"""P1-L-02: a REAL execution-runner result is ingested as signed Mission Control events and appears in the read model."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from execution_fixtures import make_repo, needs_git, red_green_plan

from shabi_platform import mission_control_cli as cli
from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import load_execution_config
from shabi_platform.execution.runner import EXECUTED_VERIFIED, execute_plan
from shabi_platform.mission_control.config import McError
from shabi_platform.mission_control.run_events import events_from_run_result
from shabi_platform.mission_control.store import MissionControlStore

pytestmark = needs_git


@pytest.fixture()
def real_result(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    spec = load_execution_config()["providers"]["local_command"]
    prov = LocalCommandProvider("local_command", spec)
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)
    res = execute_plan(red_green_plan(repo), prov, store, repo=repo, state_dir=tmp_path / "state", accept_untrusted_code=True)
    assert res["ran"] is True
    res = dict(res)
    res["_repo"], res["_state"] = str(repo), str(tmp_path / "state")  # where the signed run lives (only a pointer, never trusted)
    return res


def _ns(tmp_path, file, project="runproj", run_id=None, *, real=None, plan_id=None):
    """ingest-run now VERIFIES the run: it needs the runner state dir and the repo (round 8)."""
    return argparse.Namespace(home=str(tmp_path / "mc"), demo=False, file=str(file), project=project, run_id=run_id,
                              plan_id=plan_id, state_dir=(real or {}).get("_state"), repo=(real or {}).get("_repo"))


def test_real_runner_result_appears_in_the_read_model_with_the_runner_status_verbatim(tmp_path, real_result):
    f = tmp_path / "result.json"
    f.write_text(json.dumps(real_result, default=str), encoding="utf-8")
    assert cli.cmd_ingest_run(_ns(tmp_path, f, real=real_result)) == 0
    store = MissionControlStore(tmp_path / "mc")
    model = store.model("runproj")
    assert model is not None
    tasks = model.list_tasks()
    ids = {t["id"] for t in tasks["items"]}
    assert ids == set(real_result["tasks"]) and ids
    assert {t["id"]: t["state"] for t in tasks["items"]} == {k: v for k, v in real_result["tasks"].items()}
    ev = model.list_events(limit=100)["items"]
    verdicts = [e["attributes"].get("verdict") for e in ev if e["type"] == "session.end"]
    # round 8: the verdict is DERIVED from the verified task states, never copied from the (unsigned) result's status
    assert verdicts == ["ALL_TASKS_VERIFIED"] and verdicts != [real_result["status"]]
    assert {e["source"] for e in ev} == {"plan-store-verified"}
    assert model.summary()["integrity"].get("quarantined", 0) == 0  # every line passed HMAC + hash-chain verification on read


def test_reingesting_the_same_run_is_idempotent(tmp_path, real_result):
    f = tmp_path / "result.json"
    f.write_text(json.dumps(real_result, default=str), encoding="utf-8")
    cli.cmd_ingest_run(_ns(tmp_path, f, run_id="r1", real=real_result))
    n1 = MissionControlStore(tmp_path / "mc").model("runproj").summary()["integrity"]["events"]
    cli.cmd_ingest_run(_ns(tmp_path, f, run_id="r1", real=real_result))
    assert MissionControlStore(tmp_path / "mc").model("runproj").summary()["integrity"]["events"] == n1


def test_no_percentages_or_usage_are_invented(tmp_path, real_result):
    evs = events_from_run_result(real_result, project_id="runproj", run_id="r1")
    assert not any(e["type"] == "usage" for e in evs)
    assert all("percent" not in json.dumps(e).lower() for e in evs)


@pytest.mark.parametrize("bad", [[], {"status": "x"}, {"tasks": {}}, "text"])
def test_non_result_input_is_refused(bad):
    with pytest.raises(McError, match="not an execution result"):
        events_from_run_result(bad, project_id="p", run_id="r")


def test_unknown_task_state_is_shown_as_blocked_not_trusted():
    evs = events_from_run_result({"status": "FAILED", "tasks": {"T1": "weird"}, "errors": ["boom"]}, project_id="p", run_id="r")
    t = next(e for e in evs if e["type"] == "task.state")
    assert t["attributes"]["state"] == "blocked" and "unrecognised" in t["attributes"]["message"]
    assert any(e["type"] == "error" for e in evs)


# ------------------------------------------------------------------ forged / unverifiable results are refused

def _forge(real_result, tmp_path, **changes):
    forged = dict(real_result, **changes)
    f = tmp_path / "forged.json"
    f.write_text(json.dumps(forged, default=str), encoding="utf-8")
    return f


def test_a_forged_result_status_and_source_are_never_copied(tmp_path, real_result):
    f = _forge(real_result, tmp_path, status="EXECUTED_VERIFIED", source="trusted-ci", tasks={k: "completed" for k in real_result["tasks"]})
    assert cli.cmd_ingest_run(_ns(tmp_path, f, real=real_result)) == 0
    ev = MissionControlStore(tmp_path / "mc").model("runproj").list_events(limit=100)["items"]
    assert [e["attributes"].get("verdict") for e in ev if e["type"] == "session.end"] == ["ALL_TASKS_VERIFIED"]
    assert "trusted-ci" not in json.dumps(ev) and all(e["source"] == "plan-store-verified" for e in ev)


def test_a_result_pointing_at_an_unsigned_or_missing_run_is_refused(tmp_path, real_result):
    f = _forge(real_result, tmp_path)
    with pytest.raises(McError, match="--state-dir and --repo"):
        cli.cmd_ingest_run(argparse.Namespace(home=str(tmp_path / "mc"), demo=False, file=str(f), project="p", run_id=None,
                                              plan_id=None, state_dir=None, repo=None))
    ns = _ns(tmp_path, f, real=real_result, plan_id="no-such-plan")
    with pytest.raises(McError, match="no persisted run"):
        cli.cmd_ingest_run(ns)
    assert MissionControlStore(tmp_path / "mc").model("p") is None


def test_an_edited_signed_plan_file_is_refused(tmp_path, real_result):
    f = _forge(real_result, tmp_path)
    plan_path = Path(real_result["_state"]) / "runs" / "e2e-plan" / "plan.json"
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    data["tasks"][0]["owner"] = "mallory"
    plan_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(McError, match="signed plan load failed|signature"):
        cli.cmd_ingest_run(_ns(tmp_path, f, real=real_result))


def test_unsigned_plan_file_is_refused(tmp_path, real_result):
    f = _forge(real_result, tmp_path)
    plan_path = Path(real_result["_state"]) / "runs" / "e2e-plan" / "plan.json"
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    data.pop("_sig", None)
    plan_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(McError, match="signed plan load failed|signature"):
        cli.cmd_ingest_run(_ns(tmp_path, f, real=real_result))


def test_tampered_evidence_object_is_refused(tmp_path, real_result):
    f = _forge(real_result, tmp_path)
    ev_dir = Path(real_result["_state"]) / "runs" / "e2e-plan" / "evidence"
    objs = [p for p in ev_dir.rglob("*") if p.is_file()]
    assert objs
    for p in objs:
        p.write_bytes(p.read_bytes() + b" ")
    with pytest.raises(McError, match="does not verify|not backed|unresolvable"):
        cli.cmd_ingest_run(_ns(tmp_path, f, real=real_result))


def test_a_different_repository_cannot_vouch_for_the_run(tmp_path, real_result):
    f = _forge(real_result, tmp_path)
    other = make_repo(tmp_path / "other", trusted=False)
    ns = _ns(tmp_path, f, real=real_result)
    ns.repo = str(other)
    (Path(str(other)) / "extra.txt").write_text("different tree", encoding="utf-8")
    import subprocess
    subprocess.run(["git", "-C", str(other), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(other), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], check=True, capture_output=True)
    with pytest.raises(McError, match="does not verify|stale state"):
        cli.cmd_ingest_run(ns)


def test_derive_status_uses_verified_task_states_only():
    from shabi_platform.mission_control.run_events import derive_status
    mk = lambda *states, **kw: {"tasks": [{"id": f"t{i}", "state": s} for i, s in enumerate(states)], **kw}  # noqa: E731
    assert derive_status(mk("verified", "completed")) == "ALL_TASKS_VERIFIED"
    assert derive_status(mk("verified", "failed")) == "FAILED"
    assert derive_status(mk("verified", "review-needed")) == "REVIEW_NEEDED"
    assert derive_status(mk("verified", "planned")) == "INCOMPLETE"
    assert derive_status(mk("verified", cancelled=True)) == "CANCELLED"
    assert derive_status(mk("verified", status="EXECUTED_VERIFIED", source="x")) == "ALL_TASKS_VERIFIED"


def test_bad_file_is_refused(tmp_path):
    with pytest.raises(McError):
        cli.cmd_ingest_run(_ns(tmp_path, tmp_path / "missing.json"))
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(McError, match="not valid JSON"):
        cli.cmd_ingest_run(_ns(tmp_path, bad))
