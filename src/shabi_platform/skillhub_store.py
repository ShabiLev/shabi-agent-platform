"""Operational, governed skill hub: durable state on top of the static inspector.

Lifecycle: discover -> catalog -> import (quarantine) -> provenance -> license validation ->
evaluation -> conflict/duplicate detection -> version pin -> approval -> activation ->
update -> deactivation -> rollback -> remove.

Hard guarantees (enforced by construction, covered by tests):
  * Nothing from a skill tree is ever executed, imported or fetched; there is no network code.
  * State lives OUTSIDE the repo tree by default (``$SHABI_STATE_DIR`` / per-user dir); the
    canonical registries (``skills/registry.yaml``) are never modified by the hub.
  * Content is copied (never following links, no executable bit) into a sha256-keyed
    store; every use re-verifies the pinned checksum and a mismatch auto-quarantines.
  * Promotion quarantine -> approved needs an ``ApprovalAuthority``-verified approval by a
    reviewer distinct from the importer; without an authority the answer is UNVERIFIED.
  * Activation writes ONLY ``<project>/.shabi/skills.enabled.yaml``.
  * The ledger is append-only JSONL with a hash chain. It is tamper-EVIDENT against partial
    edits, not tamper-PROOF: a writer with disk access can recompute the whole chain
    (there is no external anchor or signing key).

Known limits (see docs/SKILL_HUB.md): heuristic detection, no behavioural sandbox
(``NOT_VERIFIED``), signature verification only for an optional detached Ed25519 signature checked against pinned trusted signers
(``skillhub_signing``); otherwise source metadata is declared by the importer and unsigned, and an optional detached sha256 manifest gives integrity-only checking, single-writer.
"""
from __future__ import annotations

import datetime as _dt
import difflib
import hashlib
import json
import os
import time
import re
import stat
import tempfile
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

import yaml

from . import skillhub as hub
from .skillhub_signing import INVALID as SIG_INVALID, TAMPERED as SIG_TAMPERED, UNSIGNED as SIG_UNSIGNED, normalize_trust_store, verify_signature_file
from .plan_lifecycle import ApprovalAuthority, _ident, evidence_hash, task_content_hash
from .execution import keys as _keys
from .registry import load_bundle, load_yaml, platform_root

SCHEMA_VERSION = 1
ENABLED_FILE = Path(".shabi") / "skills.enabled.yaml"
OWNER_MARKER = ".shabi-hub-owner"
LEDGER_NAME = "ledger.jsonl"
STATE_NAME = "state.json"

QUARANTINED, PENDING, APPROVED, REJECTED = "QUARANTINED", "PENDING", "APPROVED", "REJECTED"
NOT_VERIFIED = "NOT_VERIFIED"
BLOCKING, OVERLAP = "blocking", "overlap"

_SHA_RE = re.compile(r"^[0-9a-f]{64}\Z")
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}\Z")
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}\Z")
_RESERVED_WIN = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_TOKEN_RE = re.compile(r"[^\W_]{3,}", re.UNICODE)


class HubError(ValueError):
    """A refusal. ``code`` is machine readable; the message never contains file contents."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --------------------------------------------------------------------------- utils

def _real_versions(rec: Mapping[str, Any]) -> dict[str, Any]:
    """Versions that came from a real folder import. Stubs re-registered from a manifest carry UNTRUSTED declared data and never
    take part in collision / namespace / duplicate decisions."""
    return {k: v for k, v in (rec.get("versions") or {}).items() if not v.get("fromManifest")}


MAX_PROVENANCE_BYTES = 8 * 1024
_PROV_STR_KEYS = ("repo", "ref", "commit_sha", "url", "namespace", "author", "attribution")


def _sanitize_manifest_provenance(raw: Any, where: str) -> dict[str, Any]:
    """Imported provenance is DATA from an unsigned-trust file: bound its size, type-check every field, keep only known string fields."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise HubError("manifest_invalid", f"provenance for {where} must be an object")
    try:
        size = len(json.dumps(raw, ensure_ascii=False, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        raise HubError("manifest_invalid", f"provenance for {where} is not serialisable") from None
    if size > MAX_PROVENANCE_BYTES:
        raise HubError("manifest_invalid", f"provenance for {where} exceeds {MAX_PROVENANCE_BYTES} bytes")
    out: dict[str, Any] = {}
    for k in _PROV_STR_KEYS:
        if k in raw and raw[k] is not None:
            if not isinstance(raw[k], str) or len(raw[k]) > 500:
                raise HubError("manifest_invalid", f"provenance.{k} for {where} must be a string of at most 500 chars")
            out[k] = raw[k]
    return out


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(10):  # Windows: a scanner/indexer can briefly hold the target open
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _inside(child: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(os.path.realpath(child)), os.path.normcase(os.path.realpath(parent))]) \
            == os.path.normcase(os.path.realpath(parent))
    except ValueError:
        return False


def default_hub_dir() -> Path:
    """User-level hub state dir OUTSIDE any repo tree (reuses the tool_runtime state convention)."""
    from .tool_runtime import default_state_dir  # lazy: keeps this module importable standalone
    return default_state_dir(Path.home()) / "skillhub"


def project_key(project_root: str | os.PathLike) -> str:
    return _sha(os.path.normcase(os.path.realpath(str(project_root))).encode("utf-8"))[:16]


_NS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def skill_key(namespace: str | None, name: str) -> str:
    """Hub state key: ``namespace/name`` when the importer declares a namespace, else the bare name.
    Two namespaces may therefore hold the same skill name (and even the same version) side by side."""
    return f"{namespace}/{name}" if namespace else name


def key_name(key: str) -> str:
    """The bare skill name (directory / frontmatter ``name``) of a hub key."""
    return key.rsplit("/", 1)[-1]


def _tokens(text: str, stop: set[str]) -> set[str]:
    norm = unicodedata.normalize("NFKC", text or "").casefold()
    return {t for t in _TOKEN_RE.findall(norm) if t not in stop}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def tree_digest(root: Path) -> str | None:
    """Recompute the inspector's content checksum without following links. ``None`` if the tree
    contains links/special files (treated by callers as a mismatch)."""
    entries: list[tuple[str, str]] = []
    for directory, dirs, files in os.walk(root, topdown=True, followlinks=False):
        base = Path(directory)
        for d in list(dirs):
            if hub._is_link(base / d):
                return None
        for name in files:
            p = base / name
            try:
                if hub._is_link(p) or not stat.S_ISREG(p.lstat().st_mode):
                    return None
                entries.append((p.relative_to(root).as_posix(), _sha(p.read_bytes())))
            except OSError:
                return None
    digest = hashlib.sha256()
    for rel, h in sorted(entries):
        digest.update(rel.encode("utf-8") + b"\0" + h.encode("ascii") + b"\n")
    return digest.hexdigest()


def _body_sha(skill_md: str) -> str:
    lines = skill_md.lstrip("﻿").splitlines()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0) if lines and lines[0].strip() == "---" else 0
    body = "\n".join(lines[end + 1:] if end else lines)
    return _sha(" ".join(body.split()).casefold().encode("utf-8"))


def _check_names(rel_parts: tuple[str, ...]) -> str | None:
    for part in rel_parts:
        stem = part.split(".")[0].casefold()
        if stem in _RESERVED_WIN:
            return f"windows reserved device name: {part[:40]}"
        if part.endswith((" ", ".")) or "\\" in part or ":" in part or any(ord(c) < 32 for c in part):
            return f"unsafe file name: {part[:40]!r}"
    return None


def _copy_tree(src: Path, dst: Path) -> None:
    """Copy regular files only (never follow links), no exec bit. Raises HubError on anything odd."""
    seen: set[str] = set()
    total = 0
    count = 0
    dst.mkdir(parents=True, exist_ok=False)
    for directory, dirs, files in os.walk(src, topdown=True, followlinks=False):
        base = Path(directory)
        for d in sorted(dirs):
            if hub._is_link(base / d):
                raise HubError("unsafe_tree", "directory link encountered while copying")
        for name in sorted(files):
            p = base / name
            rel = p.relative_to(src)
            bad = _check_names(rel.parts)
            if bad:
                raise HubError("unsafe_tree", bad)
            if rel.as_posix().casefold() in seen:
                raise HubError("unsafe_tree", f"case-insensitive path collision: {rel.as_posix()[:60]}")
            seen.add(rel.as_posix().casefold())
            if hub._is_link(p) or not stat.S_ISREG(p.lstat().st_mode):
                raise HubError("unsafe_tree", "link or special file encountered while copying")
            count += 1
            data = p.read_bytes()
            total += len(data)
            if len(data) > hub.MAX_FILE_BYTES or total > hub.MAX_TOTAL_BYTES or count > hub.MAX_FILES:
                raise HubError("unsafe_tree", "size limits exceeded while copying")
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "xb") as fh:
                fh.write(data)
            os.chmod(target, 0o644)  # normalise: never executable


def _is_reparse(path: Path) -> bool:
    """Symlink, Windows junction or any reparse point. ``os.walk`` does NOT treat a junction as a
    link (``islink`` is False), so it would descend into it and delete the TARGET's files."""
    if hub._is_link(path):
        return True
    junction = getattr(os.path, "isjunction", None)
    return bool(junction(str(path))) if junction else False


def _rmtree_fd(dir_fd: int) -> None:
    """POSIX: delete the CONTENTS of an already-open directory using only dir_fd-relative, no-follow calls, so a
    link swapped in after the check cannot redirect the deletion (no check-then-use window)."""
    for name in os.listdir(dir_fd):
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        if stat.S_ISDIR(st.st_mode):
            sub = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
            try:
                _rmtree_fd(sub)
            finally:
                os.close(sub)
            os.rmdir(name, dir_fd=dir_fd)
        else:  # regular file or symlink (a symlink is unlinked itself)
            os.unlink(name, dir_fd=dir_fd)


def _rmtree_safe(directory: Path) -> None:
    """Recursively delete ``directory`` without ever descending into a link/junction/reparse point.
    POSIX: fully fd-relative (O_NOFOLLOW) - race-free. Windows: no dir_fd API exists, so each directory is
    re-checked as a reparse point immediately before it is listed and again before each removal; a residual
    microsecond check-then-use window remains there (documented in docs/SKILL_HUB.md)."""
    if hasattr(os, "O_NOFOLLOW") and os.listdir in getattr(os, "supports_fd", set()):
        fd = os.open(str(directory), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            _rmtree_fd(fd)
        finally:
            os.close(fd)
        os.rmdir(directory)
        return
    if _is_reparse(directory):
        raise HubError("not_owned", "refusing to descend into a link/junction")
    with os.scandir(directory) as it:
        entries = list(it)
    for entry in entries:
        p = Path(entry.path)
        if _is_reparse(p):
            try:
                os.unlink(p)
            except (IsADirectoryError, PermissionError, OSError):
                os.rmdir(p)  # junction: removes the link only, not the target's contents
        elif entry.is_dir(follow_symlinks=False):
            _rmtree_safe(p)
        else:
            if os.name == "nt":
                os.chmod(p, 0o666)
            os.unlink(p)
    if _is_reparse(directory):  # swapped for a link while we worked: never rmdir through it
        raise HubError("not_owned", "directory became a link during removal")
    os.rmdir(directory)


def _remove_owned(directory: Path, expected_parent: Path) -> None:
    """Delete a tool-owned directory: must be a direct child of expected_parent, carry the owner
    marker, never descends into links (a link is unlinked itself, never followed)."""
    if os.path.normcase(os.path.realpath(directory.parent)) != os.path.normcase(os.path.realpath(expected_parent)):
        raise HubError("not_owned", "directory is not directly under the hub area")
    if _is_reparse(directory) or not (directory / OWNER_MARKER).is_file():
        raise HubError("not_owned", "missing ownership marker or directory is a link; refusing to delete")
    _rmtree_safe(directory)


# ------------------------------------------------------------------------- config

def load_hub_config(root: Path | None = None) -> dict[str, Any]:
    root = Path(root) if root else platform_root()
    cfg = load_yaml(root / "config" / "skillhub.yaml")
    problems: list[str] = []
    sim = cfg.get("semantic_similarity")
    if not isinstance(sim, dict) or not isinstance(sim.get("threshold"), (int, float)) or isinstance(sim.get("threshold"), bool) \
            or not 0 < sim["threshold"] <= 1:
        problems.append("semantic_similarity.threshold must be a number in (0, 1]")
    elif not isinstance(sim.get("min_tokens"), int) or sim["min_tokens"] < 1 or not isinstance(sim.get("stopwords"), list):
        problems.append("semantic_similarity.min_tokens must be a positive int and stopwords a list")
    rules = cfg.get("collision_rules")
    if not isinstance(rules, dict) or not isinstance(rules.get("reserved_prefixes"), list) \
            or not isinstance(rules.get("trusted_namespaces"), list) or not isinstance(rules.get("aliases"), dict):
        problems.append("collision_rules needs reserved_prefixes (list), trusted_namespaces (list), aliases (map)")
    signing = cfg.get("signing")
    if signing is not None:
        if not isinstance(signing, dict) or not isinstance(signing.get("trusted_signers", []), list):
            problems.append("signing.trusted_signers must be a list")
        else:
            problems.extend(normalize_trust_store(signing.get("trusted_signers", []))[1])
    activation = cfg.get("activation")
    if activation is not None and (not isinstance(activation, dict) or set(activation) - {"require_sandbox_test"}
                                   or not isinstance(activation.get("require_sandbox_test", False), bool)):
        problems.append("activation may only contain require_sandbox_test (boolean)")
    if cfg.get("version") != 1:
        problems.append("version must be 1")
    if problems:
        raise HubError("invalid_config", "; ".join(problems))
    return cfg


def load_sources(root: Path | None = None) -> dict[str, Any]:
    """Load + validate the curated local catalog. Offline snapshot only; nothing is fetched."""
    root = Path(root) if root else platform_root()
    data = load_yaml(root / "config" / "skill-sources.yaml")
    if data.get("version") != 1 or data.get("mode") != "offline-snapshot" or data.get("network") != "disabled":
        raise HubError("invalid_sources", "skill-sources.yaml must be version 1, mode offline-snapshot, network disabled")
    seen: set[str] = set()
    for src in data.get("sources") or []:
        if not isinstance(src, dict) or not all(isinstance(src.get(k), str) and src[k] for k in ("id", "repo", "ref", "commit_sha", "license")):
            raise HubError("invalid_sources", "each source needs id, repo, ref, commit_sha, license (use 'unknown' explicitly)")
        if src["id"] in seen:
            raise HubError("invalid_sources", f"duplicate source id {src['id']}")
        seen.add(src["id"])
    return data


def approval_request(skill_id: str, version: str, sha256: str, importer: str, license_value: str | None) -> dict[str, Any]:
    """The (plan_id, task, evidence) triple a reviewer signs with ``ApprovalAuthority.sign``."""
    task = {"id": f"approve:{skill_id}@{version}", "owner": importer, "risk": "skill-activation",
            "acceptance_criteria": [f"sha256={sha256}", f"license={license_value or 'unknown'}"]}
    evidence = {"skill": skill_id, "version": version, "sha256": sha256}
    return {"plan_id": f"skillhub:{skill_id}", "task": task, "evidence": evidence}


# --------------------------------------------------------------------------- store

class HubStore:
    """Durable hub. Single-writer; every mutating verb appends a hash-chained ledger entry."""

    def __init__(self, state_dir: str | os.PathLike | None = None, *, registry_root: str | os.PathLike | None = None,
                 bundle: Any | None = None, allow_in_repo: bool = False):
        self.root = Path(state_dir) if state_dir is not None else default_hub_dir()
        self.registry_root = Path(registry_root) if registry_root is not None else platform_root()
        if not allow_in_repo and _inside(self.root, platform_root()):
            raise HubError("state_in_repo", "hub state must live outside the repository tree")
        if self.root.exists() and hub._is_link(self.root):
            raise HubError("state_is_link", "hub state dir is a symlink/junction")
        for sub in ("quarantine", "store"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._bundle = bundle
        self.config = load_hub_config(self.registry_root if (self.registry_root / "config" / "skillhub.yaml").is_file() else None)
        self._reg_cache: list[dict[str, Any]] | None = None
        self.networkAccessed = False
        self.executed = False

    # ---- paths / bundle
    @property
    def ledger_path(self) -> Path:
        return self.root / LEDGER_NAME

    @property
    def state_path(self) -> Path:
        return self.root / STATE_NAME

    def _get_bundle(self) -> Any:
        if self._bundle is None:
            self._bundle = load_bundle(self.registry_root)
        return self._bundle

    def _dir(self, area: str, sha: str) -> Path:
        if area not in ("quarantine", "store") or not _SHA_RE.match(sha):
            raise HubError("bad_path", "invalid area or checksum")
        return self.root / area / sha

    # ---- state
    def _load(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"schemaVersion": SCHEMA_VERSION, "skills": {}}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HubError("state_corrupt", f"state file unreadable: {type(exc).__name__}") from exc
        if not isinstance(data, dict) or data.get("schemaVersion") != SCHEMA_VERSION or not isinstance(data.get("skills"), dict):
            raise HubError("state_corrupt", "state file has an unexpected shape")
        return data

    def _save(self, state: dict[str, Any]) -> None:
        _atomic_write_text(self.state_path, json.dumps(state, indent=2, sort_keys=True))

    # ---- ledger
    def _ledger_entries(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        out = []
        for i, line in enumerate(self.ledger_path.read_text(encoding="utf-8").split("\n")):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError as exc:
                    raise HubError("ledger_corrupt", f"line {i + 1} is not valid JSON (torn or edited)") from exc
        return out

    INTERNAL_ONLY_EVENTS = frozenset({"approve"})

    def ledger_append(self, event: str, actor: str, data: Mapping[str, Any]) -> dict[str, Any]:
        """PUBLIC append. The 'approve' event is internal-only: it is written exclusively by
        ``approve()`` after a verified ApprovalAuthority token, never by a caller."""
        if event in self.INTERNAL_ONLY_EVENTS:
            raise HubError("internal_event", f"ledger event {event!r} can only be written by a verified approval")
        return self._ledger_append(event, actor, data)

    def _ledger_append(self, event: str, actor: str, data: Mapping[str, Any]) -> dict[str, Any]:
        entries = self._ledger_entries()
        self._verify_chain(entries)
        prev = entries[-1]["hash"] if entries else "0" * 64
        entry = {"seq": len(entries) + 1, "ts": _now(), "event": event, "actor": actor, "data": dict(data), "prev": prev}
        entry["hash"] = _sha(_canon(entry).encode("utf-8"))
        entry["mac"] = _keys.sign("ledger", dict(entry))  # HMAC (per-user key): a rewritten-and-rehashed ledger fails
        line = (json.dumps(entry, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
        fd = os.open(self.ledger_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line)
            os.fsync(fd)
        finally:
            os.close(fd)
        return entry

    @staticmethod
    def _verify_chain(entries: list[dict[str, Any]]) -> None:
        prev = "0" * 64
        for i, e in enumerate(entries):
            body = {k: v for k, v in e.items() if k not in ("hash", "mac")}
            if e.get("seq") != i + 1 or e.get("prev") != prev or e.get("hash") != _sha(_canon(body).encode("utf-8")):
                raise HubError("ledger_corrupt", f"hash chain broken at entry {i + 1}")
            if not _keys.verify("ledger", {k: v for k, v in e.items() if k != "mac"}, e.get("mac")):
                raise HubError("ledger_corrupt", f"entry {i + 1} has no valid HMAC (ledger rewritten outside the hub)")
            prev = e["hash"]

    def verify_ledger(self) -> dict[str, Any]:
        """Chain verification + cross-check that every APPROVED version has a matching approval event."""
        problems: list[str] = []
        try:
            entries = self._ledger_entries()
            self._verify_chain(entries)
        except HubError as exc:
            return {"ok": False, "entries": 0, "head": None, "problems": [str(exc)]}
        approvals = {(e["data"].get("skill"), e["data"].get("version"), e["data"].get("sha256"))
                     for e in entries if e["event"] == "approve"}
        for sid, rec in self._load()["skills"].items():
            for ver, v in rec["versions"].items():
                if v["status"] == APPROVED and (sid, ver, v["sha256"]) not in approvals:
                    problems.append(f"{sid}@{ver}: APPROVED in state but no matching approval in ledger")
        return {"ok": not problems, "entries": len(entries), "head": entries[-1]["hash"] if entries else None,
                "problems": problems}

    # ---- registered skills (read-only)
    def _registered(self) -> list[dict[str, Any]]:
        if self._reg_cache is not None:
            return self._reg_cache
        reg = load_yaml(self.registry_root / "skills" / "registry.yaml")
        stop = set(self.config["semantic_similarity"]["stopwords"])
        out = []
        for entry in reg.get("skills") or []:
            if not isinstance(entry, dict) or not entry.get("id") or not entry.get("path"):
                continue
            path = self.registry_root / "skills" / str(entry["path"])
            if hub._unsafe_relative(str(entry["path"])) or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            desc = hub._skill_description(text)
            out.append({"id": str(entry["id"]), "description": desc, "bodySha256": _body_sha(text),
                        "tokens": _tokens(desc, stop), "text": text})
        self._reg_cache = out
        return out

    # ---- conflicts
    def detect_conflicts(self, name: str, description: str, *, body_sha: str, sha256: str, aliases: list[str] | None = None,
                         namespace: str | None = None, repo: str | None = None, state: dict[str, Any] | None = None,
                         key: str | None = None) -> list[dict[str, Any]]:
        cfg = self.config
        key = key or skill_key(namespace, name)
        state = state or self._load()
        found: list[dict[str, Any]] = []
        norm = lambda s: s.casefold().replace("_", "-")  # noqa: E731
        try:
            registered = self._registered()
        except Exception as exc:
            return [{"kind": "registry_unavailable", "severity": BLOCKING, "with": "skills/registry.yaml",
                     "detail": f"cannot compare against registry: {type(exc).__name__}"}]
        ids, _err = hub._registered_ids(self.registry_root, self._get_bundle())
        if ids is not None:
            hit = hub._shadow_check(name, ids)
            if hit:
                found.append({"kind": "id_collision", "severity": BLOCKING, "with": hit[0], "detail": f"id equals registered {hit[1]}"})
        for alias in list(aliases or []) + [a for a, c in cfg["collision_rules"]["aliases"].items() if norm(str(c)) == norm(name)]:
            if ids is not None and hub._shadow_check(str(alias), ids):
                found.append({"kind": "alias_collision", "severity": BLOCKING, "with": str(alias), "detail": "alias equals a registered id"})
            if str(alias) in state["skills"] and _real_versions(state["skills"][str(alias)]) and norm(str(alias)) != norm(name):
                found.append({"kind": "alias_collision", "severity": BLOCKING, "with": str(alias), "detail": "alias equals a hub skill id"})
        for alias, canon in cfg["collision_rules"]["aliases"].items():
            if norm(str(alias)) == norm(name) and norm(str(canon)) != norm(name):
                found.append({"kind": "alias_collision", "severity": BLOCKING, "with": str(canon), "detail": "name is a configured alias of another skill"})
        if any(name.startswith(p) for p in cfg["collision_rules"]["reserved_prefixes"]) \
                and namespace not in cfg["collision_rules"]["trusted_namespaces"]:
            found.append({"kind": "reserved_namespace", "severity": BLOCKING, "with": name,
                          "detail": "name uses a reserved platform prefix without a trusted namespace"})
        existing = state["skills"].get(key)
        if existing and _real_versions(existing) and repo is not None:
            real = _real_versions(existing)
            repos = {v["provenance"].get("repo") for v in real.values()}
            if real and repo not in repos:
                found.append({"kind": "namespace_collision", "severity": BLOCKING, "with": name,
                              "detail": "same id already imported from a different source repo"})
        for reg in registered:
            if reg["bodySha256"] == body_sha and norm(reg["id"]) != norm(name):
                found.append({"kind": "duplicate_content", "severity": BLOCKING, "with": reg["id"], "detail": "identical SKILL.md body to a registered skill"})
        for sid, rec in state["skills"].items():
            if sid == key:
                continue
            for ver, v in _real_versions(rec).items():
                if v["bodySha256"] == body_sha or v["sha256"] == sha256:
                    found.append({"kind": "duplicate_content", "severity": BLOCKING, "with": f"{sid}@{ver}", "detail": "identical content to a hub entry"})
        sim = cfg["semantic_similarity"]
        stop = set(sim["stopwords"])
        mine = _tokens(description, stop)
        if len(mine) >= sim["min_tokens"]:
            pool = [(r["id"], r["tokens"], "registry") for r in registered if norm(r["id"]) != norm(name)]
            pool += [(sid, set(_real_versions(rec)[max(_real_versions(rec), key=lambda k: _real_versions(rec)[k]["importedAt"])]["descTokens"]), "hub")
                     for sid, rec in state["skills"].items() if sid != key and _real_versions(rec)]
            for oid, toks, where in pool:
                if len(toks) >= sim["min_tokens"]:
                    score = jaccard(mine, toks)
                    if score >= sim["threshold"]:
                        found.append({"kind": "semantic_overlap", "severity": OVERLAP, "with": f"{where}:{oid}", "score": round(score, 3),
                                      "detail": f"description token Jaccard {score:.2f} >= {sim['threshold']}"})
        seen = set()
        uniq = []
        for c in found:
            key = (c["kind"], c["with"])
            if key not in seen:
                seen.add(key)
                uniq.append(c)
        return uniq

    # ---- discover / catalog
    def discover(self, query: str | None = None) -> dict[str, Any]:
        data = load_sources(self.registry_root if (self.registry_root / "config" / "skill-sources.yaml").is_file() else None)
        toks = [t for t in (query or "").casefold().split() if t]
        results = [s for s in data.get("sources") or [] if all(t in _canon(s).casefold() for t in toks)]
        return {"source": "local-curated-catalog", "mode": data["mode"], "snapshotDate": data.get("snapshot_date"),
                "networkAccessed": False, "count": len(results), "sources": results,
                "note": "records only; the hub never fetches. Obtain the folder yourself, then `import`."}

    def _source_listed(self, repo: str, commit: str) -> dict[str, Any]:
        try:
            data = load_sources(self.registry_root if (self.registry_root / "config" / "skill-sources.yaml").is_file() else None)
        except Exception:
            return {"listed": False, "note": "catalog unavailable"}
        for s in data.get("sources") or []:
            if s["repo"] == repo:
                return {"listed": True, "sourceId": s["id"], "catalogCommit": s["commit_sha"],
                        "commitMatchesCatalog": s["commit_sha"] == commit}
        return {"listed": False}

    # ---- import
    def import_skill(self, source_path: str | os.PathLike, source_meta: Mapping[str, Any], *, actor: str,
                     integrity_manifest: str | os.PathLike | None = None, _expected_id: str | None = None,
                     signature: str | os.PathLike | None = None, trusted_signers: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
        if not isinstance(actor, str) or not actor.strip():
            raise HubError("actor_required", "an importing actor identity is required")
        meta = self._validate_source_meta(source_meta)
        src = Path(source_path)
        if src.is_file():
            raise HubError("archive_not_importable", "archives are never extracted by the hub; unpack in a sandbox and import the folder")
        report = hub.inspect_skill(src, registry_root=self.registry_root, bundle=self._get_bundle())
        name = report.get("name")
        if report["disposition"] == hub.REJECT or not name or hub.validate_skill_name(name) or not (report.get("checksum") or {}).get("value"):
            self._ledger_append("import_rejected", actor, {"name": name if isinstance(name, str) and not hub.validate_skill_name(name) else None,
                                                          "codes": sorted({r["code"] for r in report["reasons"]})[:20], "repo": meta["repo"]})
            return {"ok": False, "status": REJECTED, "name": name, "reasons": report["reasons"], "copied": False}
        if _expected_id and key_name(_expected_id) != name:
            raise HubError("id_mismatch", f"update source is '{name}', expected '{key_name(_expected_id)}'")
        sha = report["checksum"]["value"]
        integrity = self._check_integrity(src, integrity_manifest, report)
        if integrity["status"] == "MISMATCH":
            self._ledger_append("import_rejected", actor, {"name": name, "codes": ["integrity_manifest_mismatch"], "repo": meta["repo"]})
            return {"ok": False, "status": REJECTED, "name": name, "integrity": integrity, "copied": False,
                    "reasons": [{"code": "integrity_manifest_mismatch", "severity": "reject", "message": "detached sha256 manifest does not match the folder"}]}
        sigcheck = verify_signature_file(sha, signature, trusted_signers if trusted_signers is not None else (self.config.get("signing") or {}).get("trusted_signers"))
        if sigcheck["status"] in (SIG_INVALID, SIG_TAMPERED):  # a PRESENT but bad signature is never downgraded to "unsigned"
            self._ledger_append("import_rejected", actor, {"name": name, "codes": ["signature_" + sigcheck["status"].lower()], "repo": meta["repo"]})
            return {"ok": False, "status": REJECTED, "name": name, "signature": sigcheck, "copied": False,
                    "reasons": [{"code": "signature_" + sigcheck["status"].lower(), "severity": "reject", "message": sigcheck["reason"]}]}
        state = self._load()
        skill_md = (src / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        front, _ = hub.parse_frontmatter(skill_md)
        front = front or {}
        fmeta = front.get("metadata") if isinstance(front.get("metadata"), dict) else {}
        version = fmeta.get("version") if isinstance(fmeta.get("version"), (str, int, float)) and not isinstance(fmeta.get("version"), bool) else None
        version = str(version) if version is not None else None
        if version is None or not _VERSION_RE.match(version):
            version = f"sha-{sha[:12]}"
        if meta.get("namespace") is not None and not _NS_RE.match(meta["namespace"]):
            raise HubError("bad_source_meta", "namespace must be 1-64 chars of letters, digits, '.', '_' or '-' (no '/')")
        key = skill_key(meta.get("namespace"), name)
        rec = state["skills"].get(key)
        if rec and version in rec["versions"] and rec["versions"][version].get("fromManifest"):
            # content-less stub from import_manifest (untrusted declared data): a real folder import always replaces it, whatever
            # sha256 the stub claimed, so a hostile pre-registered stub cannot make a legitimate import fail
            if rec["versions"][version]["sha256"] != sha:
                self._ledger_append("manifest_stub_replaced", actor, {"skill": key, "version": version, "stubSha256": rec["versions"][version]["sha256"], "sha256": sha})
            del rec["versions"][version]
        if rec and version in rec["versions"]:
            if rec["versions"][version]["sha256"] == sha:
                return {"ok": True, "status": rec["versions"][version]["status"], "name": name, "version": version,
                        "sha256": sha, "idempotent": True, "copied": False}
            self._ledger_append("import_refused", actor, {"skill": key, "version": version, "code": "version_content_mismatch"})
            raise HubError("version_content_mismatch", f"{key}@{version} already exists with different content; bump the version (versions are immutable)")
        aliases = [str(a) for a in (fmeta.get("aliases") or []) if isinstance(a, str)] if isinstance(fmeta.get("aliases"), list) else []
        description = report.get("description") or ""
        conflicts = self.detect_conflicts(name, description, body_sha=_body_sha(skill_md), sha256=sha, aliases=aliases,
                                          namespace=meta.get("namespace"), repo=meta["repo"], state=state, key=key)
        # copy into quarantine, then re-inspect the COPY (guards against source changing mid-import)
        qdir = self._dir("quarantine", sha)
        if qdir.exists():
            self._drop_dir("quarantine", sha)
        try:
            qdir.mkdir(parents=True)
            _atomic_write_text(qdir / OWNER_MARKER, json.dumps({"owner": "shabi-skillhub", "sha256": sha, "skill": name}))
            _copy_tree(src.resolve(), qdir / name)
        except HubError:
            self._drop_dir("quarantine", sha)
            raise
        copy_report = hub.inspect_skill(qdir / name, registry_root=self.registry_root, bundle=self._get_bundle())
        if (copy_report.get("checksum") or {}).get("value") != sha:
            self._drop_dir("quarantine", sha)
            raise HubError("source_changed", "source folder changed during import; nothing was recorded")
        reasons = [f"{r['code']}: {r['message']}" for r in report["reasons"]]
        blocking = [c for c in conflicts if c["severity"] == BLOCKING]
        status = PENDING if report["disposition"] == hub.ACCEPT and not blocking else QUARANTINED
        perms = report.get("permissions") or []
        endpoints = report.get("externalEndpoints") or []
        record = {
            "version": version, "sha256": sha, "bodySha256": _body_sha(skill_md), "status": status, "area": "quarantine",
            "importedAt": _now(), "importedBy": actor.strip(), "descTokens": sorted(_tokens(description, set(self.config["semantic_similarity"]["stopwords"]))),
            "description": description[:300],
            "quarantineReasons": reasons + [f"conflict:{c['kind']}:{c['with']}" for c in blocking],
            "provenance": {**meta, "sourceCatalog": self._source_listed(meta["repo"], meta["commit_sha"]),
                           "level": "signature-verified" if sigcheck["verified"] else "declared-by-importer-unverified",
                           "signature": f"ed25519:VERIFIED:{sigcheck['key_id']}" if sigcheck["verified"] else
                                        ("unsigned/unverified" if sigcheck["status"] == SIG_UNSIGNED else f"unverified:{sigcheck['status']}"),
                           "signatureCheck": sigcheck, "trusted": sigcheck["trusted"], "integrity": integrity,
                           "author": fmeta.get("author") or meta.get("author") or "unknown",
                           "attribution": fmeta.get("attribution") or meta.get("attribution") or "unknown"},
            "license": report["license"], "capabilities": [str(c) for c in fmeta.get("capabilities", [])] if isinstance(fmeta.get("capabilities"), list) else [],
            "permissions": perms, "externalEndpoints": endpoints, "harnesses": front.get("compatibility") if isinstance(front.get("compatibility"), str) else "unknown",
            "maturity": str(fmeta.get("maturity") or "unreviewed"), "dataRetention": "unknown",
            "risk": self._risk(report), "access": {"network": bool(endpoints), "process": bool(report.get("executables")),
                                                    "filesystem": "unknown (declared via permissions only)"},
            "inspection": {"disposition": report["disposition"], "reasons": report["reasons"], "warnings": report["warnings"],
                           "files": [{"path": f["path"], "size": f["size"], "sha256": f.get("sha256"), "executable": f.get("executable")} for f in report["files"]],
                           "executables": report["executables"], "securityScan": report.get("securityScan"), "tokenCostEstimate": None},
            "conflicts": conflicts, "evaluation": None, "approval": None,
        }
        rec = state["skills"].setdefault(key, {"current": None, "versions": {}, "projects": {}})
        rec["versions"][version] = record
        self._save(state)
        self._ledger_append("import", actor, {"skill": key, "version": version, "sha256": sha, "status": status, "repo": meta["repo"],
                                             "ref": meta["ref"], "commit_sha": meta["commit_sha"], "disposition": report["disposition"]})
        return {"ok": status == PENDING, "status": status, "name": name, "skillId": key, "version": version, "sha256": sha, "copied": True,
                "signature": sigcheck,
                "conflicts": conflicts, "reasons": record["quarantineReasons"], "license": report["license"], "enabled": False,
                "next": "evaluate -> approve (ApprovalAuthority-verified, distinct reviewer) -> enable (project opt-in)" if status == PENDING
                else "quarantined: remediate at the source and import a new version"}

    @staticmethod
    def _risk(report: Mapping[str, Any]) -> str:
        if report["disposition"] != hub.ACCEPT:
            return "high"
        return "medium" if report.get("permissions") or report.get("externalEndpoints") else "low"

    @staticmethod
    def _validate_source_meta(meta: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(meta, Mapping):
            raise HubError("bad_source_meta", "source_meta must be a mapping")
        out: dict[str, Any] = {}
        for key in ("repo", "ref", "commit_sha"):
            if not isinstance(meta.get(key), str) or not meta[key].strip():
                raise HubError("bad_source_meta", f"source_meta.{key} is required (use 'unknown' explicitly where unknown)")
            out[key] = meta[key].strip()
        if out["commit_sha"] != "unknown" and not _COMMIT_RE.match(out["commit_sha"]):
            raise HubError("bad_source_meta", "commit_sha must be 7-64 lowercase hex chars or 'unknown'")
        url = meta.get("url")
        if url is not None:
            if not isinstance(url, str) or not re.match(r"^https?://", url, re.I) or re.match(r"^https?://[^/]*@", url, re.I):
                raise HubError("bad_source_meta", "url must be http(s) without embedded credentials (it is recorded, never fetched)")
            out["url"] = url
        for key in ("namespace", "author", "attribution"):
            if isinstance(meta.get(key), str) and meta[key].strip():
                out[key] = meta[key].strip()
        return out

    @staticmethod
    def _check_integrity(src: Path, manifest: str | os.PathLike | None, report: Mapping[str, Any]) -> dict[str, Any]:
        """Detached ``<sha256>  <relpath>`` manifest. INTEGRITY ONLY: it proves the folder matches a
        list someone supplied, not who made it. This is not signature/provenance verification."""
        base = {"kind": "integrity-only", "provesProvenance": False}
        if manifest is None:
            return {**base, "status": "NOT_PROVIDED"}
        try:
            declared: dict[str, str] = {}
            for line in Path(manifest).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    h, _, rel = line.strip().partition("  ")
                    if not _SHA_RE.match(h) or not rel:
                        return {**base, "status": "MISMATCH", "detail": "malformed manifest line"}
                    declared[rel.strip()] = h
        except (OSError, UnicodeDecodeError):
            return {**base, "status": "MISMATCH", "detail": "manifest unreadable"}
        actual = {f["path"]: f.get("sha256") for f in report["files"]}
        ok = declared == actual
        return {**base, "status": "MATCH" if ok else "MISMATCH", "manifestSha256": _sha(Path(manifest).read_bytes()),
                **({} if ok else {"detail": "file list or hashes differ"})}

    def _drop_dir(self, area: str, sha: str) -> None:
        """Delete a hub-owned directory. The ownership marker is REQUIRED: an existing directory without it
        is refused (never "assumed ours")."""
        d = self._dir(area, sha)
        if d.exists() or os.path.lexists(d):
            _remove_owned(d, self.root / area)  # raises HubError(not_owned) without the marker / for links

    # ---- lookup
    def _version(self, state: dict[str, Any], skill_id: str, version: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
        rec = state["skills"].get(skill_id)
        if not rec:
            raise HubError("unknown_skill", f"no hub entry for '{skill_id}'")
        if version is None:
            cands = [v for v in rec["versions"].values() if v["status"] == APPROVED] or list(rec["versions"].values())
            version = max(cands, key=lambda v: v["importedAt"])["version"]
        if version not in rec["versions"]:
            raise HubError("unknown_version", f"{skill_id}@{version} is not in the hub")
        return rec, rec["versions"][version]

    def _tree(self, v: Mapping[str, Any], skill_id: str) -> Path:
        return self._dir(v["area"], v["sha256"]) / key_name(skill_id)

    def _verify_content(self, skill_id: str, v: dict[str, Any]) -> bool:
        tree = self._tree(v, skill_id)
        return tree.is_dir() and not hub._is_link(tree) and tree_digest(tree) == v["sha256"]

    def _auto_quarantine(self, state: dict[str, Any], skill_id: str, v: dict[str, Any], why: str, actor: str = "hub") -> None:
        v["status"] = QUARANTINED
        v["quarantineReasons"] = list(v.get("quarantineReasons") or []) + [why]
        v["approval"] = None
        rec = state["skills"][skill_id]
        if rec.get("current") == v["version"]:
            rec["current"] = None
        self._save(state)
        self._ledger_append("auto_quarantine", actor, {"skill": skill_id, "version": v["version"], "sha256": v["sha256"], "reason": why})

    # ---- evaluation (static only)
    # The fixed, PLATFORM-AUTHORED probe (execution.isolation.SKILL_SANDBOX_PROBE) never executes anything from the skill.

    def _sandbox_test(self, tree: Path, isolation: Any) -> dict[str, Any]:
        """Behavioural check inside ``isolation``. Self-run: the probe output comes from the backend's own interpreter, so this is never
        independent verification; with no connected backend nothing runs and the status stays NOT_VERIFIED."""
        from .execution.isolation import SKILL_SANDBOX_PROBE, SKILL_SANDBOX_REQUIRED, parse_probes
        from .execution.provider import CONNECTED
        st = isolation.status()
        if st.status != CONNECTED:
            return {"status": NOT_VERIFIED, "sandboxProvider": getattr(isolation, "name", None),
                    "note": f"isolation backend is {st.status}: {st.reason}. Nothing was run."}
        try:
            res = isolation.run(["python", "-c", SKILL_SANDBOX_PROBE], mounts=[(str(tree), "/work/skill", "ro")], network="none", readonly=True,
                                timeout=60, max_output_bytes=65536)
        except (RuntimeError, ValueError) as exc:
            return {"status": NOT_VERIFIED, "sandboxProvider": isolation.name, "note": f"sandbox run refused: {exc}"}
        probes = parse_probes(res.run.stdout)
        ok = res.run.exit_code == 0 and res.cleanup_ok and all(probes.get(k) == "OK" for k in SKILL_SANDBOX_REQUIRED)
        return {"status": "SANDBOX_TEST_PASS" if ok else "SANDBOX_TEST_FAIL", "sandboxProvider": isolation.name, "probes": probes,
                "cleanupOk": res.cleanup_ok, "evidence": res.evidence, "selfRun": True,
                "note": "platform-authored probe run inside the isolation backend; skill code was not executed. Self-run: not independent verification"
                        + ("" if ok else "; a required probe failed or was missing")}

    def evaluate(self, skill_id: str, version: str | None = None, *, actor: str = "hub", isolation: Any = None) -> dict[str, Any]:
        state = self._load()
        rec, v = self._version(state, skill_id, version)
        checks: list[dict[str, Any]] = []

        def chk(name: str, ok: bool, detail: str = "") -> None:
            checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})

        tree = self._tree(v, skill_id)
        intact = self._verify_content(skill_id, v)
        chk("content_checksum_matches_pin", intact, "" if intact else "stored tree differs from pinned sha256")
        text = ""
        front: dict[str, Any] | None = None
        if intact:
            try:
                text = (tree / "SKILL.md").read_text(encoding="utf-8")
                front, err = hub.parse_frontmatter(text)
                chk("static_load_skill_md", front is not None, err or "")
            except (OSError, UnicodeDecodeError):
                chk("static_load_skill_md", False, "SKILL.md unreadable as UTF-8")
        chk("name_matches_directory", bool(front) and front.get("name") == key_name(skill_id))
        chk("description_present", bool(front) and isinstance(front.get("description"), str) and bool(front["description"].strip()))
        chk("inspection_disposition_accept", v["inspection"]["disposition"] == hub.ACCEPT, v["inspection"]["disposition"])
        chk("no_executable_content", not v["inspection"]["executables"], ", ".join(v["inspection"]["executables"][:5]))
        chk("license_spdx_known", bool(v["license"].get("spdxValid")), str(v["license"].get("status")))
        missing = []
        if intact:
            for target in hub._LINK_RE.findall(text):
                if re.match(r"^[a-z][a-z0-9+.-]+:", target, re.I) or target.startswith("#") or hub._unsafe_relative(target):
                    continue
                if not (tree / PurePosixPath(target.split("#")[0])).exists():
                    missing.append(target[:60])
        chk("relative_links_resolve", not missing, ", ".join(missing[:5]))
        meta_text = f"{key_name(skill_id)}: {(front or {}).get('description', '')}"
        refs = 0
        if intact:
            for f in v["inspection"]["files"]:
                if f["path"] != "SKILL.md" and f["path"].casefold().endswith((".md", ".txt", ".markdown")):
                    refs += hub._estimate_tokens((tree / f["path"]).read_text(encoding="utf-8", errors="replace"))
        cost = {"isEstimate": True, "method": "characters/4 heuristic (not a tokenizer)",
                "metadataOnlyTokens": hub._estimate_tokens(meta_text), "fullBodyTokens": hub._estimate_tokens(text) if text else 0,
                "referencesTokens": refs, "progressiveDisclosureSavingTokens": max(0, hub._estimate_tokens(text) - hub._estimate_tokens(meta_text)) if text else 0}
        static_ok = all(c["status"] == "PASS" for c in checks)
        if isolation is not None and intact:
            behavioural = self._sandbox_test(tree, isolation)
        else:
            behavioural = {"status": NOT_VERIFIED, "sandboxProvider": None,
                           "note": "no sandbox provider was supplied; the hub never executes skill code, so runtime behaviour is not verified"}
        result = {"schemaVersion": SCHEMA_VERSION, "skill": skill_id, "version": v["version"], "sha256": v["sha256"], "at": _now(),
                  "static": "PASS" if static_ok else "FAIL", "checks": checks, "tokenCost": cost,
                  "behavioural": behavioural, "executed": False, "networkAccessed": False}
        v["evaluation"] = result
        v["inspection"]["tokenCostEstimate"] = cost
        self._save(state)
        self._ledger_append("evaluate", actor, {"skill": skill_id, "version": v["version"], "sha256": v["sha256"], "static": result["static"],
                                                "behavioural": behavioural.get("status")})
        return result

    # ---- approval
    def approval_request(self, skill_id: str, version: str | None = None) -> dict[str, Any]:
        _, v = self._version(self._load(), skill_id, version)
        return approval_request(skill_id, v["version"], v["sha256"], v["importedBy"], v["license"].get("value"))

    def approve(self, skill_id: str, version: str | None, reviewer: str, approval_token: str | None, *,
                authority: ApprovalAuthority | None, acknowledge_overlap: bool = False,
                reviewer_run: Any = None) -> dict[str, Any]:
        state = self._load()
        rec, v = self._version(state, skill_id, version)

        def refuse(code: str, msg: str) -> HubError:
            self._ledger_append("approve_refused", str(reviewer), {"skill": skill_id, "version": v["version"], "code": code})
            return HubError(code, msg)

        if v["status"] == APPROVED:
            raise refuse("already_approved", "version is already approved")
        if authority is None:
            raise refuse("approval_unverified", "UNVERIFIED: no ApprovalAuthority supplied (caller-asserted approvals are refused)")
        if _ident(reviewer) is None:
            raise refuse("reviewer_required", "a reviewer identity is required")
        if _ident(reviewer) == _ident(v["importedBy"]):
            raise refuse("self_approval", "reviewer must differ from the importer")
        if v["status"] != PENDING:
            raise refuse("not_pending", f"status is {v['status']}; only a clean PENDING version can be approved")
        req = approval_request(skill_id, v["version"], v["sha256"], v["importedBy"], v["license"].get("value"))
        if not authority.verify_approval(approval_token, req["plan_id"], req["task"], reviewer, req["evidence"], reviewer_run):
            raise refuse("approval_unverified", "UNVERIFIED: token does not verify for this reviewer, skill, version and checksum")
        # re-validate everything against the CURRENT state of the quarantine copy and registries
        if not self._verify_content(skill_id, v):
            self._auto_quarantine(state, skill_id, v, "quarantine content checksum mismatch at approval")
            raise HubError("checksum_mismatch", "quarantined copy no longer matches its pin; auto-quarantined")
        report = hub.inspect_skill(self._tree(v, skill_id), registry_root=self.registry_root, bundle=self._get_bundle())
        if report["disposition"] != hub.ACCEPT:
            raise refuse("disposition_not_accept", f"re-inspection disposition is {report['disposition']}")
        if not report["license"].get("spdxValid"):
            raise refuse("license_unknown", "license is not a recognised SPDX identifier/expression")
        ev = v.get("evaluation")
        if not ev or ev.get("sha256") != v["sha256"] or ev.get("static") != "PASS":
            raise refuse("evaluation_required", "a passing static evaluation of this exact content is required first")
        conflicts = self.detect_conflicts(key_name(skill_id), v["description"], body_sha=v["bodySha256"], sha256=v["sha256"],
                                          namespace=v["provenance"].get("namespace"), repo=v["provenance"].get("repo"), state=state, key=skill_id)
        if any(c["severity"] == BLOCKING for c in conflicts):
            raise refuse("conflict", "blocking conflict: " + ", ".join(sorted({f"{c['kind']}({c['with']})" for c in conflicts if c["severity"] == BLOCKING})))
        if any(c["severity"] == OVERLAP for c in conflicts) and not acknowledge_overlap:
            raise refuse("semantic_overlap_unacknowledged", "overlaps an existing skill; pass acknowledge_overlap=True after review")
        # promote: copy quarantine -> store (immutable, keyed by sha), verify, drop the quarantine copy
        sdir = self._dir("store", v["sha256"])
        if sdir.exists():
            if tree_digest(sdir / key_name(skill_id)) != v["sha256"]:
                raise refuse("store_tampered", "existing store entry for this checksum does not verify")
        else:
            try:
                sdir.mkdir(parents=True)
                _atomic_write_text(sdir / OWNER_MARKER, json.dumps({"owner": "shabi-skillhub", "sha256": v["sha256"], "skill": skill_id}))
                _copy_tree(self._tree(v, skill_id), sdir / key_name(skill_id))
            except HubError:
                self._drop_dir("store", v["sha256"])
                raise
            if tree_digest(sdir / key_name(skill_id)) != v["sha256"]:
                self._drop_dir("store", v["sha256"])
                raise refuse("store_copy_mismatch", "store copy does not match the pin")
        self._drop_dir("quarantine", v["sha256"])
        entry = self._ledger_append("approve", reviewer, {"skill": skill_id, "version": v["version"], "sha256": v["sha256"],
                                                          "tokenSha256": _sha(str(approval_token).encode()), "ackOverlap": bool(acknowledge_overlap)})
        v.update(status=APPROVED, area="store", approval={"reviewer": reviewer.strip(), "at": entry["ts"], "ledgerSeq": entry["seq"],
                                                          "tokenSha256": _sha(str(approval_token).encode()), "verified": "ApprovalAuthority-HMAC"})
        v["quarantineReasons"] = []
        rec["current"] = v["version"]
        self._save(state)
        return {"ok": True, "skill": skill_id, "version": v["version"], "sha256": v["sha256"], "status": APPROVED, "enabled": False,
                "pin": {"version": v["version"], "sha256": v["sha256"]}, "next": "enable in a project (explicit opt-in)"}

    # ---- activation
    def _enabled_path(self, project_root: str | os.PathLike) -> Path:
        root = Path(project_root)
        if not root.is_dir():
            raise HubError("bad_project", "project root does not exist")
        shabi = root / ".shabi"
        target = root / ENABLED_FILE
        if (shabi.exists() and hub._is_link(shabi)) or (target.exists() and hub._is_link(target)):
            raise HubError("bad_project", ".shabi or the enablement file is a link; refusing to write through it")
        if not _inside(target.parent, root) and shabi.exists():
            raise HubError("bad_project", "enablement path escapes the project root")
        return target

    def _read_enabled(self, target: Path) -> dict[str, Any]:
        if not target.exists():
            return {"schemaVersion": SCHEMA_VERSION, "managedBy": "shabi-skillhub", "skills": []}
        try:
            data = yaml.safe_load(target.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise HubError("enabled_file_corrupt", f"{target.name} is unreadable ({type(exc).__name__}); refusing to overwrite") from exc
        if not isinstance(data, dict) or data.get("schemaVersion") != SCHEMA_VERSION or not isinstance(data.get("skills"), list):
            raise HubError("enabled_file_corrupt", f"{target.name} has an unexpected shape; refusing to overwrite")
        return data

    def _write_enabled(self, target: Path, data: dict[str, Any]) -> None:
        data["skills"] = sorted(data["skills"], key=lambda e: e["id"])
        _atomic_write_text(target, "# Managed by shabi skill hub. Pins are (version, sha256); edit via `shabi hub`.\n"
                           + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))

    def _gate_activation(self, state: dict[str, Any], skill_id: str, v: dict[str, Any]) -> None:
        if v["status"] != APPROVED:
            raise HubError("not_approved", f"{skill_id}@{v['version']} is {v['status']}; activation needs an approved version")
        if not any(e["event"] == "approve" and e["data"].get("skill") == skill_id and e["data"].get("version") == v["version"]
                   and e["data"].get("sha256") == v["sha256"] for e in self._ledger_entries()):
            self._auto_quarantine(state, skill_id, v, "approval not found in ledger (state edited by hand?)")
            raise HubError("approval_not_in_ledger", "no matching ledger approval; version auto-quarantined")
        if not self._verify_content(skill_id, v):
            self._auto_quarantine(state, skill_id, v, "pinned checksum mismatch (content store tampered)")
            raise HubError("checksum_mismatch", "stored content no longer matches its pinned sha256; auto-quarantined")
        ids, _ = hub._registered_ids(self.registry_root, self._get_bundle())
        if ids is not None and hub._shadow_check(key_name(skill_id), ids):
            raise HubError("shadowing", "id now collides with a registered capability")
        if (self.config.get("activation") or {}).get("require_sandbox_test"):
            ev = v.get("evaluation") or {}
            beh = ev.get("behavioural") or {}
            in_ledger = any(e["event"] == "evaluate" and e["data"].get("skill") == skill_id and e["data"].get("sha256") == v["sha256"]
                            and e["data"].get("behavioural") == "SANDBOX_TEST_PASS" and e["data"].get("static") == "PASS" for e in self._ledger_entries())
            if (ev.get("sha256") != v["sha256"] or ev.get("static") != "PASS" or beh.get("status") != "SANDBOX_TEST_PASS"
                    or beh.get("selfRun") is not True or not in_ledger):
                raise HubError("sandbox_test_required", "activation is refused: no SANDBOX_TEST_PASS result for this exact content "
                                                        "(run `shabi hub evaluate --isolation <backend>` with a connected isolation backend)")

    def enable(self, skill_id: str, project_root: str | os.PathLike, version: str | None = None, *, actor: str) -> dict[str, Any]:
        state = self._load()
        rec, v = self._version(state, skill_id, version if version else rec_current(state, skill_id))
        self._gate_activation(state, skill_id, v)
        target = self._enabled_path(project_root)
        data = self._read_enabled(target)
        data["skills"] = [e for e in data["skills"] if e.get("id") != skill_id]
        entry = {"id": skill_id, "version": v["version"], "sha256": v["sha256"], "enabledAt": _now(), "enabledBy": actor}
        data["skills"].append(entry)
        self._write_enabled(target, data)
        rec["projects"][project_key(project_root)] = str(Path(project_root).resolve())
        self._save(state)
        self._ledger_append("enable", actor, {"skill": skill_id, "version": v["version"], "sha256": v["sha256"], "project": project_key(project_root)})
        return {"ok": True, "file": str(target), "entry": entry, "registryModified": False}

    def disable(self, skill_id: str, project_root: str | os.PathLike, *, actor: str) -> dict[str, Any]:
        state = self._load()
        target = self._enabled_path(project_root)
        data = self._read_enabled(target)
        before = len(data["skills"])
        data["skills"] = [e for e in data["skills"] if e.get("id") != skill_id]
        if len(data["skills"]) == before:
            raise HubError("not_enabled", f"'{skill_id}' is not enabled in this project")
        self._write_enabled(target, data)
        if skill_id in state["skills"]:
            state["skills"][skill_id]["projects"].pop(project_key(project_root), None)
            self._save(state)
        self._ledger_append("disable", actor, {"skill": skill_id, "project": project_key(project_root)})
        return {"ok": True, "file": str(target)}

    def project_status(self, project_root: str | os.PathLike, *, quarantine_on_mismatch: bool = True) -> dict[str, Any]:
        """Revalidate every pin in a project; a checksum mismatch auto-quarantines the version."""
        state = self._load()
        data = self._read_enabled(self._enabled_path(project_root))
        active, blocked = [], []
        for e in data["skills"]:
            rec = state["skills"].get(e.get("id"))
            v = rec["versions"].get(e.get("version")) if rec else None
            if not v or v["sha256"] != e.get("sha256") or v["status"] != APPROVED:
                blocked.append({**e, "reason": "unknown, unapproved, quarantined or pin mismatch"})
            elif not self._verify_content(e["id"], v):
                if quarantine_on_mismatch:
                    self._auto_quarantine(state, e["id"], v, "pinned checksum mismatch (content store tampered)")
                blocked.append({**e, "reason": "content checksum mismatch; auto-quarantined"})
            else:
                active.append(e)
        return {"active": active, "blocked": blocked}

    # ---- update / rollback / remove
    def diff_versions(self, skill_id: str, old: str, new: str) -> dict[str, Any]:
        rec = self._load()["skills"].get(skill_id)
        if not rec or old not in rec["versions"] or new not in rec["versions"]:
            raise HubError("unknown_version", "both versions must exist")
        a, b = rec["versions"][old], rec["versions"][new]
        fa = {f["path"]: f for f in a["inspection"]["files"]}
        fb = {f["path"]: f for f in b["inspection"]["files"]}
        sset = lambda x, y: sorted(set(x) - set(y))  # noqa: E731
        return {"from": old, "to": new,
                "files": {"added": sset(fb, fa), "removed": sset(fa, fb), "changed": sorted(p for p in fa if p in fb and fa[p]["sha256"] != fb[p]["sha256"])},
                "checksum": {"from": a["sha256"], "to": b["sha256"]},
                "permissions": {"added": sset(b["permissions"], a["permissions"]), "removed": sset(a["permissions"], b["permissions"])},
                "endpoints": {"added": sset(b["externalEndpoints"], a["externalEndpoints"]), "removed": sset(a["externalEndpoints"], b["externalEndpoints"])},
                "license": {"from": a["license"].get("value"), "to": b["license"].get("value"), "changed": a["license"].get("value") != b["license"].get("value")},
                "newExecutables": sset(b["inspection"]["executables"], a["inspection"]["executables"]),
                "requiresRevalidationAndNewApproval": True}

    def update(self, skill_id: str, new_source: str | os.PathLike, source_meta: Mapping[str, Any], *, actor: str) -> dict[str, Any]:
        state = self._load()
        rec = state["skills"].get(skill_id)
        if not rec:
            raise HubError("unknown_skill", f"no hub entry for '{skill_id}'")
        base = rec["current"] or max(rec["versions"].values(), key=lambda v: v["importedAt"])["version"]
        res = self.import_skill(new_source, source_meta, actor=actor, _expected_id=skill_id)
        if not res.get("version"):
            return {**res, "diff": None}
        if res.get("idempotent"):
            return {**res, "unchanged": True, "diff": None}
        res["diff"] = self.diff_versions(skill_id, base, res["version"]) if base in self._load()["skills"][skill_id]["versions"] else None
        res["impact"] = {"projectsPinnedToBase": [p for p in self._load()["skills"][skill_id]["projects"].values()],
                         "oldVersionKept": base, "note": "projects keep their current pin until explicitly re-enabled on an approved new version"}
        self._ledger_append("update", actor, {"skill": skill_id, "from": base, "to": res["version"]})
        return res

    def rollback(self, skill_id: str, to_version: str, project_root: str | os.PathLike | None = None, *, actor: str) -> dict[str, Any]:
        state = self._load()
        rec, v = self._version(state, skill_id, to_version)
        self._gate_activation(state, skill_id, v)
        repinned = None
        if project_root is not None:
            target = self._enabled_path(project_root)
            data = self._read_enabled(target)
            hit = [e for e in data["skills"] if e.get("id") == skill_id]
            if not hit:
                raise HubError("not_enabled", f"'{skill_id}' is not enabled in this project")
            hit[0].update(version=v["version"], sha256=v["sha256"], enabledAt=_now(), enabledBy=actor)
            self._write_enabled(target, data)
            repinned = str(target)
        rec["current"] = v["version"]
        self._save(state)
        self._ledger_append("rollback", actor, {"skill": skill_id, "to": v["version"], "sha256": v["sha256"],
                                               "project": project_key(project_root) if project_root is not None else None})
        return {"ok": True, "skill": skill_id, "current": v["version"], "repinned": repinned}

    def _pinned_projects(self, skill_id: str, version: str, rec: dict[str, Any]) -> list[str]:
        out = []
        for path in rec["projects"].values():
            try:
                data = self._read_enabled(Path(path) / ENABLED_FILE)
            except HubError:
                out.append(path)  # unreadable => assume in use (fail safe)
                continue
            if any(e.get("id") == skill_id and e.get("version") == version for e in data["skills"]):
                out.append(path)
        return out

    def remove(self, skill_id: str, version: str | None = None, *, actor: str) -> dict[str, Any]:
        state = self._load()
        rec = state["skills"].get(skill_id)
        if not rec:
            raise HubError("unknown_skill", f"no hub entry for '{skill_id}'")
        versions = [version] if version else list(rec["versions"])
        for ver in versions:
            if ver not in rec["versions"]:
                raise HubError("unknown_version", f"{skill_id}@{ver} is not in the hub")
            pinned = self._pinned_projects(skill_id, ver, rec)
            if pinned:
                raise HubError("in_use", f"{skill_id}@{ver} is enabled in {len(pinned)} project(s); disable first")
        removed = []
        for ver in versions:
            v = rec["versions"].pop(ver)
            still = any(o["sha256"] == v["sha256"] and o["area"] == v["area"] for r in state["skills"].values() for o in r["versions"].values())
            if not still:
                d = self._dir(v["area"], v["sha256"])
                if d.exists():
                    _remove_owned(d, self.root / v["area"])
            if rec["current"] == ver:
                rec["current"] = None
            removed.append(ver)
        if not rec["versions"]:
            del state["skills"][skill_id]
        self._save(state)
        self._ledger_append("remove", actor, {"skill": skill_id, "versions": removed})
        return {"ok": True, "removed": removed}

    # ---- catalog / export
    def list_entries(self, status: str | None = None) -> list[dict[str, Any]]:
        out = []
        for sid, rec in sorted(self._load()["skills"].items()):
            for ver, v in sorted(rec["versions"].items()):
                if status is None or v["status"] == status:
                    out.append({"id": sid, "version": ver, "status": v["status"], "sha256": v["sha256"], "license": v["license"].get("value"),
                                "risk": v["risk"], "current": rec["current"] == ver, "description": v["description"]})
        return out

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        reg = hub.catalog_search(query, registry_root=self.registry_root, limit=limit)
        toks = [t for t in query.casefold().split() if t]
        hubhits = [e for e in self.list_entries() if all(t in f"{e['id']} {e['description']}".casefold() for t in toks)][:limit]
        return {"query": query, "registry": reg["results"], "hub": hubhits, "networkAccessed": False,
                "note": "registry results are canonical; hub results are NOT active until approved and enabled per project"}

    def inspect_entry(self, skill_id: str, version: str | None = None) -> dict[str, Any]:
        rec, v = self._version(self._load(), skill_id, version)
        return {"id": skill_id, "current": rec["current"], "projects": len(rec["projects"]),
                **{k: v[k] for k in v if k not in ("descTokens",)}}

    def export_evidence(self, skill_id: str, version: str | None = None) -> dict[str, Any]:
        _, v = self._version(self._load(), skill_id, version)
        body = {"schemaVersion": SCHEMA_VERSION, "skill": skill_id, "record": {k: v[k] for k in v if k != "descTokens"},
                "ledger": [e for e in self._ledger_entries() if e["data"].get("skill") == skill_id and e["data"].get("version", v["version"]) == v["version"]]}
        return {**body, "evidenceSha256": _sha(_canon(body).encode("utf-8"))}

    def export_manifest(self, dest: str | os.PathLike | None = None, *, force: bool = False) -> dict[str, Any]:
        if dest is not None:
            target = Path(dest)
            real = Path(os.path.realpath(target.parent)) / target.name
            for guarded in (self.root, self.registry_root if self.registry_root else platform_root()):
                if _inside(real, Path(os.path.realpath(guarded))):
                    raise HubError("dest_inside_hub", f"refusing to write the manifest inside {guarded}")
            if os.path.lexists(target) and not force:
                raise HubError("dest_exists", f"{target} already exists; pass --force to overwrite")
            if os.path.lexists(target) and (target.is_dir() or _is_reparse(target)):
                raise HubError("dest_not_file", "destination is a directory or a link")
        state = self._load()
        led = self.verify_ledger()
        entries = [{"id": sid, "current": rec["current"], "versions": [
            {"version": ver, "status": v["status"], "sha256": v["sha256"], "license": v["license"], "provenance": v["provenance"],
             "capabilities": v["capabilities"], "permissions": v["permissions"], "risk": v["risk"], "maturity": v["maturity"],
             "files": v["inspection"]["files"], "evaluation": (v["evaluation"] or {}).get("static")}
            for ver, v in sorted(rec["versions"].items())]} for sid, rec in sorted(state["skills"].items())]
        # DETERMINISTIC: the checksum covers only `body` (no timestamps). `generatedAt` is informational,
        # sits beside the checksummed body and is excluded from `manifestSha256`.
        body = {"schemaVersion": SCHEMA_VERSION, "kind": "shabi-skillhub-manifest", "offline": True,
                "ledger": {"ok": led["ok"], "entries": led["entries"], "head": led["head"]}, "entries": entries}
        manifest = {**body, "manifestSha256": _sha(_canon(body).encode("utf-8")), "generatedAt": _now(),
                    # HMAC over the checksummed body with the per-user hub key: the unkeyed checksum alone can be forged by anyone
                    "signature": {"alg": "HMAC-SHA256", "key": "user:hub", "value": _keys.sign("hub", body)}}
        if dest is not None:
            _atomic_write_text(Path(dest), json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False))
        return manifest

    def import_manifest(self, path: str | os.PathLike, *, actor: str, allow_unsigned: bool = False) -> dict[str, Any]:
        """Verify a manifest produced by :meth:`export_manifest` and re-register its entries.

        Re-registered entries are content-less records: always QUARANTINED, never approved, never
        enabled, regardless of the status the manifest claims. To activate one the folder must be
        imported again (same sha256) and go through evaluate -> approve -> enable. Existing hub entries
        are never overwritten; a differing sha256 for the same key@version is reported as a conflict.

        The manifest must carry a valid HMAC signature made with THIS user's hub key; unsigned or invalid manifests are refused unless
        ``allow_unsigned=True`` (the checksum must still verify, and the result carries a warning); a present-but-INVALID signature is
        ALWAYS refused, even with ``allow_unsigned``. Everything inside an imported
        entry (provenance included) is untrusted data: bounded, type-checked, and never used for collision decisions."""
        if not isinstance(actor, str) or not actor.strip():
            raise HubError("actor_required", "an importing actor identity is required")
        if not self.verify_manifest(path):
            raise HubError("manifest_invalid", "manifest checksum does not verify (edited or not a hub manifest)")
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("kind") != "shabi-skillhub-manifest" or data.get("schemaVersion") != SCHEMA_VERSION:
            raise HubError("manifest_invalid", "unsupported manifest kind or schemaVersion")
        sig_state = self.manifest_signature_status(path)
        warnings: list[str] = []
        if sig_state != "valid":
            if sig_state != "unsigned":
                # round 9: a PRESENT but INVALID signature (wrong key, edited body, malformed) is never overridable: it means the
                # manifest was tampered with or made for another hub. ``allow_unsigned`` covers a manifest with NO signature only.
                raise HubError("manifest_signature_invalid",
                               f"manifest signature is {sig_state}; refusing (allow_unsigned does not override a present-but-invalid signature)")
            if not allow_unsigned:
                raise HubError("manifest_unsigned",
                               f"manifest signature is {sig_state}; refusing (pass allow_unsigned=True / --allow-unsigned to accept an unsigned manifest)")
            warnings.append(f"WARNING: manifest signature is {sig_state}; imported unsigned by explicit operator choice")
        if not isinstance(data.get("entries") or [], list):
            raise HubError("manifest_invalid", "entries must be a list")
        state = self._load()
        added: list[str] = []
        skipped: list[str] = []
        conflicts: list[str] = []
        for entry in data.get("entries") or []:
            if not isinstance(entry, dict):
                raise HubError("manifest_invalid", "entry must be an object")
            sid = entry.get("id")
            if not isinstance(sid, str) or not sid or any(p in ("", ".", "..") for p in sid.split("/")) or len(sid.split("/")) > 2                     or hub.validate_skill_name(key_name(sid))                     or ("/" in sid and not _NS_RE.match(sid.split("/")[0])):
                raise HubError("manifest_invalid", f"invalid entry id {str(sid)[:60]!r}")
            if not isinstance(entry.get("versions") or [], list):
                raise HubError("manifest_invalid", f"versions for {str(sid)[:60]!r} must be a list")
            for ver in entry.get("versions") or []:
                if not isinstance(ver, dict):
                    raise HubError("manifest_invalid", f"version record for {sid} must be an object")
                prov = _sanitize_manifest_provenance(ver.get("provenance"), f"{sid}")
                vid = str(ver.get("version"))
                sha = ver.get("sha256")
                if not _VERSION_RE.match(vid) or not isinstance(sha, str) or not _SHA_RE.match(sha):
                    raise HubError("manifest_invalid", f"invalid version/sha256 for {sid}")
                rec = state["skills"].get(sid)
                if rec and vid in rec["versions"]:
                    (skipped if rec["versions"][vid]["sha256"] == sha else conflicts).append(f"{sid}@{vid}")
                    continue
                rec = state["skills"].setdefault(sid, {"current": None, "versions": {}, "projects": {}})
                files = [f for f in (ver.get("files") or []) if isinstance(f, dict) and isinstance(f.get("path"), str)
                         and not hub._unsafe_relative(f["path"])]
                rec["versions"][vid] = {
                    "version": vid, "sha256": sha, "bodySha256": "", "status": QUARANTINED, "area": "quarantine",
                    "importedAt": _now(), "importedBy": actor.strip(), "descTokens": [], "description": "", "fromManifest": True,
                    "quarantineReasons": ["re-registered from a manifest: content is not present; re-import the folder, then evaluate -> approve"],
                    "provenance": {**prov,
                                   "level": "declared-by-importer-unverified", "signature": "unsigned/unverified",
                                   "reregisteredFromManifest": True},
                    "license": ver.get("license") if isinstance(ver.get("license"), dict) else {"value": None, "spdxValid": False},
                    "capabilities": [str(c) for c in ver.get("capabilities") or []], "permissions": [str(c) for c in ver.get("permissions") or []],
                    "externalEndpoints": [], "harnesses": "unknown", "maturity": str(ver.get("maturity") or "unreviewed"),
                    "dataRetention": "unknown", "risk": "high",
                    "access": {"network": False, "process": False, "filesystem": "unknown"},
                    "inspection": {"disposition": "manifest-only", "reasons": [], "warnings": [], "files": files, "executables": [],
                                   "securityScan": None, "tokenCostEstimate": None},
                    "conflicts": [], "evaluation": None, "approval": None}
                added.append(f"{sid}@{vid}")
        self._save(state)
        self._ledger_append("import_manifest", actor, {"added": added[:100], "skipped": len(skipped), "conflicts": conflicts[:100],
                                                       "manifestSha256": data.get("manifestSha256"), "signature": sig_state, "allowUnsigned": bool(allow_unsigned)})
        return {"ok": not conflicts, "added": added, "skipped": skipped, "conflicts": conflicts,
                "status": QUARANTINED, "enabled": False, "signature": sig_state, "warnings": warnings,
                "next": "re-import each folder (identical sha256), then evaluate -> approve -> enable"}

    @staticmethod
    def manifest_signature_status(path: str | os.PathLike) -> str:
        """``valid`` | ``unsigned`` | ``invalid`` (HMAC with this user's hub key over the checksummed body)."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            sig = data.pop("signature", None)
            data.pop("manifestSha256", None)
            data.pop("generatedAt", None)
        except (OSError, ValueError, AttributeError):
            return "invalid"
        if sig is None:
            return "unsigned"
        if not isinstance(sig, dict) or sig.get("alg") != "HMAC-SHA256":
            return "invalid"
        return "valid" if _keys.verify("hub", data, sig.get("value")) else "invalid"

    @staticmethod
    def verify_manifest(path: str | os.PathLike) -> bool:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            claimed = data.pop("manifestSha256")
            data.pop("generatedAt", None)  # informational, outside the checksummed body
            data.pop("signature", None)  # signed separately (see manifest_signature_status)
            return claimed == _sha(_canon(data).encode("utf-8"))
        except (OSError, ValueError, KeyError, AttributeError):
            return False

    def export_registry_entry(self, skill_id: str, version: str | None = None) -> dict[str, Any]:
        """Dry run: what a REVIEWED PR to skills/registry.yaml would add. Writes nothing."""
        _, v = self._version(self._load(), skill_id, version)
        if v["status"] != APPROVED:
            raise HubError("not_approved", "only approved versions can be proposed for the canonical registry")
        reg_path = self.registry_root / "skills" / "registry.yaml"
        old = reg_path.read_text(encoding="utf-8")
        new = old.rstrip("\n") + f"\n  - id: {skill_id}\n    path: {key_name(skill_id)}/SKILL.md\n"
        diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a/skills/registry.yaml", "b/skills/registry.yaml"))
        from .schemas import validate_skill_markdown
        md_errors: list[str] = []
        if self._verify_content(skill_id, v):
            md_errors = validate_skill_markdown(skill_id, (self._tree(v, skill_id) / "SKILL.md").read_text(encoding="utf-8"))
        return {"dryRun": True, "written": False, "registryDiff": diff,
                "copy": [{"to": f"skills/{key_name(skill_id)}/{f['path']}", "sha256": f["sha256"]} for f in v["inspection"]["files"]],
                "auditReady": not md_errors, "auditErrors": md_errors,
                "note": "registry changes are a normal reviewed PR; `shabi audit` must pass (house SKILL.md sections required)"}


def rec_current(state: dict[str, Any], skill_id: str) -> str | None:
    rec = state["skills"].get(skill_id)
    return rec["current"] if rec else None


__all__ = ["HubStore", "HubError", "approval_request", "load_hub_config", "load_sources", "default_hub_dir", "project_key",
           "tree_digest", "jaccard", "QUARANTINED", "PENDING", "APPROVED", "REJECTED", "ENABLED_FILE"]
