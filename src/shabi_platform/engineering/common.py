"""Small shared helpers for the engineering layer (git runner, config loading, redaction)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from ..registry import load_yaml, platform_root
from shabi_platform.fsutil import replace_retry

IDENT = ["-c", "user.name=shabi-engineering", "-c", "user.email=engineering@shabi.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false"]
SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?\Z")


class EngineeringError(RuntimeError):
    """Base class: raised loudly, never swallowed."""


def load_config(name: str, section: str | None = None, root=None) -> dict:
    base = Path(root) if root is not None else platform_root()
    cfg = load_yaml(base / "config" / name)
    if not isinstance(cfg, dict):
        raise EngineeringError(f"config/{name} must be a mapping")
    if section is None:
        return cfg
    sec = cfg.get(section)
    if not isinstance(sec, dict):
        raise EngineeringError(f"config/{name} missing section {section!r}")
    return sec


def git_env() -> dict[str, str]:
    keys = ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATHEXT")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["SHABI_HOOK_ACTIVE"] = "1"  # recursion guard for anything a hook spawns
    return env


def git(args: list[str], cwd: str | os.PathLike, *, timeout: float = 120, check: bool = True,
        ident: bool = False, input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    argv = ["git"] + (IDENT if ident else []) + list(args)
    try:
        cp = subprocess.run(argv, cwd=str(cwd), env=git_env(), capture_output=True, timeout=timeout, shell=False,
                            input=input_bytes)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineeringError(f"git {' '.join(args[:2])} failed: {exc}") from exc
    if check and cp.returncode != 0:
        raise EngineeringError(f"git {' '.join(args[:2])} failed ({cp.returncode}): "
                               f"{cp.stderr.decode('utf-8', 'replace').strip()[:400]}")
    return cp


def out(cp: subprocess.CompletedProcess) -> str:
    return cp.stdout.decode("utf-8", "replace").strip()


def is_link(p: str) -> bool:
    if os.path.islink(p):
        return True
    junction = getattr(os.path, "isjunction", None)
    return bool(junction(p)) if junction else False


def has_link_component(path: str, stop: str | None = None) -> bool:
    """True if ``path`` or any ancestor (down to ``stop``) is a symlink/junction."""
    cur = os.path.abspath(path)
    stop_n = os.path.normcase(os.path.abspath(stop)) if stop else None
    while True:
        if os.path.lexists(cur) and is_link(cur):
            return True
        parent = os.path.dirname(cur)
        if parent == cur or (stop_n and os.path.normcase(cur) == stop_n):
            return False
        cur = parent


def inside(child: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(os.path.realpath(child)),
                                   os.path.normcase(os.path.realpath(parent))]) == os.path.normcase(os.path.realpath(parent))
    except ValueError:
        return False


def same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode("utf-8")


def canonical_hash(data: Any) -> str:
    return sha256_bytes(canonical(data))


def atomic_write_text(path: str | os.PathLike, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(60):  # Windows: replacing a file another thread/process has open can fail transiently
            try:
                replace_retry(tmp, path)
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


def atomic_write_json(path: str | os.PathLike, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True, default=str) + "\n")


def read_json(path: str | os.PathLike) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ------------------------------------------------------------------ redaction
_DEFAULT_KEYS = [r"(?i)(token|secret|passw(or)?d|api[_-]?key|authorization|credential|private[_-]?key|cookie)"]
_DEFAULT_VALUES = [r"sk-[A-Za-z0-9_-]{16,}", r"gh[pousr]_[A-Za-z0-9]{20,}", r"AKIA[0-9A-Z]{16}",
                   r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}",
                   r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}",
                   r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"]
REDACTED = "[REDACTED]"


class Redactor:
    def __init__(self, key_patterns=None, value_patterns=None, max_string: int = 2000):
        self.keys = [re.compile(p) for p in (key_patterns or _DEFAULT_KEYS)]
        self.values = [re.compile(p) for p in (value_patterns or _DEFAULT_VALUES)]
        self.max_string = max_string

    def text(self, s: str) -> str:
        for rx in self.values:
            s = rx.sub(lambda m: (m.group(1) + REDACTED + "@") if m.groups() and m.group(1) and m.group(0).endswith("@")
                       else REDACTED, s)
        return s if len(s) <= self.max_string else s[: self.max_string] + "...[TRUNCATED]"

    def value(self, v: Any, _depth: int = 0) -> Any:
        if _depth > 12:
            return REDACTED
        if isinstance(v, str):
            return self.text(v)
        if isinstance(v, dict):
            return {str(k): (REDACTED if any(rx.search(str(k)) for rx in self.keys) and not isinstance(val, (dict, list))
                             else self.value(val, _depth + 1)) for k, val in v.items()}
        if isinstance(v, (list, tuple)):
            return [self.value(x, _depth + 1) for x in v]
        return v
