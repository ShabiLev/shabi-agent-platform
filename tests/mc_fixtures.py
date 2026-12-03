"""Shared Mission Control test fixtures: a REAL store home with a real persisted plan, evidence objects and
signed/hash-chained ingested events. Nothing here is mocked; the server under test reads these files."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution.evidence import EvidenceStore
from shabi_platform.mission_control.store import MissionControlStore


def ts(offset_s: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_s)).strftime("%Y-%m-%dT%H:%M:%SZ")


def ev(n, typ, task=None, *, project="alpha", session="s1", when=None, **attrs):
    e = {"schema_version": 1, "event_id": f"{project}-e{n}", "ts": when or ts(-300 + n), "project_id": project, "session_id": session,
         "type": typ, "source": "test", "attributes": attrs}
    if task:
        e["task_id"] = task
    return e


def make_plan(path: Path, *, title_t1="Design the schema", states=("verified", "running", "planned")) -> pl.PlanStore:
    """Persist a 3-task plan (T1 <- T2 <- T3) with real, hash-verifiable evidence for verified tasks."""
    estore = EvidenceStore(path.parent / "evidence")
    store = pl.PlanStore(path, evidence_store=estore)  # done-state claims need a resolvable evidence store (plan_lifecycle trust basis)
    tasks = []
    for i, (tid, deps) in enumerate((("T1", []), ("T2", ["T1"]), ("T3", ["T2"]))):
        tasks.append({"id": tid, "title": title_t1 if tid == "T1" else f"Task {tid}", "owner": f"owner-{tid}", "risk": "low", "deps": deps,
                      "acceptance_criteria": ["works"], "expected_evidence": ["run"]})
    plan = pl.new_plan("plan-1", str(path.parent / "root"), tasks)
    store.save(plan, expected_revision=None)
    cur = plan
    for tid, state in zip(("T1", "T2", "T3"), states):
        if state in ("running", "verified"):
            cur2 = pl.transition_task(cur, tid, "running", expected_revision=cur["revision"], actor=f"owner-{tid}")
            store.save(cur2, expected_revision=cur["revision"])
            cur = cur2
        if state == "verified":
            ref = estore.put({"task": tid, "passed": True, "executed_sha": "a" * 40})
            cur2 = pl.transition_task(cur, tid, "verified", expected_revision=cur["revision"], actor=f"owner-{tid}",
                                      evidence={"run": {"ref": ref, "passed": True}}, evidence_store=estore)
            store.save(cur2, expected_revision=cur["revision"])
            cur = cur2
    return store


def make_home(tmp_path: Path, *, with_plan: bool = True, events: bool = True, project: str = "alpha", config=None) -> MissionControlStore:
    home = tmp_path / "mc-home"
    store = MissionControlStore(home, config=config)
    fields = {"name": project.title()}
    if with_plan:
        make_plan(tmp_path / "run" / "plan.json")
        fields["plan"] = str(tmp_path / "run" / "plan.json")
    store.registry.register(project, **fields)
    if events:
        store.ingest(project, [
            ev(1, "session.start", project=project),
            ev(2, "task.state", "T2", project=project, state="running"),
            ev(3, "task.action", "T2", project=project, action="running the parser tests"),
            ev(4, "tool.call", "T2", project=project, tool_name="Edit", duration_ms=12),
            ev(5, "tool.call", "T2", project=project, tool_name="Bash", error_class="Timeout"),
            ev(6, "error", "T2", project=project, error_class="TestFailure", message="1 failed"),
            ev(7, "retry", "T2", project=project, attempt=2),
            ev(8, "usage", "T2", project=project, usage_status="known", tokens_input=100, tokens_output=50, cost_usd=0.002),
            ev(9, "usage", "T3", project=project, usage_status="estimated", tokens_input=900),
            ev(10, "usage", "T1", project=project, usage_status="unavailable"),
            ev(11, "vcs", "T2", project=project, sha="b" * 40, pr="PR-12", ci="passed"),
        ])
    return store


def wait_for(pred, timeout=5.0, step=0.02):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    return False
