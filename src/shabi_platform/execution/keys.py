"""Per-user HMAC keys for local state (sandbox markers, run files, evidence objects, plan revisions, provider
live-verification records, trust records).

Honest scope: the keys sit under the per-user state directory (``$SHABI_KEY_DIR`` or ``%LOCALAPPDATA%/shabi/keys`` /
``$XDG_STATE_HOME/shabi/keys``), created 0700 / owner-only ACL. Signatures detect accidental or offline edits. They do
NOT resist code running as your user: such code can locate and read the key (for example through the OS known-folder
APIs, whatever the environment says) and forge any record.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


def key_dir() -> Path:
    env = os.environ.get("SHABI_KEY_DIR")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(base) / "shabi" / "keys"
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "shabi" / "keys"


MIN_KEY_BYTES = 32


def _restrict_windows(path: Path) -> None:
    """Best effort: owner-only ACL on a file or directory (inheritance removed)."""
    user = os.environ.get("USERNAME")
    if os.name != "nt" or not user:
        return
    try:
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F" if path.is_dir() else f"{user}:F"],
                       capture_output=True, timeout=20, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _ensure_dir(d: Path) -> None:
    created = not d.exists()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    if created:
        if os.name == "nt":
            _restrict_windows(d)
        else:
            os.chmod(d, 0o700)


def _read_valid(path: Path) -> bytes | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return data if len(data) >= MIN_KEY_BYTES else None


def _is_short(path: Path) -> bool:
    """True only if the file exists, can be read, and holds fewer than MIN_KEY_BYTES. A read error is NOT shortness."""
    try:
        return len(path.read_bytes()) < MIN_KEY_BYTES
    except OSError:
        return False


def user_key(name: str) -> bytes:
    """Return the per-user purpose key, creating it atomically if needed. A missing, empty or SHORT key file is
    never returned: it is replaced (atomic rename) by a fresh 32-byte key (old signatures then fail to verify,
    which is the safe direction). The key is written to a private temp file first and published with an atomic
    link/rename, so concurrent creators converge on ONE key and a reader never sees a partial file."""
    d = key_dir()
    _ensure_dir(d)
    path = d / f"{name}.key"
    existing = _read_valid(path)
    if existing is not None:
        return existing
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=str(d))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(secrets.token_bytes(MIN_KEY_BYTES))
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        _restrict_windows(Path(tmp))
        winner = _read_valid(path)  # somebody may have published a valid key while we prepared ours
        if winner is not None:
            return winner
        try:
            if _is_short(path):  # present, READABLE and too short/empty: atomically replace
                os.replace(tmp, path)
            else:
                # absent -> create; present-but-unreadable (a transient sharing violation while another creator publishes it) is NOT "short":
                # replacing it would give two creators different keys (hosted Windows run 46609969738), so the link fails with
                # FileExistsError and the read loop below returns the winner's key
                os.link(tmp, path)  # atomic create-if-absent: the loser of a race gets FileExistsError
        except FileExistsError:
            pass
        except OSError:
            if not path.exists():  # filesystem without hard links: fall back to rename
                os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    for _ in range(5):
        key = _read_valid(path)
        if key is not None:
            return key
        time.sleep(0.02)
    raise RuntimeError(f"could not obtain a valid {MIN_KEY_BYTES}-byte key for {name!r}")


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode("utf-8")


def sign(name: str, obj: Any) -> str:
    return hmac.new(user_key(name), _canon(obj), hashlib.sha256).hexdigest()


def verify(name: str, obj: Any, sig: Any) -> bool:
    if not isinstance(sig, str):
        return False
    return hmac.compare_digest(sign(name, obj), sig)


def sign_record(name: str, record: dict) -> dict:
    body = {k: v for k, v in record.items() if k != "sig"}
    return {**body, "sig": sign(name, body)}


def verify_record(name: str, record: Any) -> bool:
    if not isinstance(record, dict):
        return False
    body = {k: v for k, v in record.items() if k != "sig"}
    return verify(name, body, record.get("sig"))
