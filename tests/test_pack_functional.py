"""W6 part 2: functional domain packs. Real skills/workflows exist, are registered and referenced, and every pack
marked TESTED has a deterministic dry run of its representative workflow. Remaining gaps keep a pack DRAFT."""
from __future__ import annotations

import pytest
import yaml

from shabi_platform.core import audit
from shabi_platform.packs import load_packs, pack_dry_run
from shabi_platform.registry import load_bundle, platform_root
from shabi_platform.schemas import validate_skill_markdown

ROOT = platform_root()
NEW_SKILLS = [
    "requirements-elicitation", "test-driven-development", "safe-refactoring", "code-review-practice", "threat-modeling",
    "prd-authoring", "kpi-outcome-definition", "prioritization-roadmap", "forecasting-assumptions", "accounting-aware-review",
    "budget-planning", "issue-triage-escalation", "reply-drafting-approval", "feedback-synthesis", "sop-authoring",
    "workflow-analysis", "prompt-engineering", "red-team-exercises", "tutorial-authoring", "marketing-planning",
    "experiment-design", "source-provenance-research", "cardinality-analysis", "type-safe-queries", "eval-authoring",
    "communication-editorial-quality",
]
NEW_WORKFLOWS = [
    "requirements-to-tdd", "threat-model-review", "prd-to-kpi", "financial-forecast-review", "support-triage-reply",
    "sop-creation", "ai-prompt-eval-redteam", "marketing-plan-draft", "research-with-provenance", "visual-qa-review",
    "bi-readonly-report", "editorial-review",
]
STRUCTURAL = ["software-engineering", "data-bi", "product-management", "business-finance", "customer-success", "operations",
          "ai-learning", "editorial-quality"]
DRAFT = {
    "marketing-growth": "NOT_VERIFIED",  # SEO/analytics/CRO skills now exist; live platform data and the external source stay unverified
    "documents-research": "Visual rendering of DOCX",
    "design-creative": "Generative image",  # brand skill exists; generative production stays NOT_CONNECTED
}
GAP_CLOSED = ["quality-engineering", "devops-security"]  # P1-G-04 / P1-G-06: database, UI-visual and environment-management skills authored


@pytest.fixture(scope="module")
def bundle():
    return load_bundle(ROOT)


@pytest.fixture(scope="module")
def packs():
    return load_packs(ROOT)


def _wf(wid):
    return yaml.safe_load((ROOT / "workflows" / f"{wid}.yaml").read_text(encoding="utf-8"))


def test_audit_passes_with_all_new_content():
    report = audit()
    assert report["status"] == "PASS", report["errors"]
    assert report["orphaned_skills"] == []


@pytest.mark.parametrize("sid", NEW_SKILLS)
def test_new_skill_is_registered_valid_and_substantive(bundle, sid):
    assert sid in bundle.skills
    text = bundle.skills[sid].text
    assert validate_skill_markdown(sid, text) == []
    low = text.lower()
    assert len(text) > 1800
    assert "never" in low or "not " in low  # boundary / negative guidance exists
    assert "evidence" in low


@pytest.mark.parametrize("sid", NEW_SKILLS)
def test_new_skill_is_referenced_by_an_agent(bundle, sid):
    assert any(sid in a.data.get("skills", []) for a in bundle.agents.values())


@pytest.mark.parametrize("wid", NEW_WORKFLOWS)
def test_new_workflow_registered_with_real_steps_and_gates(bundle, wid):
    assert wid in bundle.workflows
    d = _wf(wid)
    assert len(d["steps"]) >= 6 and len(d["gates"]) >= 4 and d["failure_handling"] and d["evidence"]
    assert len(set(d["steps"])) == len(d["steps"])
    assert all(a in bundle.agents for a in d["agents"]) and all(s in bundle.skills for s in d["skills"])


@pytest.mark.parametrize("pid", STRUCTURAL)
def test_structural_pack_is_draft_with_honest_note_and_workflow_representative(packs, pid):
    # QA review: these dry-run/keyword checks are self-referential, so the packs are DRAFT, not TESTED.
    m = packs[pid]
    assert m["maturity"] == "DRAFT" and m["gaps"] == []
    assert "Structural validation only; no domain-expert review or live execution evidence" in m["risks"]
    assert not m.get("evidence")
    assert "workflow" in m["representative_workflow"]
    assert m["representative_workflow"]["workflow"] in NEW_WORKFLOWS


@pytest.mark.parametrize("pid", STRUCTURAL)
def test_tested_pack_dry_run_is_deterministic_and_matches_workflow(packs, pid):
    plan = pack_dry_run(pid, ROOT)
    wid = packs[pid]["representative_workflow"]["workflow"]
    assert plan["executed"] is False and plan["mode"] == "dry_run"
    assert plan["steps"] == _wf(wid)["steps"]
    assert plan == pack_dry_run(pid, ROOT)
    assert "plan only" in plan["statement"]
    assert wid in plan["workflows"]


@pytest.mark.parametrize("pid", STRUCTURAL)
def test_tested_pack_workflow_skills_belong_to_the_pack(packs, pid):
    wid = packs[pid]["representative_workflow"]["workflow"]
    assert set(_wf(wid)["skills"]) <= set(packs[pid]["skills"])
    assert set(_wf(wid)["agents"]) <= set(packs[pid]["agents"])


@pytest.mark.parametrize("pid,needle", sorted(DRAFT.items()))
def test_draft_packs_keep_honest_remaining_gap(packs, pid, needle):
    m = packs[pid]
    assert m["maturity"] == "DRAFT"
    assert any(needle.lower() in g.lower() for g in m["gaps"])


def test_pack_maturity_summary_matches_expected(packs):
    assert [p for p, m in packs.items() if m["maturity"] == "TESTED"] == []
    assert sorted(p for p, m in packs.items() if m["maturity"] == "DRAFT") == sorted(set(DRAFT) | set(STRUCTURAL) | set(GAP_CLOSED))


@pytest.mark.parametrize("pid,skills", [("quality-engineering", ["database-testing", "visual-regression-testing"]), ("devops-security", ["environment-management"]),
                                         ("marketing-growth", ["seo-optimization", "analytics-reporting", "conversion-optimization"]), ("design-creative", ["brand-identity"])])
def test_gap_skills_are_registered_carried_valid_and_in_the_pack(packs, bundle, pid, skills):
    graph_carriers = {a: set(r.data.get("skills") or []) for a, r in bundle.agents.items()}
    for sid in skills:
        assert sid in packs[pid]["skills"] and sid in bundle.skills
        assert validate_skill_markdown(sid, bundle.skills[sid].text) == []
        assert any(sid in carried for carried in graph_carriers.values())


@pytest.mark.parametrize("pid", GAP_CLOSED)
def test_closed_gap_packs_declare_no_gaps_but_stay_draft(packs, pid):
    assert packs[pid]["gaps"] == [] and packs[pid]["maturity"] == "DRAFT"


def _gates(wid):
    return " ".join(_wf(wid)["gates"]).lower()


def test_customer_success_never_sends():
    g = _gates("support-triage-reply")
    assert "not sent" in g and "explicit approval" in g and "personal data" in g
    assert _wf("support-triage-reply")["steps"][-1] == "stop-nothing-is-sent"


def test_marketing_workflow_no_publish_no_invented_metrics():
    g = _gates("marketing-plan-draft")
    assert "no publish" in g and "invented" in g
    assert _wf("marketing-plan-draft")["steps"][-1] == "stop-nothing-is-published"


def test_finance_workflow_read_only_no_transactions():
    g = _gates("financial-forecast-review")
    assert "no financial transaction" in g and "never filled with invented" in g


def test_data_bi_workflow_read_only_and_parameterized():
    g = _gates("bi-readonly-report")
    assert "read-only" in g and "parameterized" in g and "private schema" in g


def test_threat_model_requires_authorization_and_is_analysis_only():
    g = _gates("threat-model-review")
    assert "authorization" in g and "no scanning" in g
    assert _wf("threat-model-review")["steps"][0] == "confirm-authorization-and-scope"


def test_red_team_workflow_authorized_synthetic_only():
    g = _gates("ai-prompt-eval-redteam")
    assert "authorized" in g and "synthetic" in g


def test_tdd_workflow_requires_red_evidence_and_independent_reviewer():
    g = _gates("requirements-to-tdd")
    assert "red" in g and "different identity" in g


def test_research_workflow_never_sends_private_data_out():
    assert "never sent to external search" in _gates("research-with-provenance")


def test_visual_qa_requires_captured_evidence_only():
    g = _gates("visual-qa-review")
    assert "actually captured" in g and "not run" in g


def test_editorial_workflow_falls_back_and_no_bypass_claim():
    g = _gates("editorial-review")
    assert "original text is returned" in g and "bypass" in g


def test_skill_forbids_fabrication_where_required():
    names = ("forecasting-assumptions", "kpi-outcome-definition", "marketing-planning", "reply-drafting-approval", "threat-modeling")
    texts = {s: (ROOT / "skills" / s / "SKILL.md").read_text(encoding="utf-8").lower() for s in names}
    assert "invent" in texts["marketing-planning"] and "never" in texts["kpi-outcome-definition"]
    assert "never" in texts["reply-drafting-approval"] and "not sent" in texts["reply-drafting-approval"]
    assert "authoriz" in texts["threat-modeling"] and "assumption" in texts["forecasting-assumptions"]


def test_all_pack_permissions_remain_safe(packs):
    for m in packs.values():
        p = m["permissions"]
        assert p["auto_send"] is False and p["auto_publish"] is False and p["financial_transactions"] is False
