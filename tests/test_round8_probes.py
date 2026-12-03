"""Round 8 (P1-I-05): probe policy is an ALLOWLIST of exact argv shapes; probes get an empty temp home."""
import os
import sys

import pytest

from shabi_platform import tool_runtime
from shabi_platform.registry import load_bundle
from test_tool_runtime import _base_tool


@pytest.mark.parametrize("argv", [
    ["tool", "-ofile"], ["tool", "--out-dir=/tmp/a"], ["tool", "-OutFile", "x"], ["tool", "/o", "x"],
    ["git", "config", "--global", "k", "v"], ["python", "script.py"], ["node", "evil.js"], ["python", "-m", "pip", "download", "x"],
    ["tool", "%VAR%"], ["tool", "--version", "extra"], ["tool", "--version", "--output", "x"], ["tool", "status"],
    ["tool", "--this-flag-does-not-exist"], ["tool"], ["tool.cmd", "--version"], ["tool.bat", "--version"],
    ["tool", "VERSION"][:1] + ["--VERSION"], ["tool", "-version"],
])
def test_non_allowlisted_argv_is_refused(argv):
    assert tool_runtime.probe_policy_violation(argv), argv


@pytest.mark.parametrize("argv", [["tool", a] for a in ("--version", "-V", "-v", "version", "--help", "-h", "help")])
def test_allowlisted_shapes_pass(argv):
    assert tool_runtime.probe_policy_violation(argv) is None


@pytest.mark.parametrize("shape", [["-ofile"], ["--out-dir=/tmp/a"], ["-OutFile"], ["/o"], ["config"], ["install"], ["download"], ["run"],
                                   ["x.cmd"], ["x.bat"], ["x.py"], ["./x"], ["C:\\x"], ["a=b"], ["%VAR%"], ["$X"], ["--output"], ["-c"]])
def test_declared_probe_shape_must_pass_the_stricter_check(shape):
    argv = ["tool"] + shape
    assert tool_runtime.probe_policy_violation(argv, {"health": shape})


def test_exact_declared_shape_is_allowed_but_only_exactly():
    assert tool_runtime.probe_policy_violation(["sqlcmd", "-?"], {"health": ["-?"]}) is None
    assert tool_runtime.probe_policy_violation(["sqlcmd", "-?", "x"], {"health": ["-?"]})
    assert tool_runtime.probe_policy_violation(["sqlcmd", "-?"])  # no declaration -> refused


def test_refused_probe_never_runs(tmp_path):
    target = tmp_path / "pwned.txt"
    tool = _base_tool(health={"command": [sys.executable, str(tmp_path / "evil.py")]})
    (tmp_path / "evil.py").write_text(f"open({str(target)!r}, 'w').write('x')\n", encoding="utf-8")
    report = tool_runtime.inspect_tool(tool)
    assert report["state"] == "BLOCKED" and "probe-policy" in report["blocked_reason"]
    assert not target.exists()
    assert tool_runtime.verify_tool(tool, record=False)["status"] == tool_runtime.GATED


def test_probe_env_has_no_real_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", "/real/home")
    monkeypatch.setenv("USERPROFILE", "C:\\real\\home")
    monkeypatch.setenv("APPDATA", "C:\\real\\appdata")
    env = tool_runtime._probe_env()
    assert not ({"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"} & {k.upper() for k in env})
    env = tool_runtime._probe_env(str(tmp_path))
    for k in ("HOME", "USERPROFILE", "APPDATA"):
        assert env[k] == str(tmp_path)


def test_running_probe_sees_an_empty_temp_home(tmp_path):
    script = tmp_path / "h.py"
    script.write_text("import os\nprint(os.environ.get('HOME'))\nprint(os.environ.get('USERPROFILE'))\nprint(len(os.listdir(os.environ.get('HOME', '.'))))\n",
                      encoding="utf-8")
    ok, out = tool_runtime._run_hardened([sys.executable, str(script)])
    lines = out.splitlines()
    assert ok and "shabi-probe-home-" in lines[0] and "shabi-probe-home-" in lines[1] and lines[2] == "0"
    assert os.path.realpath(lines[0]) != os.path.realpath(os.path.expanduser("~"))


def test_a_probe_writing_into_its_home_is_flagged(tmp_path):
    script = tmp_path / "w.py"
    script.write_text("import os\nopen(os.path.join(os.environ['HOME'], 'dropped.txt'), 'w').write('x')\n", encoding="utf-8")
    ok, out = tool_runtime._run_hardened([sys.executable, str(script)])
    assert ok is False and "not read-only" in out


def test_every_registered_tool_probe_conforms_to_the_allowlist():
    bundle = load_bundle()
    bad = {tid: tool_runtime.declared_probe_violations(t) for tid, t in bundle.tools.items() if tool_runtime.declared_probe_violations(t)}
    assert bad == {}
