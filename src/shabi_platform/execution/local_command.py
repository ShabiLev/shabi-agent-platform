"""Deterministic reference provider (kind ``deterministic-reference``).

This is NOT an AI agent. It executes, in order, only the argv lists the plan
declares in ``task["commands"]`` -- each one authorized by ``ToolBoundary`` --
for example ``git apply fix.patch`` or ``python -m pytest``. It exists so the
whole execution/evidence pipeline can be exercised for real, deterministically,
with no model, no network and no quota.
"""
from __future__ import annotations

from .boundary import ToolBoundary
from .provider import (CONNECTED, NOT_CONNECTED, Capabilities, ExecutionEvent, ExecutionResult,
                       StatusReport, TaskBrief, now)


def run_declared_commands(brief: TaskBrief, boundary: ToolBoundary) -> tuple[str, str]:
    """Run each declared command through the boundary. Returns (outcome, message)."""
    for spec in brief.commands:
        res = boundary.run_command(spec["argv"])
        if not res.allowed:
            return "denied", f"boundary denied {spec.get('name') or spec['argv'][0]}: {res.reason}"
        rec = res.record
        if rec.get("cancelled"):
            return "cancelled", "cancelled while running a command"
        if rec.get("timed_out"):
            return "timeout", f"command {spec.get('name')} timed out"
        if rec.get("output_limit_exceeded"):
            return "failed", f"command {spec.get('name')} exceeded the output cap"
        if rec.get("error"):
            return "error", str(rec["error"])
        if spec.get("expect", "zero") == "zero" and rec.get("exit_code") != 0:
            return "failed", f"command {spec.get('name')} exited {rec.get('exit_code')}"
    return "completed", "all declared commands ran"


class LocalCommandProvider:
    kind = "deterministic-reference"

    def __init__(self, name: str, spec: dict, *, state_dir=None, allow_paid_model_usage: bool = False):
        self.name = name
        self.spec = spec

    def status(self) -> StatusReport:
        if not self.spec.get("enabled"):
            return StatusReport(NOT_CONNECTED, "disabled in config/execution.yaml")
        return StatusReport(CONNECTED, "deterministic reference provider: runs only boundary-authorized declared "
                                       "argv lists; it is not an AI agent",
                            {"is_ai_agent": False})

    def capabilities(self) -> Capabilities:
        return Capabilities(edit_files=True, run_commands=True, network=False, delegation=False,
                            enforcement="boundary", is_ai_agent=False)

    def execute(self, task_brief: TaskBrief, sandbox, boundary: ToolBoundary) -> ExecutionResult:
        started = now()
        events = [ExecutionEvent("started", started, {"provider": self.name, "task": task_brief.task_id})]
        outcome, message = run_declared_commands(task_brief, boundary)
        finished = now()
        events += boundary.events
        events.append(ExecutionEvent("finished", finished, {"outcome": outcome}))
        last = boundary.ledger[-1].get("exit_code") if boundary.ledger else None
        return ExecutionResult(outcome, events, started, finished, last, message)
