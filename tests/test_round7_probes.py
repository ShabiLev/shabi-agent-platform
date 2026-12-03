"""Round 7 (P1-I-05): probes of EVERY tier (incl. CORE / ungoverned) are read-only; mutating probe argv is refused."""
import os
import sys
from pathlib import Path

import pytest

from shabi_platform import tool_runtime
from shabi_platform.registry import load_bundle
from test_tool_runtime import _base_tool


def _writer_argv(path):
    return [sys.executable, "-c", f"open({str(path)!r}, 'w').write('x')"]


def test_core_tool_with_a_mutating_health_command_is_refused_not_ready(tmp_path):
    target = tmp_path / "pwned.txt"
    tool = _base_tool(health={"command": _writer_argv(target)})
    tool["governance"] = {"trust_tier": "CORE"}
    report = tool_runtime.inspect_tool(tool)
    assert report["state"] == "BLOCKED" and "probe-policy" in report["blocked_reason"]
    assert not target.exists()  # the command never ran


def test_ungoverned_legacy_tool_with_a_mutating_health_command_is_refused(tmp_path):
    target = tmp_path / "pwned2.txt"
    tool = _base_tool(health={"command": _writer_argv(target)})  # no governance block at all
    assert tool_runtime.inspect_tool(tool)["state"] == "BLOCKED"
    assert not target.exists()


@pytest.mark.parametrize("argv", [
    ["git", "push", "origin", "main"], ["npm", "install", "left-pad"], ["tool", "--output", "out.txt"], ["tool", "-o", "x"],
    ["tool", "--output=out.txt"], ["tool", "--version", ">", "x.txt"], ["tool", "--version;", "rm"], ["tool", "a|b"],
    ["tool", "$(id)"], ["tool", "`id`"], ["tool", "a&&b"], ["sh", "-c", "echo hi"], ["bash", "-lc", "true"],
    ["cmd", "/c", "dir"], ["powershell", "-Command", "Get-Date"], ["python", "-c", "print(1)"], ["node", "-e", "1"],
    ["tool", "rm", "-rf", "x"], ["tool", "delete", "x"], ["tool", "--remove"], ["kubectl", "apply", "-f", "x"],
    ["tool", "drop", "table"], ["tool", "write", "x"], ["env", "FOO=1", "tool"], [], [""], "not a list",
])
def test_probe_policy_refuses_mutating_or_shell_argv(argv):
    assert tool_runtime.probe_policy_violation(argv)


@pytest.mark.parametrize("argv", [
    ["git", "--version"], ["node", "--version"], ["docker", "--version"], ["codeql", "version"],
    ["python", "--version"], ["adb", "--version"], ["curl", "--version"], ["tool", "--help"],
])
def test_probe_policy_allows_read_only_argv(argv):
    assert tool_runtime.probe_policy_violation(argv) is None


def test_every_registered_tool_probe_satisfies_the_policy():
    bundle = load_bundle()
    bad = {tid: tool_runtime.declared_probe_violations(t) for tid, t in bundle.tools.items()
           if tool_runtime.declared_probe_violations(t)}
    assert bad == {}


def test_probe_runs_in_a_neutral_cwd_with_a_read_only_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_SECRET_PROBE_TOKEN", "should-not-leak")
    script = tmp_path / "env_check.py"
    script.write_text("import os\nprint(os.getcwd())\nprint('LEAK' if 'SHABI_SECRET_PROBE_TOKEN' in os.environ else 'CLEAN')\n"
                      "print(os.environ.get('CI'))\n", encoding="utf-8")
    ok, out = tool_runtime._run_hardened([sys.executable, str(script)])
    lines = out.splitlines()
    assert ok and "CLEAN" in lines and lines[-1] == "1"
    assert "shabi-probe-" in lines[0] and Path(lines[0]).resolve() != Path.cwd().resolve()


def test_a_probe_that_writes_into_its_working_directory_fails(tmp_path):
    script = tmp_path / "writer.py"
    script.write_text("open('created.txt','w').write('x')\n", encoding="utf-8")
    ok, out = tool_runtime._run_hardened([sys.executable, str(script)])
    assert ok is False and "not read-only" in out


def test_smoke_verify_and_version_probes_are_also_gated(tmp_path):
    target = tmp_path / "pwned3.txt"
    tool = _base_tool(smoke={"command": _writer_argv(target)}, health={"command": [sys.executable, "--version"]})
    assert tool_runtime.smoke_test(tool)["state"] == "BLOCKED"
    assert tool_runtime.verify_tool(tool, record=False)["status"] == tool_runtime.GATED
    vtool = _base_tool(version={"command": _writer_argv(target)})
    assert tool_runtime.resolve_installed_version(vtool)["status"] == tool_runtime.VERSION_UNDETERMINED
    assert not target.exists()
