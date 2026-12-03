"""CLI success/failure behavior tests for the expanded `shabi` command set."""
import argparse
import pytest
from shabi_platform import cli


@pytest.fixture
def in_flowproof_project(monkeypatch):
    from shabi_platform.core import platform_root
    monkeypatch.chdir(platform_root() / "examples" / "flowproof")


def test_doctor_runs_and_returns_int(in_flowproof_project, capsys):
    code = cli.cmd_doctor(argparse.Namespace())
    assert isinstance(code, int)
    out = capsys.readouterr().out
    assert "Shabi Agent Platform Doctor" in out


def test_commands_cli_lists_registry(capsys):
    code = cli.cmd_commands(argparse.Namespace(category="debugging", json=False))
    assert code == 0
    out = capsys.readouterr().out
    assert "/rootcause" in out
    assert "workflow-command" in out


def test_command_cli_resolves_composition(capsys):
    code = cli.cmd_command(argparse.Namespace(invocation=["/flowchart", "/rootcause", "payment failure", "--format", "diagram"]))
    assert code == 0
    out = capsys.readouterr().out
    assert '"presentation_command": "flowchart"' in out


def test_command_cli_dispatches_help(capsys):
    code = cli.cmd_command(argparse.Namespace(invocation=["/help", "rootcause"]))
    assert code == 0
    out = capsys.readouterr().out
    assert '"command": "/rootcause"' in out


def test_project_command_reports_manifest(in_flowproof_project, capsys):
    code = cli.cmd_project(argparse.Namespace())
    assert code == 0
    out = capsys.readouterr().out
    assert "FlowProof" in out


def test_validate_command_passes_on_valid_manifest(in_flowproof_project, capsys):
    code = cli.cmd_validate(argparse.Namespace())
    assert code == 0
    assert "PASS" in capsys.readouterr().out


def test_validate_fails_outside_any_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError):
        cli.cmd_validate(argparse.Namespace())


def test_plan_command_produces_team(in_flowproof_project, capsys):
    code = cli.cmd_plan(argparse.Namespace(task="Add a new analytics dashboard screen"))
    assert code == 0
    out = capsys.readouterr().out
    assert "Workflow:" in out
    assert "frontend" in out


def test_agents_command_lists_all_registered_agents(capsys):
    code = cli.cmd_agents(argparse.Namespace())
    assert code == 0
    out = capsys.readouterr().out
    assert "shabi-conductor" in out


def test_skills_command_lists_all_registered_skills(capsys):
    code = cli.cmd_skills(argparse.Namespace())
    assert code == 0
    assert "risk-analysis" in capsys.readouterr().out


def test_tools_command_lists_all_registered_tools(capsys):
    code = cli.cmd_tools(argparse.Namespace())
    assert code == 0
    assert "context7" in capsys.readouterr().out


def test_workflows_command_lists_all_registered_workflows(capsys):
    code = cli.cmd_workflows(argparse.Namespace())
    assert code == 0
    assert "release" in capsys.readouterr().out


def test_graph_command_runs(capsys):
    code = cli.cmd_graph(argparse.Namespace())
    assert code == 0
    assert "Agents:" in capsys.readouterr().out


def test_inspect_agent_succeeds(capsys):
    code = cli.cmd_inspect(argparse.Namespace(kind="agent", id="senior-qa"))
    assert code == 0
    assert "senior-qa" in capsys.readouterr().out


def test_inspect_unknown_id_fails_explicitly(capsys):
    code = cli.cmd_inspect(argparse.Namespace(kind="agent", id="does-not-exist"))
    assert code == 1
    assert "ERROR" in capsys.readouterr().out


def test_audit_command_passes_on_real_platform(capsys):
    code = cli.cmd_audit(argparse.Namespace())
    assert code == 0
    assert "PASS" in capsys.readouterr().out


def test_build_parser_exposes_all_subcommands():
    parser = cli.build_parser()
    sub_actions = [a for a in parser._subparsers._group_actions if isinstance(a, argparse._SubParsersAction)]
    names = set(sub_actions[0].choices.keys())
    expected = {
        "doctor", "project", "capabilities", "validate", "plan",
        "agents", "skills", "tools", "workflows", "graph", "inspect", "audit",
        "checkpoint", "resume", "context", "history", "learn", "instincts",
        "evolve", "promote", "prune", "eval", "verify", "security-scan",
        "adapters", "sync", "tool", "tools-status", "hooks", "hook", "hooks-install",
    }
    assert expected <= names


def test_checkpoint_context_cli_round_trip(tmp_path, monkeypatch, capsys):
    from shabi_platform.core import platform_root
    args = argparse.Namespace(
        state_root=str(tmp_path / "state"), repo=str(platform_root()),
        session="cli-session", label="safe", context='{"next": "run tests"}',
    )
    assert cli.cmd_checkpoint(args) == 0
    output = capsys.readouterr().out
    import json
    checkpoint_id = json.loads(output)["checkpoint_id"]
    assert cli.cmd_context(argparse.Namespace(state_root=args.state_root, repo=args.repo, checkpoint_id=checkpoint_id)) == 0
    assert "run tests" in capsys.readouterr().out


def test_adapters_cli_reports_unsupported_generic_hooks(capsys):
    assert cli.cmd_adapters(argparse.Namespace(adapter="generic")) == 0
    assert '"hooks": "UNSUPPORTED"' in capsys.readouterr().out


def test_eval_smoke_builds_structured_grader_output(capsys):
    args = argparse.Namespace(
        list=False, definition="structured-status-smoke", smoke=True,
        attempts=2, k=2, outputs=None,
    )
    assert cli.cmd_eval(args) == 0
    assert '"status": "PASSED"' in capsys.readouterr().out


def test_eval_rejects_non_object_outputs_file(tmp_path):
    outputs_file = tmp_path / "outputs.json"
    outputs_file.write_text("[1, 2, 3]", encoding="utf-8")
    args = argparse.Namespace(
        list=False, definition="structured-status-smoke", smoke=False,
        attempts=2, k=2, outputs=str(outputs_file),
    )
    with pytest.raises(ValueError, match="--outputs file must contain a JSON object"):
        cli.cmd_eval(args)
