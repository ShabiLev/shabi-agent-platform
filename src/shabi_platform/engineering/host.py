"""Host capability discovery: what is actually installed, never what is assumed.

Only SAFE probes run: ``<abs-binary> --version`` (a fixed, allow-listed argument form) with a bounded
timeout and output cap, in a freshly created NEUTRAL working directory, with a scrubbed environment
(no tokens, HOME/USERPROFILE redirected to that neutral directory so a harness cannot read the user's
configuration). Executables are resolved to an absolute real path first; ``.bat``/``.cmd`` shims are
never executed. No credential or settings file is read.

Every fact carries ``status``: VERIFIED (observed here), NOT_VERIFIED (not probed or not probeable) or
NOT_FOUND. Native hook and delegation availability are NEVER marked VERIFIED by this module: they need a
live native session, so they are reported as the adapter's declared level plus ``verified_live:
NOT_VERIFIED``.
"""
from __future__ import annotations

import os
import platform
import re
import sys
import tempfile
import time
from typing import Any, Callable, Mapping

from ..execution import procs
from ..registry import load_yaml, platform_root
from .common import Redactor, git, load_config, out as git_out

VERIFIED = "VERIFIED"
NOT_VERIFIED = "NOT_VERIFIED"
NOT_FOUND = "NOT_FOUND"
SAFE_VERSION_ARGS = (["--version"], ["-V"], ["version"], ["-v"])
SHIM_SUFFIXES = (".bat", ".cmd")
_VERSION = re.compile(r"\d+\.\d+(\.\d+)?")
_ENV_KEYS = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")


def _fact(status: str, **kw) -> dict:
    return {"status": status, **kw}


def _neutral_env(neutral: str) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEYS if k in os.environ}
    env["HOME"] = neutral
    env["USERPROFILE"] = neutral
    env["APPDATA"] = neutral
    env["LOCALAPPDATA"] = neutral
    env["NO_COLOR"] = "1"
    return env


def probe_version(binary: str, neutral: str, *, which: Callable[[str], str | None] | None = None, timeout: float, max_chars: int,
                  version_argv: list[str] | None = None) -> dict:
    argv_tail = list(version_argv) if version_argv is not None else ["--version"]
    if argv_tail not in SAFE_VERSION_ARGS:
        raise ValueError(f"unsafe version probe {argv_tail!r}; allowed: {SAFE_VERSION_ARGS}")
    from ..native_verify import pinned_which, trusted_found
    # hardened resolution: absolute PATH entries only, never the cwd; an injected resolver's answer is re-checked
    found = trusted_found((which or pinned_which)(binary)) if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", binary or "") else None
    if not found:
        return _fact(NOT_FOUND, binary=binary, reason=f"{binary!r} not found on PATH")
    path = os.path.realpath(found)
    base = {"binary": binary, "path": path}
    if path.lower().endswith(SHIM_SUFFIXES):
        return _fact(NOT_VERIFIED, found=True, version=None,
                     reason="resolved to a .bat/.cmd shim; not executed (cmd.exe argument handling)", **base)
    res = procs.run_bounded([path] + argv_tail, cwd=neutral, env=_neutral_env(neutral), timeout=timeout, max_output_bytes=65536)
    if res.error:
        return _fact(NOT_VERIFIED, found=True, version=None, reason=f"could not execute: {res.error[:120]}", **base)
    if res.timed_out:
        return _fact(NOT_VERIFIED, found=True, version=None, reason=f"version probe timed out after {timeout}s", **base)
    text = (res.stdout + b"\n" + res.stderr).decode("utf-8", "replace").strip()
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if res.exit_code != 0 or not _VERSION.search(first):
        return _fact(NOT_VERIFIED, found=True, version=None, exit_code=res.exit_code,
                     reason="output did not look like a version string", **base)
    return _fact(VERIFIED, found=True, version=Redactor(max_string=max_chars).text(first), **base)


def _parse_git_version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def discover_host(*, repo: str | os.PathLike | None = None, probe: bool = True, which: Callable[[str], str | None] | None = None,
                  binaries: list[str] | None = None, config: Mapping[str, Any] | None = None, root=None) -> dict:
    cfg = dict(config) if config is not None else load_config("engineering.yaml", "host", root)
    timeout = float(cfg.get("probe_timeout_seconds", 10))
    max_chars = int(cfg.get("max_version_chars", 200))
    names = list(binaries) if binaries is not None else list(cfg.get("harness_binaries") or [])
    adapters = (load_yaml((root or platform_root()) / "adapters" / "registry.yaml").get("adapters")) or {}
    facts: dict[str, Any] = {"schema": "shabi-host-facts/1", "probed_at": time.time(), "probing": bool(probe),
                             "secrets_read": False}
    facts["os"] = _fact(VERIFIED, system=platform.system(), release=platform.release(), machine=platform.machine(),
                        is_windows=os.name == "nt")
    facts["python"] = _fact(VERIFIED, version=platform.python_version(), executable=os.path.realpath(sys.executable))
    neutral = tempfile.mkdtemp(prefix="shabi-host-probe-")
    try:
        if not probe:
            facts["git"] = _fact(NOT_VERIFIED, reason="probing disabled")
            facts["worktrees"] = _fact(NOT_VERIFIED, reason="probing disabled")
            facts["harnesses"] = {n: _fact(NOT_VERIFIED, binary=n, reason="probing disabled") for n in names}
        else:
            g = probe_version("git", neutral, which=which, timeout=timeout, max_chars=max_chars)
            facts["git"] = g
            ver = _parse_git_version(g.get("version") or "")
            if g["status"] != VERIFIED or ver is None:
                facts["worktrees"] = _fact(NOT_VERIFIED, reason="git version unknown")
            else:
                facts["worktrees"] = _fact(VERIFIED if ver >= (2, 5) else NOT_VERIFIED, supported_by_version=ver >= (2, 5),
                                           reason="git worktree exists since git 2.5" if ver >= (2, 5) else "git older than 2.5",
                                           live_check=_live_worktree_check(repo, which) if repo else
                                           _fact(NOT_VERIFIED, reason="no repository supplied"))
            facts["harnesses"] = {}
            for n in names:
                h = probe_version(n, neutral, which=which, timeout=timeout, max_chars=max_chars)
                spec = adapters.get(n)
                if spec is not None:
                    h["adapter"] = {"declared_hooks": (spec.get("features") or {}).get("hooks"),
                                    "declared_sessions": (spec.get("features") or {}).get("sessions")}
                else:
                    h["adapter"] = None
                h["native_hooks"] = _fact(NOT_VERIFIED, declared=(spec or {}).get("features", {}).get("hooks"),
                                          verified_live=NOT_VERIFIED,
                                          reason="hook availability depends on version and project trust and needs a live session")
                h["native_delegation"] = _fact(NOT_VERIFIED, verified_live=NOT_VERIFIED,
                                               reason="subagent delegation needs a live native session to verify")
                facts["harnesses"][n] = h
    finally:
        try:
            os.rmdir(neutral)
        except OSError:
            pass
    facts["summary"] = {"verified": sorted(_flat(facts, VERIFIED)), "not_verified": sorted(_flat(facts, NOT_VERIFIED)),
                        "not_found": sorted(_flat(facts, NOT_FOUND))}
    return facts


def _live_worktree_check(repo, which) -> dict:
    try:
        cp = git(["worktree", "list", "--porcelain"], repo, timeout=20, check=False)
    except Exception as exc:  # noqa: BLE001
        return _fact(NOT_VERIFIED, reason=f"could not run git worktree list: {exc}")
    if cp.returncode != 0:
        return _fact(NOT_VERIFIED, reason="git worktree list failed in the supplied repository")
    return _fact(VERIFIED, worktrees=git_out(cp).count("worktree "))


def _flat(facts: Mapping[str, Any], status: str, prefix: str = "") -> set[str]:
    found: set[str] = set()
    for k, v in facts.items():
        if isinstance(v, dict):
            if v.get("status") == status:
                found.add(prefix + k)
            found |= _flat(v, status, prefix + k + ".")
    return found
