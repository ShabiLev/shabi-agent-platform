"""Capability enforcement at the ACTUAL tool boundary.

Every action a provider performs is requested through ``ToolBoundary``; nothing
the provider reports about itself is trusted. The boundary:

* is deny-by-default: unknown action types are denied;
* confines file reads/writes to the task's ``allowed_paths`` via
  ``plan_lifecycle.resolve_allowed`` (realpath containment), denies secret files
  (``.env`` ...) and ``.git`` internals;
* runs a command only when its argv (an array, never a shell string) EXACTLY
  matches one declared in the task's ``commands`` and ``argv[0]`` resolves to a
  real executable outside the sandbox; ``shell=False`` always;
* denies network access (there is no network action);
* applies data-egress/classification checks reusing ``governance``;
* applies per-action timeouts, an output cap, a task deadline and an action cap;
* records every action AND every denial in an authoritative ledger. The runner
  derives evidence from this ledger, never from provider claims.
"""
from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

from ..governance import NEVER_EGRESS, classification_rank, load_governance_config, _norm
from ..plan_lifecycle import PlanError, resolve_allowed
from . import procs
from .gitsafe import HARDEN_ARGS, child_path, git_env, pinned_exe
from .policy import match_template, spec_problems
from .provider import ExecutionEvent, now

PYTHON_PLACEHOLDER = "{python}"
CONTAINER_JUNIT = "/tmp/junit.xml"
ALLOWED_ACTIONS = ("read_file", "write_file", "run_command", "delegate", "snapshot")
SHIM_SUFFIXES = (".bat", ".cmd")


@dataclass
class ActionResult:
    allowed: bool
    ok: bool = False
    reason: str = ""
    record: dict = field(default_factory=dict)
    data: bytes = b""
    stdout: bytes = b""
    stderr: bytes = b""
    exit_code: int | None = None


def egress_decision(provider_cfg: Mapping[str, Any], classification: str | None) -> tuple[bool, str]:
    """Data-classification gate for providers that send content off-machine."""
    egress = provider_cfg.get("data_egress", "project_content")
    if egress == "none":
        return True, "provider performs no external egress"
    cfg = load_governance_config()
    allowed = {(_norm(c) or "").upper() for c in provider_cfg.get("allowed_data_classifications") or []}
    key = (_norm(classification) or "").upper()
    if not key:
        key = cfg["data_classification"]["default"]
    if key not in allowed:
        return False, f"data classification {key} is not allowed for this provider (allowed: {sorted(allowed)})"
    rank = classification_rank(key, cfg, unknown="max")
    never = min(classification_rank(c, cfg) for c in NEVER_EGRESS)
    if rank >= never:
        return False, f"data egress is never allowed for {key} data"
    return True, "classification permitted"


def resolve_classification(levels) -> str:
    """The MOST sensitive of the supplied levels (None/empty entries ignored; an unparseable value
    ranks as the most sensitive). Nothing can lower the project's classification."""
    cfg = load_governance_config()
    best, best_rank = cfg["data_classification"]["default"], -1
    for lv in levels:
        if not isinstance(lv, str) or not lv.strip():
            continue
        r = classification_rank(lv, cfg, unknown="max")
        if r > best_rank:
            best, best_rank = (lv.strip() if r == len(cfg["data_classification"]["order"]) - 1 and
                               (_norm(lv) or "").upper() not in cfg["data_classification"]["order"] else
                               (_norm(lv) or "").upper()), r
    return best


def build_env(cfg: Mapping[str, Any]) -> dict[str, str]:
    """Scrubbed command environment: an allowlist only (no PYTHON*/GIT_*/token variables inherited),
    plus forced values and the git hardening variables."""
    env = {k: os.environ[k] for k in cfg.get("env_passthrough") or [] if k in os.environ and k != "PATH"}
    env.update({str(k): str(v) for k, v in (cfg.get("env_forced") or {}).items()})
    env.update({k: v for k, v in git_env().items() if k.startswith("GIT_")})
    # PATH = ONLY the directories of the pinned executables (this interpreter, git) + the system directories;
    # the caller's PATH is never passed wholesale (a hostile/planted entry cannot shadow git or python).
    pins = [sys.executable] + [g for g in [pinned_exe("git")] if g]
    env["PATH"] = child_path(pins)
    return env


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _within(base: str, full: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(base), os.path.normcase(full)]) == os.path.normcase(base)
    except ValueError:
        return False


class ToolBoundary:
    def __init__(self, *, sandbox, task: Mapping[str, Any], cfg: Mapping[str, Any], classification: str | None = None,
                 provider_cfg: Mapping[str, Any] | None = None, delegation_binaries: set[str] | None = None,
                 cancel_token=None, task_timeout: float | None = None, junit_dir: str | None = None,
                 isolation=None):
        self.sandbox = sandbox
        self.root = os.path.realpath(str(sandbox.work_dir))
        self.task = task
        self.cfg = cfg
        lim = cfg["limits"]
        self.per_action = float(lim["per_action_timeout_seconds"])
        self.max_output = int(lim["max_output_bytes"])
        self.max_actions = int(lim["max_actions"])
        self.deadline = time.monotonic() + float(task_timeout if task_timeout is not None else lim["task_timeout_seconds"])
        self.cancel_token = cancel_token
        self.env = build_env(cfg)
        self.isolation = isolation
        self.specs = [dict(c) for c in (task.get("commands") or []) if isinstance(c, Mapping)]
        self.allowed_paths = list(task.get("allowed_paths") or [])
        self.classification = classification
        self.provider_cfg = dict(provider_cfg or {})
        self.delegation_binaries = {os.path.normcase(os.path.realpath(b)) for b in (delegation_binaries or set())}
        self.policy = cfg.get("command_policy") or {"templates": []}
        self.junit_dir = junit_dir
        self.ledger: list[dict] = []
        self.outputs: dict[int, tuple[bytes, bytes]] = {}
        self.events: list[ExecutionEvent] = []
        self.denials: list[dict] = []
        self.violations: list[str] = []
        self._seq = 0

    # ------------------------------------------------------------ plumbing
    def _event(self, type_: str, **data) -> None:
        self.events.append(ExecutionEvent(type_, now(), data))

    def _deny(self, action: str, reason: str, **data) -> ActionResult:
        rec = {"action": action, "reason": reason, **data}
        self.denials.append(rec)
        self._event("denied", **rec)
        return ActionResult(False, False, reason, rec)

    def _gate(self, action: str, **data) -> ActionResult | None:
        if action not in ALLOWED_ACTIONS:
            return self._deny(action, "unknown action type denied by default", **data)
        if self.cancel_token is not None and self.cancel_token.is_set():
            return self._deny(action, "cancelled", **data)
        if time.monotonic() >= self.deadline:
            return self._deny(action, "task deadline exceeded", **data)
        if len(self.ledger) >= self.max_actions:
            return self._deny(action, f"max_actions={self.max_actions} reached", **data)
        return None

    def _timeout_for(self, requested) -> float:
        t = self.per_action
        if isinstance(requested, (int, float)) and not isinstance(requested, bool) and requested > 0:
            t = min(t, float(requested))
        return max(0.05, min(t, self.deadline - time.monotonic()))

    def _record(self, rec: dict) -> dict:
        self._seq += 1
        rec["seq"] = self._seq
        self.ledger.append(rec)
        self._event("action", **rec)
        return rec

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    # --------------------------------------------------------------- paths
    def _path_problem(self, rel: Any) -> tuple[str | None, str | None]:
        """Return (absolute real path, None) or (None, reason)."""
        if isinstance(rel, str) and "\\" in rel:
            return None, "backslash in path: ambiguous between platforms (a separator on Windows)"
        try:
            full = str(resolve_allowed(self.root, rel))
        except PlanError as exc:
            return None, str(exc)
        denied = {d.casefold() for d in self.cfg.get("denied_path_components") or []}
        prefixes = tuple(d.casefold() for d in self.cfg.get("denied_path_prefixes") or [])
        parts = [p for p in str(rel).replace("\\", "/").split("/") if p]
        parts += [p for p in os.path.relpath(full, self.root).replace("\\", "/").split("/") if p]
        # Windows ignores trailing spaces/dots: ".env " == ".env", ".git." == ".git"
        norm_parts = [p.rstrip(" .").casefold() or p.casefold() for p in parts]
        if any(p in denied or (prefixes and p.startswith(prefixes)) or re.match(r"^git~\d", p) for p in norm_parts):
            return None, "path component is denied (repository internals / .git* files)"
        name = norm_parts[-1] if norm_parts else ""
        for pat in self.cfg.get("secret_file_patterns") or []:
            if fnmatch.fnmatch(name, pat.casefold()):
                return None, f"secret file pattern {pat!r} is denied"
        if not self.allowed_paths:
            return None, "task declares no allowed_paths"
        for ap in self.allowed_paths:
            try:
                base = str(resolve_allowed(self.root, ap))
            except PlanError:
                continue
            if _within(base, full):
                return full, None
        return None, "path is outside the task's allowed_paths"

    def read_file(self, rel: str) -> ActionResult:
        gate = self._gate("read_file", path=str(rel))
        if gate:
            return gate
        full, reason = self._path_problem(rel)
        if full is None:
            return self._deny("read_file", reason, path=str(rel))
        try:
            with open(full, "rb") as fh:
                data = fh.read(self.max_output + 1)
        except OSError as exc:
            return self._deny("read_file", f"unreadable: {exc}", path=str(rel))
        if len(data) > self.max_output:
            return self._deny("read_file", f"file exceeds max_output_bytes={self.max_output}", path=str(rel))
        rec = self._record({"action": "read_file", "path": str(rel), "bytes": len(data), "sha256": sha256_bytes(data)})
        return ActionResult(True, True, "ok", rec, data=data)

    def write_file(self, rel: str, data: bytes) -> ActionResult:
        gate = self._gate("write_file", path=str(rel))
        if gate:
            return gate
        full, reason = self._path_problem(rel)
        if full is None:
            return self._deny("write_file", reason, path=str(rel))
        if len(data) > self.max_output:
            return self._deny("write_file", f"data exceeds max_output_bytes={self.max_output}", path=str(rel))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        full2, reason = self._path_problem(rel)  # re-check after directory creation (symlink swap)
        if full2 is None:
            return self._deny("write_file", reason, path=str(rel))
        with open(full2, "wb") as fh:
            fh.write(data)
        rec = self._record({"action": "write_file", "path": str(rel), "bytes": len(data), "sha256": sha256_bytes(data)})
        return ActionResult(True, True, "ok", rec)

    def network(self, target: str = "") -> ActionResult:
        return self._deny("network", "network access is denied by default", target=str(target))

    # ------------------------------------------------------------ commands
    def _resolve_exe(self, arg0: str) -> tuple[str | None, str | None]:
        if arg0 == PYTHON_PLACEHOLDER:
            return sys.executable, None
        if os.sep in arg0 or (os.altsep and os.altsep in arg0):
            path = arg0 if os.path.isfile(arg0) else None
        else:  # pinned lookup in the restricted child PATH only (no cwd-first search, nothing inside the sandbox)
            path = pinned_exe(arg0, forbid=[self.root], path=self.env.get("PATH"))
        if not path:
            return None, f"executable {arg0!r} does not resolve"
        real = os.path.realpath(path)
        if _within(self.root, real):
            return None, "executable resolves inside the sandbox (planted binary denied)"
        if real.lower().endswith(SHIM_SUFFIXES):
            return None, "batch/cmd shims are denied (cmd.exe argument injection); use the real executable"
        return real, None

    @staticmethod
    def _argv_ok(argv: Any) -> bool:
        return (isinstance(argv, (list, tuple)) and bool(argv)
                and all(isinstance(a, str) and "\x00" not in a for a in argv) and bool(argv[0].strip()))

    def run_command(self, argv: Any, *, timeout: float | None = None) -> ActionResult:
        gate = self._gate("run_command")
        if gate:
            return gate
        if not self._argv_ok(argv):
            return self._deny("run_command", "argv must be a non-empty list of strings (shell strings are never accepted)")
        argv = list(argv)
        spec = next((s for s in self.specs if list(s.get("argv") or []) == argv), None)
        if spec is None:
            return self._deny("run_command", "argv is not on the task's declared command allowlist", argv=argv)
        problems = spec_problems(spec, self.policy)  # the plan's own list is NOT the trust root
        if problems:
            return self._deny("run_command", "command policy: " + "; ".join(problems), argv=argv)
        if self.isolation is not None:
            exe = argv[0]  # resolved inside the container image, not on the host
        else:
            exe, reason = self._resolve_exe(argv[0])
            if exe is None:
                return self._deny("run_command", reason, argv=argv)
        return self._exec(argv, exe, spec, "command", timeout if timeout is not None else spec.get("timeout"))

    def delegate(self, argv: Any, *, name: str = "delegate") -> ActionResult:
        """Run an external agent harness. Allowed only for a binary the runner
        granted for this provider, after the data-egress gate; the harness's
        internal actions are NOT mediated (enforcement is post-hoc)."""
        gate = self._gate("delegate")
        if gate:
            return gate
        if not self._argv_ok(argv):
            return self._deny("delegate", "argv must be a non-empty list of strings")
        ok, why = egress_decision(self.provider_cfg, self.classification)
        if not ok:
            return self._deny("delegate", why)
        exe, reason = self._resolve_exe(argv[0])
        if exe is None:
            return self._deny("delegate", reason)
        if os.path.normcase(exe) not in self.delegation_binaries:
            return self._deny("delegate", "binary is not a granted delegation target")
        spec = {"name": name, "expect": "any", "evidence": None}
        return self._exec(list(argv), exe, spec, "delegate", None, record_argv=[argv[0], "<invocation-redacted>"])

    def snapshot(self) -> ActionResult:
        gate = self._gate("snapshot")
        if gate:
            return gate
        sha = self.sandbox.snapshot()
        rec = self._record({"action": "snapshot", "executed_sha": sha})
        return ActionResult(True, True, "ok", rec)

    def perform(self, action_type: str, **kw) -> ActionResult:
        """Generic dispatcher; any type outside ALLOWED_ACTIONS is denied."""
        if action_type not in ALLOWED_ACTIONS:
            return self._deny(str(action_type), "unknown action type denied by default")
        return getattr(self, action_type)(**kw)

    def _exec(self, argv, exe, spec, kind, requested_timeout, record_argv=None) -> ActionResult:
        executed_sha = None
        if spec.get("tdd_phase"):
            executed_sha = self.sandbox.snapshot()  # bind the run to a real commit
        tpl = match_template(argv, self.policy.get("templates") or []) if kind == "command" else None
        run_argv = [exe] + argv[1:]
        junit_path = None
        if tpl is not None and tpl.get("kind") == "git":
            run_argv = [exe] + HARDEN_ARGS + argv[1:]  # no fsmonitor / hooks / external protocols
        elif tpl is not None and tpl.get("kind") == "pytest" and self.junit_dir:
            os.makedirs(self.junit_dir, exist_ok=True)
            junit_path = os.path.join(self.junit_dir, f"{self.task.get('id', 'task')}-{self._seq + 1}.xml")
            run_argv = run_argv + [f"--junitxml={junit_path}"]  # injected by the RUNNER, never by the plan
        before = self.sandbox.fs_manifest()
        started = now()
        isolated_by = None
        iso_evidence = None
        iso_cleanup_failed = False
        if self.isolation is not None and kind == "command":
            iso_argv = [a for a in argv] + ([f"--junitxml={CONTAINER_JUNIT}"] if junit_path else [])
            if tpl is not None and tpl.get("kind") == "git":
                iso_argv = [argv[0]] + HARDEN_ARGS + argv[1:]  # same hardening as the host path: no fsmonitor / hooks / external protocols
            ir = self.isolation.run(iso_argv, mounts=[(self.root, "/work", "rw")], network="none", readonly=True,
                                    timeout=self._timeout_for(requested_timeout), max_output_bytes=self.max_output,
                                    collect=[CONTAINER_JUNIT] if junit_path else None, cancel_token=self.cancel_token)
            res = ir.run
            res.contained = "container"
            isolated_by = ir.backend
            iso_evidence = dict(ir.evidence or {})
            iso_cleanup_failed = not ir.cleanup_ok
            if junit_path and CONTAINER_JUNIT in ir.artifacts:  # the RUNNER writes the report, outside the container
                with open(junit_path, "wb") as fh:
                    fh.write(ir.artifacts[CONTAINER_JUNIT])
        else:
            res = procs.run_bounded(run_argv, cwd=self.root, env=self.env, timeout=self._timeout_for(requested_timeout),
                                    max_output_bytes=self.max_output, cancel_token=self.cancel_token)
        finished = now()
        after = self.sandbox.fs_manifest()
        fs_changed = [p.rstrip("/") for p in self.sandbox.manifest_diff(before, after)]
        changed = self.sandbox.changed_files()
        # ignored, hidden, *.pyc and .git/ writes all count (git status alone would miss them)
        bad = sorted({p for p in fs_changed + changed if self._path_problem(p)[0] is None})
        # Only changes INSIDE the sandbox are detected. Writes anywhere else the user can write (including the run
        # state directory and the OS temp dir) are NOT detected: that needs an OS-level boundary.
        integrity = []
        try:
            self.sandbox.verify_integrity()
        except Exception as exc:  # SandboxError or git failure: the clone's config/hooks/HEAD ancestry changed
            integrity = [f"INTEGRITY:{exc}"]
        bad = sorted(set(bad) | set(integrity) | ({"ISOLATION_CLEANUP_FAILED"} if iso_cleanup_failed else set()))
        rec = {"action": kind, "name": spec.get("name"), "evidence": spec.get("evidence"),
               "argv": record_argv if record_argv is not None else argv, "exit_code": res.exit_code,
               "timed_out": res.timed_out, "cancelled": res.cancelled,
               "output_limit_exceeded": res.output_limit_exceeded, "error": res.error,
               "stdout_sha256": sha256_bytes(res.stdout), "stderr_sha256": sha256_bytes(res.stderr),
               "stdout_bytes": len(res.stdout), "stderr_bytes": len(res.stderr),
               "started_at": started, "finished_at": finished, "duration": res.duration,
               "executed_sha": executed_sha, "changed_files": changed, "fs_changed": fs_changed, "violations": bad,
               "junit_path": junit_path, "contained": res.contained, "isolation": isolated_by, "isolation_evidence": iso_evidence, "template": tpl.get("id") if tpl else None}
        seq_rec = self._record(rec)
        self.outputs[seq_rec["seq"]] = (res.stdout, res.stderr)
        if bad:
            self.violations.extend(bad)
            self._deny("post_check", "command wrote outside allowed_paths (or under .git/), failed an integrity check, or its isolation container could not be removed", paths=bad)
        return ActionResult(True, res.exit_code == 0 and not res.timed_out, "ok", seq_rec,
                            stdout=res.stdout, stderr=res.stderr, exit_code=res.exit_code)
