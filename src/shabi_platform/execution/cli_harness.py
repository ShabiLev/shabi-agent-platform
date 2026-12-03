"""Generic CLI agent-harness adapter (kind ``cli-harness``), e.g. Claude Code or
Codex. Everything vendor-specific (binary name, probe argv, flags that must exist
in the binary's own ``--help`` output, invocation template) is DATA in
``config/execution.yaml``.

Honesty contract:
* status CONNECTED only after a real ``--version`` probe AND a recorded live
  verification for that exact version (otherwise NOT_VERIFIED / NOT_CONNECTED);
* the invocation is built only if every required flag token is present in the
  binary's own help output at runtime (no flags from memory);
* a real model is run only with the explicit paid-usage opt-in (config
  ``allow_paid_model_usage`` or the CLI flag) AND a passing data-egress check;
* the harness acts opaquely: enforcement is POST-HOC (the runner rejects any
  result that changed paths outside ``allowed_paths``).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from . import keys, procs
from .boundary import ToolBoundary, build_env, SHIM_SUFFIXES
from .local_command import run_declared_commands
from .provider import (CONNECTED, NOT_CONNECTED, NOT_VERIFIED, Capabilities, ExecutionEvent, ExecutionResult,
                       StatusReport, TaskBrief, load_execution_config, now)

VERIFICATION_FILE = "provider-verification.json"
PROBE_TIMEOUT = 20.0
PROBE_MAX_BYTES = 262144


def load_live_verification(state_dir, name: str) -> dict | None:
    """A live-verification record counts ONLY if its HMAC (per-user key, see keys.py) verifies;
    an unsigned or edited record is treated as absent (=> NOT_VERIFIED)."""
    if state_dir is None:
        return None
    try:
        data = json.loads((Path(state_dir) / VERIFICATION_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rec = data.get(name) if isinstance(data, dict) else None
    if not isinstance(rec, dict) or rec.get("provider") != name or not keys.verify_record("provider", rec):
        return None
    return rec


def record_live_verification(state_dir, name: str, version: str, note: str = "") -> dict:
    """Deliberate OPERATOR action, to be called only after a real, supervised live pilot of this
    exact version. Writes an HMAC-signed record; nothing in the platform calls this automatically."""
    from datetime import datetime, timezone
    path = Path(state_dir) / VERIFICATION_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    rec = keys.sign_record("provider", {"provider": name, "version": version, "note": note,
                                        "verified_at": datetime.now(timezone.utc).isoformat()})
    data[name] = rec
    from ..plan_lifecycle import atomic_write_json
    atomic_write_json(path, data)
    return rec


class CliHarnessProvider:
    kind = "cli-harness"

    def __init__(self, name: str, spec: dict, *, state_dir=None, allow_paid_model_usage: bool = False):
        self.name = name
        self.spec = spec
        self.state_dir = state_dir
        self.allow_paid = bool(spec.get("allow_paid_model_usage")) or bool(allow_paid_model_usage)

    # ---------------------------------------------------------------- probes
    def _resolve(self) -> tuple[str | None, str]:
        from .gitsafe import pinned_exe
        found = pinned_exe(self.spec["binary"])
        if not found:
            return None, f"binary {self.spec['binary']!r} not found on PATH"
        real = os.path.realpath(found)
        if real.lower().endswith(SHIM_SUFFIXES):
            return None, f"{real} is a batch/cmd shim; it cannot be launched safely without a shell (need a real executable)"
        return real, "ok"

    def _probe(self, exe: str, argv: list[str]) -> procs.ProcResult:
        env = build_env(load_execution_config())
        return procs.run_bounded([exe] + list(argv), cwd=tempfile.gettempdir(), env=env, timeout=PROBE_TIMEOUT,
                                 max_output_bytes=PROBE_MAX_BYTES)

    def probe(self) -> dict:
        """Run the real --version and --help probes. Never runs a model."""
        info: dict = {"installed": False, "version": None, "missing_help_tokens": None, "binary": None}
        exe, why = self._resolve()
        if exe is None:
            info["reason"] = why
            return info
        info["binary"] = exe
        res = self._probe(exe, self.spec["version_argv"])
        text = (res.stdout + b"\n" + res.stderr).decode("utf-8", "replace").strip()
        if res.exit_code != 0 or res.timed_out or not text:
            info["reason"] = "--version probe failed"
            return info
        m = re.search(r"\d+(?:\.\d+)+\S*", text)
        info["installed"] = True
        info["version"] = m.group(0) if m else text.splitlines()[0][:80]
        helped = self._probe(exe, self.spec["help_argv"])
        help_text = (helped.stdout + b"\n" + helped.stderr).decode("utf-8", "replace")
        info["missing_help_tokens"] = ([t for t in self.spec["required_help_tokens"] if t not in help_text]
                                       if helped.exit_code == 0 else list(self.spec["required_help_tokens"]))
        return info

    def status(self) -> StatusReport:
        if not self.spec.get("enabled"):
            return StatusReport(NOT_CONNECTED, "disabled in config/execution.yaml (paid-model providers are opt-in)")
        info = self.probe()
        if not info["installed"]:
            return StatusReport(NOT_CONNECTED, info.get("reason", "not installed"), {"binary": info["binary"]})
        details = {"binary": info["binary"], "version": info["version"], "paid_model_opt_in": self.allow_paid}
        if info["missing_help_tokens"]:
            return StatusReport(NOT_VERIFIED, "binary is installed but its --help does not advertise required flags: "
                                + ", ".join(info["missing_help_tokens"]), details)
        rec = load_live_verification(self.state_dir, self.name)
        if not rec or rec.get("version") != info["version"]:
            return StatusReport(NOT_VERIFIED, "installed and --version works, but no recorded live verification "
                                "exists for this version; task execution is NOT_VERIFIED", details)
        return StatusReport(CONNECTED, "version probe OK; live verification recorded for this version",
                            {**details, "verified_at": rec.get("verified_at")})

    def capabilities(self) -> Capabilities:
        return Capabilities(edit_files=True, run_commands=True, network=True, delegation=True,
                            enforcement="post-hoc", is_ai_agent=True)

    def delegation_binaries(self) -> set[str]:
        exe, _ = self._resolve()
        return {exe} if exe else set()

    def build_argv(self, brief: TaskBrief, cwd: str) -> list[str] | None:
        exe, _ = self._resolve()
        if exe is None:
            return None
        if self.probe()["missing_help_tokens"]:
            return None
        prompt = brief.prompt()
        return [self.spec["binary"]] + [a.replace("{prompt}", prompt).replace("{cwd}", cwd)
                                        for a in self.spec["invocation"]]

    # --------------------------------------------------------------- execute
    def execute(self, task_brief: TaskBrief, sandbox, boundary: ToolBoundary) -> ExecutionResult:
        started = now()
        events = [ExecutionEvent("started", started, {"provider": self.name, "task": task_brief.task_id})]

        def done(outcome, message, code=None):
            events.extend(boundary.events)
            events.append(ExecutionEvent("finished", now(), {"outcome": outcome}))
            return ExecutionResult(outcome, events, started, now(), code, message)

        if not self.allow_paid:
            return done("denied", "paid model usage is not opted in (allow_paid_model_usage=false); nothing was run")
        argv = self.build_argv(task_brief, str(sandbox.work_dir))
        if argv is None:
            return done("denied", "cannot build a verified invocation (binary missing or required flags absent)")
        res = boundary.delegate(argv, name=self.name)
        if not res.allowed:
            return done("denied", res.reason)
        if res.record.get("timed_out"):
            return done("timeout", "harness timed out", res.exit_code)
        if res.record.get("cancelled"):
            return done("cancelled", "cancelled", res.exit_code)
        if res.exit_code != 0:
            return done("failed", f"harness exited {res.exit_code}", res.exit_code)
        outcome, message = run_declared_commands(task_brief, boundary)
        return done(outcome, message)
