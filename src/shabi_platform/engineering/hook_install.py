"""Owned native hook artifacts: preview / apply / uninstall / rollback (spec D5).

Harness-neutral: the settings file, tool events and event names come from the adapter's
``hook_contract`` (adapters/registry.yaml) and config/hook-dispatch.yaml; nothing here names a harness.

Only the PROJECT-scoped settings file named by the adapter contract is ever written, and only with an
explicit ``apply=True``. The user's global (home-directory) configuration is refused outright. Every
entry this module creates carries an ownership marker (``--owner <marker>`` inside the command);
anything without it -- user hooks, permissions, env, other keys -- is preserved byte-semantically
and never touched. A manifest next to the settings records a hash of each owned entry so that an
owned entry the user edited is reported as a CONFLICT instead of being overwritten. Every write is
backed up first and verified afterwards; a failed verification rolls the file back.

Round 8: every mutation holds an exclusive project lock and re-verifies the settings hash IMMEDIATELY before writing; writes go
(temp + ``os.replace``) to the REALPATH of the settings file, so a symlinked dotfile keeps its link (the target is written,
not replaced) and a target that resolves outside the project root is refused; the manifest is HMAC-signed
(``keys.user_key('hooks')``) and an unsigned or edited manifest is refused.
"""
from __future__ import annotations

import base64
import contextlib
import copy
import difflib
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from .common import EngineeringError, atomic_write_text, canonical_hash, read_json, same_path
from .hook_dispatcher import HookError, TrustStore, adapter_events, hook_contract, load_policy

MODULE = "shabi_platform.engineering.hook_dispatcher"
MANIFEST_NAME = "shabi-hooks.manifest.json"
BACKUP_KEEP = 10


class HookInstallError(HookError):
    pass


def _contract(harness: str | None = None) -> dict:
    h = harness or load_policy()["default_harness"]
    c = hook_contract(h)
    if c is None:
        raise HookInstallError(f"native hook artifacts are not defined for {h!r} (no hook_contract in adapters/registry.yaml)")
    return c


def settings_path(project_dir: str | os.PathLike, harness: str | None = None) -> Path:
    return Path(os.path.realpath(str(project_dir))) / _contract(harness)["settings_path"]


def _is_global(project_dir: str | os.PathLike, harness: str | None = None) -> bool:
    home_settings = Path(os.path.expanduser("~")) / _contract(harness)["settings_path"]
    return same_path(str(settings_path(project_dir, harness)), str(home_settings)) \
        or same_path(str(project_dir), os.path.expanduser("~"))


def _posix(p: str) -> str:
    return str(p).replace("\\", "/")


def build_command(python: str, project_dir: str, state_dir: str, event: str, harness: str, marker: str) -> str:
    """A STATIC bash-quoted command line (hooks run through a POSIX shell; Git Bash on Windows). No event
    data is ever interpolated into it; events arrive on stdin."""
    for v in (python, project_dir, state_dir):
        if "\x00" in v or "\n" in v or "\r" in v:
            raise HookInstallError("paths for a hook command must not contain NUL or newlines")
    parts = [_posix(python), "-m", MODULE, "run", "--event", event, "--harness", harness,
             "--project-dir", _posix(project_dir), "--state-dir", _posix(state_dir), "--owner", marker]
    return " ".join(shlex.quote(p) for p in parts)


def is_owned_command(command: Any, marker: str) -> bool:
    if not isinstance(command, str):
        return False
    try:
        toks = shlex.split(command, posix=True)
    except ValueError:
        return False
    return MODULE in toks and "--owner" in toks and toks[toks.index("--owner") + 1:][:1] == [marker]


def _entry_hash(group: Mapping[str, Any]) -> str:
    return canonical_hash(group)


def _make_group(native: str, command: str, timeout: int, tool_events=()) -> dict:
    g: dict[str, Any] = {"hooks": [{"type": "command", "command": command, "timeout": timeout}]}
    if native in tool_events:
        g = {"matcher": "*", **g}
    return g


def _owned_groups(settings: Mapping[str, Any], marker: str) -> list[tuple[str, int, dict]]:
    res = []
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return res
    for native, groups in hooks.items():
        if not isinstance(groups, list):
            continue
        for i, g in enumerate(groups):
            if isinstance(g, dict) and any(isinstance(h, dict) and is_owned_command(h.get("command"), marker)
                                           for h in g.get("hooks") or []):
                res.append((native, i, g))
    return res


def owned_native_events(project_dir, marker: str | None = None, harness: str | None = None) -> set[str]:
    marker = marker or load_policy()["owner_marker"]
    p = settings_path(project_dir, harness)
    try:
        data = read_json(p)
    except (OSError, ValueError):
        return set()
    return {n for n, _, _ in _owned_groups(data, marker)} if isinstance(data, dict) else set()


def _manifest_path(project_dir) -> Path:
    return settings_path(project_dir).parent / MANIFEST_NAME


def _load_manifest(project_dir) -> dict:
    """The signed install manifest ({} when there is none). An unreadable, unsigned or edited manifest is REFUSED: its
    ``original_b64``/hashes drive a byte-exact restore, so it must be authentic."""
    from ..execution import keys
    path = _manifest_path(project_dir)
    if not path.exists():
        return {}
    try:
        m = read_json(path)
    except (OSError, ValueError) as exc:
        raise HookInstallError(f"hook manifest {path.name} is unreadable ({exc}); refusing to use it") from None
    if not isinstance(m, dict) or not keys.verify_record("hooks", m):
        raise HookInstallError(f"hook manifest {path.name} is unsigned or was edited (signature invalid); refusing to use it. "
                               "Remove the manifest and the owned entries by hand, then reinstall.")
    return {k: v for k, v in m.items() if k != "sig"}


def _inside_root(real: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(str(real)), os.path.normcase(str(root))]) == os.path.normcase(str(root))
    except ValueError:
        return False


def _guard_target(project_dir, target: Path) -> Path:
    """REALPATH of the settings file to write. A symlinked dotfile is written THROUGH (the link is preserved); a link whose
    target is outside the project root is refused."""
    root = Path(os.path.realpath(str(project_dir)))
    real = Path(os.path.realpath(str(target)))
    if not _inside_root(real, root):
        raise HookInstallError(f"settings file {target} resolves to {real}, outside the project root {root}; refusing to write it")
    return real


@contextlib.contextmanager
def _project_lock(project_dir, wait: float = 15.0, stale: float = 120.0):
    """Exclusive lock for install/uninstall/rollback of one project (O_EXCL lock file with stale recovery)."""
    import secrets
    lock = settings_path(project_dir).parent / ".shabi-hooks.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    nonce = secrets.token_hex(8)
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {nonce}".encode("ascii"))
            os.close(fd)
            break
        except (FileExistsError, PermissionError):
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                age = 0.0
            if age > stale:
                try:
                    lock.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() > deadline:
                raise HookInstallError("another hook install/uninstall is running (project lock busy)")
            time.sleep(0.02)
    try:
        yield
    finally:
        for _ in range(50):  # no ``return`` here: it would swallow an exception raised inside the with-block
            try:
                if lock.read_text(encoding="ascii").endswith(nonce):
                    lock.unlink()
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.02)


def _current_sha(path: Path) -> str | None:
    return _sha(path.read_bytes()) if path.exists() else None


def _assert_unchanged(path: Path, expected: str | None) -> None:
    """Immediately before a write/restore: the settings file must still be exactly what the plan was computed from."""
    if _current_sha(path) != expected:
        raise HookInstallError("settings file changed while the operation was being prepared (conflict); nothing was written")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Byte-exact atomic write (no newline translation, BOM and line endings preserved)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(60):  # Windows: replacing a file another process has open can fail transiently
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 59:
                    raise
                time.sleep(0.05)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _detect_format(raw: bytes | None) -> dict:
    """Formatting of an existing settings file so a rewrite keeps it: BOM, line ending, indent unit, compact
    separators, trailing newline. A missing/empty file gets the platform default (2 spaces, LF, trailing newline)."""
    fmt = {"bom": False, "newline": "\n", "indent": 2, "separators": None, "trailing_newline": True}
    if not raw or not raw.strip():
        return fmt
    fmt["bom"] = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    fmt["newline"] = "\r\n" if "\r\n" in text else "\n"
    fmt["trailing_newline"] = text.endswith("\n")
    body = text.strip()
    if "\n" not in body:
        fmt["indent"] = None
        fmt["separators"] = (", ", ": ") if (": " in body or ", " in body) else (",", ":")
    else:
        m = re.search(r"^([ \t]+)\S", text, re.M)
        if m:
            unit = m.group(1)
            fmt["indent"] = "\t" if unit.startswith("\t") else len(unit)
    return fmt


def _read_settings(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return {}, None
    text = path.read_bytes().decode("utf-8-sig")
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError as exc:
        raise HookInstallError(f"{path} is not valid JSON ({exc}); refusing to modify it") from exc
    if not isinstance(data, dict):
        raise HookInstallError(f"{path} must contain a JSON object; refusing to modify it")
    if "hooks" in data and not isinstance(data["hooks"], dict):
        raise HookInstallError(f"{path}: 'hooks' is not an object; refusing to modify it")
    return data, text


def _dump(data: Mapping[str, Any], fmt: Mapping[str, Any] | None = None) -> str:
    fmt = fmt or {"bom": False, "newline": "\n", "indent": 2, "separators": None, "trailing_newline": True}
    text = json.dumps(data, indent=fmt["indent"], separators=fmt["separators"], ensure_ascii=False)
    if fmt["newline"] != "\n":
        text = text.replace("\n", fmt["newline"])
    if fmt["trailing_newline"]:
        text += fmt["newline"]
    return ("\ufeff" if fmt["bom"] else "") + text


def _encode(text: str) -> bytes:
    return text.encode("utf-8")


def _conflicts(settings: Mapping[str, Any], manifest: Mapping[str, Any], marker: str) -> list[dict]:
    out_: list[dict] = []
    recorded = manifest.get("entries") or {}
    for native, _, g in _owned_groups(settings, marker):
        want = recorded.get(native)
        if want is None:
            out_.append({"native": native, "reason": "owned-looking entry exists but is not recorded in the manifest"})
        elif _entry_hash(g) != want:
            out_.append({"native": native, "reason": "owned entry was modified since it was installed"})
    return out_


def plan_install(project_dir, events: Iterable[str] | None = None, *, python: str | None = None, state_dir: str,
                 harness: str | None = None, policy: Mapping[str, Any] | None = None, shell: str = "posix") -> dict:
    """Pure preview: what would change. Writes nothing."""
    pol = dict(policy) if policy is not None else load_policy()
    if shell != "posix":
        raise HookInstallError("only the bash-quoted (posix) command form is generated; generated hook commands run through Git Bash on Windows")
    harness = harness or pol["default_harness"]
    contract = _contract(harness)
    project_dir = os.path.realpath(str(project_dir))
    if not os.path.isdir(project_dir):
        raise HookInstallError(f"project directory does not exist: {project_dir}")
    supported = adapter_events(harness, pol)
    evs = list(events) if events is not None else ["pre_tool"]
    for e in evs:
        if e not in supported:
            raise HookInstallError(f"event {e!r} is not supported by the {harness} adapter (supported: {sorted(supported)})")
    target = settings_path(project_dir, harness)
    is_global = _is_global(project_dir, harness)
    settings, old_text = _read_settings(target)
    old_bytes = target.read_bytes() if target.exists() else None
    fmt = _detect_format(old_bytes)
    marker = pol["owner_marker"]
    manifest = _load_manifest(project_dir)
    conflicts = _conflicts(settings, manifest, marker)
    new = copy.deepcopy(settings)
    py = python or sys.executable
    wanted: dict[str, dict] = {}
    for e in evs:
        native = supported[e]
        cmd = build_command(py, project_dir, str(state_dir), e, harness, marker)
        wanted[native] = _make_group(native, cmd, int(pol.get("hook_timeout_seconds", 10)), contract.get("tool_events") or ())
    had_hooks = "hooks" in new
    hooks = new.setdefault("hooks", {})
    existing_events = set(hooks)
    added, replaced, unchanged = [], [], []
    for native, group in wanted.items():
        arr = hooks.setdefault(native, [])
        mine = [i for i, g in enumerate(arr) if isinstance(g, dict) and any(
            isinstance(h, dict) and is_owned_command(h.get("command"), marker) for h in g.get("hooks") or [])]
        if mine and arr[mine[0]] == group and len(mine) == 1:
            unchanged.append(native)
        elif mine:
            arr[mine[0]] = group
            for i in reversed(mine[1:]):
                del arr[i]
            replaced.append(native)
        else:
            arr.append(group)
            added.append(native)
    new_text = _dump(new, fmt)
    diff = "".join(difflib.unified_diff((old_text or "").splitlines(True), new_text.lstrip("\ufeff").splitlines(True),
                                        fromfile=str(target) + " (current)", tofile=str(target) + " (proposed)"))
    return {"target": str(target), "exists": old_text is not None, "global_target": is_global, "added": added,
            "replaced": replaced, "unchanged": unchanged, "conflicts": conflicts, "changes": bool(added or replaced),
            "diff": diff, "new_text": new_text, "old_text": old_text, "wanted": wanted, "marker": marker,
            "had_hooks_key": had_hooks, "pre_existing_events": sorted(existing_events), "applied": False,
            "current_sha256": _sha(old_bytes) if old_bytes is not None else None}


def _backup(path: Path) -> str | None:
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(100):
        b = path.with_name(f"{path.name}.shabi-bak-{stamp}-{n}")
        if not b.exists():
            b.write_bytes(path.read_bytes())
            _prune_backups(path)
            return str(b)
    raise HookInstallError("could not allocate a backup file name")


def _prune_backups(path: Path) -> None:
    baks = sorted(path.parent.glob(path.name + ".shabi-bak-*"), key=lambda p: p.stat().st_mtime)
    for b in baks[: max(0, len(baks) - BACKUP_KEEP)]:
        try:
            b.unlink()
        except OSError:
            pass


def _verify_preserved(before: Mapping[str, Any], after: Mapping[str, Any], marker: str) -> list[str]:
    """After install/uninstall every NON-owned part of the settings must be unchanged."""
    problems = []

    def strip(d):
        d = copy.deepcopy(dict(d))
        hooks = d.get("hooks")
        if isinstance(hooks, dict):
            for n in list(hooks):
                if isinstance(hooks[n], list):
                    hooks[n] = [g for g in hooks[n] if not (isinstance(g, dict) and any(
                        isinstance(h, dict) and is_owned_command(h.get("command"), marker) for h in g.get("hooks") or []))]
                    if not hooks[n]:
                        del hooks[n]
            if not hooks:
                del d["hooks"]
        return d

    if strip(before) != strip(after):
        problems.append("non-owned settings changed")
    return problems


def apply_install(project_dir, events: Iterable[str] | None = None, *, apply: bool = False, force_owned: bool = False,
                  trust: bool = True, **kw) -> dict:
    if not apply:
        raise HookInstallError("preview only: pass apply=True (--apply) to write; nothing was changed")
    with _project_lock(project_dir):
        return _apply_install_locked(project_dir, events, apply=apply, force_owned=force_owned, trust=trust, **kw)


def _apply_install_locked(project_dir, events, *, apply, force_owned, trust, **kw) -> dict:
    plan = plan_install(project_dir, events, **kw)
    state_dir = kw["state_dir"]
    if not apply:
        raise HookInstallError("preview only: pass apply=True (--apply) to write; nothing was changed")
    if plan["global_target"]:
        raise HookInstallError("refusing to write the user's global harness configuration")
    if plan["conflicts"] and not force_owned:
        raise HookInstallError(f"conflict: {plan['conflicts']}; resolve or pass force_owned")
    target = _guard_target(project_dir, Path(plan["target"]))
    manifest_old = _load_manifest(project_dir)
    if not plan["changes"]:
        return {**_public(plan), "applied": False, "backup": None, "message": "already installed; no change"}
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup(target)
    before, _ = _read_settings(target)
    pre_bytes = target.read_bytes() if target.exists() else None
    new_bytes = _encode(plan["new_text"])
    _assert_unchanged(target, plan.get("current_sha256"))
    _atomic_write_bytes(target, new_bytes)
    try:
        after, text = _read_settings(target)
        bad = _verify_preserved(before, after, plan["marker"])
        owned = {n for n, _, _ in _owned_groups(after, plan["marker"])}
        if bad or not set(plan["wanted"]) <= owned:
            raise HookInstallError(f"post-write verification failed: {bad or 'owned entries missing'}")
    except BaseException:
        _restore(target, backup)
        raise
    entries = {n: _entry_hash(g) for n, g in plan["wanted"].items()}
    file_created = (not plan["exists"]) if not manifest_old else bool(manifest_old.get("file_created", False))
    # The ORIGINAL bytes (before the first install) are kept in the manifest so an uninstall can restore them
    # byte-for-byte whatever the formatting (indent, CRLF, BOM, trailing newline, key order).
    if manifest_old and "original_sha256" in manifest_old:
        original = {k: manifest_old.get(k) for k in ("original_b64", "original_sha256")}
    else:
        ob = pre_bytes
        original = {"original_b64": base64.b64encode(ob).decode("ascii") if ob is not None else None,
                    "original_sha256": _sha(ob) if ob is not None else None}
    manifest = {**original, "marker": plan["marker"], "entries": {**(manifest_old.get("entries") or {}), **entries},
                "backup": backup, "installed_at": time.time(), "file_created": file_created,
                "had_hooks_key": manifest_old.get("had_hooks_key", plan["had_hooks_key"]),
                "pre_existing_events": manifest_old.get("pre_existing_events", plan["pre_existing_events"]),
                "post_install_sha256": _sha(new_bytes)}
    from ..execution import keys
    atomic_write_text(_manifest_path(project_dir), json.dumps(keys.sign_record("hooks", manifest), indent=2, sort_keys=True) + "\n")
    if trust:
        TrustStore(state_dir).trust(project_dir, "trusted by `hook apply`")
    return {**_public(plan), "applied": True, "backup": backup, "trusted": bool(trust)}


def _public(plan: Mapping[str, Any]) -> dict:
    return {k: v for k, v in plan.items() if k not in ("new_text", "old_text", "wanted")}


def _restore(target: Path, backup: str | None) -> None:
    if backup is not None:
        _atomic_write_bytes(target, Path(backup).read_bytes())
    else:
        try:
            target.unlink()
        except OSError:
            pass


def plan_uninstall(project_dir, *, policy: Mapping[str, Any] | None = None) -> dict:
    pol = dict(policy) if policy is not None else load_policy()
    marker = pol["owner_marker"]
    target = settings_path(project_dir)
    settings, old_text = _read_settings(target)
    manifest = _load_manifest(project_dir)
    conflicts = _conflicts(settings, manifest, marker)
    cur_bytes = target.read_bytes() if target.exists() else None
    fmt = _detect_format(cur_bytes)
    byte_restore = False
    if manifest.get("original_sha256") is not None or manifest.get("file_created"):
        if cur_bytes is not None and manifest.get("post_install_sha256") == _sha(cur_bytes):
            byte_restore = True  # untouched since install: restore the original bytes exactly
        elif manifest.get("post_install_sha256") and "original_sha256" in manifest:
            conflicts = conflicts + [{"native": None, "reason": "settings file was edited after install: refusing a "
                                                               "byte-exact restore; a structural merge needs force_owned"}]
    new = copy.deepcopy(settings)
    removed: list[str] = []
    hooks = new.get("hooks") if isinstance(new.get("hooks"), dict) else {}
    for native in list(hooks):
        arr = hooks[native]
        if not isinstance(arr, list):
            continue
        keep = [g for g in arr if not (isinstance(g, dict) and any(
            isinstance(h, dict) and is_owned_command(h.get("command"), marker) for h in g.get("hooks") or []))]
        if len(keep) != len(arr):
            removed.append(native)
            if keep or native in (manifest.get("pre_existing_events") or []):
                hooks[native] = keep
            else:
                del hooks[native]
    if "hooks" in new and not new["hooks"] and not manifest.get("had_hooks_key", True):
        del new["hooks"]
    new_text = _dump(new, fmt)
    delete_file = bool(manifest.get("file_created")) and not new
    original_bytes = None
    if byte_restore and manifest.get("original_b64") is not None:
        original_bytes = base64.b64decode(manifest["original_b64"])
        if _sha(original_bytes) != manifest.get("original_sha256"):
            raise HookInstallError("manifest original bytes fail their recorded hash; refusing a byte-exact restore")
    if byte_restore and manifest.get("file_created"):
        delete_file = True
    return {"target": str(target), "current_sha256": _sha(cur_bytes) if cur_bytes is not None else None,
            "global_target": _is_global(project_dir), "removed": removed, "conflicts": conflicts,
            "changes": bool(removed), "new_text": new_text, "old_text": old_text, "delete_file": delete_file,
            "byte_restore": byte_restore and original_bytes is not None,
            "diff": "".join(difflib.unified_diff((old_text or "").splitlines(True), new_text.splitlines(True),
                                                 fromfile=str(target) + " (current)", tofile=str(target) + " (after uninstall)")),
            "marker": marker}


def apply_uninstall(project_dir, *, apply: bool = False, force_owned: bool = False, **kw) -> dict:
    if not apply:
        raise HookInstallError("preview only: pass apply=True to write; nothing was changed")
    with _project_lock(project_dir):
        return _apply_uninstall_locked(project_dir, apply=apply, force_owned=force_owned, **kw)


def _apply_uninstall_locked(project_dir, *, apply, force_owned, **kw) -> dict:
    plan = plan_uninstall(project_dir, **kw)
    if plan["global_target"]:
        raise HookInstallError("refusing to write the user's global harness configuration")
    if plan["conflicts"] and not force_owned:
        raise HookInstallError(f"conflict: {plan['conflicts']}; owned entries were edited, pass force_owned to remove anyway")
    if not plan["changes"]:
        return {**_public2(plan), "applied": False, "message": "no owned entries found"}
    target = _guard_target(project_dir, Path(plan["target"]))
    backup = _backup(target)
    before, _ = _read_settings(target)
    _assert_unchanged(target, plan.get("current_sha256"))  # re-verify the hash immediately before restore/write
    if plan["delete_file"]:
        target.unlink()
    elif plan.get("byte_restore"):
        original_bytes = base64.b64decode(_load_manifest(project_dir)["original_b64"])
        _atomic_write_bytes(target, original_bytes)
    else:
        _atomic_write_bytes(target, _encode(plan["new_text"]))
    try:
        if plan.get("byte_restore"):
            if target.read_bytes() != original_bytes:
                raise HookInstallError("post-write verification failed: restored bytes differ from the original")
        elif not plan["delete_file"]:
            after, _ = _read_settings(target)
            bad = _verify_preserved(before, after, plan["marker"])
            if bad or _owned_groups(after, plan["marker"]):
                raise HookInstallError(f"post-write verification failed: {bad or 'owned entries remain'}")
    except BaseException:
        _restore(target, backup)
        raise
    try:
        _manifest_path(project_dir).unlink()
    except OSError:
        pass
    return {**_public2(plan), "applied": True, "backup": backup}


def _public2(plan):
    return {k: v for k, v in plan.items() if k not in ("new_text", "old_text")}


def rollback(project_dir) -> dict:
    """Restore the settings file recorded as backed up by the last install, if the file is still exactly
    what that install wrote (otherwise the user changed it since: conflict, nothing is touched)."""
    if _is_global(project_dir):
        raise HookInstallError("refusing to write the user's global harness configuration")
    with _project_lock(project_dir):
        return _rollback_locked(project_dir)


def _rollback_locked(project_dir) -> dict:
    target = _guard_target(project_dir, settings_path(project_dir))
    manifest = _load_manifest(project_dir)
    if not manifest:
        raise HookInstallError("no install manifest: nothing to roll back")
    cur = _sha(target.read_bytes()) if target.exists() else None
    if cur != manifest.get("post_install_sha256"):
        raise HookInstallError("settings changed since install; refusing to overwrite with the backup (conflict)")
    backup = manifest.get("backup")
    _assert_unchanged(target, cur)
    if backup:
        _atomic_write_bytes(target, Path(backup).read_bytes())
    else:
        target.unlink()
    _manifest_path(project_dir).unlink()
    return {"rolled_back": True, "restored_from": backup, "target": str(target)}
