"""Round 16: third-harness preparation (Gemini CLI). Written from the official google-gemini/gemini-cli documentation; nothing here was run
against an installed Gemini CLI, and native verification stays NOT_VERIFIED until an authorized live run and an independent review."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from shabi_platform import readiness
from shabi_platform.adapters import adapter_capabilities, sync_adapter
from shabi_platform.execution.provider import NOT_CONNECTED, build_provider, load_execution_config
from shabi_platform.native_verify import load_config

ROOT = Path(__file__).resolve().parents[1]


def test_gemini_adapter_is_defined_with_honest_limits():
    spec = adapter_capabilities("gemini")
    assert spec["artifact_root"] == ".gemini/skills" and spec["features"]["skills"] == "NATIVE" and spec["native_worktree"]["status"] == "NOT_VERIFIED"
    assert spec["event_mappings"]["BeforeTool"] == "tool.before" and spec["event_mappings"]["AfterTool"] == "tool.after"
    assert any("Nothing here was run against an installed Gemini CLI" in u for u in spec["unsupported"])
    assert not any("hook_contract" == k for k in spec)  # no hook installer is claimed


def test_sync_plans_and_writes_only_managed_gemini_skill_files(tmp_path):
    plan = sync_adapter("gemini", tmp_path, apply=False)
    assert plan and not any(tmp_path.iterdir())  # dry run writes nothing
    sync_adapter("gemini", tmp_path, apply=True)
    skills = list((tmp_path / ".gemini" / "skills").glob("*/SKILL.md"))
    assert skills and all("Adapter: gemini" in s.read_text(encoding="utf-8") for s in skills)
    assert "not a verified native command" in skills[0].read_text(encoding="utf-8")


def test_gemini_execution_provider_is_disabled_unpaid_and_not_connected_by_default():
    cfg = load_execution_config()
    spec = cfg["providers"]["gemini_cli"]
    assert spec["enabled"] is False and spec["allow_paid_model_usage"] is False and spec["kind"] == "cli-harness"
    assert spec["allowed_data_classifications"] == ["PUBLIC", "INTERNAL"]
    for flag in ("--prompt", "--output-format", "--approval-mode"):
        assert flag in spec["required_help_tokens"]
    assert build_provider("gemini_cli", cfg, state_dir=None, allow_paid_model_usage=False).status().status == NOT_CONNECTED


def test_native_verification_and_matrix_do_not_overclaim_for_gemini():
    cfg = load_config(ROOT)
    assert "adapter_expected" not in cfg["harnesses"]["gemini"] and cfg["harnesses"]["gemini"]["help_subcommands"] == ["mcp", "extensions", "skills"]
    row = next(h for h in readiness.harness_matrix(ROOT)["harnesses"] if h["id"] == "gemini")
    assert row["adapter_defined"] is True and row["native_verified"] is False and row["native_verification"] == "NOT_VERIFIED"


def test_cursor_has_no_adapter_because_its_docs_could_not_be_verified():
    reg = yaml.safe_load((ROOT / "adapters" / "registry.yaml").read_text(encoding="utf-8"))["adapters"]
    assert "cursor" not in reg and load_config(ROOT)["harnesses"]["cursor"]["adapter_expected"] is False


def test_live_scenarios_exist_for_the_three_harnesses_and_require_a_marker():
    cfg = load_config(ROOT)
    for h in ("claude", "codex", "gemini"):
        sc = cfg["live_scenarios"][h][0]
        assert sc["expect_markers"] == ["SHABI_LIVE_OK"] and "{prompt}" in sc["argv"]
    assert "ANTHROPIC_API_KEY" in cfg["live_env_passthrough"]  # names only; values are never recorded
    assert json.dumps(cfg).count("sk-") == 0
