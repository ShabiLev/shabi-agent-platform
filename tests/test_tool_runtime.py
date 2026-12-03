"""Unit, negative, and config-driven-proof tests for the Verified Tool Runtime.

Verifies the platform can no longer claim a tool is READY merely because its
executable exists on PATH: health, version, configuration, authentication and
risk-gated permissions are each checked independently, and the worst relevant
finding determines the reported state.
"""
from pathlib import Path
import os
import sys

import pytest

from shabi_platform import tool_runtime
from shabi_platform.registry import load_bundle
from shabi_platform.validation import validate_bundle
from shabi_platform.core import doctor


PYTHON = Path(sys.executable).name


def _base_tool(**overrides) -> dict:
    tool = {
        "id": "fixture-tool",
        "type": ["cli"],
        "purpose": ["fixture"],
        "detect": {"commands": [sys.executable]},
        "risk": {"level": "low"},
        "permissions": {"filesystem": "none", "network": "none", "external_write": False},
    }
    tool.update(overrides)
    return tool


def test_not_installed_when_no_detect_command_found():
    tool = _base_tool(detect={"commands": ["definitely-not-a-real-binary-xyz"]})
    report = tool_runtime.inspect_tool(tool)
    assert report["state"] == "NOT_INSTALLED"
    assert report["checks"]["installed"] == "FAIL"


def test_degraded_when_installed_without_declared_health_check():
    tool = _base_tool()
    report = tool_runtime.inspect_tool(tool)
    assert report["command"] == sys.executable
    assert report["checks"]["health"] == "N/A"
    assert report["state"] == "DEGRADED"


def test_ready_when_installed_with_a_passing_declared_health_check():
    tool = _base_tool(health={"command": [sys.executable, "--version"]})
    report = tool_runtime.inspect_tool(tool)
    assert report["checks"]["health"] == "PASS"
    assert report["checks"]["smoke"] == "PASS"
    assert report["state"] == "READY"


def test_failed_when_declared_health_check_fails(monkeypatch):
    tool = _base_tool(health={"command": [sys.executable, "--this-flag-does-not-exist"]})
    # round 8: an unknown flag is not an allowlisted probe shape, so run it through the (policy-free) execution half
    monkeypatch.setattr(tool_runtime, "probe_policy_violation", lambda argv, declared=None: None)
    report = tool_runtime.inspect_tool(tool)
    assert report["checks"]["health"] == "FAIL"
    assert report["state"] == "FAILED"


def test_high_risk_tool_is_blocked_without_project_enablement():
    tool = _base_tool(risk={"level": "high"}, project_controls_enablement=True)
    report = tool_runtime.inspect_tool(tool, enabled_tool_ids=set())
    assert report["checks"]["permissions"] == "FAIL"
    assert report["state"] == "BLOCKED"


def test_high_risk_tool_is_ready_once_project_enables_it():
    tool = _base_tool(
        risk={"level": "high"}, project_controls_enablement=True,
        health={"command": [sys.executable, "--version"]},
    )
    report = tool_runtime.inspect_tool(tool, enabled_tool_ids={"fixture-tool"})
    assert report["checks"]["permissions"] == "PASS"
    assert report["state"] == "READY"


def test_unauthorized_when_required_auth_env_missing(monkeypatch):
    monkeypatch.delenv("FIXTURE_TOOL_TOKEN", raising=False)
    tool = _base_tool(authentication={"required_env": ["FIXTURE_TOOL_TOKEN"]})
    report = tool_runtime.inspect_tool(tool)
    assert report["checks"]["authentication"] == "FAIL"
    assert report["state"] == "UNAUTHORIZED"


def test_misconfigured_when_required_config_env_missing(monkeypatch):
    monkeypatch.delenv("FIXTURE_TOOL_CONFIG", raising=False)
    tool = _base_tool(configuration={"required_env": ["FIXTURE_TOOL_CONFIG"]})
    report = tool_runtime.inspect_tool(tool)
    assert report["checks"]["configuration"] == "FAIL"
    assert report["state"] == "MISCONFIGURED"


def test_misconfigured_when_installed_version_is_below_minimum():
    tool = _base_tool(
        detect={"commands": ["python", "py"]},
        version={"minimum": "999.0.0", "command": ["python", "--version"], "regex": r"(\d+\.\d+\.\d+)"},
    )
    report = tool_runtime.inspect_tool(tool)
    assert report["checks"]["version"] == "FAIL"
    assert report["state"] == "MISCONFIGURED"


def test_evidence_report_reflects_declared_evidence_only():
    assert tool_runtime.evidence_report(_base_tool(evidence=["screenshot"]))["supported"] is True
    assert tool_runtime.evidence_report(_base_tool())["supported"] is False


def test_smoke_test_is_not_applicable_when_tool_not_installed():
    tool = _base_tool(detect={"commands": ["definitely-not-a-real-binary-xyz"]})
    assert tool_runtime.smoke_test(tool)["smoke"] == "N/A"


def test_relevance_is_always_true_without_a_relevance_block():
    assert tool_runtime.is_relevant(_base_tool(), set(), set()) is True


def test_relevance_requires_a_matching_tool_id_or_capability_tag():
    tool = _base_tool(relevance={"tool_ids": ["fixture-tool"]})
    assert tool_runtime.is_relevant(tool, set(), set()) is False
    assert tool_runtime.is_relevant(tool, {"fixture-tool"}, set()) is True

    tool = _base_tool(relevance={"capability_tags": ["database_mongodb"]})
    assert tool_runtime.is_relevant(tool, set(), set()) is False
    assert tool_runtime.is_relevant(tool, set(), {"database_mongodb"}) is True


def test_unknown_tool_id_fails_explicitly_via_cli():
    from shabi_platform import cli
    import argparse

    code = cli.cmd_tool_inspect(argparse.Namespace(id="does-not-exist"))
    assert code == 1


# --- Real-platform integration ------------------------------------------------

def test_real_platform_tool_registry_validates_against_the_tool_schema():
    bundle = load_bundle()
    errors = validate_bundle(bundle)
    assert errors == [], errors


def test_real_platform_supabase_tool_is_high_risk_and_blocked_by_default():
    bundle = load_bundle()
    report = tool_runtime.inspect_tool(bundle.tools["supabase"], enabled_tool_ids=set())
    assert bundle.tools["supabase"]["risk"]["level"] == "high"
    assert report["checks"]["permissions"] == "FAIL"
    assert report["state"] in ("BLOCKED", "NOT_INSTALLED")


def test_doctor_is_registry_driven_and_returns_one_row_per_tool():
    bundle = load_bundle()
    rows = doctor(bundle)
    assert {row["name"] for row in rows} == set(bundle.tools)


# --- Config-driven proof: adding a tool never touches core.py ---------------

def _write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_synthetic_tool_is_discovered_from_yaml_with_zero_python_changes(tmp_path):
    root = tmp_path / "fixture-platform"
    _write(root / "tools" / "registry.yaml", "version: 3\ntools:\n  - synthetic-tool\n")
    _write(root / "tools" / "synthetic-tool.yaml", f"""
id: synthetic-tool
type: [cli]
purpose: [fixture]
detect:
  commands: [{PYTHON!r}]
risk:
  level: low
permissions:
  filesystem: none
  network: none
  external_write: false
""")
    errors: list[str] = []
    from shabi_platform.registry import load_tools
    tools = load_tools(root, errors)
    assert errors == []
    assert "synthetic-tool" in tools
    report = tool_runtime.inspect_tool(tools["synthetic-tool"])
    assert report["state"] in ("DEGRADED", "READY", "NOT_INSTALLED")


@pytest.mark.skipif(sys.platform != "win32", reason="npm ships an extensionless POSIX shim beside <tool>.cmd only on Windows")
def test_probe_prefers_cmd_over_extensionless_npm_shim_on_windows(tmp_path, monkeypatch):
    # Regression: the extensionless shim (`newman`) was picked and CreateProcess failed with WinError 193, so a
    # healthy npm-installed tool was reported FAILED on a clean Windows CI runner.
    (tmp_path / "fakenpmtool").write_text("#!/bin/sh\necho 1.2.3\n", encoding="utf-8")
    (tmp_path / "fakenpmtool.cmd").write_text("@echo 1.2.3\r\n", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    ok, out = tool_runtime._run(["fakenpmtool", "--version"])
    assert ok and "1.2.3" in out
