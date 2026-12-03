import json
from pathlib import Path

import pytest

from shabi_platform.command_artifacts import generate_command_artifacts
from shabi_platform.commands import (
    command_help,
    find_commands,
    list_commands,
    parse_invocation,
    resolve_command,
)
from shabi_platform.registry import load_bundle
from shabi_platform.validation import validate_bundle


REQUIRED_COMMANDS = {
    "xray", "explodedview", "stickynotes", "flowchart", "rootcause", "bughunt",
    "testplan", "mongo-audit", "sql-check", "release-readiness", "repo-health",
    "api-testpack", "mobile-check", "repo-xray", "kt-doc", "find-command",
}


def test_required_command_library_is_registered_and_valid():
    bundle = load_bundle()
    assert REQUIRED_COMMANDS <= set(bundle.commands)
    assert len(bundle.commands) >= 100
    assert validate_bundle(bundle) == []
    assert all(c.data["implementation_type"] != "native" for c in bundle.commands.values())


def test_alias_and_syntax_are_normalized_from_registry():
    bundle = load_bundle()
    result = resolve_command("/explode EV connector", bundle=bundle)
    assert result["command"] == "explodedview"
    assert command_help("explodedview", bundle)["syntax"].startswith("/explodedview")


def test_parse_structured_arguments_and_reject_bad_inputs():
    parsed = parse_invocation('/testplan "checkout flow" --platform mobile --priority critical')
    assert parsed.subject == "checkout flow"
    assert parsed.options == {"platform": "mobile", "priority": "critical"}
    with pytest.raises(ValueError, match="At most two"):
        parse_invocation("/flowchart /rootcause /debug issue")
    with pytest.raises(ValueError, match="requires a value"):
        parse_invocation("/rootcause issue --format")


def test_windows_paths_keep_backslashes_in_text_and_cli_tokens():
    text_result = resolve_command("/repo C:\\" "Users\\Shabi\\project")
    token_result = resolve_command(["/repo", "C:\\" "Users\\Shabi\\My Project"])
    assert text_result["subject"] == "C:\\" "Users\\Shabi\\project"
    assert token_result["subject"] == "C:\\" "Users\\Shabi\\My Project"


def test_visual_execution_composition_unions_capabilities():
    result = resolve_command("/flowchart /rootcause payment failure --format diagram")
    assert result["presentation_command"] == "flowchart"
    assert result["command"] == "rootcause"
    assert "image-expert" in result["capabilities"]["agents"]
    assert "incident-root-cause-investigator" in result["capabilities"]["agents"]
    assert "Potential causes" in result["prompt"]
    assert "flowchart" in result["prompt"].lower()


def test_ambiguous_or_unsupported_composition_fails_loudly():
    with pytest.raises(ValueError, match="presentation command first"):
        resolve_command("/rootcause /flowchart payment failure")
    with pytest.raises(ValueError, match="must perform analysis or execution"):
        resolve_command("/flowchart /xray payment failure")
    with pytest.raises(ValueError, match="Unsupported flag"):
        resolve_command("/rootcause issue --tenant alpha")


def test_project_profile_adds_rules_without_hard_coding_core_logic():
    result = resolve_command("/mobile-test notification prompt --project message-reader")
    assert result["project_profile"] == "message-reader"
    assert "locked-screen" in result["prompt"]


def test_invalid_project_profile_fails_platform_audit():
    bundle = load_bundle()
    bundle.command_projects["message-reader"].data.pop("rules")
    errors = validate_bundle(bundle)
    assert any("commands.projects.message-reader" in error and "rules" in error for error in errors)


def test_help_listing_and_discovery_are_registry_derived():
    help_data = command_help("rootcause")
    assert help_data["command"] == "/rootcause"
    assert "/debug" in help_data["related_commands"]
    assert any(item["name"] == "sql-check" for item in list_commands(category="database"))
    recommendations = find_commands("investigate API issue")
    assert recommendations
    assert all(row["command"].startswith("/") for row in recommendations)


def test_artifact_generation_produces_landing_and_skill_adapters(tmp_path: Path):
    source = Path(__file__).resolve().parents[1]
    # Generation targets the real registry root because all cross-referenced
    # capability registries are required; outputs are deterministic snapshots.
    report = generate_command_artifacts(source)
    landing = json.loads((source / "generated" / "slash-commands.json").read_text(encoding="utf-8"))
    assert report["commands"] == len(landing)
    assert {"name", "displayName", "category", "description", "example", "aliases", "tags", "type"} <= landing[0].keys()
    claude_skill = source / "generated" / "adapters" / "claude" / "skills" / "rootcause" / "SKILL.md"
    codex_skill = source / "generated" / "adapters" / "codex" / "skills" / "rootcause" / "SKILL.md"
    assert "not a verified native command" in claude_skill.read_text(encoding="utf-8")
    assert codex_skill.exists()


# ---- P2-31-01: tool intake/audit, codebase benchmark, token report, tool explanation and capability scout reuse the ONE command registry
NEW_TOOLING_COMMANDS = {"tool-intake", "tool-audit", "codebase-benchmark", "token-report", "tool-explain", "capability-scout"}


def test_tooling_commands_live_in_the_command_registry_and_validate():
    bundle = load_bundle()
    assert NEW_TOOLING_COMMANDS <= set(bundle.commands)
    assert validate_bundle(bundle) == []
    for name in NEW_TOOLING_COMMANDS:
        data = bundle.commands[name].data
        assert data["implementation_type"] != "native" and data["status"] == "active"
        assert set(data["related_commands"]) <= set(bundle.commands)


def test_generated_adapters_derive_from_the_registry_without_drift(tmp_path):
    import shutil
    from shabi_platform.registry import platform_root
    root = platform_root()
    committed = json.loads((root / "generated" / "slash-commands.json").read_text(encoding="utf-8"))
    names = {c["name"] for c in (committed["commands"] if isinstance(committed, dict) and "commands" in committed else committed)}
    assert names == set(load_bundle().commands)  # regenerated: no drift between registry and generated landing page
    for name in NEW_TOOLING_COMMANDS:
        assert (root / "generated" / "adapters" / "claude" / "skills" / name / "SKILL.md").is_file()


def test_no_second_slash_registry_exists():
    from shabi_platform.registry import platform_root
    root = platform_root()
    registries = [p for p in root.rglob("*.yaml") if p.name == "registry.yaml" and "commands" in p.parts and "projects" not in p.parts and ".venv" not in p.parts]
    assert [p.relative_to(root).as_posix() for p in registries] == ["commands/registry.yaml"]
