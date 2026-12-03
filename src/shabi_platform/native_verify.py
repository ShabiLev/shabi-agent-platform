"""Native harness CONFIG-SURFACE verification (spec K).

What this module can and cannot establish:

* It runs SAFE probes only (``--version``, ``--help``, ``<subcommand> --help``, a local feature listing)
  in an empty neutral directory with a scrubbed environment and bounded output. No model is contacted, no
  credential or user configuration is read, no project file is written.
* It statically scans the INSTALLED binary for the names our adapters declare (hook events, settings keys,
  skill/instruction file names). That proves the installed version knows those names -- not that a live
  session honours our generated files.
* Therefore the best result it can ever record is ``PARTIAL`` (config surface only, ``live_session:
  NOT_EXECUTED``). ``PASS`` is deliberately unreachable here: a live session needs operator opt-in and
  consumes paid usage, so it is never run by this module and never self-authored.

Evidence is written only for checks that actually ran; a failed check is recorded as ``FAIL``.
"""
from __future__ import annotations

import datetime as _dt
import mmap
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from .registry import load_yaml, platform_root

EVIDENCE_DIR = Path("tests") / "native"
PARTIAL = "PARTIAL"
FAIL = "FAIL"
_VERSION = re.compile(r"\d+\.\d+(\.\d+)?")
_ENV_KEYS = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")
SHIM_SUFFIXES = (".bat", ".cmd")


def load_config(root: Path | None = None) -> dict:
    return load_yaml((Path(root) if root else platform_root()) / "config" / "native-verification.yaml")


def _neutral_env(neutral: str) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEYS if k in os.environ}
    for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "CODEX_HOME"):
        env[k] = neutral
    env["NO_COLOR"] = "1"
    env["CI"] = "1"
    return env


def pinned_which(name: str) -> str | None:
    """Hardened PATH resolution (``execution.gitsafe.pinned_exe``): only ABSOLUTE PATH entries, never the current directory or a
    relative/empty entry, PATHEXT-aware. ``shutil.which`` would also look in the cwd on Windows, so a planted ``claude.exe``
    in the working directory could be executed by a version probe."""
    from .execution.gitsafe import pinned_exe
    return pinned_exe(name)


def trusted_found(found: str | None) -> str | None:
    """Defence in depth for an injected ``which``: its answer must be an absolute path outside the current directory."""
    if not found or not os.path.isabs(found):
        return None
    cwd = os.path.normcase(os.path.realpath(os.getcwd()))
    parent = os.path.normcase(os.path.realpath(os.path.dirname(found)))
    return None if parent == cwd else found


def resolve_executable(spec: Mapping[str, Any], which: Callable[[str], str | None] | None = None) -> dict:
    """Find the real executable for a harness. A ``.cmd``/``.bat`` shim is never executed; if the spec lists
    ``shim_targets`` the real binary next to the shim is used. Returns {status, path?, via, shim_dir?}."""
    name = spec.get("binary")
    if name and (os.sep in str(name) or "/" in str(name) or str(name) in (".", "..")):
        return {"status": "NOT_FOUND", "via": None}  # a harness binary is a bare name, never a path
    found = trusted_found((which or pinned_which)(name)) if name else None
    if not found:
        return {"status": "NOT_FOUND", "via": None}
    real = os.path.realpath(found)
    if not real.lower().endswith(SHIM_SUFFIXES):
        return {"status": "FOUND", "path": real, "via": "path", "dir": os.path.dirname(real)}
    shim_dir = os.path.dirname(real)
    for rel in spec.get("shim_targets") or []:
        cand = os.path.realpath(os.path.join(shim_dir, *str(rel).split("/")))
        if os.path.isfile(cand) and not cand.lower().endswith(SHIM_SUFFIXES):
            return {"status": "FOUND", "path": cand, "via": "shim-target", "dir": shim_dir}
    return {"status": "SHIM_ONLY", "via": "shim", "dir": shim_dir,
            "reason": "only a .cmd/.bat shim was found; shims are never executed"}


def run_probe(exe: str, argv: list[str], neutral: str, timeout: float, max_bytes: int) -> dict:
    """One bounded, shell-free call. Never raises."""
    t0 = time.monotonic()
    try:
        cp = subprocess.run([exe] + list(argv), cwd=neutral, env=_neutral_env(neutral), capture_output=True,
                            timeout=timeout, stdin=subprocess.DEVNULL, shell=False)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "timed_out": True, "output": "", "seconds": round(time.monotonic() - t0, 2)}
    except OSError as exc:
        return {"exit_code": None, "error": type(exc).__name__, "output": "", "seconds": round(time.monotonic() - t0, 2)}
    out = (cp.stdout + b"\n" + cp.stderr)[:max_bytes].decode("utf-8", "replace")
    return {"exit_code": cp.returncode, "output": out, "seconds": round(time.monotonic() - t0, 2)}


def binary_contains(path: str, tokens, max_scan_bytes: int = 1 << 30) -> dict[str, bool]:
    """Static byte scan (utf-8 or utf-16-le) of an installed binary. Read-only."""
    result = {str(t): False for t in tokens}
    try:
        size = os.path.getsize(path)
        if size == 0 or size > max_scan_bytes:
            return result
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            for t in result:
                raw = t.encode("utf-8")
                result[t] = mm.find(raw) >= 0 or mm.find(t.encode("utf-16-le")) >= 0
    except (OSError, ValueError):
        pass
    return result


def _check(cid: str, description: str, ok: bool, detail: str) -> dict:
    return {"id": cid, "description": description, "result": "PASS" if ok else FAIL, "detail": detail}


def adapter_events(root: Path, harness: str) -> list[str]:
    reg = (load_yaml(root / "adapters" / "registry.yaml").get("adapters") or {}).get(harness) or {}
    return sorted((reg.get("event_mappings") or {}).keys())


def _hook_install_schema_check(binary_path: str, max_scan: int) -> dict:
    """The keys/event names the owned hook installer WRITES must be known to the installed binary."""
    try:
        from .engineering import hook_install
        group = hook_install._make_group("PreToolUse", "echo", 5)
        used = sorted(set(group.keys()) | set(group["hooks"][0].keys()) | {"PreToolUse"})
    except Exception as exc:  # absence of the installer is never a pass
        return _check("generated_hook_schema_keys_known", "owned hook installer schema keys", False,
                      f"could not generate hook schema: {type(exc).__name__}")
    scan = binary_contains(binary_path, used, max_scan)
    missing = sorted(k for k, v in scan.items() if not v)
    return _check("generated_hook_schema_keys_known",
                  "keys/event names written by the owned hook installer exist in the installed binary",
                  not missing, "keys checked: " + ", ".join(used) + (f"; missing: {missing}" if missing else ""))


def verify_harness(harness: str, *, root: Path | None = None, config: Mapping[str, Any] | None = None,
                   which: Callable[[str], str | None] | None = None) -> dict:
    """Run every configured safe check for one harness; return a result dict (nothing is written)."""
    root = Path(root) if root else platform_root()
    cfg = dict(config) if config is not None else load_config(root)
    limits = cfg.get("limits") or {}
    timeout = float(limits.get("timeout_seconds", 60))
    max_bytes = int(limits.get("max_output_bytes", 262144))
    max_scan = int(limits.get("max_scan_bytes", 1 << 30))
    spec = (cfg.get("harnesses") or {}).get(harness)
    if spec is None:
        raise KeyError(f"harness {harness!r} is not configured in config/native-verification.yaml")
    res: dict[str, Any] = {
        "harness": harness, "date": _dt.date.today().isoformat(),
        "host": {"os": platform.system(), "os_release": platform.release(), "machine": platform.machine(),
                 "python": platform.python_version()},
        "live_session": "NOT_EXECUTED", "checks": [], "installed": False, "tested_version": None,
    }
    exe = resolve_executable(spec, which)
    res["resolution"] = {k: exe.get(k) for k in ("status", "via", "reason")}
    if exe["status"] == "NOT_FOUND":
        res["status"] = "NOT_INSTALLED"
        res["reason"] = f"{spec.get('binary')!r} was not found on PATH"
        return res
    res["installed"] = True
    neutral = tempfile.mkdtemp(prefix="shabi-native-probe-")
    checks = res["checks"]
    try:
        if exe["status"] == "SHIM_ONLY":
            pj = spec.get("package_json")
            version = None
            if pj:
                try:
                    data = yaml.safe_load(Path(os.path.realpath(os.path.join(exe["dir"], *pj.split("/")))).read_text(encoding="utf-8"))
                    version = str((data or {}).get("version") or "") or None
                except (OSError, yaml.YAMLError, UnicodeDecodeError):
                    version = None
            res["tested_version"] = version
            res["status"] = "INSTALLED_NOT_PROBED"
            res["reason"] = ("installed, but only a command shim is available and shims are never executed; "
                             "version read from the application's package metadata" if version else exe.get("reason"))
            return res
        path = exe["path"]
        v = run_probe(path, ["--version"], neutral, timeout, max_bytes)
        first = next((ln.strip() for ln in v["output"].splitlines() if ln.strip()), "")
        ok = v.get("exit_code") == 0 and bool(_VERSION.search(first))
        checks.append(_check("version_probe", "`--version` exits 0 and prints a version", ok, first[:80] if ok else "no version"))
        if ok:
            m = re.search(r"\d+\.\d+\.\d+", first) or _VERSION.search(first)
            res["tested_version"] = m.group(0)
        if not ok:
            res["status"] = "PROBE_FAILED"
            return res
        h = run_probe(path, ["--help"], neutral, timeout, max_bytes)
        help_text = h["output"]
        flags = list(spec.get("help_flags") or [])
        if flags:
            missing = [f for f in flags if f not in help_text]
            checks.append(_check("help_flags_present", "`--help` lists the flags our adapters/commands rely on",
                                 h.get("exit_code") == 0 and not missing, f"checked {len(flags)}; missing: {missing}" if missing else f"all {len(flags)} present"))
        subs = list(spec.get("help_subcommands") or [])
        if subs:
            missing = [s for s in subs if not re.search(rf"(?m)^\s+{re.escape(s)}\b", help_text)]
            checks.append(_check("help_subcommands_present", "`--help` lists the subcommands relied upon",
                                 h.get("exit_code") == 0 and not missing, f"checked {len(subs)}; missing: {missing}" if missing else f"all {len(subs)} present"))
        listing = spec.get("feature_listing")
        if listing:
            fl = run_probe(path, list(listing["argv"]), neutral, timeout, max_bytes)
            want = list(listing.get("expect_enabled") or [])
            enabled = {}
            for line in fl["output"].splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    enabled[parts[0]] = parts[-1].lower() == "true"
            missing = [w for w in want if not enabled.get(w)]
            checks.append(_check("feature_listing", "local feature listing reports required features enabled (no model call)",
                                 fl.get("exit_code") == 0 and not missing, f"required: {want}; not enabled/unknown: {missing}" if missing else f"required enabled: {want}"))
        tokens = spec.get("binary_tokens") or {}
        events = adapter_events(root, harness)
        if events:
            scan = binary_contains(path, events, max_scan)
            missing = [e for e, f in scan.items() if not f]
            checks.append(_check("adapter_hook_events_known",
                                 "every hook event our adapter maps exists in the installed binary (names only; not a live hook run)",
                                 not missing, f"{len(events)} events checked; missing: {missing}" if missing else f"{len(events)} events present"))
        if tokens.get("hook_settings_keys"):
            scan = binary_contains(path, tokens["hook_settings_keys"], max_scan)
            missing = [e for e, f in scan.items() if not f]
            checks.append(_check("hook_payload_keys_known", "hook settings/payload key names exist in the installed binary",
                                 not missing, f"missing: {missing}" if missing else f"{len(scan)} keys present"))
        if tokens.get("artifact_paths"):
            scan = binary_contains(path, tokens["artifact_paths"], max_scan)
            missing = [e for e, f in scan.items() if not f]
            checks.append(_check("artifact_paths_known", "skill/instruction/settings paths our adapter targets exist in the installed binary",
                                 not missing, f"missing: {missing}" if missing else f"{len(scan)} paths present"))
        if harness == "claude":
            checks.append(_hook_install_schema_check(path, max_scan))
        res["status"] = "CONFIG_SURFACE_VERIFIED" if checks and all(c["result"] == "PASS" for c in checks) else "CONFIG_SURFACE_FAILED"
        return res
    finally:
        shutil.rmtree(neutral, ignore_errors=True)


def evidence_from_result(res: Mapping[str, Any]) -> dict | None:
    """Evidence document for a harness result, or None when nothing ran (never fabricated). The result is at most
    PARTIAL; a failed check yields FAIL; PASS (live session) cannot be produced here."""
    checks = list(res.get("checks") or [])
    if not res.get("installed") or not checks or not res.get("tested_version"):
        return None
    result = PARTIAL if all(c["result"] == "PASS" for c in checks) else FAIL
    return {
        "harness": res["harness"], "tested_version": res["tested_version"], "date": res["date"],
        "result": result, "scope": "config_surface_only",
        "live_session": "NOT_EXECUTED",
        "live_session_reason": "requires operator opt-in and consumes paid model usage; not executed by native_verify",
        "host": res["host"], "checks": checks,
        "notes": ["Probes are --version/--help/listing and static byte scans of the installed binary; "
                  "no session, no model call, no user configuration read."],
    }


def write_evidence(evidence: Mapping[str, Any], root: Path | None = None) -> Path:
    root = Path(root) if root else platform_root()
    if evidence.get("result") not in (PARTIAL, FAIL):
        raise ValueError("native_verify never writes a PASS: a live native session is required for that")
    target = root / EVIDENCE_DIR / str(evidence["harness"]) / "evidence.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(dict(evidence), sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, target)
    return target


def host_probe(root: Path | None = None, which: Callable[[str], str | None] | None = None) -> dict:
    """Which harnesses are installed on this host (no execution except for harnesses with a real binary)."""
    root = Path(root) if root else platform_root()
    cfg = load_config(root)
    adapters = load_yaml(root / "adapters" / "registry.yaml").get("adapters") or {}
    rows: dict[str, Any] = {}
    for hid, spec in (cfg.get("harnesses") or {}).items():
        r = verify_harness(hid, root=root, config=cfg, which=which)
        if hid in adapters or spec.get("adapter_expected") is not False:
            connected = "ADAPTER_DEFINED"
        else:
            connected = "NOT_CONNECTED"
        rows[hid] = {"installed": r["installed"], "status": r["status"], "version": r.get("tested_version"),
                     "reason": r.get("reason"), "adapter": connected,
                     "checks_passed": sum(1 for c in r["checks"] if c["result"] == "PASS"),
                     "checks_total": len(r["checks"])}
    return {"date": _dt.date.today().isoformat(),
            "host": {"os": platform.system(), "os_release": platform.release(), "machine": platform.machine()},
            "harnesses": rows}


def write_host_probe(probe: Mapping[str, Any], root: Path | None = None) -> Path:
    root = Path(root) if root else platform_root()
    target = root / EVIDENCE_DIR / "host-probe.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = {"note": "Installed-harness facts for one host on one date. Informational; not native verification.", **dict(probe)}
    tmp = target.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, target)
    return target
