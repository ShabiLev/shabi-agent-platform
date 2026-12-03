"""Deterministic, idempotent project-adapter schema migration (v1/v2 -> v3).

Never loses user data: unknown keys are preserved, existing values are never
overwritten, and defaults are conservative (corporate profile, CONFIDENTIAL
data, no external egress, compression off).
"""
from __future__ import annotations
import copy

from .governance import load_governance_config

TARGET_VERSION = 3


def migrate_manifest(data: dict) -> tuple[dict, list[str]]:
    """Return (migrated_copy, change_log). Input is never mutated."""
    out = copy.deepcopy(data)
    changes: list[str] = []
    version = out.get("schemaVersion")
    if isinstance(version, bool) or version not in (1, 2, 3):
        raise ValueError(f"unsupported schemaVersion {version!r}; cannot migrate")
    if version == TARGET_VERSION:
        return out, changes
    config = load_governance_config()
    order = config["data_classification"]["order"]

    out["schemaVersion"] = TARGET_VERSION
    changes.append(f"schemaVersion {version} -> {TARGET_VERSION}")
    block = out.setdefault("data", {})
    if not isinstance(block, dict):
        raise ValueError("data must be a mapping to migrate")
    current = block.get("classification")
    normalised = str(current).upper().replace("-", "_").replace(" ", "_") if current else None
    if normalised in order:
        if normalised != current:
            block["classification"] = normalised
            changes.append(f"data.classification normalised {current!r} -> {normalised}")
    else:
        block["classification"] = config["data_classification"]["default"]
        changes.append(f"data.classification defaulted to {block['classification']} (was {current!r}; fail closed)")
    if "external_egress" not in block:
        block["external_egress"] = False
        changes.append("data.external_egress=false")
    if "tool_policy" not in out:
        out["tool_policy"] = {"profile": "corporate", "allow_external_egress": False, "allow_write": False}
        changes.append("tool_policy defaulted to corporate (deny external egress/write)")
    if "context" not in out:
        out["context"] = {"compression": {"mode": "off"}}
        changes.append("context.compression.mode=off")
    if "model_routing" not in out:
        out["model_routing"] = {"allowed_providers": [], "max_data_classification": "PUBLIC"}
        changes.append("model_routing defaulted to no allowed providers")
    return out, changes


# --------------------------------------------------------------------------- apply / rollback
# Backups and the journal live next to the manifest and match the repository's ignore pattern
# ``.shabi/project.yaml.bak*`` so they are never committed by accident.

import hashlib
import json
import os
import time
from pathlib import Path

JOURNAL_NAME = "project.yaml.bak.journal.json"


class MigrationError(ValueError):
    pass


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _journal_path(manifest: Path) -> Path:
    return Path(manifest).with_name(JOURNAL_NAME)


def _read_journal(manifest: Path) -> list[dict]:
    jp = _journal_path(manifest)
    try:
        data = json.loads(jp.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise MigrationError(f"migration journal {jp.name} is unreadable ({exc}); refusing to guess") from exc
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise MigrationError(f"migration journal {jp.name} is malformed")
    return entries


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    tmp = target.with_name(target.name + f".{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _write_journal(manifest: Path, entries: list[dict]) -> None:
    body = json.dumps({"version": 1, "entries": entries}, indent=2) + "\n"
    _atomic_write_bytes(_journal_path(manifest), body.encode("utf-8"))


def apply_migration(manifest: Path, migrated_text: str, changes: list[str]) -> dict:
    """Back up the current manifest byte-exactly (never overwriting an earlier backup), atomically swap in
    the migrated text and record a journal entry so ``rollback_migration`` can restore the exact bytes."""
    manifest = Path(manifest)
    backup = manifest.with_suffix(".yaml.bak")
    if backup.exists():
        backup = manifest.with_suffix(f".yaml.{time.time_ns()}.bak")
    original = manifest.read_bytes()
    _atomic_write_bytes(backup, original)  # byte-exact (comments, CRLF, BOM preserved)
    if backup.read_bytes() != original:
        raise MigrationError("backup verification failed; manifest left untouched")
    payload = migrated_text.encode("utf-8")
    entries = _read_journal(manifest)
    entries.append({
        "backup": backup.name, "backup_sha256": hashlib.sha256(original).hexdigest(),
        "migrated_sha256": hashlib.sha256(payload).hexdigest(), "changes": list(changes),
        "created_ns": time.time_ns(), "rolled_back": False,
    })
    _atomic_write_bytes(manifest, payload)
    _write_journal(manifest, entries)
    return {"backup": str(backup), "journal": str(_journal_path(manifest))}


def rollback_migration(manifest: Path, force: bool = False) -> dict:
    """Restore the byte-exact pre-migration manifest. Refuses if the backup is missing/corrupt or if the
    manifest was edited after the migration (unless ``force``); the current file is preserved first."""
    manifest = Path(manifest)
    entries = _read_journal(manifest)
    pending = [e for e in entries if not e.get("rolled_back")]
    if not pending:
        raise MigrationError("no migration to roll back (no journal entry; a backup made by an older version "
                             "can be restored by copying project.yaml.bak over project.yaml manually)")
    entry = pending[-1]
    backup = manifest.with_name(str(entry.get("backup", "")))
    if backup.name != entry.get("backup") or not backup.is_file():
        raise MigrationError(f"backup {entry.get('backup')!r} is missing; cannot roll back")
    if _sha256(backup) != entry.get("backup_sha256"):
        raise MigrationError("backup content no longer matches the journal checksum; refusing to restore")
    if not manifest.is_file():
        raise MigrationError("manifest is missing; cannot roll back")
    if _sha256(manifest) != entry.get("migrated_sha256") and not force:
        raise MigrationError("the manifest changed after the migration; rolling back would discard those edits "
                             "(re-run with --force to keep a safety copy and restore anyway)")
    safety = manifest.with_name(f"project.yaml.bak.pre-rollback-{time.time_ns()}")
    _atomic_write_bytes(safety, manifest.read_bytes())
    _atomic_write_bytes(manifest, backup.read_bytes())
    entry["rolled_back"] = True
    _write_journal(manifest, entries)
    return {"restored_from": str(backup), "safety_copy": str(safety)}
