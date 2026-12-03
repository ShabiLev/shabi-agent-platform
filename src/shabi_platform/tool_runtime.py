"""Verified Tool Runtime.

Turns a declarative tool contract (``tools/<id>.yaml``) into an actual
readiness state. A tool is never reported READY merely because its
executable exists on PATH -- health, version, configuration, authentication
and risk-gated permissions are checked explicitly and independently, and the
worst relevant finding determines the reported state.

Nothing here knows about any specific tool id; every check reads from the
tool definition dict that the registry loader hands it.
"""
from __future__ import annotations
import os
import re
import shutil
import subprocess

CHECK_PASS = "PASS"
CHECK_FAIL = "FAIL"
CHECK_NA = "N/A"

STATES = [
    "UNKNOWN", "DECLARED", "NOT_INSTALLED", "INSTALLED", "MISCONFIGURED",
    "UNAUTHORIZED", "READY", "DEGRADED", "BLOCKED", "FAILED",
]


STATES.append("NOT_VERIFIED")

GATE_BLOCKED = "BLOCKED"
GATE_NOT_VERIFIED = "NOT_VERIFIED"


def execution_gate_detail(tool_def: dict, enabled_tool_ids: set[str] | None = None,
                          purpose: str = "run") -> tuple[str, str] | None:
    """THE execution gate for every subprocess the runtime may start (detect/
    version/health/smoke/verify probes). Returns ``(state, reason)`` when the
    tool's commands must NOT be executed, else None.

    Rules (fail closed, evaluated in order):
      1. Malformed definitions (not a mapping / non-mapping governance) are
         BLOCKED. Legacy definitions with no ``governance`` key at all are not
         gated here (registry validation requires the block for every
         registered tool).
      2. trust tier BLOCKED, or an unrecognised tier -> BLOCKED.
      3. verification_status STALE (fingerprint drift) -> BLOCKED.
      4. NON-CORE (governed) tools additionally require BOTH
           a. the project explicitly enabled the tool (``enabled_tool_ids``;
              None means "project unknown" and counts as not enabled), and
           b. verification_status VERIFIED -- except ``purpose="verify"``,
              the explicit operator action that PRODUCES verification
              evidence, which may probe an enabled, not-yet-verified tool.
         Otherwise the tool is NOT_VERIFIED / BLOCKED and no subprocess runs.
      5. CORE tools keep the historical behaviour (grandfathered primitives).
    """
    from .governance import verification_status, load_governance_config, tier_rank
    if not isinstance(tool_def, dict):
        return GATE_BLOCKED, "malformed tool definition: commands are not executed"
    violations = declared_probe_violations(tool_def)
    if violations:  # read-only probe policy applies to EVERY tool, governed or not
        return GATE_BLOCKED, "probe-policy: " + "; ".join(violations) + " (commands are not executed)"
    if "governance" not in tool_def:
        return None
    gov = tool_def.get("governance")
    if not isinstance(gov, dict):
        return GATE_BLOCKED, "malformed governance block: commands are not executed"
    tier = gov.get("trust_tier")
    if tier == "BLOCKED":
        return GATE_BLOCKED, "trust tier BLOCKED: commands are not executed"
    status = verification_status(tool_def)
    if status == "STALE":
        return GATE_BLOCKED, "definition drifted since verification (STALE): commands are not executed"
    if tier == "CORE":
        return None
    if tier_rank(tier, load_governance_config()) == 0:
        return GATE_BLOCKED, "unknown trust tier: commands are not executed"
    tool_id = tool_def.get("id")
    if not isinstance(enabled_tool_ids, (set, frozenset)) or tool_id not in enabled_tool_ids:
        return GATE_BLOCKED, "governed tool is not enabled by the project: commands are not executed"
    if purpose != "verify" and status != "VERIFIED":
        return GATE_NOT_VERIFIED, f"governed tool is {status}: commands are not executed until verified"
    return None


def execution_gate(tool_def: dict, enabled_tool_ids: set[str] | None = None, purpose: str = "run") -> str | None:
    """Reason string form of ``execution_gate_detail`` (None == may execute)."""
    detail = execution_gate_detail(tool_def, enabled_tool_ids, purpose)
    return detail[1] if detail else None


def _find_command(tool_def: dict) -> str | None:
    for command in (tool_def.get("detect") or {}).get("commands") or []:
        if shutil.which(command):
            return command
    return None


_PROBE_MAX_BYTES = 256 * 1024


def _pinned_probe_exe(name: str) -> str | None:
    """Pinned absolute path for a probe command. On Windows npm-style installs ship an extensionless POSIX shim
    (``newman``) beside ``newman.cmd``; ``pinned_exe`` tries the bare name first and would return the shim, which
    CreateProcess cannot start (WinError 193). Prefer a PATHEXT-suffixed match there."""
    from .execution.gitsafe import pinned_exe
    if os.name != "nt":
        return pinned_exe(name)
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e]
    if os.path.splitext(name)[1].upper() in {e.upper() for e in exts}:
        return pinned_exe(name)
    for ext in exts:
        found = pinned_exe(name + ext)
        if found:
            return found
    return None


_SCRIPT_EXT = (".cmd", ".bat", ".ps1", ".sh", ".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".vbs", ".wsf", ".jar", ".exe", ".com")


DEFAULT_DECLARED_KEYS = ("version", "health", "smoke", "detect")
DEFAULT_DECLARED_TOKENS = ("--version", "-V", "-v", "version", "--help", "-h", "help", "-?", "/?", "doctor", "status", "--check",
                           "ping", "list", "ls", "info")


def _declared_keys(policy: dict) -> set[str]:
    return {str(k) for k in (policy.get("declared_probe_keys") or DEFAULT_DECLARED_KEYS)}


def _declared_tokens(policy: dict) -> set[str]:
    return {str(t).casefold() for t in (policy.get("declared_allowed_tokens") or DEFAULT_DECLARED_TOKENS)}


def _declared_shape_violation(args: list, policy: dict) -> str | None:
    """Check for an exact per-tool declared probe shape (``probe.version|health|smoke|detect`` in the tool YAML): every token must be in
    the POSITIVE allowlist ``probe_policy.declared_allowed_tokens`` (round 9: a denylist cannot make arbitrary argv read-only --
    ``clean``/``reset``/``gc``/``deploy``/``--force``/``--yes``/``-m http.server``/``-``/``--exec-path``/``--server`` were accepted);
    the older shape checks remain as defence in depth."""
    if isinstance(args, list) and all(isinstance(a, str) and a for a in args):
        allowed = _declared_tokens(policy)
        for arg in args:
            if arg.casefold() not in allowed:
                return f"declared probe argument {arg!r} is not in the read-only token allowlist"
    verbs = {str(v).casefold() for v in policy.get("deny_verbs") or []} | {"config", "install", "download", "run"}
    flags = {str(f).casefold() for f in policy.get("deny_flags") or []}
    inline = {str(f).casefold() for f in policy.get("deny_inline_code_flags") or []}
    metas = [str(m) for m in policy.get("deny_metachars") or []] + ["%", "$", "~", "*", "\x00"]
    if not isinstance(args, list) or not all(isinstance(a, str) and a for a in args):
        return "declared probe shape is not a list of non-empty strings"
    for arg in args:
        low = arg.casefold()
        if arg == "/?":  # the Windows help switch: on the positive allowlist, and not a path
            continue
        if any(m in arg for m in metas):
            return f"declared probe argument {arg!r} contains a shell metacharacter/expansion"
        if "=" in arg:
            return f"declared probe argument {arg!r} carries an inline value (=)"
        if "/" in arg or "\\" in arg or (len(arg) > 1 and arg[1] == ":") or arg.startswith("."):
            return f"declared probe argument {arg!r} is path-like"
        if low.endswith(_SCRIPT_EXT):
            return f"declared probe argument {arg!r} names a script/executable file"
        if re.fullmatch(r"-[A-Za-z][^\s]+", arg) and not arg.startswith("--"):
            return f"declared probe argument {arg!r} is a glued short flag with a value (or a single-dash long flag)"
        if low in flags or low in inline or low.lstrip("-/") in verbs:
            return f"declared probe argument {arg!r} is an output/inline-code flag or a mutating verb"
    return None


def probe_policy_violation(argv, declared: dict | None = None) -> str | None:
    """Read-only probe policy = ALLOWLIST of exact argv shapes (data: ``probe_policy`` in config/governance.yaml), applied to
    every tier incl. CORE. A denylist cannot make an arbitrary command read-only, so ``argv[1:]`` must be EXACTLY one of
    ``probe_policy.allowed_args`` (``--version``, ``-V``, ``-v``, ``version``, ``--help``, ``-h``, ``help``) or an exact
    per-tool declared shape (``probe: {version: [...], health: [...], smoke: [...]}`` in the tool YAML) that itself passes the
    stricter ``_declared_shape_violation`` check. Anything else is refused (BLOCKED / NOT_VERIFIED) without running.
    Returns the reason, else None. Fail closed: malformed argv/policy is refused."""
    from .governance import load_governance_config
    if not _argv_ok(argv):
        return "probe argv is not a non-empty list of strings"
    policy = load_governance_config().get("probe_policy")
    if not isinstance(policy, dict):
        return "probe policy missing from config/governance.yaml (fail closed)"
    exe = os.path.splitext(os.path.basename(argv[0].replace("\\", "/")))[0].casefold()
    if exe in {str(x).casefold() for x in policy.get("deny_executables") or []}:
        return f"probe executable {exe!r} is a shell/launcher, not a read-only probe"
    if os.path.splitext(argv[0])[1].casefold() in (".cmd", ".bat", ".ps1", ".sh", ".py", ".js", ".vbs"):
        return f"probe executable {argv[0]!r} is a script file"
    rest = list(argv[1:])
    allowed = [[str(x)] for x in policy.get("allowed_args") or []]
    if rest in allowed:
        return None
    if isinstance(declared, dict):
        keys = _declared_keys(policy)
        for key, shape in declared.items():
            if key in keys and isinstance(shape, list) and rest == shape:
                return _declared_shape_violation(shape, policy)
    return (f"probe argv {rest!r} is not an allowlisted read-only shape (allowed: {[a[0] for a in allowed]} or an exact "
            "per-tool 'probe:' shape in the tool definition)")


_HOME_VARS = {"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"}


def _probe_env(home: str | None = None) -> dict:
    """Minimal, read-only environment for probes: an allowlist of the ambient environment plus fixed safe extras. The user's
    HOME/USERPROFILE/APPDATA are NEVER inherited: when ``home`` (an empty temp dir) is given they point at it, so a probe
    cannot read or write the real user configuration."""
    from .governance import load_governance_config
    policy = load_governance_config().get("probe_policy") or {}
    allow = {str(k).upper() for k in policy.get("env_allowlist") or []} - _HOME_VARS
    env = {k: v for k, v in os.environ.items() if k.upper() in allow}
    env.update({str(k): str(v) for k, v in (policy.get("env_extra") or {}).items()})
    if home:
        env.update({"HOME": home, "USERPROFILE": home, "APPDATA": home, "LOCALAPPDATA": home, "XDG_CONFIG_HOME": home,
                    "XDG_DATA_HOME": home, "XDG_CACHE_HOME": home})
    return env


def declared_probe_violations(tool_def: dict) -> list[str]:
    """Policy problems in the argvs a tool declares (version/health/smoke), for ANY tier. [] == all read-only."""
    problems: list[str] = []
    from .governance import load_governance_config
    pol = load_governance_config().get("probe_policy") or {}
    probe = tool_def.get("probe") if isinstance(tool_def, dict) else None
    if probe is not None and not isinstance(probe, dict):
        problems.append("probe: must be a mapping of version|health|smoke|detect to argument lists")
    elif isinstance(probe, dict):
        for pkey, shape in probe.items():
            if pkey not in _declared_keys(pol):
                problems.append(f"probe.{pkey}: key not allowed (allowed: {sorted(_declared_keys(pol))})")
                continue
            why = _declared_shape_violation(shape, pol)
            if why:
                problems.append(f"probe.{pkey}: {why}")
    for key in ("version", "health", "smoke"):
        block = tool_def.get(key) if isinstance(tool_def, dict) else None
        argv = block.get("command") if isinstance(block, dict) else None
        if argv is not None:
            why = probe_policy_violation(argv, tool_def.get("probe"))
            if why:
                problems.append(f"{key}.command: {why}")
    return problems


def _run(argv: list[str], timeout: int = 15, declared: dict | None = None) -> tuple[bool, str]:
    """Run a probe (argv list, shell=False). Hardened (W0 re-review):
    * argv[0] is replaced by its pinned ABSOLUTE path (``gitsafe.pinned_exe``), so Windows
      cwd-first executable search cannot be hijacked by a planted binary;
    * cwd is a neutral temp directory, never the project tree;
    * the whole process TREE is killed on timeout and output is capped BEFORE decoding.
    NOTE (documented grandfathering): CORE tools' declared commands still run without a
    verification gate; governed tools are gated by ``execution_gate`` before reaching here."""
    import tempfile
    from .execution.procs import run_bounded
    if not (isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)):
        return False, "invalid argv"
    refused = probe_policy_violation(argv, declared)
    if refused:
        return False, f"probe refused by read-only policy: {refused}"
    return _run_hardened(argv, timeout)


def _run_hardened(argv: list[str], timeout: int = 15) -> tuple[bool, str]:
    """Execution half of ``_run`` (pinned exe, neutral cwd, empty temp home, bounded tree-kill, post-run write check).
    NOT policy checked: callers must have applied ``probe_policy_violation`` (``_run`` does)."""
    import tempfile
    from .execution.procs import run_bounded
    if os.sep in argv[0] or (os.altsep and os.altsep in argv[0]):
        exe = os.path.abspath(argv[0]) if os.path.isfile(argv[0]) else None
    else:  # pinned lookup: absolute PATH entries only, never the current directory (Windows cwd-first search)
        exe = _pinned_probe_exe(argv[0])
    if not exe:
        return False, f"executable not found: {argv[0]}"
    with tempfile.TemporaryDirectory(prefix="shabi-probe-") as neutral, \
            tempfile.TemporaryDirectory(prefix="shabi-probe-home-") as home:
        res = run_bounded([os.path.abspath(exe)] + list(argv[1:]), cwd=neutral, env=_probe_env(home),
                          timeout=timeout, max_output_bytes=_PROBE_MAX_BYTES)
        wrote = sorted(os.listdir(neutral)) + [f"HOME/{n}" for n in sorted(os.listdir(home))]
    if wrote:
        return False, f"probe wrote to its working directory ({', '.join(wrote[:3])}): not read-only"
    if res.error:
        return False, res.error
    if res.timed_out:
        return False, f"timed out after {timeout}s (process tree killed)"
    out = (res.stdout.decode("utf-8", "replace").strip() or res.stderr.decode("utf-8", "replace").strip())
    return (res.exit_code == 0 and not res.output_limit_exceeded), out


def _check_version(tool_def: dict, found_command: str) -> str:
    version = tool_def.get("version") or {}
    minimum = version.get("minimum")
    if not minimum:
        return CHECK_NA
    argv = version.get("command") or [found_command, "--version"]
    ok, output = _run(argv, declared=tool_def.get("probe"))
    if not ok:
        return CHECK_FAIL
    pattern = version.get("regex") or r"(\d+\.\d+\.\d+)"
    match = re.search(pattern, output)
    if not match:
        return CHECK_FAIL
    installed = tuple(int(part) for part in match.group(1).split("."))
    if installed < tuple(int(part) for part in str(minimum).split(".")):
        return CHECK_FAIL
    maximum = version.get("maximum")
    if maximum and installed > tuple(int(part) for part in str(maximum).split(".")):
        return CHECK_FAIL
    return CHECK_PASS


def _check_env(tool_def: dict, field: str) -> str:
    required = (tool_def.get(field) or {}).get("required_env") or []
    if not required:
        return CHECK_NA
    return CHECK_PASS if all(os.environ.get(name) for name in required) else CHECK_FAIL


def _check_permissions(tool_def: dict, enabled_tool_ids: set[str]) -> str:
    if (tool_def.get("risk") or {}).get("level") != "high":
        return CHECK_PASS
    if tool_def.get("project_controls_enablement") and tool_def.get("id") in enabled_tool_ids:
        return CHECK_PASS
    return CHECK_FAIL


def _check_health(tool_def: dict, found_command: str | None) -> tuple[str, str]:
    if not found_command:
        return CHECK_NA, ""
    argv = (tool_def.get("health") or {}).get("command")
    if not argv:
        # Installed but no explicit health probe is declared for this tool: we
        # can confirm presence, not actual health, so this can never reach
        # READY on health alone -- see _compute_state.
        return CHECK_NA, ""
    ok, output = _run(argv, declared=tool_def.get("probe"))
    return (CHECK_PASS if ok else CHECK_FAIL), output


def _run_smoke(tool_def: dict, found_command: str | None, health_status: str, health_output: str) -> tuple[str, str]:
    if not found_command:
        return CHECK_NA, ""
    smoke_argv = (tool_def.get("smoke") or {}).get("command")
    if smoke_argv:
        ok, output = _run(smoke_argv, declared=tool_def.get("probe"))
        return (CHECK_PASS if ok else CHECK_FAIL), output
    # No distinct smoke command declared: reuse the already-computed health
    # result instead of re-running the same probe a second time.
    return health_status, health_output


def _compute_state(checks: dict) -> str:
    if checks["installed"] == CHECK_FAIL:
        return "NOT_INSTALLED"
    if checks["permissions"] == CHECK_FAIL:
        return "BLOCKED"
    if checks["authentication"] == CHECK_FAIL:
        return "UNAUTHORIZED"
    if checks["configuration"] == CHECK_FAIL or checks["version"] == CHECK_FAIL:
        return "MISCONFIGURED"
    if checks["health"] == CHECK_FAIL or checks["smoke"] == CHECK_FAIL:
        return "FAILED"
    if checks["health"] == CHECK_NA:
        return "DEGRADED"
    return "READY"


def inspect_tool(tool_def: dict, enabled_tool_ids: set[str] | None = None) -> dict:
    """Return the full verified-tool-runtime report for one tool definition."""
    enabled_tool_ids = enabled_tool_ids or set()
    gated = execution_gate_detail(tool_def, enabled_tool_ids)
    if gated:
        gate_state, gate = gated
        na = {k: CHECK_NA for k in ("version", "configuration", "authentication", "health", "smoke", "evidence_support")}
        return {"id": tool_def.get("id"), "command": None, "state": gate_state, "blocked_reason": gate,
                "checks": {"declared": CHECK_PASS, "installed": CHECK_NA,
                           "permissions": CHECK_FAIL if gate_state == GATE_BLOCKED else CHECK_NA, **na}}
    found_command = _find_command(tool_def)
    health_status, health_output = _check_health(tool_def, found_command)
    smoke_status, _ = _run_smoke(tool_def, found_command, health_status, health_output)
    checks = {
        "declared": CHECK_PASS,
        "installed": CHECK_PASS if found_command else CHECK_FAIL,
        "version": _check_version(tool_def, found_command) if found_command else CHECK_NA,
        "configuration": _check_env(tool_def, "configuration"),
        "authentication": _check_env(tool_def, "authentication"),
        "permissions": _check_permissions(tool_def, enabled_tool_ids),
        "health": health_status,
        "smoke": smoke_status,
        "evidence_support": CHECK_PASS if tool_def.get("evidence") else CHECK_NA,
    }
    return {
        "id": tool_def.get("id"),
        "command": found_command,
        "checks": checks,
        "state": _compute_state(checks),
    }


def smoke_test(tool_def: dict, enabled_tool_ids: set[str] | None = None) -> dict:
    """Run the tool's smoke command (falling back to its health command).
    Governed (non-CORE) tools run only when project-enabled AND VERIFIED; the
    result then carries ``state`` NOT_VERIFIED / BLOCKED and no subprocess runs."""
    gated = execution_gate_detail(tool_def, enabled_tool_ids)
    if gated:
        return {"id": tool_def.get("id"), "command": None, "smoke": CHECK_NA, "output": gated[1], "state": gated[0]}
    found_command = _find_command(tool_def)
    health_status, health_output = _check_health(tool_def, found_command)
    status, output = _run_smoke(tool_def, found_command, health_status, health_output)
    return {"id": tool_def.get("id"), "command": found_command, "smoke": status, "output": output}


def evidence_report(tool_def: dict) -> dict:
    evidence = tool_def.get("evidence") or []
    return {"id": tool_def.get("id"), "evidence": evidence, "supported": bool(evidence)}


def is_relevant(tool_def: dict, enabled_tool_ids: set[str], enabled_capability_tags: set[str]) -> bool:
    """A tool with no ``relevance`` block is always relevant (a platform-wide
    utility); a tool that declares ``relevance`` is only relevant when the
    project enables the matching tool id or capability tag. Purely
    config-driven: adding a new tool never touches this function."""
    relevance = tool_def.get("relevance")
    if not relevance:
        return True
    if set(relevance.get("tool_ids") or []) & enabled_tool_ids:
        return True
    if set(relevance.get("capability_tags") or []) & enabled_capability_tags:
        return True
    return False


def status_report(tools: dict[str, dict], enabled_tool_ids: set[str], enabled_capability_tags: set[str]) -> list[dict]:
    """Registry-driven replacement for a hardcoded doctor checklist: one row
    per registered tool, each independently inspected."""
    rows = []
    for tool_id, tool_def in sorted(tools.items()):
        relevant = is_relevant(tool_def, enabled_tool_ids, enabled_capability_tags)
        platform_required = bool(tool_def.get("platform_required"))
        report = inspect_tool(tool_def, enabled_tool_ids)
        state = report["state"]
        if state in ("READY", "DEGRADED"):
            status = "PASS"
        elif state == "NOT_INSTALLED":
            status = "FAIL" if platform_required else ("WARN" if relevant else "NOT REQUIRED")
        elif state == "NOT_VERIFIED":  # governed tool never executed: not a failure, never a PASS
            status = "WARN" if (platform_required or relevant) else "NOT REQUIRED"
        else:  # BLOCKED, UNAUTHORIZED, MISCONFIGURED, FAILED
            status = "FAIL" if (platform_required or relevant) else "NOT REQUIRED"
        rows.append({
            "id": tool_id,
            "status": status,
            "state": state,
            "command": report["command"] or "-",
            "platform_required": platform_required,
            "relevant": relevant,
        })
    return rows


# ------------------------------------------------- installed-version policy --

VERSION_UNDETERMINED = "UNDETERMINED"
_GENERIC_VERSION = r"(\d+(?:\.\d+)+(?:[.\-+][0-9A-Za-z.]+)?)"
_MAX_OUTPUT = 4096


def _argv_ok(argv) -> bool:
    return isinstance(argv, list) and bool(argv) and all(isinstance(a, str) and a and "\x00" not in a for a in argv)


def resolve_installed_version(tool_def: dict, enabled_tool_ids: set[str] | None = None) -> dict:
    """Obtain the REAL installed version via the tool's declared ``version.command``
    (list argv, never a shell) through the SAME execution gate as every other
    probe. Returns ``{"version": str|None, "status": ..., "reason": ...}`` where
    status is DETERMINED or UNDETERMINED (reason says why: gated, no declared
    command, binary missing, command failed, unparseable output). Never raises
    and never executes a gated tool."""
    gated = execution_gate_detail(tool_def, enabled_tool_ids)
    if gated:
        return {"version": None, "status": VERSION_UNDETERMINED, "reason": f"execution gate: {gated[1]}"}
    version = tool_def.get("version") if isinstance(tool_def.get("version"), dict) else {}
    argv = version.get("command")
    if not _argv_ok(argv):
        return {"version": None, "status": VERSION_UNDETERMINED, "reason": "no declared version.command"}
    if shutil.which(argv[0]) is None:
        return {"version": None, "status": VERSION_UNDETERMINED, "reason": "version command binary not found"}
    ok, output = _run(argv, declared=tool_def.get("probe"))
    if not ok:
        return {"version": None, "status": VERSION_UNDETERMINED, "reason": "version command failed"}
    pattern = version.get("regex") if isinstance(version.get("regex"), str) else _GENERIC_VERSION
    try:
        match = re.search(pattern, output[:_MAX_OUTPUT])
    except re.error:
        return {"version": None, "status": VERSION_UNDETERMINED, "reason": "invalid version regex"}
    if not match:
        return {"version": None, "status": VERSION_UNDETERMINED, "reason": "version output not parseable"}
    found = match.group(1) if match.groups() else match.group(0)
    return {"version": found, "status": "DETERMINED", "reason": "version.command"}


# ------------------------------------------------- CORE verification probes --

PROBE_PASSED = "PROBE_PASSED"
PROBE_FAILED = "PROBE_FAILED"
UNVERIFIABLE = "UNVERIFIABLE"
GATED = "GATED"
STATE_FILE_NAME = "tool-verification.json"


def default_state_dir(project_root=None):
    """Project-scoped state directory OUTSIDE any repo tree: ``$SHABI_STATE_DIR`` or
    the per-user data dir, keyed by a hash of the project root."""
    from pathlib import Path
    import hashlib
    base = os.environ.get("SHABI_STATE_DIR")
    if not base:
        if os.name == "nt":
            base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "shabi", "state")
        else:
            base = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "shabi")
    key = hashlib.sha256(os.path.realpath(str(project_root or os.getcwd())).encode("utf-8")).hexdigest()[:16]
    return Path(base) / key


def _inside(child: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(child), os.path.normcase(parent)]) == os.path.normcase(parent)
    except ValueError:
        return False


def _checked_state_file(state_dir, project_root):
    from pathlib import Path
    from .registry import platform_root
    real = os.path.realpath(str(state_dir))
    for tree in (project_root, platform_root()):
        if tree is not None and _inside(real, os.path.realpath(str(tree))):
            raise ValueError(f"verification state must live outside the repository tree ({tree})")
    return Path(real) / STATE_FILE_NAME


def load_verification_records(state_dir) -> dict:
    import json
    from pathlib import Path
    try:
        data = json.loads((Path(os.path.realpath(str(state_dir))) / STATE_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data.get("tools", {}) if isinstance(data, dict) and isinstance(data.get("tools"), dict) else {}


def recorded_verification(tool_def: dict, state_dir) -> dict:
    """The stored probe result for a tool, bound to its CURRENT fingerprint: a
    record made against a different definition is reported ``STALE_RECORD``.
    Evidence only -- it never changes ``governance.verification_status``;
    promotion to VERIFIED is a reviewed YAML change that cites this record."""
    from .governance import tool_fingerprint
    rec = load_verification_records(state_dir).get(tool_def.get("id"))
    if not isinstance(rec, dict):
        return {"status": "NO_RECORD"}
    if rec.get("fingerprint") != tool_fingerprint(tool_def):
        return {**rec, "status": "STALE_RECORD"}
    return rec


def verify_tool(tool_def: dict, *, enabled_tool_ids: set[str] | None = None, project_root=None,
                state_dir=None, record: bool = True) -> dict:
    """Generic ``shabi tools verify <id>``: execute the probe contract declared in
    the tool's own data (``detect`` presence + optional ``version.command`` +
    required ``health.command``) strictly through ``execution_gate``
    (``purpose="verify"``), then record result + fingerprint + timestamp in the
    project-scoped state file (refused if it would sit inside the repo tree).

    A tool without a health command is UNVERIFIABLE (presence is not health).
    Nothing here edits tools/*.yaml or flips any ``verification_status``."""
    import hashlib
    from datetime import datetime, timezone
    from pathlib import Path
    from .governance import tool_fingerprint
    from .plan_lifecycle import atomic_write_json

    tool_id = tool_def.get("id") if isinstance(tool_def, dict) else None
    result = {"id": tool_id, "status": UNVERIFIABLE, "fingerprint": None, "probes": [],
              "timestamp": datetime.now(timezone.utc).isoformat()}
    if not isinstance(tool_def, dict):
        result["reason"] = "malformed tool definition"
        return result
    result["fingerprint"] = tool_fingerprint(tool_def)
    gated = execution_gate_detail(tool_def, enabled_tool_ids, purpose="verify")
    if gated:
        result.update(status=GATED, reason=gated[1])
        return result  # nothing executed, nothing recorded

    command = _find_command(tool_def)
    result["probes"].append({"name": "detect", "ok": bool(command), "detail": command or "not found on PATH"})
    health = (tool_def.get("health") or {}).get("command") if isinstance(tool_def.get("health"), dict) else None
    version = tool_def.get("version") if isinstance(tool_def.get("version"), dict) else {}
    if not command:
        result.update(status=PROBE_FAILED, reason="detect probe: tool not installed")
    elif not _argv_ok(health):
        result.update(status=UNVERIFIABLE, reason="no health.command declared: presence alone cannot verify health")
    else:
        ok_all = True
        if _argv_ok(version.get("command")):
            ok, out = _run(version["command"], declared=tool_def.get("probe"))
            result["probes"].append({"name": "version", "ok": ok, "detail": out[:200]})
            ok_all &= ok
        ok, out = _run(health, declared=tool_def.get("probe"))
        result["probes"].append({"name": "health", "ok": ok, "detail": out[:200],
                                 "output_sha256": hashlib.sha256(out.encode("utf-8", "replace")).hexdigest()})
        ok_all &= ok
        result["status"] = PROBE_PASSED if ok_all else PROBE_FAILED

    if record and tool_id:
        path = _checked_state_file(state_dir or default_state_dir(project_root), project_root)
        data = {"version": 1, "tools": load_verification_records(path.parent)}
        data["tools"][tool_id] = dict(result)
        atomic_write_json(Path(path), data)
        result["recorded_to"] = str(path)
    return result
