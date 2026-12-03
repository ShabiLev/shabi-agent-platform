"""P1-L-02: `shabi run --execute` auto-emits verified Mission Control events for the local run (no operator ingest-run)."""
import json
from types import SimpleNamespace as NS

import pytest

from shabi_platform import cli
from shabi_platform.mission_control import auto_emit
from shabi_platform.mission_control.store import MissionControlStore, project_id_for_repo
from execution_fixtures import make_repo, needs_git, red_green_plan

pytestmark = needs_git


def _run(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(red_green_plan(repo)))
    ns = NS(plan=str(plan), execute=True, provider=None, repo=str(repo), state_dir=str(tmp_path / "state"), allow_paid_model_usage=False)
    rc = cli.cmd_run(ns)
    return repo, rc, json.loads(capsys.readouterr().out)


def test_run_execute_emits_events_into_the_read_model_without_ingest_run(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SHABI_MC_HOME", str(tmp_path / "mc"))
    repo, rc, out = _run(tmp_path, capsys)
    assert rc == 0 and out["mission_control"]["emitted"] is True and out["mission_control"]["events"] >= 3
    pid = project_id_for_repo(repo)
    model = MissionControlStore(tmp_path / "mc").model(pid)
    assert model is not None
    states = {t["id"]: t["state"] for t in model.list_tasks()["items"]}
    assert states == {"red": "verified", "green": "verified"}


def test_emission_is_idempotent_for_a_rerun(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SHABI_MC_HOME", str(tmp_path / "mc"))
    repo, _, first = _run(tmp_path, capsys)
    again = auto_emit.emit_local_run(repo, tmp_path / "state", "e2e-plan", home=tmp_path / "mc")
    assert again["emitted"] is True and again["run_id"] == first["mission_control"]["run_id"]
    model = MissionControlStore(tmp_path / "mc").model(project_id_for_repo(repo))
    assert len(model.list_tasks()["items"]) == 2  # not duplicated


def test_opt_out_env_emits_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SHABI_MC_HOME", str(tmp_path / "mc"))
    monkeypatch.setenv(auto_emit.ENV_OPT_OUT, "0")
    repo, rc, out = _run(tmp_path, capsys)
    assert rc == 0 and out["mission_control"]["emitted"] is False and not (tmp_path / "mc" / "projects").exists()


def test_unverifiable_run_is_not_emitted_and_does_not_break_the_run(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_MC_HOME", str(tmp_path / "mc"))
    repo = make_repo(tmp_path / "repo")
    res = auto_emit.emit_local_run(repo, tmp_path / "no-state", "ghost-plan")
    assert res["emitted"] is False and "McError" in res["reason"] and not (tmp_path / "mc" / "projects").exists()
