"""CLI surface: `shabi run [--execute]`, `shabi providers`, and unified plan classification."""
import json
from types import SimpleNamespace as NS

from shabi_platform import cli
from shabi_platform.core import load_bundle
from shabi_platform.routing import build_plan
from execution_fixtures import git, make_repo, needs_git, red_green_plan, tree_snapshot


def _ns(**kw):
    base = dict(plan=None, execute=False, provider=None, repo=None, state_dir=None, allow_paid_model_usage=False)
    base.update(kw)
    return NS(**base)


def _plan_file(tmp_path, repo):
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    return f


@needs_git
def test_run_without_execute_is_plan_only_dry_run_with_provider_status(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo")
    before = tree_snapshot(repo)
    rc = cli.cmd_run(_ns(plan=str(_plan_file(tmp_path, repo))))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "PLAN_ONLY" and out["mode"] == "dry-run"
    rows = {p["name"]: p for p in out["providers"]}
    assert rows["local_command"]["status"] == "CONNECTED" and rows["claude_code"]["status"] == "NOT_CONNECTED"
    assert tree_snapshot(repo) == before and not (tmp_path / "state").exists()


@needs_git
def test_run_execute_requires_repo_and_runs_for_real(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo")
    plan = _plan_file(tmp_path, repo)
    assert cli.cmd_run(_ns(plan=str(plan), execute=True)) == 1
    assert "--repo" in capsys.readouterr().out
    state = tmp_path / "state"
    rc = cli.cmd_run(_ns(plan=str(plan), execute=True, repo=str(repo), state_dir=str(state)))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "EXECUTED_VERIFIED" and out["tdd_validation"]["status"] == "VALID"
    assert git(repo, "status", "--porcelain") == ""
    # resuming a finished plan is idempotent and runs nothing new
    rc = cli.cmd_run(_ns(plan=str(plan), execute=True, repo=str(repo), state_dir=str(state)))
    assert rc == 0 and json.loads(capsys.readouterr().out)["status"] == "EXECUTED_VERIFIED"


@needs_git
def test_run_execute_with_unconnected_provider_reports_not_connected(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo")
    rc = cli.cmd_run(_ns(plan=str(_plan_file(tmp_path, repo)), execute=True, repo=str(repo), provider="claude_code",
                         state_dir=str(tmp_path / "state")))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["status"] == "NOT_CONNECTED" and out["ran"] is False
    assert not (tmp_path / "state" / "runs").exists()


def test_run_execute_unknown_provider_and_invalid_plan(tmp_path, capsys):
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"id": "x"}))
    assert cli.cmd_run(_ns(plan=str(f), execute=True, repo=str(tmp_path))) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "INVALID"


def test_providers_command_lists_honest_status(capsys):
    assert cli.cmd_providers(NS(json=True, state_dir=None, allow_paid_model_usage=False)) == 0
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["local_command"]["capabilities"]["is_ai_agent"] is False
    assert rows["codex"]["status"] == "NOT_CONNECTED"
    assert cli.cmd_providers(NS(json=False, state_dir=None, allow_paid_model_usage=False)) == 0


def test_plan_carries_execution_profile_and_merges_gates():
    bundle = load_bundle()
    manifest = {"schemaVersion": 3, "project": {"name": "p", "type": ["app"]}, "platform": {"version": "0.3.0"}}
    plan = build_plan("fix a billing bug", manifest, bundle)
    assert plan["execution_profile"]["profile"] == "CRITICAL"
    assert set(plan["execution_profile"]["required_gates"]) <= set(plan["gates"])
    plain = build_plan("fix a billing bug", manifest, bundle, validate=True)
    assert set(plan["gates"]) == set(plain["gates"])
