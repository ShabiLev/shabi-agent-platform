"""Round 9: (6) a tool's declared probe map is a positive allowlist; (7) skillhub import_manifest allow_unsigned never overrides a present-but-invalid signature;
browser evidence gate requires --junit under CI."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from shabi_platform import tool_runtime as tr

ROOT = Path(__file__).resolve().parents[1]


def violation(tool, argv):
    return tr.probe_policy_violation([tool] + argv, {"health": argv})


# ---------------------------------------------------------------- item 6
@pytest.mark.parametrize("argv", [["clean"], ["reset"], ["gc"], ["deploy"], ["--force"], ["--yes"], ["-m", "http.server"], ["-"],
                                  ["--exec-path"], ["--server"], ["status", "--force"], ["list", "--yes"], ["doctor", "--fix"]])
def test_reviewers_accepted_but_harmful_shapes_are_refused(argv):
    assert violation("sometool", argv), argv


@pytest.mark.parametrize("argv", [["--version"], ["-V"], ["-v"], ["version"], ["--help"], ["-h"], ["help"], ["-?"], ["/?"], ["doctor"],
                                  ["status"], ["--check"], ["ping"], ["list"], ["ls"], ["info"], ["status", "--version"]])
def test_positive_allowlist_tokens_are_accepted(argv):
    assert violation("sometool", argv) is None, argv


def test_sqlcmd_question_mark_probe_still_works():
    assert tr.probe_policy_violation(["sqlcmd", "-?"], {"health": ["-?"]}) is None
    defs = json.loads(json.dumps({"probe": {"health": ["-?"]}, "health": {"command": ["sqlcmd", "-?"]}}))
    assert tr.declared_probe_violations(defs) == []


@pytest.mark.parametrize("key", ["run", "deploy", "exec", "install", "VERSION"])
def test_probe_map_keys_are_restricted(key):
    assert tr.probe_policy_violation(["t", "--version-x"], {key: ["--version-x"]})  # key not allowed -> not a declared shape
    problems = tr.declared_probe_violations({"probe": {key: ["--version"]}})
    assert any("key not allowed" in p for p in problems), problems


@pytest.mark.parametrize("key", ["version", "health", "smoke", "detect"])
def test_allowed_probe_keys_with_safe_tokens_pass(key):
    assert tr.declared_probe_violations({"probe": {key: ["--version"]}}) == []


def test_declared_harmful_probe_is_reported_at_definition_time():
    problems = tr.declared_probe_violations({"probe": {"health": ["clean"]}})
    assert any("allowlist" in p for p in problems), problems
    assert tr.declared_probe_violations({"probe": "not-a-map"})


# ---------------------------------------------------------------- item 7 (hub manifest tests live in test_skillhub_store.py)
def test_junit_is_required_under_ci(tmp_path):
    import os
    env = {**os.environ, "CI": "1"}
    res = subprocess.run([sys.executable, str(ROOT / "tests" / "browser" / "check_evidence.py"), "chromium"], env=env,
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 1 and "--junit" in res.stdout


def test_seal_docstring_states_it_is_not_a_security_control():
    sys.path.insert(0, str(ROOT / "tests" / "browser"))
    try:
        import check_evidence
    finally:
        sys.path.pop(0)
    assert "NOT a security control" in check_evidence.seal.__doc__
