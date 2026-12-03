"""Negative tests: invalid configuration must fail loudly and specifically,
never be silently ignored (section 90 / section 10 of the v0.2.0 brief)."""
from pathlib import Path
import pytest
from shabi_platform.registry import load_bundle
from shabi_platform.validation import validate_bundle


def _write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _minimal_valid_root(tmp_path: Path) -> Path:
    root = tmp_path / "platform"
    _write(root / "config" / "platform.yaml", "version: '1.0.0'\n")
    _write(root / "agents" / "registry.yaml", "version: 1\nagents:\n  - alpha\n")
    _write(root / "agents" / "alpha" / "agent.yaml", """
id: alpha
name: "Alpha"
version: 1
description: "A minimal valid agent for negative-test fixtures."
mission: "Serve as a valid baseline agent that negative tests can corrupt."
responsibilities: [baseline]
skills: [skill-a]
tools: {required: [], optional: []}
policies: [policy-a]
definition_of_done: ["baseline behavior confirmed"]
""")
    _write(root / "agents" / "alpha" / "README.md", "# Alpha\n\n" + ("Baseline fixture agent documentation. " * 10))
    _write(root / "skills" / "registry.yaml", "version: 1\nskills:\n  - id: skill-a\n    path: skill-a/SKILL.md\n")
    _write(root / "skills" / "skill-a" / "SKILL.md", """## Purpose
Baseline fixture skill used only to give negative tests a known-valid starting
point that they can then deliberately corrupt, one field at a time.

## When to use
Only inside this test module's fixtures, as the baseline that each negative
test mutates to prove a specific validation rule fires correctly.

## When not to use
Never in real project work; this exists solely to support negative testing
of the validation module itself.

## Procedure
Do the baseline thing in a single deterministic step so that any validation
failure introduced by a test can be attributed to the specific mutation made.

## Validation
Confirmed by the fixture test asserting zero errors on the unmodified
baseline before any corrupting mutation is applied.

## Evidence Requirements
The passing baseline test (`test_baseline_fixture_is_valid`) is the evidence
that this fixture itself is valid before it gets used elsewhere.

## Outputs
A valid, loadable skill resource that other negative tests can safely mutate.

## Anti-patterns
Do not use this fixture outside of the validation negative-test module.
""")
    _write(root / "tools" / "registry.yaml", "version: 1\ntools: {}\n")
    _write(root / "workflows" / "registry.yaml", "version: 1\nworkflows: []\n")
    _write(root / "policies" / "registry.yaml", "version: 1\npolicies:\n  - id: policy-a\n    path: policy-a.md\n")
    _write(root / "policies" / "policy-a.md", "# Policy A\n\n" + ("Baseline fixture policy content. " * 5))
    _write(root / "conductor" / "routing-rules.yaml", "version: 1\ndefaults: {agents: [], skills: []}\nrules: []\n")
    _write(root / "conductor" / "task-taxonomy.yaml", "version: 1\ntags:\n  feature:\n    default: true\n")
    _write(root / "conductor" / "risk-rules.yaml", "version: 1\ndefault_level: low\nrules: []\n")
    return root


def test_baseline_fixture_is_valid(tmp_path):
    root = _minimal_valid_root(tmp_path)
    errors = validate_bundle(load_bundle(root))
    assert errors == [], errors


def test_missing_registered_agent_file_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    (root / "agents" / "alpha" / "agent.yaml").unlink()
    errors = validate_bundle(load_bundle(root))
    assert any("alpha" in e for e in errors)


def test_agent_referencing_unknown_skill_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    agent_path = root / "agents" / "alpha" / "agent.yaml"
    agent_path.write_text(agent_path.read_text(encoding="utf-8").replace("skills: [skill-a]", "skills: [does-not-exist]"), encoding="utf-8")
    errors = validate_bundle(load_bundle(root))
    assert any("does-not-exist" in e for e in errors)


def test_agent_referencing_unknown_tool_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    agent_path = root / "agents" / "alpha" / "agent.yaml"
    agent_path.write_text(
        agent_path.read_text(encoding="utf-8").replace("tools: {required: [], optional: []}", "tools: {required: [nonexistent-tool], optional: []}"),
        encoding="utf-8",
    )
    errors = validate_bundle(load_bundle(root))
    assert any("nonexistent-tool" in e for e in errors)


def test_agent_referencing_unknown_policy_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    agent_path = root / "agents" / "alpha" / "agent.yaml"
    agent_path.write_text(agent_path.read_text(encoding="utf-8").replace("policies: [policy-a]", "policies: [ghost-policy]"), encoding="utf-8")
    errors = validate_bundle(load_bundle(root))
    assert any("ghost-policy" in e for e in errors)


def test_routing_rule_referencing_unknown_agent_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "conductor" / "routing-rules.yaml", """
version: 1
defaults: {agents: [], skills: []}
rules:
  - id: broken-rule
    when_any: [some-tag]
    add_agents: [ghost-agent]
""")
    errors = validate_bundle(load_bundle(root))
    assert any("ghost-agent" in e for e in errors)


def test_duplicate_routing_rule_id_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "conductor" / "routing-rules.yaml", """
version: 1
defaults: {agents: [], skills: []}
rules:
  - id: dup
    when_any: [tag-one]
  - id: dup
    when_any: [tag-two]
""")
    errors = validate_bundle(load_bundle(root))
    assert any("duplicate rule id" in e for e in errors)


def test_invalid_yaml_fails_with_explicit_error(tmp_path):
    root = _minimal_valid_root(tmp_path)
    (root / "agents" / "alpha" / "agent.yaml").write_text("id: alpha\n  bad_indent: [oops\n", encoding="utf-8")
    errors = validate_bundle(load_bundle(root))
    assert any("agents.alpha" in e for e in errors)


def test_bad_semver_platform_version_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "config" / "platform.yaml", "version: 'not-a-version'\n")
    errors = validate_bundle(load_bundle(root))
    assert any("not-a-version" in e for e in errors)


def test_skeleton_skill_fails_min_length(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "skills" / "skill-a" / "SKILL.md", "## Purpose\ntoo short\n")
    errors = validate_bundle(load_bundle(root))
    assert any("skill-a" in e for e in errors)


def test_skill_missing_required_section_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    text = (root / "skills" / "skill-a" / "SKILL.md").read_text(encoding="utf-8")
    text = text.replace(
        "## Anti-patterns\nDo not use this fixture outside of the validation negative-test module.\n",
        "",
    )
    _write(root / "skills" / "skill-a" / "SKILL.md", text)
    errors = validate_bundle(load_bundle(root))
    assert any("Anti-patterns" in e for e in errors)


def test_agent_id_mismatch_with_registered_id_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    agent_path = root / "agents" / "alpha" / "agent.yaml"
    agent_path.write_text(agent_path.read_text(encoding="utf-8").replace("id: alpha", "id: not-alpha"), encoding="utf-8")
    errors = validate_bundle(load_bundle(root))
    assert any("does not match registered id" in e for e in errors)


def test_skeleton_readme_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "agents" / "alpha" / "README.md", "See agent.yaml.\n")
    errors = validate_bundle(load_bundle(root))
    assert any("README" in e for e in errors)


def test_runtime_hook_unknown_event_and_handler_fail(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "runtime" / "registry.yaml", """
version: 1
event_types: [session.started]
handlers:
  record:
    implementation: fixture.handlers:record
    permissions: [state-write]
    timeout_seconds: 5
hooks:
  broken:
    event_types: [unknown.event]
    handler: missing
    failure_mode: closed
""")
    errors = validate_bundle(load_bundle(root))
    assert any("unknown event types" in error for error in errors)
    assert any("unknown handler" in error for error in errors)


def test_adapter_mapping_unknown_runtime_event_fails(tmp_path):
    root = _minimal_valid_root(tmp_path)
    _write(root / "runtime" / "registry.yaml", "version: 1\nevent_types: [session.started]\nhandlers: {}\nhooks: {}\n")
    _write(root / "adapters" / "registry.yaml", """
version: 1
adapters:
  fixture:
    version: 1
    artifact_root: .fixture/skills
    features: {hooks: PARTIAL}
    event_mappings: {SessionEnd: session.ended}
    unsupported: []
""")
    errors = validate_bundle(load_bundle(root))
    assert any("unknown runtime event" in error for error in errors)
