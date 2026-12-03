"""Dependency-aware parallel scheduler over a persisted plan (spec D4 / A1-02).

Per task: its own git worktree (created from the CURRENT integration commit, so dependants see
their dependencies' verified results) and its own runner sandbox, executed by the existing
``execution.runner.execute_plan`` with whatever provider the caller supplies. Scheduling is
wave based and therefore deterministic:

1. ready set = planned tasks whose dependencies are all verified;
2. a wave takes ready tasks in plan order, never two whose footprints (allowed paths or declared
   artifacts/ports/databases) conflict, at most ``max_parallel_implementers`` (default 2);
   deferred tasks are SERIALIZED into a later wave and the reason is reported;
3. the wave runs concurrently; results are integrated in task-id order as PATCHES into a
   tool-owned integration worktree/branch (``git apply --check`` first; a patch that does not
   apply marks the task ``conflict`` and blocks its dependants).

Nothing is merged into the user's branch or pushed: the output is an integration branch plus a
combined patch for normal reviewed Git operations. With a provider that is not CONNECTED nothing
is created or run (NOT_CONNECTED). A task that needs independent review stops at
``review-needed`` and is NOT integrated.
"""
from __future__ import annotations

import copy
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Mapping

from .. import plan_lifecycle as pl
from ..execution import runner as rn
from ..execution import trust as trust_mod
from ..execution.provider import CONNECTED, load_execution_config
from ..execution.sandbox import Sandbox, SandboxError, git as sb_git
from .checkpoint import checkpoint_on
from .common import EngineeringError, git, load_config, out, sha256_bytes
from .worktrees import WorktreeConflictError, WorktreeManager, detect_conflicts, footprint


UNISOLATED = "unisolated"                 # ran, met expectations, but only self-reported by the target code
ACCEPTED_UNISOLATED = "unisolated-accepted"  # same, integrated because the caller passed accept_unisolated=True
TRUST_SELF = "target_code_self_reported"


class ParallelError(EngineeringError):
    pass


def ready_tasks(plan: Mapping[str, Any], states: Mapping[str, str] | None = None) -> list[str]:
    """Task ids ready to run (planned, all deps verified/completed), in dependency/plan order."""
    states = dict(states) if states is not None else {t["id"]: t["state"] for t in plan["tasks"]}
    order = pl._topological(plan)
    ready = []
    for tid in order:
        t = pl._task(plan, tid)
        if states[tid] == "planned" and all(states[d] in pl.DONE or states[d] == ACCEPTED_UNISOLATED
                                           for d in t.get("deps") or []):
            ready.append(tid)
    return ready


def select_wave(plan: Mapping[str, Any], ready: list[str], max_parallel: int,
                kinds=("artifacts", "ports", "databases")) -> tuple[list[str], list[dict]]:
    """Greedy collision-free subset of ``ready`` (<= max_parallel) and the deferred conflicts."""
    chosen: list[str] = []
    fps: dict[str, dict] = {}
    deferred: list[dict] = []
    for tid in ready:
        fps[tid] = footprint(pl._task(plan, tid), kinds)
        clashes = [c for other in chosen for c in detect_conflicts(fps[tid], fps[other])]
        if clashes:
            deferred.append({"task": tid, "reason": clashes[0]["reason"], "conflicts_with": sorted({c["b"] for c in clashes})})
            continue
        if len(chosen) >= max_parallel:
            deferred.append({"task": tid, "reason": f"max_parallel_implementers={max_parallel} reached"})
            continue
        chosen.append(tid)
    return chosen, deferred


class ParallelScheduler:
    def __init__(self, repo: str | os.PathLike, state_root: str | os.PathLike, provider, *,
                 config: Mapping[str, Any] | None = None, execution_config: Mapping[str, Any] | None = None,
                 worktree_config: Mapping[str, Any] | None = None, max_parallel: int | None = None,
                 classification: str | None = None, adapter: str | None = None):
        pcfg = dict(config) if config is not None else load_config("engineering.yaml", "parallel")
        self.hard_cap = int(pcfg.get("max_hard_cap", 8))
        mp = max_parallel if max_parallel is not None else int(pcfg.get("max_parallel_implementers", 2))
        if not isinstance(mp, int) or isinstance(mp, bool) or mp < 1:
            raise ParallelError("max_parallel must be a positive integer")
        self.max_parallel = min(mp, self.hard_cap)
        self.repo = os.path.realpath(str(repo))
        self.state_root = Path(os.path.realpath(str(state_root)))
        self.provider = provider
        self.exec_cfg = dict(execution_config) if execution_config is not None else load_execution_config()
        wcfg = dict(worktree_config) if worktree_config is not None else dict(load_config("worktrees.yaml"))
        wcfg["max_concurrent_worktrees"] = max(int(wcfg.get("max_concurrent_worktrees", 4)), self.max_parallel + 1)
        self.wcfg = wcfg
        self.classification = classification
        self.adapter = adapter  # consumed by WorktreeManager (native_worktrees.select_strategy)
        self.peak_concurrency = 0
        self._running = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ public
    def run(self, plan: Mapping[str, Any], *, cancel_token: rn.CancelToken | None = None,
            approvals: Mapping[str, Mapping[str, Any]] | None = None, authority=None,
            accept_unisolated: bool = False, accept_untrusted_code: bool = False,
            budget_pressure: Callable[[], Mapping[str, Any]] | None = None) -> dict:
        """``budget_pressure`` (P1-P-08) is called before every wave and must return an ``observability.ledger_cost.budget_pressure``
        decision. TIGHT lowers the wave size per its ``reduce_parallelism`` action; EXHAUSTED writes a checkpoint plus a redacted
        handoff (trigger ``budget_exhausted``) and STOPS scheduling: no further wave starts, finished work stays integrated, the
        result is INCOMPLETE with ``budget_stop`` naming the checkpoint. UNKNOWN or a failing callable assumes no pressure (never a guess).

        ``accept_untrusted_code`` is the operator's explicit consent to run code from a repository (or an integration
        tree) that is not operator-trusted, or from an agent-kind provider. Default False: such tasks are
        BLOCKED_BY_POLICY by the runner and nothing runs (the same default-deny as ``shabi run``)."""
        errs = pl.validate_plan(plan)
        if errs:
            return {"status": rn.INVALID, "errors": errs, "ran": False, "tasks": {}}
        st = self.provider.status()
        if st.status != CONNECTED:
            return {"status": st.status, "ran": False, "tasks": {t["id"]: "planned" for t in plan["tasks"]}, "errors": [],
                    "message": f"provider {self.provider.name} is {st.status}: {st.reason}. No worktree was created, "
                               "no task was executed."}
        if not accept_untrusted_code:
            # fail early, before any worktree exists, with the same reasons the runner would give per task
            reasons = []
            ok, why = trust_mod.is_trusted(self.repo)
            if not ok:
                reasons.append(f"repository is not operator-trusted ({why})")
            if getattr(self.provider, "kind", None) != "deterministic-reference":
                reasons.append(f"provider kind {getattr(self.provider, 'kind', None)!r} runs or writes agent-authored code")
            if reasons:
                return {"status": rn.BLOCKED_BY_POLICY, "ran": False, "errors": reasons,
                        "tasks": {t["id"]: "planned" for t in plan["tasks"]},
                        "message": "untrusted code is refused by default; nothing was run. Pass accept_untrusted_code=True only "
                                   "if you accept: " + rn.UNTRUSTED_WARNING}
        plan = copy.deepcopy(dict(plan))
        try:
            mgr = WorktreeManager(self.repo, self.state_root / "worktrees", config=self.wcfg, adapter=self.adapter)
            integ = mgr.create("__integration__", "parallel-scheduler")
        except EngineeringError as exc:  # e.g. dirty user repo: refuse loudly, touch nothing
            return {"status": rn.INVALID, "ran": False, "errors": [str(exc)], "tasks": {t["id"]: "planned" for t in plan["tasks"]}}
        integ_head = integ["base_sha"]
        base_sha = integ["base_sha"]
        states = {t["id"]: t["state"] for t in plan["tasks"]}
        info: dict[str, dict] = {t["id"]: {"state": states[t["id"]]} for t in plan["tasks"]}
        waves: list[dict] = []
        serialized: list[dict] = []
        run_dir = self.state_root / "runs" / str(plan["id"]).replace("/", "_")
        wave_no = 0
        cancelled = False
        wave_cap = self.max_parallel
        budget_stop: dict | None = None
        budget_log: list[dict] = []
        while True:
            if cancel_token is not None and cancel_token.is_set():
                cancelled = True
                break
            if budget_pressure is not None:
                try:
                    bp = dict(budget_pressure())
                except Exception as exc:  # unknown pressure is never guessed; recorded, not swallowed silently
                    bp = {"status": "UNKNOWN", "error": f"{type(exc).__name__}: {exc}"}
                budget_log.append({"wave": wave_no + 1, "status": bp.get("status"), "ratio": bp.get("ratio")})
                if bp.get("status") == "EXHAUSTED":
                    budget_stop = self._budget_stop(plan, states, bp, mgr)
                    break
                if bp.get("status") == "TIGHT":
                    for a in bp.get("actions") or []:
                        if a.get("action") == "reduce_parallelism" and isinstance(a.get("to"), int) and a["to"] >= 1:
                            wave_cap = min(wave_cap, a["to"])
            self._propagate_blocked(plan, states, info)
            ready = ready_tasks(plan, states)
            if not ready:
                break
            wave, deferred = select_wave(plan, ready, wave_cap, mgr.kinds)
            wave_no += 1
            for d in deferred:
                serialized.append({**d, "wave": wave_no})
            results = self._run_wave(plan, wave, mgr, integ_head, run_dir, cancel_token, approvals, authority, info,
                                     accept_untrusted_code)
            integ_head = self._integrate(mgr, integ, wave, results, states, info, integ_head, accept_unisolated)
            waves.append({"wave": wave_no, "tasks": list(wave), "deferred": [d["task"] for d in deferred]})
        self._propagate_blocked(plan, states, info)
        mgr.mark_done(integ["id"])
        patch = mgr.export_patch(integ["id"])
        values = set(states.values())
        unisolated = {UNISOLATED, ACCEPTED_UNISOLATED} & values
        policy_blocked = any(i.get("policy_blocked") for i in info.values())
        if cancelled:
            status = rn.CANCELLED
        elif budget_stop is not None and not ({"failed", "conflict"} & values):
            status = rn.INCOMPLETE  # stopped for budget: never reported as verified, resumable from the checkpoint
        elif "failed" in values or "conflict" in values:
            status = rn.FAILED
        elif policy_blocked:
            status = rn.BLOCKED_BY_POLICY  # some task was refused by default-deny; never reported as a success
        elif unisolated and "review-needed" not in values:
            status = rn.EXECUTED_UNISOLATED  # never reported as verified success
        elif values <= pl.DONE:
            status = rn.EXECUTED_VERIFIED
        elif "review-needed" in values:
            status = rn.REVIEW_NEEDED
        else:
            status = rn.INCOMPLETE
        return {"status": status, "ran": True, "errors": [], "tasks": states, "task_info": info, "waves": waves,
                "serialized": serialized, "max_parallel": self.max_parallel, "peak_concurrency": self.peak_concurrency,
                "budget_stop": budget_stop, "budget_log": budget_log, "effective_max_parallel": wave_cap,
                "integration": {"worktree_id": integ["id"], "branch": integ["branch"], "path": integ["path"],
                                "base_sha": base_sha, "head_sha": patch["head_sha"],
                                "patch_sha256": patch["patch_sha256"], "patch": patch["patch"],
                                "trust": TRUST_SELF if ACCEPTED_UNISOLATED in values else "verified-only"},
                "provider": {"name": self.provider.name, "kind": self.provider.kind, "status": st.status}}

    # ------------------------------------------------------------------ internals
    def _budget_stop(self, plan, states, bp, mgr) -> dict:
        """Persist a checkpoint + handoff for the EXHAUSTED decision; the record names what was left pending."""
        snapshot = {**plan, "tasks": [{**t, "state": states[t["id"]]} for t in plan["tasks"]]}
        pending = [tid for tid, s in states.items() if s in ("planned", "blocked")]
        try:
            res = checkpoint_on("budget_exhausted", self.repo, self.state_root, plan=snapshot,
                                next_action="operator decision required: authorized quota is insufficient; do not purchase, bypass or switch provider/account",
                                gates={"budget": "EXHAUSTED", "mandatory_gates": "PENDING"},
                                budget={"status": str(bp.get("status")), "ratio": str(bp.get("ratio"))})
        except EngineeringError as exc:
            return {"stopped": True, "checkpoint": None, "error": str(exc), "pending": pending}
        return {"stopped": True, "checkpoint": res["path"], "handoff": res["handoff"], "checkpoint_id": res["id"], "pending": pending,
                "ratio": bp.get("ratio")}

    @staticmethod
    def _propagate_blocked(plan, states, info) -> None:
        changed = True
        while changed:
            changed = False
            for t in plan["tasks"]:
                tid = t["id"]
                if states[tid] != "planned":
                    continue
                bad = [d for d in t.get("deps") or [] if states[d] in ("failed", "conflict", "blocked", "review-needed",
                                                                        "cancelled", UNISOLATED)]
                if bad:
                    states[tid] = "blocked"
                    info[tid] = {"state": "blocked", "reason": f"dependency not verified: {bad}"}
                    changed = True

    def _run_wave(self, plan, wave, mgr, integ_head, run_dir, cancel_token, approvals, authority, info,
                  accept_untrusted_code=False) -> dict[str, dict]:
        handles: dict[str, dict] = {}
        for tid in wave:
            task = pl._task(plan, tid)
            try:
                handles[tid] = mgr.create(tid, str(task.get("owner") or "implementer"), base_sha=integ_head,
                                          allowed_paths=task.get("allowed_paths") or [],
                                          declarations=task.get("conflict_declarations"), allow_dirty_source=True)
            except WorktreeConflictError as exc:  # cannot happen inside a wave; reported, never ignored
                info[tid] = {"state": "failed", "reason": f"worktree conflict: {exc}"}
        results: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=max(1, len(handles))) as pool:
            futures = {tid: pool.submit(self._run_task, plan, tid, h, run_dir, cancel_token, approvals, authority,
                                 accept_untrusted_code)
                       for tid, h in handles.items()}
            for tid in sorted(futures):
                try:
                    results[tid] = futures[tid].result()
                except Exception as exc:  # recorded, never swallowed
                    results[tid] = {"status": rn.FAILED, "error": f"{type(exc).__name__}: {exc}", "patch": b""}
        for tid, h in handles.items():
            results[tid]["worktree"] = h
        return results

    def _run_task(self, plan, tid, handle, run_dir, cancel_token, approvals, authority,
                  accept_untrusted_code=False) -> dict:
        with self._lock:
            self._running += 1
            self.peak_concurrency = max(self.peak_concurrency, self._running)
        try:
            task = copy.deepcopy(pl._task(plan, tid))
            task["deps"] = []
            sub = pl.new_plan(f"{plan['id']}-{tid}", handle["path"], [task])
            tdir = run_dir / "runs" / tid  # mirrors the runner layout: <state>/runs/<id>/ next to <state>/sandboxes/
            store = pl.PlanStore(tdir / "plan.json", sign=True)  # done-state claims need a signed store (plan_lifecycle trust basis)
            res = rn.execute_plan(sub, self.provider, store, authority, cancel_token, repo=handle["path"],
                                  state_dir=run_dir, config=self.exec_cfg, approvals=approvals,
                                  classification=self.classification, keep_sandbox=True, allow_dirty_source=False,
                                  accept_untrusted_code=accept_untrusted_code)
            patch = b""
            if res["status"] in (rn.EXECUTED_VERIFIED, rn.REVIEW_NEEDED, *rn.SELF_REPORTED_STATUSES):
                patch = self._collect_patch(tdir, run_dir)
            return {"status": res["status"], "runner": {k: res.get(k) for k in ("status", "errors", "tasks")},
                    "patch": patch, "tdd_validation": res.get("tdd_validation")}
        finally:
            with self._lock:
                self._running -= 1

    @staticmethod
    def _collect_patch(tdir: Path, state_dir: Path) -> bytes:
        run = rn._read_run(tdir / "run.json")  # signed run record: unsigned/edited reads as empty
        rd = run.get("sandbox_run_dir")
        if not rd:
            return b""
        try:
            sb = Sandbox.reopen(rd, state_dir / "sandboxes")
            sb.snapshot()
            # --no-ext-diff: W1's hardened git config sets diff.external= (empty), which makes a plain `git diff`
            # fail on git 2.45 ("cannot spawn"); Sandbox.diff_patch() is affected, so diff here explicitly
            patch = sb_git(["diff", "--binary", "--no-ext-diff", sb.base_sha, "HEAD"], sb.work_dir).stdout
            sb.cleanup()
            return patch
        except SandboxError:
            return b""

    def _integrate(self, mgr, integ, wave, results, states, info, integ_head, accept_unisolated=False) -> str:
        for tid in sorted(wave):
            r = results.get(tid)
            if r is None:
                continue
            h = r.get("worktree")
            status = r["status"]
            entry: dict[str, Any] = {"runner_status": status, "wave_worktree": h["id"] if h else None}
            unis = status in rn.SELF_REPORTED_STATUSES  # includes EXECUTED_ISOLATED_SELF_REPORTED (host-safe, still self-reported)
            if unis and not accept_unisolated:
                states[tid] = UNISOLATED
                entry.update(state=UNISOLATED, trust=TRUST_SELF, patch_sha256=sha256_bytes(r["patch"]),
                             reason="evidence is only self-reported by the target code (repo not operator-trusted, no "
                                    "isolation attestation); NOT integrated. Operator: trust the repo, or pass accept_unisolated=True")
            elif status == rn.EXECUTED_VERIFIED or unis:
                patch = r["patch"]
                if unis:
                    entry["trust"] = TRUST_SELF
                entry["patch_sha256"] = sha256_bytes(patch)
                if patch:
                    ok, why = self._apply(mgr, integ, patch)
                    if not ok:
                        states[tid] = "conflict"
                        entry.update(state="conflict", reason=f"patch does not apply to the integration branch: {why}")
                        info[tid] = entry
                        self._finish_worktree(mgr, h, None)
                        continue
                    integ_head = mgr.commit_work(integ["id"], f"integrate {tid}")
                    self._apply(mgr, h, patch)
                    mgr.commit_work(h["id"], f"task {tid}")
                    entry["branch"] = h["branch"]
                states[tid] = ACCEPTED_UNISOLATED if unis else "verified"
                entry["state"] = states[tid]
                entry["integrated_head"] = integ_head
            elif status == rn.REVIEW_NEEDED:
                states[tid] = "review-needed"
                entry.update(state="review-needed", patch_sha256=sha256_bytes(r["patch"]),
                             reason="independent review required; result NOT integrated")
            elif status == rn.CANCELLED:
                states[tid] = "cancelled"
                entry.update(state="cancelled")
            elif status == rn.BLOCKED_BY_POLICY:
                states[tid] = "blocked"
                entry.update(state="blocked", policy_blocked=True,
                             reason="refused by default-deny (untrusted code); pass accept_untrusted_code=True to override",
                             errors=(r.get("runner") or {}).get("errors"))
            else:
                states[tid] = "failed"
                entry.update(state="failed", reason=r.get("error") or f"runner status {status}",
                             errors=(r.get("runner") or {}).get("errors"))
            info[tid] = entry
            self._finish_worktree(mgr, h, entry.get("branch"))
        return integ_head

    @staticmethod
    def _apply(mgr, h, patch: bytes) -> tuple[bool, str]:
        chk = git(["apply", "--check", "--binary", "-"], h["path"], check=False, input_bytes=patch)
        if chk.returncode != 0:
            return False, chk.stderr.decode("utf-8", "replace").strip()[:300]
        git(["apply", "--binary", "-"], h["path"], input_bytes=patch)
        return True, ""

    @staticmethod
    def _finish_worktree(mgr, h, branch) -> None:
        if not h:
            return
        try:
            mgr.mark_done(h["id"])
            mgr.remove(h["id"], retain_branch=bool(branch), discard_unmerged=False)
        except EngineeringError:
            pass  # retained (dirty/unmerged): never forced
