"""Routing matrix tests: prove the Conductor routes realistic tasks to sensible
teams across the required domain matrix (section 66 / section 88 of the brief)."""
import yaml
from shabi_platform.core import build_plan, platform_root


def _load_example(name: str) -> dict:
    path = platform_root() / "examples" / name / ".shabi" / "project.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


FLOWPROOF = _load_example("flowproof")
MONGO = _load_example("mongo-reporting")


def test_frontend_routes_to_ui_roles_and_tools():
    p = build_plan("Add a new analytics dashboard screen", FLOWPROOF)
    assert {"frontend", "ui-ux", "senior-qa"} <= set(p["agents"])
    assert {"playwright", "skillui"} <= set(p["tools"])


def test_backend_api_routes_to_backend_and_contract_testing():
    p = build_plan("Add a new API endpoint for order status", FLOWPROOF)
    assert {"backend", "senior-qa"} <= set(p["agents"])
    assert "contract-testing" in p["skills"]


def test_sql_metabase_routes_to_sql_and_dba():
    p = build_plan("Create a Metabase billing report", MONGO)
    assert {"sql", "dba", "senior-qa"} <= set(p["agents"])
    assert "metabase-reporting" in p["skills"]
    assert p["workflow"] == "database-change"


def test_mongo_routes_to_mongodb_expert_not_sql():
    p = build_plan("Create MongoDB aggregation for monthly customers", MONGO)
    assert {"mongodb", "dba"} <= set(p["agents"])
    assert "sql" not in p["agents"]
    assert "playwright" not in p["tools"]


def test_data_pipeline_routes_to_python_data_engineer():
    p = build_plan("Build a Mongo multi-tenant Excel export", MONGO)
    assert {"python-data-engineer", "data-quality-reconciliation", "senior-qa"} <= set(p["agents"])
    assert p["workflow"] == "data-export-reconciliation"


def test_golden_data_drift_routes_to_data_quality_reconciliation():
    p = build_plan("Check Golden Data drift on the customers collection", MONGO)
    assert {"data-quality-reconciliation", "senior-qa"} <= set(p["agents"])
    assert p["workflow"] == "golden-data-drift"


def test_mobile_message_reader_bug_routes_to_android_and_mobile_qa():
    p = build_plan("Fix repeated WhatsApp prompts in Message Reader", FLOWPROOF)
    assert {"android-mobile", "mobile-qa", "senior-qa"} <= set(p["agents"])


def test_release_routes_to_release_manager_and_flowproof_gate():
    p = build_plan("Release version 2.1.0", FLOWPROOF)
    assert "release-manager" in p["agents"]
    assert p["workflow"] == "release"
    assert "flowproof:independent_release_gate" in p["gates"]


def test_image_restoration_routes_to_image_expert():
    p = build_plan("Improve an old family photo without changing faces", FLOWPROOF)
    assert "image-expert" in p["agents"]
    assert "identity-preserving-restoration" in p["skills"]


def test_second_brain_routes_to_knowledge_and_agent_system_architects():
    p = build_plan("Design the Second Brain knowledge system", FLOWPROOF)
    assert {"knowledge-architect", "agent-system-architect"} <= set(p["agents"])


def test_security_task_requires_security_review_gate():
    p = build_plan("Run a security vulnerability review", FLOWPROOF)
    assert "security" in p["agents"]
    assert "security-review" in p["gates"]
    assert p["risk"] == "high"


def test_incident_routes_to_incident_investigator_with_high_risk():
    p = build_plan("Production incident: the site is down", FLOWPROOF)
    assert "incident-root-cause-investigator" in p["agents"]
    assert p["workflow"] == "incident"
    assert p["risk"] == "high"


def test_ci_failure_routes_to_devops_and_release_manager():
    p = build_plan("Our CI pipeline failed on the last push", FLOWPROOF)
    assert {"devops", "release-manager"} <= set(p["agents"])
    assert p["workflow"] == "ci-failure-recovery"


def test_agent_system_change_routes_to_agent_system_architect():
    p = build_plan("Add a new Skill to the agent platform capability system", FLOWPROOF)
    assert "agent-system-architect" in p["agents"]
    assert p["workflow"] == "agent-system-change"


def test_bug_fix_default_routing():
    p = build_plan("There is a bug where the export crashes", FLOWPROOF)
    assert p["workflow"] == "bug-fix"
    assert "root-cause-analysis" in p["skills"]


def test_unclassified_task_defaults_to_feature_workflow():
    p = build_plan("Some completely generic task description", FLOWPROOF)
    assert "feature" in p["classification"]
    assert p["workflow"] == "feature"


# --- codebase-intelligence routing matrix: task shape -> provider eligibility, via governance metadata only (no vendor branches)

import pytest
from shabi_platform.governance import NOT_ELIGIBLE, broker_select
from shabi_platform.registry import load_bundle


@pytest.mark.parametrize("tags,expected", [
    ({"repository-orientation"}, {"codebase-memory", "repomix"}),            # orientation / one-shot handoff overview
    ({"impact-analysis"}, {"codebase-memory"}),                              # broad impact -> graph provider
    ({"cross-layer-trace"}, {"codebase-memory"}),
    ({"symbol-navigation"}, {"serena"}),                                     # exact symbol -> symbol provider
    ({"codebase-investigation"}, {"codebase-memory", "serena"}),
])
def test_codebase_task_shape_routes_by_metadata(tags, expected):
    tools = load_bundle().tools
    cands = {"codebase-memory", "serena", "repomix", "graft", "gitnexus"}
    project = {"schemaVersion": 3, "data": {"classification": "PUBLIC"}, "tool_policy": {"profile": "private"}, "tools": {t: True for t in cands}}
    res = broker_select(tools, cands, project, {"task_tags": tags, "write_required": False})
    eligible = {d["tool"] for d in res["decisions"] if d["decision"] != NOT_ELIGIBLE}
    assert expected <= eligible and not ({"graft", "gitnexus"} & set(res["selected"]))


def test_experimental_codebase_providers_denied_outside_private_profile_and_write_needs_flag():
    tools = load_bundle().tools
    corp = {"schemaVersion": 3, "data": {"classification": "PUBLIC"}, "tool_policy": {"profile": "corporate"}, "tools": {"serena": True}}
    res = broker_select(tools, {"serena"}, corp, {"task_tags": {"symbol-navigation"}, "write_required": True})
    assert res["selected"] == [] and res["decisions"][0]["decision"] == "DENY"
    assert any("EXPERIMENTAL" in r for r in res["decisions"][0]["reasons"])
    assert "replace_symbol_body" in tools["serena"]["governance"]["write_capabilities"]  # writes exist only behind write_required
