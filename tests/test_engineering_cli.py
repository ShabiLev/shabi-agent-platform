"""engineering_cli.register(): wiring and safety defaults."""
import argparse
import json
from pathlib import Path

import pytest

from shabi_platform import engineering_cli as ec
from shabi_platform.engineering import checkpoint as cp
from shabi_platform.engineering import debugging as dbg
from shabi_platform.engineering import hook_install as hi
from execution_fixtures import git, make_repo, needs_git, write


def run(argv, capsys):
    p = argparse.ArgumentParser()
    ec.register(p.add_subparsers(dest="cmd", required=True))
    args = p.parse_args(argv)
    code = args.func(args)
    return code, capsys.readouterr().out


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    write(home / ".claude" / "settings.json", "{}\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    yield home
    assert (home / ".claude" / "settings.json").read_text() == "{}\n"


def test_host_no_probe_outputs_json(capsys):
    code, out = run(["engineering", "host", "--no-probe"], capsys)
    assert code == 0 and json.loads(out)["probing"] is False


@needs_git
def test_hook_preview_writes_nothing_and_apply_writes_project_only(tmp_path, capsys):
    repo = make_repo(tmp_path / "p")
    st = str(tmp_path / "st")
    code, out = run(["engineering", "--state-dir", st, "hook", "preview", "--project-dir", str(repo), "--events", "pre_tool"], capsys)
    assert code == 0 and "PreToolUse" in out and not (repo / ".claude").exists()
    code, out = run(["engineering", "--state-dir", st, "hook", "apply", "--project-dir", str(repo), "--events", "pre_tool"], capsys)
    assert code == 0 and (repo / ".claude" / "settings.json").exists()
    code, out = run(["engineering", "--state-dir", st, "hook", "report", "--project-dir", str(repo)], capsys)
    rep = {r["event"]: r["state"] for r in json.loads(out)}
    assert rep["pre_tool"] == "PARTIAL" and "ENFORCED" not in rep.values()
    code, out = run(["engineering", "--state-dir", st, "hook", "uninstall", "--project-dir", str(repo)], capsys)
    assert (repo / ".claude" / "settings.json").exists()  # preview only without --apply
    run(["engineering", "--state-dir", st, "hook", "uninstall", "--project-dir", str(repo), "--apply"], capsys)
    assert not (repo / ".claude" / "settings.json").exists()


def test_cli_cannot_write_global_config(fake_home, tmp_path, capsys):
    with pytest.raises(hi.HookInstallError):
        run(["engineering", "--state-dir", str(tmp_path / "st"), "hook", "apply", "--project-dir", str(fake_home)], capsys)


def test_debug_validate_exit_codes(tmp_path, capsys):
    rec = dbg.new_record("B", "s")
    f = tmp_path / "r.json"
    f.write_text(json.dumps(rec))
    code, out = run(["engineering", "debug-validate", str(f)], capsys)
    assert code == 1 and json.loads(out)["status"] == dbg.INVALID


@needs_git
def test_worktree_status_and_checkpoint_resume(tmp_path, capsys):
    repo = make_repo(tmp_path / "r")
    git(repo, "checkout", "-q", "-b", "feature")
    st = str(tmp_path / "st")
    code, out = run(["engineering", "--state-dir", st, "worktree", "status", "--repo", str(repo)], capsys)
    assert code == 0 and json.loads(out)["owned"] == []
    res = cp.write_checkpoint(repo, st, next_action="go")
    code, out = run(["engineering", "--state-dir", st, "checkpoint", "resume", "--repo", str(repo), "--checkpoint", res["path"]], capsys)
    assert json.loads(out)["status"] in ("OK", "REVALIDATE") and code == 0
    code, out = run(["engineering", "--state-dir", st, "checkpoint", "resume", "--repo", str(repo), "--checkpoint", res["path"]], capsys)
    assert code == 1 and json.loads(out)["status"] == "BLOCKED"  # duplicate resume
    code, out = run(["engineering", "--state-dir", st, "checkpoint", "latest", "--repo", str(repo)], capsys)
    assert json.loads(out)["id"] == res["id"]
