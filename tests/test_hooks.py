"""Unit, negative, integration, and config-driven-proof tests for the
Lifecycle Hooks Engine: deterministic ALLOW/DENY/WARN/REQUIRE_* decisions,
never advisory prompts.
"""
import argparse
from pathlib import Path

import pytest

from shabi_platform import hooks, cli
from shabi_platform.registry import load_bundle
from shabi_platform.validation import validate_bundle


RULES = {
    "default_action": "ALLOW",
    "events": ["before_commit", "before_release"],
    "rules": [
        {"id": "deny-main", "event": "before_commit", "when": {"branch": {"in": ["main"]}}, "action": "DENY", "message": "no direct commits to main"},
        {"id": "warn-secondary-branch", "event": "before_commit", "when": {"branch": {"equals": "develop"}}, "action": "WARN", "message": "develop is watched"},
        {"id": "require-evidence", "event": "before_release", "when": {"evidence_present": {"truthy": False}}, "action": "REQUIRE_EVIDENCE", "message": "attach evidence"},
    ],
}


def test_no_matching_rule_returns_default_action():
    result = hooks.evaluate("before_commit", {"branch": "feature-x"}, RULES)
    assert result["action"] == "ALLOW"
    assert result["matched_rules"] == []


def test_in_condition_matches_and_denies():
    result = hooks.evaluate("before_commit", {"branch": "main"}, RULES)
    assert result["action"] == "DENY"
    assert result["matched_rules"] == ["deny-main"]


def test_equals_condition_matches_and_warns():
    result = hooks.evaluate("before_commit", {"branch": "develop"}, RULES)
    assert result["action"] == "WARN"


def test_truthy_false_condition_matches_when_field_is_falsy():
    result = hooks.evaluate("before_release", {"evidence_present": False}, RULES)
    assert result["action"] == "REQUIRE_EVIDENCE"


def test_truthy_false_condition_does_not_match_when_field_is_truthy():
    result = hooks.evaluate("before_release", {"evidence_present": True}, RULES)
    assert result["action"] == "ALLOW"


def test_most_restrictive_action_wins_when_multiple_rules_match():
    rules = {
        "default_action": "ALLOW",
        "events": ["before_commit"],
        "rules": [
            {"id": "warn-a", "event": "before_commit", "when": {"x": True}, "action": "WARN", "message": "warn a"},
            {"id": "deny-b", "event": "before_commit", "when": {"y": True}, "action": "DENY", "message": "deny b"},
        ],
    }
    result = hooks.evaluate("before_commit", {"x": True, "y": True}, rules)
    assert result["action"] == "DENY"
    assert result["matched_rules"] == ["deny-b"]


def test_unrelated_event_never_matches_a_rule_for_another_event():
    result = hooks.evaluate("before_push", {"branch": "main"}, RULES)
    assert result["action"] == "ALLOW"


# --- CLI ---------------------------------------------------------------------

def test_cli_hook_check_blocks_on_deny(capsys):
    code = cli.cmd_hook_check(argparse.Namespace(event="before_commit", context='{"branch": "main", "secrets_found": false}'))
    out = capsys.readouterr().out
    assert code == 1
    assert '"action": "DENY"' in out


def test_cli_hook_check_allows_safe_branch(capsys):
    code = cli.cmd_hook_check(argparse.Namespace(event="before_commit", context='{"branch": "my-feature", "secrets_found": false}'))
    out = capsys.readouterr().out
    assert code == 0
    assert '"action": "ALLOW"' in out


def test_cli_hook_check_rejects_non_object_context():
    with pytest.raises(ValueError, match="--context must be a JSON object"):
        cli.cmd_hook_check(argparse.Namespace(event="before_commit", context="[1, 2]"))


def test_cli_hooks_list_prints_rules(capsys):
    assert cli.cmd_hooks_list(argparse.Namespace()) == 0
    assert "deny-direct-commit-to-protected-branch" in capsys.readouterr().out


def test_cli_hooks_install_writes_an_executable_hook(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    code = cli.cmd_hooks_install(argparse.Namespace(repo=str(repo)))
    assert code == 0
    installed = repo / ".git" / "hooks" / "pre-commit"
    assert installed.exists()
    assert "before_commit" in installed.read_text(encoding="utf-8")


def test_cli_hooks_install_fails_explicitly_outside_a_git_repo(tmp_path):
    with pytest.raises(ValueError, match="not a git repository"):
        cli.cmd_hooks_install(argparse.Namespace(repo=str(tmp_path)))


# --- Real-platform integration ------------------------------------------------

def test_real_platform_hook_registry_validates():
    bundle = load_bundle()
    errors = validate_bundle(bundle)
    assert errors == [], errors


def test_real_platform_denies_direct_commit_to_main():
    bundle = load_bundle()
    result = hooks.evaluate("before_commit", {"branch": "main", "secrets_found": False}, bundle.lifecycle_hooks)
    assert result["action"] == "DENY"
    assert "deny-direct-commit-to-protected-branch" in result["matched_rules"]


def test_real_platform_denies_commit_with_secrets_found():
    bundle = load_bundle()
    result = hooks.evaluate("before_commit", {"branch": "feature/x", "secrets_found": True}, bundle.lifecycle_hooks)
    assert result["action"] == "DENY"
    assert "deny-secret-detected-in-tree" in result["matched_rules"]


def test_real_platform_allows_clean_commit_on_a_feature_branch():
    bundle = load_bundle()
    result = hooks.evaluate("before_commit", {"branch": "feature/x", "secrets_found": False}, bundle.lifecycle_hooks)
    assert result["action"] == "ALLOW"


def test_real_platform_requires_approval_for_production_delete():
    bundle = load_bundle()
    result = hooks.evaluate(
        "before_database_write",
        {"environment": "production", "operation": "DELETE", "rollback_plan_present": True},
        bundle.lifecycle_hooks,
    )
    assert result["action"] == "REQUIRE_APPROVAL"


# --- Config-driven proof: adding a hook rule never touches core.py ----------

def _write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_synthetic_hook_rule_is_discovered_from_yaml_with_zero_python_changes(tmp_path):
    root = tmp_path / "fixture-platform"
    _write(root / "hooks" / "registry.yaml", """
version: 1
default_action: ALLOW
events: [synthetic-event]
categories: [synthetic.yaml]
""")
    _write(root / "hooks" / "synthetic.yaml", """
rules:
  - id: deny-synthetic
    event: synthetic-event
    when:
      flag: {truthy: true}
    action: DENY
    message: "synthetic fixture rule fired"
""")
    from shabi_platform.registry import load_lifecycle_hooks
    errors: list[str] = []
    lifecycle_hooks = load_lifecycle_hooks(root, errors)
    assert errors == []
    result = hooks.evaluate("synthetic-event", {"flag": True}, lifecycle_hooks)
    assert result["action"] == "DENY"
    assert result["matched_rules"] == ["deny-synthetic"]


def test_duplicate_rule_id_across_category_files_is_a_load_error(tmp_path):
    root = tmp_path / "fixture-platform"
    _write(root / "hooks" / "registry.yaml", "version: 1\nevents: [e]\ncategories: [a.yaml, b.yaml]\n")
    _write(root / "hooks" / "a.yaml", "rules:\n  - id: dup\n    event: e\n    action: ALLOW\n    message: from a\n")
    _write(root / "hooks" / "b.yaml", "rules:\n  - id: dup\n    event: e\n    action: DENY\n    message: from b\n")
    from shabi_platform.registry import load_lifecycle_hooks
    errors: list[str] = []
    load_lifecycle_hooks(root, errors)
    assert any("duplicate rule id" in error for error in errors)
