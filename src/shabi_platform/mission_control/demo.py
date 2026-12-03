"""Built-in DEMO fixture data. Only ever served when the operator passes ``--demo``; every response carries
``mode: DEMO`` and the UI shows a persistent banner. It is never written to the event log or mixed with live data."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .store import SourceData

_BASE = datetime(2026, 1, 15, 9, 0, 0, tzinfo=timezone.utc)


def _t(minutes: float) -> str:
    return (_BASE + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ev(n: int, minutes: float, session: str, typ: str, task: str | None = None, **attrs) -> dict:
    e = {"schema_version": 1, "event_id": f"demo-{n:04d}", "ts": _t(minutes), "project_id": "demo", "session_id": session,
         "type": typ, "source": "demo-fixture", "attributes": attrs, "_seq": n}
    if task:
        e["task_id"] = task
    return e


def demo_source() -> SourceData:
    tasks = [
        ("T1", "Design the schema", "planner", [], "verified"),
        ("T2", "Implement the parser", "builder", ["T1"], "verified"),
        ("T3", "Write parser tests", "tester", ["T2"], "running"),
        ("T4", "Security review", "reviewer-a", ["T2"], "review-needed"),
        ("T5", "Wire the CLI", "builder", ["T2", "T3"], "planned"),
        ("T6", "Publish docs", "writer", ["T5"], "blocked"),
    ]
    plan = {"schema_version": 1, "id": "demo-plan", "root": "(demo)", "revision": 7, "cancelled": False, "tasks": [
        {"id": i, "title": title, "owner": owner, "deps": deps, "state": st, "attempts": 1, "max_retries": 2, "risk": "medium",
         "reviewer": "reviewer-a" if i == "T4" else None, "history": [], "evidence": {}} for i, title, owner, deps, st in tasks]}
    plan["tasks"][5]["history"] = [{"from": "planned", "to": "blocked", "actor": "writer", "reason": "waiting for T5", "revision": 6}]
    ev = [
        _ev(1, 0, "demo-s1", "session.start"),
        _ev(2, 1, "demo-s1", "task.state", "T1", state="verified", title="Design the schema"),
        _ev(3, 2, "demo-s1", "tool.call", "T1", tool_name="Read", duration_ms=12),
        _ev(4, 3, "demo-s1", "usage", "T1", usage_status="known", tokens_input=1200, tokens_output=300, cost_usd=0.01),
        _ev(5, 10, "demo-s1", "task.state", "T2", state="running"),
        _ev(6, 11, "demo-s1", "tool.call", "T2", tool_name="Edit", duration_ms=30),
        _ev(7, 12, "demo-s1", "error", "T2", error_class="TestFailure", message="1 failing test"),
        _ev(8, 13, "demo-s1", "retry", "T2", attempt=2),
        _ev(9, 14, "demo-s1", "usage", "T2", usage_status="estimated", tokens_input=5000, tokens_output=900),
        _ev(10, 20, "demo-s1", "session.end"),
        _ev(11, 30, "demo-s2", "session.start"),
        _ev(12, 31, "demo-s2", "task.state", "T3", state="running"),
        _ev(13, 32, "demo-s2", "task.action", "T3", action="running pytest -k parser"),
        _ev(14, 33, "demo-s2", "usage", "T3", usage_status="unavailable"),
        _ev(15, 34, "demo-s2", "checkpoint", "T3", checkpoint_id="demo-cp-1"),
        _ev(16, 35, "demo-s2", "tool.call", "T4", tool_name="Grep", duration_ms=8),
    ]
    src = SourceData(project_id="demo", name="Demo project (fixture)", mode="DEMO", events=ev, plan=plan, plan_status="ok",
                     plan_signature="absent", checkpoints_status="absent", baseline={
                         "plan_id": "demo-plan", "revision": 1, "task_count": 5, "first_seen": _t(0),
                         "fingerprint": "demo-baseline-differs"})
    src.log = {"events": len(ev), "quarantined": 0, "quarantine_reasons": {}, "chain_gaps": 0, "partial_tail": False, "segments": 0,
               "quarantine_sample": [], "last_write": None}
    src.sources = {"events": "demo", "plan": "demo", "runtime": "not-configured", "checkpoints": "not-configured", "backlog": "not-configured"}
    return src
