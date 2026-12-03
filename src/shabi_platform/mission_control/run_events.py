"""Adapter: an execution-runner result (``execution.runner.execute_plan`` return value, saved as JSON) -> Mission Control events.

The events are appended through ``MissionControlStore.ingest`` (validated, redacted, hash-chained and HMAC-signed by the event log).
Nothing is invented and NOTHING CLAIMED IS TRUSTED (round 8): ``load_verified_run`` loads the run through a SIGNED, strict
``PlanStore`` and re-checks the persisted evidence exactly like the runner's resume (resolvable, signed, bound to plan/task/
definition/repo), and ``events_from_verified_plan`` derives the verdict itself from the verified task states. A result JSON
(unsigned, hand-editable) is never ingested directly: its ``status``/``source`` labels are not copied. No usage/percentage values.
The runner itself does not call this module; ingestion is an explicit operator step (``shabi mission-control ingest-run``).
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from .config import McError

TASK_STATES = {"planned", "running", "blocked", "failed", "review-needed", "verified", "completed", "cancelled"}
_ID = re.compile(r"[^A-Za-z0-9._-]+")


def _eid(run_id: str, *parts: Any) -> str:
    h = hashlib.sha256("|".join([run_id, *map(str, parts)]).encode("utf-8")).hexdigest()[:24]
    return f"run-{h}"


def _safe_id(value: Any, fallback: str) -> str:
    s = _ID.sub("-", str(value or "")).strip("-.")[:100]
    return s if s and re.match(r"^[A-Za-z0-9]", s) else fallback


def derive_status(plan: Mapping[str, Any]) -> str:
    """Verdict computed from the VERIFIED task states only (never copied from a claimed result)."""
    states = [t.get("state") for t in plan.get("tasks") or [] if isinstance(t, Mapping)]
    if plan.get("cancelled") or "cancelled" in states:
        return "CANCELLED"
    if states and all(s in ("verified", "completed") for s in states):
        return "ALL_TASKS_VERIFIED"
    if "failed" in states:
        return "FAILED"
    if "review-needed" in states:
        return "REVIEW_NEEDED"
    return "INCOMPLETE"


def load_verified_run(state_dir: Any, plan_id: str, repo: Any) -> dict:
    """Load a run's plan the way the runner resumes it: signed ``PlanStore`` (strict approvals), then every done/review-needed
    task's evidence must resolve in the run's evidence store, carry a valid runner signature and be bound to this plan, task,
    definition and repository tree. Any problem raises ``McError`` (nothing is ingested)."""
    from pathlib import Path
    from .. import plan_lifecycle as pl
    from ..execution import trust as trust_mod
    from ..execution.evidence import EvidenceStore
    from ..execution.runner import _persisted_evidence_problems
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(plan_id))[:60]
    run_root = Path(state_dir) / "runs" / safe
    path = run_root / "plan.json"
    if not path.is_file():
        raise McError(f"no persisted run for plan {plan_id!r} under {run_root}")
    try:
        plan = pl.PlanStore(path, strict_approvals=True, sign=True).load()
    except (pl.PlanError, OSError, ValueError) as exc:
        raise McError(f"run is not verifiable (signed plan load failed): {exc}") from None
    if plan.get("id") != plan_id:
        raise McError("persisted plan id differs from the requested plan id")
    try:
        ident = trust_mod.repo_identity(repo) if repo else None
    except Exception as exc:  # noqa: BLE001 - an unestablishable identity means the evidence cannot be bound
        raise McError(f"repository identity cannot be established: {exc}") from None
    problems = _persisted_evidence_problems(plan, EvidenceStore(run_root / "evidence"), ident)
    problems += pl.verify_plan_approvals(plan, None, evidence_store=EvidenceStore(run_root / "evidence"))
    if problems:
        raise McError("run evidence does not verify; nothing ingested: " + "; ".join(problems[:5]))
    return plan


def events_from_verified_plan(plan: Mapping[str, Any], *, project_id: str, run_id: str, now: datetime | None = None) -> list[dict]:
    """Events for a plan returned by ``load_verified_run``; the verdict is DERIVED (``derive_status``), the source is fixed."""
    result = {"status": derive_status(plan), "tasks": {str(t["id"]): t.get("state") for t in plan.get("tasks") or []},
              "plan": {"tasks": [{"id": t.get("id"), "title": t.get("title")} for t in plan.get("tasks") or []]},
              "errors": [], "ran": False}
    events = events_from_run_result(result, project_id=project_id, run_id=run_id, now=now, _source="plan-store-verified")
    return events


def events_from_run_result(result: Mapping[str, Any], *, project_id: str, run_id: str, now: datetime | None = None,
                           _source: str = "execution-runner") -> list[dict]:
    """Deterministic event list (same input -> same event_ids, so re-ingesting a run is idempotent). UNVERIFIED mapping of a
    result mapping: operators must go through ``load_verified_run`` + ``events_from_verified_plan`` (the CLI does)."""
    if not isinstance(result, Mapping) or "status" not in result or not isinstance(result.get("tasks"), Mapping):
        raise McError("not an execution result: expected a mapping with 'status' and 'tasks'")
    sid = _safe_id(run_id, "run")
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = {"schema_version": 1, "project_id": project_id, "session_id": sid, "source": _source, "ts": ts}
    prov = result.get("provider") if isinstance(result.get("provider"), Mapping) else {}
    events = [{**base, "event_id": _eid(sid, "start"), "type": "session.start",
               "attributes": {"agent": str(prov.get("name") or "unknown")[:200], "profile": str(prov.get("kind") or "unknown")[:100]}}]
    titles = {}
    plan = result.get("plan")
    if isinstance(plan, Mapping):
        for t in plan.get("tasks") or []:
            if isinstance(t, Mapping) and t.get("id"):
                titles[str(t["id"])] = str(t.get("title") or "")[:1000]
    for tid, state in sorted(result["tasks"].items()):
        task = _safe_id(tid, "task")
        attrs: dict[str, Any] = {"state": state if state in TASK_STATES else "blocked"}
        if titles.get(str(tid)):
            attrs["title"] = titles[str(tid)]
        if state not in TASK_STATES:
            attrs["message"] = f"unrecognised runner state {str(state)[:80]!r}; shown as blocked"
        events.append({**base, "event_id": _eid(sid, "task", task), "type": "task.state", "task_id": task, "attributes": attrs})
    for i, err in enumerate(result.get("errors") or []):
        events.append({**base, "event_id": _eid(sid, "error", i), "type": "error", "attributes": {"error_class": "RunnerError", "message": str(err)[:1000]}})
    for key in ("final_patch",):
        ref = result.get(key)
        if isinstance(ref, str) and ref:
            events.append({**base, "event_id": _eid(sid, "evidence", key), "type": "evidence", "attributes": {"evidence_ref": ref[:200]}})
    events.append({**base, "event_id": _eid(sid, "end"), "type": "session.end",
                   "attributes": {"verdict": str(result.get("status"))[:100], "ran": bool(result.get("ran"))}})
    return events
