"""Unit tests for the real platform registries: loading, counts, and full
schema + cross-reference validation (the actual repository must be clean)."""
from shabi_platform.registry import load_bundle, platform_root
from shabi_platform.validation import validate_bundle
from shabi_platform.graph import build_capability_graph
from shabi_platform.core import audit


def test_platform_root_points_at_repo_root():
    root = platform_root()
    assert (root / "agents" / "registry.yaml").exists()
    assert (root / "src" / "shabi_platform" / "core.py").exists()


def test_bundle_loads_with_no_load_errors():
    bundle = load_bundle()
    assert bundle.load_errors == []


def test_registered_counts_match_current_vocabulary():
    bundle = load_bundle()
    assert len(bundle.agents) == 27
    # W6: +26 skills (25 new domain skills + the registered editorial skill), +12 workflows; W7: +1 skill and +1 workflow (artifact-production); W9: +1 workflow (external-capability-scout)
    assert len(bundle.skills) == 91
    assert len(bundle.tools) == 32
    assert len(bundle.workflows) == 33
    assert len(bundle.policies) == 21


def test_real_platform_bundle_has_zero_validation_errors():
    bundle = load_bundle()
    errors = validate_bundle(bundle)
    assert errors == [], "\n".join(errors)


def test_audit_reports_pass_on_real_platform():
    report = audit()
    assert report["status"] == "PASS", report["errors"]
    assert report["agents"] == 27
    assert report["skills"] == 91


def test_capability_graph_covers_every_agent():
    bundle = load_bundle()
    graph = build_capability_graph(bundle)
    assert set(graph.agent_ids()) == set(bundle.agents)
    for agent_id in graph.agent_ids():
        # every agent must declare at least one skill under the v0.2.0 standard
        assert graph.agent_skills.get(agent_id), f"{agent_id} declares no skills"


def test_no_orphaned_skills_or_tools():
    report = audit()
    assert report["orphaned_skills"] == [], report["orphaned_skills"]
    assert report["orphaned_tools"] == [], report["orphaned_tools"]
