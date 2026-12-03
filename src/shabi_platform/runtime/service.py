"""High-level runtime state lifecycle with idempotency and safe resume checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from .models import Checkpoint, RuntimeEvent, validate_timestamp
from .store import StateStore
from ..registry import load_yaml, platform_root


class CheckpointNotFoundError(KeyError):
    pass


class StaleCheckpointError(RuntimeError):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__("checkpoint is stale: " + "; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class ResumeResult:
    checkpoint: dict[str, Any]
    stale: bool
    stale_reasons: tuple[str, ...]
    current_git: dict[str, Any]


def _run_git(repo: Path, *args: str) -> tuple[int, str]:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    return completed.returncode, completed.stdout.strip()


def _canonical_remote(value: str) -> str:
    value = value.strip().replace("\\", "/")
    scp_match = re.fullmatch(r"[^@/]+@([^:]+):(.+)", value)
    if scp_match:
        value = f"{scp_match.group(1)}/{scp_match.group(2)}"
    elif "://" in value:
        parsed = urlsplit(value)
        host = parsed.hostname or "unknown-host"
        port = f":{parsed.port}" if parsed.port else ""
        value = f"{host}{port}{parsed.path}"
    else:
        value = re.sub(r"^[^/@]+@", "", value)
    return value.removesuffix(".git").rstrip("/").lower()


def derive_project_namespace(repo_path: Path | str) -> str:
    """Build a privacy-safe stable namespace from Git remote/root identity."""
    candidate = Path(repo_path).expanduser().resolve()
    code, root_text = _run_git(candidate, "rev-parse", "--show-toplevel")
    root = Path(root_text).resolve() if code == 0 and root_text else candidate
    remote_code, remote = _run_git(root, "remote", "get-url", "origin")
    identity = _canonical_remote(remote) if remote_code == 0 and remote else str(root).casefold()
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    display_name = identity.rsplit("/", 1)[-1] if remote_code == 0 and remote else root.name
    slug = re.sub(r"[^a-z0-9]+", "-", display_name.casefold()).strip("-")[:48] or "project"
    return f"{slug}-{digest}"


def inspect_git(repo_path: Path | str) -> dict[str, Any]:
    repo = Path(repo_path).expanduser().resolve()
    root_code, root = _run_git(repo, "rev-parse", "--show-toplevel")
    if root_code != 0:
        return {"available": False}
    head_code, head = _run_git(repo, "rev-parse", "HEAD")
    branch_code, branch = _run_git(repo, "branch", "--show-current")
    status_code, status = _run_git(repo, "status", "--porcelain=v1", "--untracked-files=normal")
    diff_code, diff = _run_git(repo, "diff", "--binary", "HEAD", "--")
    fingerprint_hash = hashlib.sha256((status + "\0" + (diff if diff_code == 0 else "")).encode("utf-8"))
    untracked_code, untracked = _run_git(repo, "ls-files", "--others", "--exclude-standard")
    if untracked_code == 0:
        root_path = Path(root).resolve()
        for relative in sorted(line for line in untracked.splitlines() if line):
            candidate = (root_path / relative).resolve()
            try:
                candidate.relative_to(root_path)
            except ValueError:
                fingerprint_hash.update(f"unsafe:{relative}".encode("utf-8"))
                continue
            fingerprint_hash.update(relative.encode("utf-8") + b"\0")
            if candidate.is_file():
                with candidate.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        fingerprint_hash.update(chunk)
            elif candidate.exists():
                fingerprint_hash.update(b"non-file")
    fingerprint = fingerprint_hash.hexdigest()
    return {
        "available": head_code == 0 and status_code == 0,
        "root_name": Path(root).name,
        "head": head if head_code == 0 else "",
        "branch": branch if branch_code == 0 else "",
        "dirty": bool(status),
        "worktree_fingerprint": fingerprint,
        "changed_files": sorted({line[3:] for line in status.splitlines() if len(line) > 3}),
    }


class RuntimeStateService:
    def __init__(self, state_root: Path | str, repo_path: Path | str, *, namespace: str | None = None) -> None:
        self.repo_path = Path(repo_path).expanduser().resolve()
        self.namespace = namespace or derive_project_namespace(self.repo_path)
        self.store = StateStore(state_root, self.namespace)

    def ingest_event(self, event: RuntimeEvent) -> tuple[dict[str, Any], bool]:
        if event.project_namespace != self.namespace:
            raise ValueError("event project namespace does not match active project")
        registered = set(load_yaml(platform_root() / "runtime" / "registry.yaml").get("event_types") or [])
        if event.event_type not in registered:
            raise ValueError(f"event type is not registered: {event.event_type}")
        document = event.to_dict()
        with self.store.lock():
            if self.store.exists("events", event.event_id):
                existing = self.store.read("events", event.event_id)
                if existing != document:
                    raise ValueError(f"event id collision: {event.event_id}")
                return existing, True
            self.store.write("events", event.event_id, document)
        return document, False

    def history(self, *, session_id: str | None = None, event_type: str | None = None) -> list[dict[str, Any]]:
        events = self.store.list("events")
        if session_id is not None:
            events = [event for event in events if event.get("session_id") == session_id]
        if event_type is not None:
            events = [event for event in events if event.get("event_type") == event_type]
        return sorted(events, key=lambda item: (item.get("timestamp", ""), item.get("event_id", "")))

    def create_checkpoint(
        self,
        session_id: str,
        context: dict[str, Any],
        *,
        label: str = "",
        checkpoint_id: str | None = None,
    ) -> dict[str, Any]:
        git = inspect_git(self.repo_path)
        structured = {
            "repository": str(self.repo_path), "projectName": self.repo_path.name,
            "projectAdapter": context.get("projectAdapter", ".shabi/project.yaml"),
            "taskObjective": context.get("taskObjective", context.get("objective", "")),
            "workflow": context.get("workflow", ""), "selectedAgents": context.get("selectedAgents", []),
            "selectedSkills": context.get("selectedSkills", []), "selectedTools": context.get("selectedTools", []),
            "completedWork": context.get("completedWork", []), "currentWork": context.get("currentWork", ""),
            "pendingWork": context.get("pendingWork", []), "decisions": context.get("decisions", []),
            "assumptions": context.get("assumptions", []), "blockers": context.get("blockers", []),
            "risks": context.get("risks", []), "validations": context.get("validations", []),
            "testEvidence": context.get("testEvidence", []), "changedFiles": git.get("changed_files", []),
            "nextRecommendedAction": context.get("nextRecommendedAction", context.get("next_step", "Review checkpoint context")),
            **context,
        }
        checkpoint = Checkpoint(
            checkpoint_id=checkpoint_id or uuid4().hex,
            session_id=session_id,
            project_namespace=self.namespace,
            context=structured,
            git=git,
            label=label,
        )
        document = checkpoint.to_dict()
        with self.store.lock():
            if self.store.exists("checkpoints", checkpoint.checkpoint_id):
                existing = self.store.read("checkpoints", checkpoint.checkpoint_id)
                comparable_existing = {key: value for key, value in existing.items() if key != "created_at"}
                comparable_new = {key: value for key, value in document.items() if key != "created_at"}
                if comparable_existing != comparable_new:
                    raise ValueError(f"checkpoint id collision: {checkpoint.checkpoint_id}")
                return existing
            self.store.write("checkpoints", checkpoint.checkpoint_id, document)
        self.ingest_event(RuntimeEvent(
            event_type="checkpoint.created", session_id=session_id, project_namespace=self.namespace,
            payload={"checkpoint_id": checkpoint.checkpoint_id}, evidence_refs=[checkpoint.checkpoint_id],
            task_id=str(structured.get("taskId") or "unspecified"),
            project_adapter=(re.sub(r"[^A-Za-z0-9._-]+", "-", str(structured["projectAdapter"] or "unknown")).strip(".-") or "unknown")[:128],
        ))
        return document

    def list_checkpoints(self, *, session_id: str | None = None) -> list[dict[str, Any]]:
        checkpoints = self.store.list("checkpoints")
        if session_id is not None:
            checkpoints = [item for item in checkpoints if item.get("session_id") == session_id]
        return sorted(checkpoints, key=lambda item: (item.get("created_at", ""), item.get("checkpoint_id", "")), reverse=True)

    def get_checkpoint(self, checkpoint_id: str) -> dict[str, Any]:
        try:
            document = self.store.read("checkpoints", checkpoint_id)
        except FileNotFoundError as exc:
            raise CheckpointNotFoundError(checkpoint_id) from exc
        if document.get("project_namespace") != self.namespace:
            raise ValueError("checkpoint belongs to another project namespace")
        return document

    def resume(self, checkpoint_id: str, *, allow_stale: bool = False, max_age_seconds: int | None = None) -> ResumeResult:
        checkpoint = self.get_checkpoint(checkpoint_id)
        current = inspect_git(self.repo_path)
        reasons = self._stale_reasons(checkpoint, current, max_age_seconds)
        self.ingest_event(RuntimeEvent(
            event_type="resume.requested", session_id=checkpoint["session_id"], project_namespace=self.namespace,
            payload={"checkpoint_id": checkpoint_id, "stale": bool(reasons)}, evidence_refs=[checkpoint_id],
            status="BLOCKED" if reasons and not allow_stale else ("WARNING" if reasons else "READY"),
        ))
        if reasons and not allow_stale:
            raise StaleCheckpointError(reasons)
        return ResumeResult(checkpoint, bool(reasons), tuple(reasons), current)

    def _stale_reasons(
        self, checkpoint: dict[str, Any], current: dict[str, Any], max_age_seconds: int | None
    ) -> list[str]:
        reasons: list[str] = []
        saved = checkpoint.get("git", {})
        if bool(saved.get("available")) != bool(current.get("available")):
            reasons.append("Git availability changed")
        elif saved.get("available"):
            saved_head = saved.get("head")
            current_head = current.get("head")
            if saved_head != current_head:
                code, _ = _run_git(self.repo_path, "merge-base", "--is-ancestor", str(saved_head), str(current_head))
                relation = "repository advanced" if code == 0 else "repository diverged"
                reasons.append(f"Git HEAD changed ({relation})")
            if saved.get("worktree_fingerprint") != current.get("worktree_fingerprint"):
                reasons.append("working tree changed")
            if saved.get("branch") != current.get("branch"):
                reasons.append("Git branch changed")
        if max_age_seconds is not None:
            if max_age_seconds < 0:
                raise ValueError("max_age_seconds must be non-negative")
            validate_timestamp(checkpoint["created_at"])
            created = datetime.fromisoformat(checkpoint["created_at"].replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - created).total_seconds() > max_age_seconds:
                reasons.append("checkpoint exceeded maximum age")
        return reasons

    def context(self, checkpoint_id: str) -> dict[str, Any]:
        return dict(self.get_checkpoint(checkpoint_id)["context"])

    def retention_report(self, *, older_than: str) -> dict[str, Any]:
        cutoff = datetime.fromisoformat(validate_timestamp(older_than).replace("Z", "+00:00"))
        matches: dict[str, list[str]] = {"events": [], "checkpoints": []}
        for collection, timestamp_key, id_key in (
            ("events", "timestamp", "event_id"),
            ("checkpoints", "created_at", "checkpoint_id"),
        ):
            for item in self.store.list(collection):
                stamp = datetime.fromisoformat(validate_timestamp(item[timestamp_key]).replace("Z", "+00:00"))
                if stamp < cutoff:
                    matches[collection].append(item[id_key])
        return {"project_namespace": self.namespace, "older_than": older_than, "candidates": matches, "count": sum(map(len, matches.values()))}

    def archive_before(self, *, older_than: str, archive_id: str | None = None) -> dict[str, Any]:
        archive_id = archive_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        with self.store.lock():
            if self.store.exists("archive-manifests", archive_id):
                raise ValueError(f"archive id already exists: {archive_id}")
            report = self.retention_report(older_than=older_than)
            moved: dict[str, list[str]] = {"events": [], "checkpoints": []}
            manifest = {
                "schema_version": 1,
                "archive_id": archive_id,
                "project_namespace": self.namespace,
                "older_than": older_than,
                "status": "planned",
                "planned_records": report["candidates"],
                "records": moved,
            }
            self.store.write("archive-manifests", archive_id, manifest)
            for collection, record_ids in report["candidates"].items():
                for record_id in record_ids:
                    self.store.archive(collection, record_id, archive_id)
                    moved[collection].append(record_id)
                    manifest["status"] = "in_progress"
                    self.store.write("archive-manifests", archive_id, manifest)
            manifest["status"] = "completed"
            self.store.write("archive-manifests", archive_id, manifest)
        return manifest
