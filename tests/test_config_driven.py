"""Mandatory proof that the runtime is genuinely config-driven (section 87 of
the v0.2.0 brief): a synthetic Agent/Skill/routing rule added purely as YAML
fixtures must be discovered by the generic loader/router with zero changes to
src/shabi_platform/*.py.
"""
from pathlib import Path
from shabi_platform.registry import load_bundle
from shabi_platform.validation import validate_bundle
from shabi_platform.routing import build_plan


def _write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


SKILL_BODY = """## Purpose
This synthetic skill exists only to prove the platform discovers new
capabilities from configuration alone, with no Python code changes.

## When to use
Only inside the config-driven proof test fixture.

## When not to use
Never in real project work; this is a test-only fixture skill.

## Procedure
1. Register the skill id in a fixture skills/registry.yaml.
2. Point it at this SKILL.md file.
3. Confirm the generic loader picks it up without any core.py edits.

## Decision rules
If the synthetic id appears in a built plan when its trigger tag is present,
the runtime is proven config-driven for this dimension.

## Validation
The test asserts `synthetic-skill` is present in the plan returned by
`build_plan` once the fixture routing rule matches.

## Failure modes and recovery
If the id does not appear, the loader or router has a hard-coded assumption
that must be removed.

## Evidence Requirements
The pytest assertion itself is the evidence; no external proof is needed for
a fixture-only skill.

## Outputs
A discoverable `synthetic-skill` capability entry inside the fixture bundle.

## Anti-patterns
Do not reuse this fixture skill outside of this test.
"""


def _build_fixture_root(tmp_path: Path) -> Path:
    root = tmp_path / "fixture-platform"

    _write(root / "config" / "platform.yaml", "version: '9.9.9'\nname: Fixture Platform\n")

    _write(root / "agents" / "registry.yaml", "version: 1\nagents:\n  - synthetic-agent\n")
    _write(root / "agents" / "synthetic-agent" / "agent.yaml", """
id: synthetic-agent
name: "Synthetic Test Agent"
version: 1
description: "A synthetic agent used only to prove config-driven discovery."
mission: "Prove that adding a new agent via YAML alone is enough for the runtime to discover it, with no Python changes."
responsibilities: [prove-config-driven-discovery]
skills: [synthetic-skill]
tools: {required: [], optional: []}
policies: [synthetic-policy]
definition_of_done: ["synthetic-agent appears in a plan when its trigger tag is present"]
""")
    _write(
        root / "agents" / "synthetic-agent" / "README.md",
        "# Synthetic Test Agent\n\nThis fixture-only agent exists purely to prove the "
        "Shabi Agent Platform runtime discovers new capabilities from registry "
        "configuration alone, without any change to the Python runtime. " * 3,
    )

    _write(root / "skills" / "registry.yaml", "version: 1\nskills:\n  - id: synthetic-skill\n    path: synthetic-skill/SKILL.md\n")
    _write(root / "skills" / "synthetic-skill" / "SKILL.md", SKILL_BODY)

    _write(root / "tools" / "registry.yaml", "version: 1\ntools: {}\n")
    _write(root / "workflows" / "registry.yaml", "version: 1\nworkflows: []\n")

    _write(root / "policies" / "registry.yaml", "version: 1\npolicies:\n  - id: synthetic-policy\n    path: synthetic-policy.md\n")
    _write(
        root / "policies" / "synthetic-policy.md",
        "# Synthetic Policy\n\nFixture-only policy content used solely by the config-driven proof test. " * 3,
    )

    _write(root / "conductor" / "routing-rules.yaml", """
version: 1
defaults:
  agents: []
  skills: []
rules:
  - id: synthetic-trigger
    when_any: [synthetic-tag]
    add_agents: [synthetic-agent]
    add_skills: [synthetic-skill]
""")
    _write(root / "conductor" / "task-taxonomy.yaml", """
version: 1
tags:
  synthetic-tag:
    keywords_en: ["synthetic-capability-marker"]
  feature:
    default: true
""")
    _write(root / "conductor" / "risk-rules.yaml", "version: 1\ndefault_level: low\nrules: []\n")
    return root


def test_fixture_bundle_is_internally_valid(tmp_path):
    root = _build_fixture_root(tmp_path)
    bundle = load_bundle(root)
    errors = validate_bundle(bundle)
    assert errors == [], errors


def test_synthetic_capability_is_routed_without_python_changes(tmp_path):
    root = _build_fixture_root(tmp_path)
    bundle = load_bundle(root)
    plan = build_plan("Please exercise the synthetic-capability-marker path", {}, bundle, validate=False)  # synthetic fixture manifest ({}): routing.build_plan validates by default
    assert "synthetic-agent" in plan["agents"]
    assert "synthetic-skill" in plan["skills"]


def test_synthetic_capability_absent_when_trigger_not_present(tmp_path):
    root = _build_fixture_root(tmp_path)
    bundle = load_bundle(root)
    plan = build_plan("A completely unrelated task", {}, bundle, validate=False)  # synthetic fixture manifest
    assert "synthetic-agent" not in plan["agents"]
