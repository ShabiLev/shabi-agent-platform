"""Plan runner: executes tasks for real, in dependency order, through a provider.

Honest states only: EXECUTED_VERIFIED, REVIEW_NEEDED, FAILED, CANCELLED,
NOT_CONNECTED, NOT_VERIFIED, PLAN_ONLY (plus INVALID / BLOCKED_BY_POLICY /
INCOMPLETE for malformed or policy-blocked runs). A task becomes ``verified``
ONLY when every expected evidence item is derived from a real, boundary-recorded
action whose result met its declared expectation. A task needing independent
review stops at ``review-needed``; approvals are accepted only through
``plan_lifecycle.approve_task`` with an ``ApprovalAuthority`` -- the runner never
signs, never approves and never self-reviews.

Durability: the plan is persisted (atomic, revision-checked) after every
transition; ``running`` tasks left by a crash are recovered on the next run; a
sandbox survives until the plan reaches a terminal outcome so a resumed run
continues from the same code state.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from .. import plan_lifecycle as pl
from ..governance import load_governance_config
from ..registry import platform_root
from . import boundary as bnd
from .evidence import (EvidenceStore, build_evidence_object, count_assertions, evaluate_action, parse_junit,
                       tdd_records_from_store)
from .policy import plan_policy_problems
from . import keys, trust as trust_mod
from .provider import CONNECTED, ExecutionProvider, TaskBrief, load_execution_config
from .sandbox import Sandbox, SandboxError

EXECUTED_VERIFIED = "EXECUTED_VERIFIED"
REVIEW_NEEDED = "REVIEW_NEEDED"
FAILED = "FAILED"
CANCELLED = "CANCELLED"
NOT_CONNECTED = "NOT_CONNECTED"
NOT_VERIFIED = "NOT_VERIFIED"
PLAN_ONLY = "PLAN_ONLY"
INVALID = "INVALID"
BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
INCOMPLETE = "INCOMPLETE"
# Everything ran and every expectation was met, but the evidence is only SELF-REPORTED by the target repo's own
# code (no isolation backend attested the run and the repo is not operator-trusted): NOT verified. Exit code 3.
EXECUTED_UNISOLATED = "EXECUTED_UNISOLATED"
# Same, but the target code ran inside an attested isolation backend: HOST-safe, yet the results (exit code, junit)
# are still produced by the target's own code inside the container, so they remain SELF-REPORTED. Exit code 3.
EXECUTED_ISOLATED_SELF_REPORTED = "EXECUTED_ISOLATED_SELF_REPORTED"
SELF_REPORTED_STATUSES = (EXECUTED_UNISOLATED, EXECUTED_ISOLATED_SELF_REPORTED)
TRUST_ISOLATED_SELF = "isolated_self_reported"
TRUST_ISOLATED = TRUST_ISOLATED_SELF  # back-compat alias (the label never meant "verified")
VERIFIED_MEANING = ("EXECUTED_VERIFIED means the plan's policy-approved commands ran on the tree you trusted plus any in-tree patches that plan applied, and reported success. It is your attestation, not proof against tampering. It is void if any code you did not trust (another repository, changes written by an agent, a newly installed dependency) has run as your user since you created the trust record. That code can forge trust records, evidence, and this tool itself.")
UNTRUSTED_WARNING = ("Running untrusted code (--accept-untrusted-code) is arbitrary code execution as you. It can read your files and credentials, use the network, and stay on the machine. No isolation backend is installed here. Its results are self-reported and never verified.")
TRUST_OPERATOR = "operator-trusted"
TRUST_SELF = "target_code_self_reported"


class CancelToken:
    """Cooperative cancellation: an in-memory flag and/or a cancel file whose
    existence requests cancellation."""

    def __init__(self, path: str | os.PathLike | None = None):
        self._event = threading.Event()
        self.path = Path(path) if path else None

    def set(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set() or bool(self.path and self.path.exists())


class RunnerError(RuntimeError):
    pass


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))[:60] or "plan"


def _inside(child: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(child), os.path.normcase(parent)]) == os.path.normcase(parent)
    except ValueError:
        return False


def _result(status: str, current, provider, st, **extra) -> dict:
    out = {"status": status, "provider": {"name": getattr(provider, "name", None), "kind": getattr(provider, "kind", None),
                                          "status": st.status, "reason": st.reason},
           "tasks": {t["id"]: t["state"] for t in current["tasks"]} if current else {}, "errors": [],
           "ran": False, "plan": current}
    out.update(extra)
    return out


def _normalize_commands(task: Mapping[str, Any]) -> list[dict]:
    return [dict(c) for c in (task.get("commands") or []) if isinstance(c, Mapping)]


def execute_plan(plan: Mapping[str, Any], provider: ExecutionProvider, store: pl.PlanStore,
                 authority: "pl.ApprovalAuthority | None" = None, cancel_token: CancelToken | None = None, *,
                 repo: str | os.PathLike | None = None, state_dir: str | os.PathLike | None = None,
                 config: Mapping[str, Any] | None = None, approvals: Mapping[str, Mapping[str, Any]] | None = None,
                 classification: str | None = None, keep_sandbox: bool = False, allow_dirty_source: bool = False,
                 run_id: str | None = None, isolation=None, accept_untrusted_code: bool = False) -> dict:
    cfg = dict(config) if config is not None else load_execution_config()
    errs = pl.validate_plan(plan)
    if errs:
        return {"status": INVALID, "errors": errs, "ran": False, "plan": copy.deepcopy(dict(plan)),
                "provider": {"name": getattr(provider, "name", None)}, "tasks": {}}
    st = provider.status()
    if st.status != CONNECTED:
        # Nothing is run, nothing is persisted, every state stays as it was.
        return _result(st.status, copy.deepcopy(dict(plan)), provider, st,
                       message=f"provider {provider.name} is {st.status}: {st.reason}. No task was executed.")
    prov_cfg = (cfg.get("providers") or {}).get(provider.name, {})
    if repo is None:
        return _result(INVALID, copy.deepcopy(dict(plan)), provider, st, errors=["repo is required for execution"])
    if isolation is not None:
        ist = isolation.status()
        if ist.status != CONNECTED:  # an explicitly requested isolation backend that is unavailable: run nothing
            return _result(ist.status, copy.deepcopy(dict(plan)), provider, st,
                           message=f"isolation backend {isolation.name} is {ist.status}: {ist.reason}. Nothing was run.")
    if isolation is not None and getattr(provider, "kind", None) != "deterministic-reference":
        # The isolation backend contains only boundary-authorized commands; an agent harness is delegated on the HOST. Never imply otherwise.
        return _result(BLOCKED_BY_POLICY, copy.deepcopy(dict(plan)), provider, st,
                       errors=["agent-harness delegation is not run inside an isolation backend; use the deterministic local_command provider with --isolation"],
                       message="isolation was requested but this provider would run on the host; nothing was run")
    # Operator trust is decided HERE from a signed per-user record keyed to this repo's identity and tree hash.
    # The record is an attestation by the operator; code that ran as the same OS user since it was created can
    # forge it (see docs/EXECUTION_RUNTIME.md, "Claims and threat model").
    tc = trust_mod.check(repo)
    trusted, trust_reason, trusted_tree = tc["trusted"], tc["reason"], tc["tree"]
    try:
        ident = trust_mod.repo_identity(repo)
    except trust_mod.TrustError:
        ident = None
    # Data classification comes from PROJECT/REPO config (.shabi/project.yaml data.classification, default
    # CONFIDENTIAL). The plan (or a caller) may only RAISE it, never lower it.
    declared = [project_classification(repo), classification, plan.get("data_classification")]
    declared += [t.get("data_classification") for t in plan.get("tasks") or []]
    class_ = bnd.resolve_classification(declared)
    ok, why = bnd.egress_decision(prov_cfg, class_)
    if not ok:
        return _result(BLOCKED_BY_POLICY, copy.deepcopy(dict(plan)), provider, st, errors=[why],
                       message="data-egress policy blocked execution; nothing was run", classification=class_)
    if isolation is not None:
        allowed = getattr(isolation, "allowed_classifications", lambda: ())()
        if str(class_).upper() not in allowed:  # fail closed: a backend only holds classes it is explicitly allowed to hold
            return _result(BLOCKED_BY_POLICY, copy.deepcopy(dict(plan)), provider, st,
                           errors=[f"data classification {class_} is not allowed in isolation backend {isolation.name} (allowed: {list(allowed)})"],
                           message="isolation data-classification policy blocked execution; nothing was run", classification=class_)

    # DEFAULT-DENY for untrusted code: an untrusted repository, or any provider that is not the deterministic
    # reference (agent-written edits), is refused BEFORE a sandbox exists unless the operator explicitly accepts.
    agent_kind = getattr(provider, "kind", None) != "deterministic-reference"
    if (not trusted or agent_kind) and not accept_untrusted_code:
        why_blocked = []
        if not trusted:
            why_blocked.append(f"repository is not operator-trusted ({trust_reason})")
        if agent_kind:
            why_blocked.append(f"provider kind {getattr(provider, 'kind', None)!r} runs or writes agent-authored code")
        return _result(BLOCKED_BY_POLICY, copy.deepcopy(dict(plan)), provider, st, errors=why_blocked,
                       message="untrusted code is refused by default; nothing was run. Re-run with --accept-untrusted-code "
                               "only if you accept: " + UNTRUSTED_WARNING, classification=class_)

    run_root = store.path.parent
    state_root = Path(state_dir) if state_dir is not None else run_root
    for tree in (os.path.realpath(str(repo)), os.path.realpath(str(platform_root()))):
        if _inside(os.path.realpath(str(state_root)), tree) or _inside(os.path.realpath(str(run_root)), tree):
            return _result(INVALID, copy.deepcopy(dict(plan)), provider, st,
                           errors=[f"run state must live outside the repository tree ({tree})"])
    estore = EvidenceStore(run_root / "evidence")

    # ------------------------------------------------------ load / persist
    persisted = store.path.exists()
    if persisted:
        current = store.load()
        if current["id"] != plan.get("id"):
            return _result(INVALID, current, provider, st, errors=["persisted plan id differs from the supplied plan"])
        # every done/review-needed task must be PROVEN by resolvable, hash-verified runner evidence
        proven = _persisted_evidence_problems(current, estore, ident)
        if proven:
            return _result(INVALID, current, provider, st, errors=proven,
                           message="persisted done-states are not backed by verifiable runner evidence; nothing was run")
    else:
        current = copy.deepcopy(dict(plan))
        fresh = [f"{t['id']}: a fresh run must start at 'planned' with no evidence/history "
                 f"(found state={t.get('state')!r}); a plan file cannot assert completed work"
                 for t in current["tasks"] if t.get("state") != "planned" or t.get("attempts")
                 or t.get("evidence") or t.get("history")]
        if fresh:
            return _result(INVALID, current, provider, st, errors=fresh)
    unlisted = plan_policy_problems(current, cfg.get("command_policy") or {})
    if unlisted:
        return _result(BLOCKED_BY_POLICY, current, provider, st,
                       errors=[f"{tid}: {p}" for tid, probs in sorted(unlisted.items()) for p in probs],
                       message="plan commands are plan-author code and do not match the reviewed command policy; "
                               "unlisted commands are never auto-run. Nothing was run.", classification=class_)
    if not persisted:
        store.save(current, expected_revision=None)
    problems = pl.verify_plan_approvals(current, authority, evidence_store=estore)
    if problems:
        return _result(INVALID, current, provider, st, errors=problems,
                       message="persisted approvals could not be verified; nothing was run")

    errors: list[str] = []
    runs = [0]  # task attempts executed in THIS invocation (nothing ran => ran: false)
    state = {"cur": current, "stale": False}

    def step(tid, to, **kw):
        p = state["cur"]
        nxt = pl.transition_task(p, tid, to, expected_revision=p["revision"], evidence_store=estore, **kw)
        store.save(nxt, expected_revision=p["revision"])
        state["cur"] = nxt
        return nxt

    def save_plan(nxt, prev):
        store.save(nxt, expected_revision=prev["revision"])
        state["cur"] = nxt

    sandbox: Sandbox | None = None
    run_file = run_root / "run.json"
    try:
        # recovery of interrupted work
        recovered = any(t["state"] == "running" for t in state["cur"]["tasks"])
        if recovered:
            prev = state["cur"]
            save_plan(pl.recover_interrupted(prev, expected_revision=prev["revision"]), prev)
        order = pl._topological(state["cur"])
        needs_sandbox = any(t["state"] in ("planned", "blocked")
                            or (t["state"] == "failed" and t["attempts"] <= t["max_retries"])
                            for t in state["cur"]["tasks"]) and not state["cur"].get("cancelled")
        if needs_sandbox:
            sandbox = _open_sandbox(state["cur"], repo, state_root, run_file, cfg, estore, run_id, allow_dirty_source)
            if trusted and sandbox.tree_hash() != trusted_tree:
                # the code that will run must be EXACTLY the tree the operator trusted (snapshot semantics: only
                # committed content is ever cloned; untracked/ignored/modified files of the source never enter)
                sandbox.cleanup()
                raise SandboxError("sandbox tree hash differs from the operator-trusted tree; refusing to run")
            if recovered:  # a crashed task may have left partial edits: return to its recorded start state
                inflight = _read_run(run_file).get("inflight") or {}
                if inflight.get("start_sha"):
                    sandbox.reset_to(inflight["start_sha"])
        cancelled = False
        for tid in order:
            if cancelled:
                break
            while True:
                if cancel_token is not None and cancel_token.is_set():
                    cancelled = True
                    break
                task = pl._task(state["cur"], tid)
                s = task["state"]
                states = {t["id"]: t["state"] for t in state["cur"]["tasks"]}
                deps_done = all(states[d] in pl.DONE for d in task["deps"])
                if s == "review-needed":
                    _try_approve(state, tid, approvals, authority, estore, store, errors)
                    if pl._task(state["cur"], tid)["state"] in pl.DONE:
                        continue
                    break
                if s == "blocked":
                    if deps_done:
                        step(tid, "planned", reason="dependencies now verified")
                        continue
                    break
                if s == "failed":
                    if task["attempts"] <= task["max_retries"]:
                        step(tid, "planned", reason="bounded retry on resume")
                        continue
                    break
                if s != "planned":
                    break
                if not deps_done:
                    step(tid, "blocked", reason="dependency not verified")
                    break
                runs[0] += 1
                outcome = _run_task(state, tid, provider, sandbox, cfg, prov_cfg, class_, cancel_token, estore, step, errors, run_file,
                                   str(run_root / "junit"), trusted and not agent_kind, isolation, ident)
                if outcome == "cancelled":
                    cancelled = True
                    break
                if outcome == "ok":
                    continue  # re-evaluate (might need review / is verified)
                # failed: retry if budget remains, else stop this task
                if pl._task(state["cur"], tid)["attempts"] > pl._task(state["cur"], tid)["max_retries"]:
                    break
                step(tid, "planned", reason="bounded retry")
        if cancelled:
            prev = state["cur"]
            save_plan(pl.cancel_plan(prev, expected_revision=prev["revision"], reason="cancelled by token"), prev)
    except pl.StaleRevisionError as exc:
        return _result(FAILED, state["cur"], provider, st, errors=[f"stale revision: {exc}"], stale_revision=True,
                       ran=True)
    except SandboxError as exc:
        return _result(FAILED, state["cur"], provider, st, errors=[f"sandbox: {exc}"])

    cur = state["cur"]
    states = [t["state"] for t in cur["tasks"]]
    if cur.get("cancelled") or "cancelled" in states:
        status = CANCELLED
    elif all(s in pl.DONE for s in states):
        status = EXECUTED_VERIFIED
    elif any(s == "failed" for s in states):
        status = FAILED
    elif any(s == "review-needed" for s in states):
        status = REVIEW_NEEDED
    else:
        status = INCOMPLETE

    extra: dict[str, Any] = {"ran": runs[0] > 0, "errors": errors, "classification": class_}
    records = tdd_records_from_store(cur, estore)
    tdd_requested = any(c.get("tdd_phase") for t in cur["tasks"] for c in (t.get("commands") or []))
    if records:
        from ..tdd_evidence import validate_cycle
        extra["tdd_records"] = records
        extra["tdd_validation"] = validate_cycle(records)
    labels = set()
    for t in cur["tasks"]:
        for name in t.get("expected_evidence") or []:
            try:
                labels.add(estore.get((t.get("evidence") or {})[name]["ref"]).get("trust") or TRUST_SELF)
            except (KeyError, TypeError, OSError, ValueError):
                labels.add(TRUST_SELF)
    extra["trust_summary"] = {"labels": sorted(labels), "repo_trusted": trusted, "trust_reason": trust_reason,
                              "isolation": getattr(isolation, "name", None),
                              "meaning": VERIFIED_MEANING}
    if status == EXECUTED_VERIFIED and TRUST_SELF in labels:
        # Self-reported by the target code. Not verified; tdd is informational.
        status = EXECUTED_UNISOLATED
        extra["tdd_informational"] = True
    elif status == EXECUTED_VERIFIED and TRUST_ISOLATED_SELF in labels:
        # An isolation backend only limits what the code can do to the host; the exit code/junit are still its own.
        status = EXECUTED_ISOLATED_SELF_REPORTED
        extra["tdd_informational"] = True
    elif status == EXECUTED_VERIFIED and labels - {TRUST_OPERATOR}:
        status = EXECUTED_UNISOLATED
        extra["tdd_informational"] = True
    if status == EXECUTED_VERIFIED:
        # Trust is re-checked at the END of the run: a trust record removed, expired or voided while the tests ran
        # (or a tree that changed) means the result is not attested.
        fresh = trust_mod.check(repo)
        extra["trust_summary"]["repo_trusted_at_end"] = fresh["trusted"]
        if not fresh["trusted"] or fresh["tree"] != trusted_tree or not trusted or agent_kind:
            status = EXECUTED_UNISOLATED
            extra["tdd_informational"] = True
            errors.append("operator trust is not valid at the end of the run: " + str(fresh["reason"]))
    if status == EXECUTED_VERIFIED and tdd_requested:
        verdict = (extra.get("tdd_validation") or {}).get("status")
        if verdict not in ("VALID", "EXCEPTION_APPROVED"):
            status = FAILED  # a requested TDD cycle that does not validate is never EXECUTED_VERIFIED
            codes = sorted({v["code"] for v in (extra.get("tdd_validation") or {}).get("violations", [])}) or ["NO_RECORDS"]
            errors.append(f"tdd_validation {verdict or 'MISSING'}: {codes}")
            extra["tdd_invalid"] = True
    if sandbox is not None:
        extra["sandbox"] = {"base_sha": sandbox.base_sha, "head_sha": sandbox.head_sha(),
                            "changed_files": sandbox.changed_files()}
        terminal = status in (EXECUTED_VERIFIED, FAILED, CANCELLED, *SELF_REPORTED_STATUSES)
        if terminal:
            try:
                extra["final_patch"] = estore.put({"patch_sha256": hashlib.sha256(sandbox.diff_patch()).hexdigest(),
                                                   "base_sha": sandbox.base_sha, "head_sha": sandbox.head_sha()})
            except SandboxError:
                pass
        if terminal and not keep_sandbox:
            extra["sandbox"]["cleaned"] = sandbox.cleanup()
            if extra["sandbox"]["cleaned"]:
                _write_run(run_file, {"sandbox_run_dir": None, "cleaned": True})
            else:
                errors.append(f"sandbox cleanup incomplete (a file may be held open); remove {sandbox.run_dir} manually")
    return _result(status, cur, provider, st, **{k: v for k, v in extra.items()})


# ----------------------------------------------------------------- helpers

def _write_run(path: Path, data: dict) -> None:
    pl.atomic_write_json(path, keys.sign_record("run", data))


def _read_run(path: Path) -> dict:
    """The run file is HMAC-signed with the per-user key; an unsigned/edited file reads as empty."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not keys.verify_record("run", data):
        return {}
    return {k: v for k, v in data.items() if k != "sig"}


def project_classification(repo) -> str:
    """max(FLOOR, repo value). FLOOR is the operator's classification for this repo (signed user config,
    ``shabi trust classify``) when set, else the platform default (CONFIDENTIAL). The repo value is read from the
    COMMITTED HEAD blob ``.shabi/project.yaml`` through hardened git (never the working tree, the sandbox or the
    plan) and can only RAISE the result."""
    default = load_governance_config()["data_classification"]["default"]
    floor = trust_mod.operator_classification(repo) or default
    value = None
    try:
        import yaml
        from .gitsafe import refuse_hostile
        from .sandbox import git as _git
        refuse_hostile(repo)
        cp = _git(["show", "HEAD:.shabi/project.yaml"], repo, check=False)
        if cp.returncode == 0:
            data = yaml.safe_load(cp.stdout.decode("utf-8", "replace")) or {}
            value = ((data.get("data") or {}).get("classification")) if isinstance(data, dict) else None
    except Exception:
        value = None
    return bnd.resolve_classification([floor, value if isinstance(value, str) else None])


def _persisted_evidence_problems(plan, estore: EvidenceStore, ident=None) -> list[str]:
    """done/review-needed tasks must carry sha256 refs that resolve (hash-verified) in the evidence
    store AND whose objects are bound to this plan, task, evidence name and current task definition."""
    problems: list[str] = []
    for t in plan["tasks"]:
        if t["state"] not in pl.DONE and t["state"] != "review-needed":
            continue
        if ident is None:  # the binding cannot be checked: never skip it, refuse the persisted done-state
            problems.append(f"{t['id']}: stale state; re-run with fresh state (the repository identity cannot be "
                            "established, so persisted evidence cannot be bound to it)")
            continue
        ev = t.get("evidence")
        bad = estore.verify(ev)
        if bad:
            problems.append(f"{t['id']}: state {t['state']} is not backed by resolvable evidence: {bad}")
            continue
        for name in t.get("expected_evidence") or []:
            try:
                obj = estore.get(ev[name]["ref"])
            except (KeyError, TypeError, OSError, ValueError) as exc:
                problems.append(f"{t['id']}: evidence {name!r} unresolvable ({exc})")
                continue
            if ident is not None and (obj.get("repo_id") != ident["repo_id"] or obj.get("base_tree") != ident["tree"]):
                problems.append(f"{t['id']}: stale state; re-run with fresh state (evidence {name!r} was produced for a "
                                "different repository or tree)")
                continue
            if not keys.verify_record("evidence", obj):
                problems.append(f"{t['id']}: evidence {name!r} signature invalid (not written by this runner)")
                continue
            if not (obj.get("task_id") == t["id"] and obj.get("plan_id") == plan["id"] and obj.get("evidence_name") == name
                    and obj.get("passed") is True and obj.get("task_content_hash") == pl.task_content_hash(t)):
                problems.append(f"{t['id']}: evidence {name!r} is not a runner record for this plan/task/definition")
    return problems


def _open_sandbox(plan, repo, state_root: Path, run_file: Path, cfg, estore: EvidenceStore, run_id, allow_dirty) -> Sandbox:
    base_dir = state_root / "sandboxes"
    ignored = cfg.get("sandbox_ignored_artifacts") or []
    saved: dict = _read_run(run_file)  # signed: an edited/unsigned run file reads as empty
    if saved.get("sandbox_run_dir"):
        try:
            return Sandbox.reopen(saved["sandbox_run_dir"], base_dir, ignored_artifacts=ignored)
        except SandboxError:
            pass
    # a previous sandbox is gone (or never existed): only safe if no finished task changed files
    for t in plan["tasks"]:
        if t["state"] in pl.DONE or t["state"] == "review-needed":
            for item in (t.get("evidence") or {}).values():
                try:
                    obj = estore.get(item.get("ref"))
                except (OSError, ValueError, AttributeError):
                    continue
                if obj.get("changed_files"):
                    raise SandboxError("previous sandbox is gone but verified tasks changed files; cannot resume safely")
    rid = run_id or f"run-{_safe(plan['id'])}-{int(time.time())}-{os.getpid()}"
    sb = Sandbox.create(repo, base_dir, rid, require_clean_source=not allow_dirty, ignored_artifacts=ignored)
    _write_run(run_file, {"sandbox_run_dir": sb.run_dir, "run_id": rid, "base_sha": sb.base_sha,
                          "repo": str(repo), "created": time.time()})
    return sb


def _try_approve(state, tid, approvals, authority, estore, store, errors) -> None:
    ap = (approvals or {}).get(tid)
    if not ap:
        return
    task = pl._task(state["cur"], tid)
    problems = estore.verify(task.get("evidence"))
    if problems:
        errors.append(f"{tid}: evidence failed hash verification, approval refused: {problems}")
        return
    p = state["cur"]
    try:
        nxt = pl.approve_task(p, tid, ap.get("reviewer"), expected_revision=p["revision"],
                              approval_token=ap.get("token"), authority=authority, evidence_store=estore,
                              reviewer_run=ap.get("run"))
    except pl.StaleRevisionError:
        raise
    except pl.PlanError as exc:
        errors.append(f"{tid}: approval rejected: {exc}")
        return
    store.save(nxt, expected_revision=p["revision"])
    state["cur"] = nxt


def _run_task(state, tid, provider, sandbox: Sandbox, cfg, prov_cfg, classification, cancel_token, estore, step, errors, run_file,
              junit_dir, trusted=False, isolation=None, ident=None) -> str:
    """One attempt. Returns 'ok' | 'failed' | 'cancelled'."""
    task0 = pl._task(state["cur"], tid)
    step(tid, "running", actor=task0["owner"])
    task = copy.deepcopy(pl._task(state["cur"], tid))
    start_sha = sandbox.snapshot()
    _write_run(run_file, {**_read_run(run_file), "inflight": {"task": tid, "start_sha": start_sha}})
    specs = _normalize_commands(task)
    brief = TaskBrief(plan_id=str(state["cur"]["id"]), task_id=tid, goal=str(task.get("goal") or task.get("title") or tid),
                      acceptance_criteria=list(task.get("acceptance_criteria") or []),
                      allowed_paths=list(task.get("allowed_paths") or []), commands=specs, risk=task.get("risk", "low"),
                      data_classification=classification, task=task)
    grants = getattr(provider, "delegation_binaries", None)
    boundary = bnd.ToolBoundary(sandbox=sandbox, task=task, cfg=cfg, classification=classification, provider_cfg=prov_cfg,
                                delegation_binaries=grants() if callable(grants) else set(), cancel_token=cancel_token,
                                task_timeout=task.get("timeout_seconds"), junit_dir=junit_dir,
                                isolation=isolation)
    error = None
    result = None
    try:
        result = provider.execute(brief, sandbox, boundary)
    except pl.PlanError:
        raise
    except Exception as exc:  # provider failure is recorded, never swallowed
        error = f"{type(exc).__name__}: {exc}"
    if cancel_token is not None and cancel_token.is_set():
        sandbox.reset_to(start_sha)
        return "cancelled"

    rules = cfg["failure_classification"]
    evidence: dict[str, dict] = {}
    reasons: list[str] = []
    if error:
        reasons.append(error)
    if result is not None and result.outcome != "completed":
        reasons.append(f"provider outcome {result.outcome}: {result.message}")
    if boundary.violations:
        reasons.append(f"changed paths outside allowed_paths: {boundary.violations}")
    ledger_by_name: dict[str, dict] = {}
    for rec in boundary.ledger:
        if rec.get("action") == "command" and rec.get("evidence"):
            ledger_by_name[rec["evidence"]] = rec
    spec_by_ev = {s["evidence"]: s for s in specs if s.get("evidence")}
    for name in task.get("expected_evidence") or []:
        rec, spec = ledger_by_name.get(name), spec_by_ev.get(name)
        if rec is None or spec is None:
            reasons.append(f"expected evidence {name!r} was never produced by a real recorded action")
            continue
        out, err = boundary.outputs.get(rec["seq"], (b"", b""))
        junit = parse_junit(rec.get("junit_path"))
        verdict = evaluate_action(spec, rec, out, err, rules, junit)
        tests = None
        if spec.get("tdd_phase") and junit is not None:
            t = junit["totals"]
            tests = {"passed": max(0, t["tests"] - t["failures"] - t["errors"] - t["skipped"]), "failed": t["failures"],
                     "error": t["errors"], "skipped": t["skipped"], "xfailed": 0}
        asserts = count_assertions(sandbox.work_dir) if spec.get("tdd_phase") else None
        obj = build_evidence_object(task, spec, rec, verdict, out, err, base_sha=sandbox.base_sha, tests=tests,
                                    assertions=asserts, plan_id=str(state["cur"]["id"]),
                                    task_content_hash=pl.task_content_hash(task), junit=junit)
        # Freshness binding (P1-D5-07): the commit the evidence was produced at and the task content hash it was produced for.
        try:
            obj["head_sha"] = sandbox.head_sha() or "no-git"
        except Exception:  # noqa: BLE001 - unknown head is recorded as such; the binding policy refuses it
            obj["head_sha"] = "no-git"
        obj["task_version"] = obj["task_content_hash"]
        obj["trust"] = (TRUST_OPERATOR if trusted else TRUST_ISOLATED_SELF if rec.get("isolation") else TRUST_SELF)
        obj["isolation"] = rec.get("isolation")
        obj["repo_id"] = ident["repo_id"] if ident else None
        obj["base_tree"] = ident["tree"] if ident else None
        obj["run_id"] = _read_run(run_file).get("run_id")
        obj = keys.sign_record("evidence", obj)  # HMAC binds run/plan/task/evidence name/definition hash
        ref = estore.put(obj)
        if verdict["passed"]:
            evidence[name] = {"passed": True, "ref": ref, "exit_code": rec.get("exit_code")}
        else:
            reasons.append(f"evidence {name!r} not met: {verdict['reasons']} ({ref})")
    log_ref = estore.put({"task_id": tid, "ledger": boundary.ledger, "denials": boundary.denials,
                          "events": [{"type": e.type, "ts": e.ts, "data": e.data} for e in boundary.events],
                          "provider_outcome": getattr(result, "outcome", None), "error": error})
    if not reasons and evidence:
        evidence["execution_log"] = {"passed": True, "ref": log_ref}
        to = "review-needed" if pl.requires_review(task) else "verified"
        step(tid, to, evidence=evidence, reason=f"real execution evidence ({log_ref})")
        return "ok"
    sandbox.reset_to(start_sha)
    step(tid, "failed", reason="; ".join(reasons)[:900] + f" log={log_ref}")
    return "failed"
