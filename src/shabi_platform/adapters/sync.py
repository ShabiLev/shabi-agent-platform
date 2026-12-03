from __future__ import annotations

from datetime import datetime, timezone
from contextlib import contextmanager
import ctypes
import hashlib
import hmac
import base64
import json
import os
from pathlib import Path, PurePath
import shutil
import stat
import tempfile
import time

import yaml

from ..command_artifacts import _skill_text
from ..commands import list_commands
from ..registry import load_bundle, platform_root
from ..runtime import StateStore


_WINDOWS_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}

MANIFEST = ".shabi-adapter-manifest.json"
JOURNAL = ".shabi-adapter-journal.json"
LOCK = ".shabi-adapter.lock"
MAX_FILE_BYTES = 512 * 1024


def _load_registry(root: Path | None = None) -> dict:
    path = (root or platform_root()) / "adapters" / "registry.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("adapters"), dict):
        raise ValueError(f"Invalid adapter registry: {path}")
    return data


def adapter_capabilities(adapter: str, root: Path | None = None) -> dict:
    registry = _load_registry(root)
    try:
        spec = registry["adapters"][adapter]
    except KeyError as exc:
        raise ValueError(f"Unknown adapter '{adapter}'") from exc
    return {"adapter": adapter, **spec}


def _safe_relative(value: str) -> Path:
    raw = value.replace("\\", "/")
    path = PurePath(raw)
    if (not raw or path.is_absolute() or ".." in path.parts or ":" in raw
            or raw.startswith("//") or "\x00" in raw):
        raise ValueError(f"Unsafe managed path: {value!r}")
    for part in path.parts:
        if part.upper().split(".")[0] in _WINDOWS_RESERVED_NAMES:
            raise ValueError(f"Unsafe Windows device path: {value!r}")
    return Path(*path.parts)


def _is_link_or_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        attrs = path.lstat().st_file_attributes
    except (AttributeError, FileNotFoundError):
        return False
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _confined(target: Path, relative: Path) -> Path:
    target = target.resolve()
    relative = _safe_relative(relative.as_posix())
    current = target
    for part in relative.parts[:-1]:
        current = current / part
        if current.exists() and _is_link_or_reparse(current):
            raise ValueError(f"Refusing linked adapter path: {current}")
    result = target / relative
    try:
        result.resolve(strict=False).relative_to(target)
    except ValueError as exc:
        raise ValueError(f"Adapter path escapes target: {relative}") from exc
    if result.exists() and _is_link_or_reparse(result):
        raise ValueError(f"Refusing linked adapter target: {result}")
    return result


def _render(adapter: str, root: Path | None = None) -> dict[str, bytes]:
    bundle = load_bundle(root)
    spec = adapter_capabilities(adapter, bundle.root)
    base = _safe_relative(spec["artifact_root"])
    commands = list_commands(bundle)
    files: dict[str, bytes] = {}
    if adapter in {"claude", "codex", "gemini"}:
        for command in commands:
            rel = base / command["name"] / "SKILL.md"
            files[rel.as_posix()] = _skill_text(command, adapter).encode("utf-8")
    else:
        rel = base / "commands.json"
        files[rel.as_posix()] = (json.dumps(commands, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    for rel, payload in files.items():
        if len(payload) > MAX_FILE_BYTES:
            raise ValueError(f"Generated adapter file is too large: {rel}")
    return files


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _validated_target(target: Path) -> Path:
    raw = target.expanduser().absolute()
    current = raw
    while True:
        if current.exists() and _is_link_or_reparse(current):
            raise ValueError(f"Refusing linked adapter root or parent: {current}")
        if current == current.parent:
            break
        current = current.parent
    return raw.resolve()


def _integrity_key() -> bytes:
    root = Path(os.environ.get("SHABI_STATE_ROOT", Path.home() / ".shabi" / "state"))
    store = StateStore(root, "adapter-integrity")
    with store.lock("key"):
        if store.exists("secrets", "manifest-key"):
            return base64.b64decode(store.read("secrets", "manifest-key")["key"], validate=True)
        key = os.urandom(32)
        store.write("secrets", "manifest-key", {"schemaVersion": 1, "key": base64.b64encode(key).decode("ascii")})
        return key


def _sign_manifest(data: dict, key: bytes) -> str:
    unsigned = {name: value for name, value in data.items() if name != "integrity"}
    payload = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _load_manifest(path: Path, *, expected_adapter: str | None = None, integrity_key: bytes | None = None) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schemaVersion") != 2:
        raise ValueError("invalid or unsupported adapter manifest")
    if expected_adapter and data.get("adapter") != expected_adapter:
        raise ValueError("target is managed by a different adapter")
    key = integrity_key or _integrity_key()
    if not isinstance(data.get("integrity"), str) or not hmac.compare_digest(data["integrity"], _sign_manifest(data, key)):
        raise ValueError("adapter manifest integrity authentication failed")
    managed = data.get("managed")
    mutations = data.get("mutations")
    backups = data.get("backedUp")
    if not isinstance(managed, list) or not isinstance(mutations, list) or not isinstance(backups, list):
        raise ValueError("invalid adapter manifest entries")
    for entry in [*managed, *backups]:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not isinstance(entry.get("sha256"), str):
            raise ValueError("invalid adapter manifest entry")
        _safe_relative(entry["path"])
    for entry in mutations:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or (entry.get("sha256") is not None and not isinstance(entry.get("sha256"), str)):
            raise ValueError("invalid adapter manifest mutation")
        _safe_relative(entry["path"])
    _safe_relative(str(data.get("backup", "")))
    return data


@contextmanager
def _target_lock(target: Path, timeout_seconds: float = 5.0):
    lock_path = _confined(target, Path(LOCK))
    deadline = time.monotonic() + timeout_seconds
    descriptor = None
    while descriptor is None:
        try:
            descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(descriptor, f"{os.getpid()}\n".encode("ascii"))
        except (FileExistsError, PermissionError):
            StateStore._recover_abandoned_lock(lock_path)
            if time.monotonic() >= deadline:
                raise TimeoutError("timed out acquiring adapter transaction lock")
            time.sleep(0.01)
    try:
        yield
    finally:
        os.close(descriptor)
        lock_path.unlink(missing_ok=True)


def plan_sync(adapter: str, target: Path, root: Path | None = None) -> dict:
    target = _validated_target(target)
    files = _render(adapter, root)
    changes = []
    for relative, payload in sorted(files.items()):
        path = _confined(target, Path(relative))
        before = path.read_bytes() if path.exists() else None
        status = "UNCHANGED" if before == payload else ("CREATE" if before is None else "UPDATE")
        changes.append({
            "path": relative,
            "status": status,
            "before_sha256": _digest(before) if before is not None else None,
            "after_sha256": _digest(payload),
        })
    manifest_path = _confined(target, Path(MANIFEST))
    if manifest_path.exists():
        manifest = _load_manifest(manifest_path, expected_adapter=adapter)
        for entry in manifest["managed"]:
            if entry["path"] in files:
                continue
            path = _confined(target, Path(entry["path"]))
            before = path.read_bytes() if path.exists() else None
            if before is not None and _digest(before) != entry["sha256"]:
                raise ValueError(f"managed adapter file was modified outside Shabi: {entry['path']}")
            changes.append({"path": entry["path"], "status": "DELETE_MANAGED" if before else "MISSING", "before_sha256": _digest(before) if before else None, "after_sha256": None})
    return {"adapter": adapter, "target": str(target), "mode": "DRY_RUN", "changes": changes}


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _pin_directory_chain(path.parent):
        fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)


def _atomic_create(path: Path, payload: bytes) -> None:
    """Publish a new file without ever replacing a race-created destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _pin_directory_chain(path.parent):
        fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.link(name, path)
            except FileExistsError as exc:
                raise FileExistsError(f"refusing to overwrite race-created unowned adapter file: {path}") from exc
        finally:
            if os.path.exists(name):
                os.unlink(name)


@contextmanager
def _pin_directory_chain(directory: Path):
    """On Windows, deny directory deletion/rename while a publication path is used."""
    if os.name != "nt":
        yield
        return
    handles = []
    invalid = ctypes.c_void_p(-1).value
    create_file = ctypes.windll.kernel32.CreateFileW
    create_file.restype = ctypes.c_void_p
    try:
        chain = [directory, *directory.parents]
        for candidate in reversed(chain):
            if candidate.exists() and _is_link_or_reparse(candidate):
                raise ValueError(f"Refusing linked adapter publication path: {candidate}")
            handle = create_file(
                str(candidate), 0x80, 0x1 | 0x2, None, 3, 0x02000000 | 0x00200000, None
            )
            if handle == invalid:
                raise OSError(f"cannot pin adapter directory: {candidate}")
            handles.append(handle)
            if _is_link_or_reparse(candidate):
                raise ValueError(f"Refusing swapped adapter publication path: {candidate}")
        yield
    finally:
        for handle in reversed(handles):
            ctypes.windll.kernel32.CloseHandle(handle)


def sync_adapter(adapter: str, target: Path, *, apply: bool = False, root: Path | None = None) -> dict:
    plan = plan_sync(adapter, target, root)
    if not apply:
        return plan
    target = _validated_target(Path(plan["target"]))
    target.mkdir(parents=True, exist_ok=True)
    if _is_link_or_reparse(target):
        raise ValueError(f"Refusing linked adapter root: {target}")
    with _target_lock(target):
        _recover_journal(target)
        plan = plan_sync(adapter, target, root)  # close plan/apply TOCTOU window
        files = _render(adapter, root)
        prior_manifest_path = _confined(target, Path(MANIFEST))
        prior_manifest = _load_manifest(prior_manifest_path, expected_adapter=adapter) if prior_manifest_path.exists() else None
        prior_hashes = {item["path"]: item["sha256"] for item in (prior_manifest or {}).get("managed", [])}
        for change in plan["changes"]:
            if change["status"] == "UPDATE" and change["path"] not in prior_hashes:
                raise FileExistsError(f"refusing to overwrite unowned adapter file: {change['path']}")
            if change["status"] == "UPDATE" and change["before_sha256"] != prior_hashes.get(change["path"]):
                raise ValueError(f"managed adapter file was modified outside Shabi: {change['path']}")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_root = _confined(target, Path(".shabi-adapter-backups") / f"{adapter}-{stamp}")
        backup_entries: list[dict] = []
        prior_manifest_backup = None
        if prior_manifest is not None:
            prior_payload = prior_manifest_path.read_bytes()
            prior_manifest_backup = {"path": MANIFEST, "sha256": _digest(prior_payload)}
            _atomic_write(_confined(backup_root, Path(MANIFEST)), prior_payload)
        for change in plan["changes"]:
            if change["status"] not in {"UPDATE", "DELETE_MANAGED"}:
                continue
            source = _confined(target, Path(change["path"]))
            payload = source.read_bytes()
            backup_entries.append({"path": change["path"], "sha256": _digest(payload)})
            _atomic_write(_confined(backup_root, Path(change["path"])), payload)
        manifest = {
            "schemaVersion": 2, "adapter": adapter, "createdAt": datetime.now(timezone.utc).isoformat(),
            "backup": backup_root.relative_to(target).as_posix(), "backedUp": backup_entries,
            "priorManifest": prior_manifest_backup,
            "managed": [{"path": p, "sha256": _digest(v)} for p, v in sorted(files.items())],
            "mutations": [
                {"path": change["path"], "sha256": change["after_sha256"]}
                for change in plan["changes"] if change["status"] in {"CREATE", "UPDATE", "DELETE_MANAGED"}
            ],
        }
        manifest["integrity"] = _sign_manifest(manifest, _integrity_key())
        journal_path = _confined(target, Path(JOURNAL))
        _atomic_write(journal_path, (json.dumps(manifest, indent=2) + "\n").encode())
        applied_mutations = []
        try:
            for change in plan["changes"]:
                path = _confined(target, Path(change["path"]))
                if change["status"] == "CREATE":
                    _atomic_create(path, files[change["path"]])
                    applied_mutations.append({"path": change["path"], "sha256": change["after_sha256"]})
                elif change["status"] == "UPDATE":
                    _atomic_write(path, files[change["path"]])
                    applied_mutations.append({"path": change["path"], "sha256": change["after_sha256"]})
                elif change["status"] == "DELETE_MANAGED":
                    path.unlink()
                    applied_mutations.append({"path": change["path"], "sha256": None})
            _atomic_write(prior_manifest_path, (json.dumps(manifest, indent=2) + "\n").encode())
            journal_path.unlink(missing_ok=True)
        except BaseException:
            recorded = {item["path"] for item in applied_mutations}
            for change in plan["changes"]:
                if change["path"] in recorded or change["status"] not in {"CREATE", "UPDATE", "DELETE_MANAGED"}:
                    continue
                current = _confined(target, Path(change["path"]))
                completed = (
                    (change["status"] in {"CREATE", "UPDATE"} and current.is_file()
                     and _digest(current.read_bytes()) == change["after_sha256"])
                    or (change["status"] == "DELETE_MANAGED" and not current.exists())
                )
                if completed:
                    applied_mutations.append({"path": change["path"], "sha256": change["after_sha256"]})
            recovery = {**manifest, "mutations": applied_mutations}
            _restore_transaction(target, recovery, require_current_hash=False)
            journal_path.unlink(missing_ok=True)
            raise
    plan["mode"] = "APPLIED"
    plan["manifest"] = MANIFEST
    plan["backup"] = manifest["backup"]
    return plan


def rollback_adapter(target: Path) -> dict:
    target = _validated_target(target)
    with _target_lock(target):
        _recover_journal(target)
        manifest_path = _confined(target, Path(MANIFEST))
        if not manifest_path.exists():
            raise FileNotFoundError(f"No managed adapter manifest at {manifest_path}")
        manifest = _load_manifest(manifest_path)
        return _restore_transaction(target, manifest, require_current_hash=True)


def _recover_journal(target: Path) -> None:
    journal_path = _confined(target, Path(JOURNAL))
    if not journal_path.exists():
        return
    journal = _load_manifest(journal_path)
    _restore_transaction(target, journal, require_current_hash=False)
    journal_path.unlink(missing_ok=True)


def _restore_transaction(target: Path, manifest: dict, *, require_current_hash: bool) -> dict:
    manifest_path = _confined(target, Path(MANIFEST))
    backup_root = _confined(target, Path(manifest["backup"]))
    restored, removed = [], []
    backed_up = {item["path"]: item["sha256"] for item in manifest.get("backedUp") or []}
    artifact_root = _safe_relative(adapter_capabilities(manifest["adapter"])["artifact_root"])
    allowed = {item["path"] for item in manifest.get("managed") or []} | set(backed_up)
    prepared: list[tuple[str, Path, bytes | None]] = []
    for entry in manifest.get("mutations") or []:
        relative = entry["path"]
        if relative not in allowed or artifact_root not in _safe_relative(relative).parents:
            raise ValueError(f"adapter manifest mutation is outside its managed artifact root: {relative}")
        destination = _confined(target, Path(relative))
        if require_current_hash and entry["sha256"] is not None and destination.exists() and _digest(destination.read_bytes()) != entry["sha256"]:
            raise ValueError(f"refusing rollback over modified managed file: {relative}")
        if relative in backed_up:
            source = _confined(backup_root, Path(relative))
            payload = source.read_bytes()
            if _digest(payload) != backed_up[relative]:
                raise ValueError(f"adapter backup integrity check failed: {relative}")
            prepared.append((relative, destination, payload))
        elif destination.exists() and (not require_current_hash or _digest(destination.read_bytes()) == entry["sha256"]):
            prepared.append((relative, destination, None))
    prior = manifest.get("priorManifest")
    prior_manifest = _confined(backup_root, Path(MANIFEST))
    if prior:
        payload = prior_manifest.read_bytes()
        if _digest(payload) != prior.get("sha256"):
            raise ValueError("prior adapter manifest backup integrity check failed")
    current_payloads = {str(path): path.read_bytes() for _, path, _ in prepared if path.exists()}
    _atomic_write(_confined(target, Path(JOURNAL)), (json.dumps(manifest, sort_keys=True) + "\n").encode())
    try:
        for relative, destination, payload_to_restore in prepared:
            if payload_to_restore is None:
                destination.unlink(missing_ok=True)
                removed.append(relative)
            else:
                _atomic_write(destination, payload_to_restore)
                restored.append(relative)
        if prior:
            _atomic_write(manifest_path, payload)
        else:
            manifest_path.unlink(missing_ok=True)
        _confined(target, Path(JOURNAL)).unlink(missing_ok=True)
    except Exception:
        for _, destination, _ in prepared:
            original = current_payloads.get(str(destination))
            if original is None:
                destination.unlink(missing_ok=True)
            else:
                _atomic_write(destination, original)
        raise
    return {"status": "ROLLED_BACK", "restored": restored, "removed": removed}
