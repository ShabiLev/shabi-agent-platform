"""Automatic Mission Control emission for LOCAL runs (P1-L-02).

``shabi run --execute`` calls ``emit_local_run`` after the runner returns, so a local run lands in the read model's signed event log
without the operator running ``mission-control ingest-run``. Nothing is trusted from the in-memory result: the run is re-loaded through
the signed ``PlanStore`` with the runner's evidence verification (``load_verified_run``) and the verdict is derived from the verified
task states, exactly like ingest-run. Emission is best-effort and never changes the run's outcome: any problem is returned as
``{"emitted": False, "reason": ...}``. Opt out with ``SHABI_MC_AUTO_EMIT=0``.

NOT covered (B2): a live feed from a native harness session; only runs executed by this platform's own runner are emitted.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from .config import McError

ENV_OPT_OUT = "SHABI_MC_AUTO_EMIT"


def enabled() -> bool:
    return os.environ.get(ENV_OPT_OUT, "1").strip().lower() not in ("0", "false", "no", "off")


def emit_local_run(repo: Any, state_dir: Any, plan_id: Any, *, home: Any = None, project: str | None = None) -> dict:
    if not enabled():
        return {"emitted": False, "reason": f"disabled by {ENV_OPT_OUT}=0"}
    try:
        from .run_events import events_from_verified_plan, load_verified_run
        from .store import MissionControlStore, project_id_for_repo
        plan = load_verified_run(state_dir, str(plan_id), repo)
        pid = project or project_id_for_repo(repo)
        run_id = "run-" + hashlib.sha256(json.dumps(plan, sort_keys=True, default=str).encode()).hexdigest()[:12]
        events = events_from_verified_plan(plan, project_id=pid, run_id=run_id)
        res = MissionControlStore(home).ingest(pid, events)
        return {"emitted": True, "project": pid, "run_id": run_id, "events": len(events), "result": res}
    except (McError, OSError, ValueError, KeyError) as exc:
        return {"emitted": False, "reason": f"{type(exc).__name__}: {str(exc)[:300]}"}
