"""P1-F-03 (round 11 gap): duplicate-responsibility detection against the REAL agent registry.

The expectations below were written AFTER the thresholds in config/agent-factory.yaml were fixed and use phrases that were not used
to tune them (HELD_OUT). A second block pins the verifier's own failing phrases. Every case is run as a plain sentence AND as a
mapping with capabilities_required and must give the same answer (string and dict inputs are normalised identically)."""
from __future__ import annotations

import pytest

from shabi_platform import agent_factory as af
from shabi_platform.registry import load_bundle, platform_root

ROOT = platform_root()

# phrase -> (existing id, blocked_privileged). None means "genuinely new role: a specialist is generated".
HELD_OUT = {
    "QA engineer": ("senior-qa", False),
    "front-end developer": ("frontend", False),
    "mobile QA tester": ("mobile-qa", False),
    "solution architect": ("solution-architect", True),
    "product manager": ("product", False),
    "documentation lead": ("technical-documentation", True),
    "docs author": ("technical-documentation", True),
    "technical documentation writer": ("technical-documentation", True),
    "site reliability engineer": ("incident-root-cause-investigator", True),
    "incident response engineer": ("incident-root-cause-investigator", True),
    "back end developer": ("backend", True),
    "security analyst": ("security", True),
    "sql developer": ("sql", True),
    "devops engineer": ("devops", True),
    "tax advisor": None,
    "legal counsel": None,
    "translator": None,
    "UX researcher": ("ui-ux", False),  # round 14: ux/ui roles are in the role_domains taxonomy
    "payroll accountant": None,
    "game designer": None,
    "podcast producer": None,
    "social media copywriter": None,
    "sales negotiator": None,
}

# phrases from the round-11 verification (V-B.json) that the previous implementation turned into duplicate agents
VERIFIER = {
    "technical writer": ("technical-documentation", True),
    "docs writer": ("technical-documentation", True),
    "release engineer": ("release-manager", True),
    "incident responder": ("incident-root-cause-investigator", True),
    "on-call SRE": ("incident-root-cause-investigator", True),
    "frontend developer": ("frontend", False),
}


@pytest.fixture(scope="module")
def base():
    return load_bundle(ROOT)


def _forms(phrase):
    sentence = f"We need a {phrase} for the team"
    return {
        "sentence": sentence,
        "mapping": {"requirement": sentence, "capabilities_required": [phrase]},
        "mapping-other-wording": {"requirement": f"Looking for a {phrase} to help us", "capabilities_required": [phrase]},
    }


def _outcome(request, base):
    rep = af.analyze_requirement(request, ROOT, bundle=base)["capability_report"]
    return {
        "reused": sorted({(r["existing_id"], bool(r.get("blocked_privileged"))) for r in rep["reused_by_id"]}),
        "generated": [g["agent_id"] for g in rep["generated"]],
        "conflicts": [c["kind"] for c in rep["conflicts"]],
    }


def test_held_out_set_is_large_enough_and_covers_both_outcomes():
    assert len(HELD_OUT) >= 15
    assert any(v is None for v in HELD_OUT.values()) and any(v is not None for v in HELD_OUT.values())


@pytest.mark.parametrize("phrase", sorted({**HELD_OUT, **VERIFIER}))
def test_role_phrase_is_reused_or_generated_consistently_for_every_input_form(base, phrase):
    expected = {**HELD_OUT, **VERIFIER}[phrase]
    outs = {name: _outcome(req, base) for name, req in _forms(phrase).items()}
    first = next(iter(outs.values()))
    for name, out in outs.items():
        assert out == first, f"{phrase!r}: {name} differs from the plain sentence: {out} vs {first}"
    if expected is None:  # round 17: a genuinely new role is NOT created silently; it asks for confirmation (and the same in every input form)
        assert first["reused"] == [] and first["generated"] == [] and first["conflicts"] == ["new_role_needs_confirmation"], first
        confirmed = af.analyze_requirement({"requirement": f"Need a {phrase} for our team", "capabilities_required": [phrase], "confirmed_new_roles": [phrase]}, ROOT, bundle=base)
        assert len(confirmed["capability_report"]["generated"]) == 1  # explicit confirmation creates it
        return
    eid, blocked = expected
    assert first["reused"] == [(eid, blocked)], first
    assert first["generated"] == [], f"{phrase!r} must not generate a duplicate agent: {first}"
    if blocked:
        assert first["conflicts"] == ["duplicate_responsibility_privileged"]
    else:
        assert "duplicate_responsibility_privileged" not in first["conflicts"]


def test_non_privileged_reuse_becomes_a_producer_step_owned_by_the_existing_agent(base):
    a = af.analyze_requirement("Need a frontend developer for our team", ROOT, bundle=base)
    owners = {s["owner"] for s in a["step_plan"] if s["role"] == "producer"}
    assert owners == {"frontend"}  # not senior-qa (the old "ui" testing keyword hijack)


def test_frontend_developer_is_not_routed_to_the_qa_testing_agent(base):
    for req in ("Need a frontend developer for our team", {"requirement": "Need a frontend developer", "capabilities_required": ["frontend developer"]}):
        a = af.analyze_requirement(req, ROOT, bundle=base)
        assert "senior-qa" not in {s["owner"] for s in a["step_plan"] if s["role"] == "producer"}


def test_privileged_agent_is_blocked_with_an_explicit_reuse_path_by_id(base):
    a = af.analyze_requirement("Need a release engineer for our team", ROOT, bundle=base)
    conflict = a["capability_report"]["conflicts"][0]
    assert conflict["kind"] == "duplicate_responsibility_privileged" and conflict["reuse_by_id"] == "release-manager"
    assert a["capability_report"]["generated"] == []
    # the sanctioned path: name it by id
    b = af.analyze_requirement({"requirement": "Need a release engineer for our team", "capabilities_required": ["release-manager"]}, ROOT, bundle=base)
    rep = b["capability_report"]
    assert rep["generated"] == [] and rep["reused_by_id"][0]["existing_id"] == "release-manager" and rep["reused_by_id"][0]["method"] == "by-id"
    assert "release-manager" in {s["owner"] for s in b["step_plan"]}


def test_natural_text_naming_a_privileged_id_is_still_blocked(base):
    """Only an EXPLICIT capabilities_required entry may reuse a privileged agent by id; a sentence that merely says its name may not."""
    rep = af.analyze_requirement("Need a release manager for our team", ROOT, bundle=base)["capability_report"]
    assert rep["reused_by_id"][0]["blocked_privileged"] is True and rep["generated"] == []


def test_genuinely_new_role_still_generates_in_both_forms(base):
    for req in ("Need a tax advisor for our team", {"requirement": "Need a tax advisor for our team", "capabilities_required": ["tax advisor"]}):
        rep = af.analyze_requirement(req, ROOT, bundle=base)["capability_report"]
        assert rep["reused_by_id"] == [] and rep["generated"] == [] and [c["kind"] for c in rep["conflicts"]] == ["new_role_needs_confirmation"]
    rep = af.analyze_requirement({"requirement": "Need a tax advisor for our team", "capabilities_required": ["tax advisor"], "confirmed_new_roles": ["tax advisor"]}, ROOT, bundle=base)["capability_report"]
    assert len(rep["generated"]) == 1


def test_role_phrase_extraction_is_lexical_and_conservative():
    dd = af.load_factory_config(ROOT)["duplicate_detection"]
    assert af.extract_role_phrases("Need a docs writer for our team", dd) == ["docs writer"]
    assert af.extract_role_phrases("We need a QA tester to write test plans", dd) == ["qa tester"]
    assert af.extract_role_phrases("technical writer for user guides", dd) == ["technical writer"]
    # an arbitrary sentence without a lead-in is never mined for role phrases
    assert af.extract_role_phrases("regression testing and independent qa review of a release", dd) == []


def test_changing_a_threshold_in_config_changes_the_decision(base):
    cfg = af.load_factory_config(ROOT)
    cfg["duplicate_detection"]["enabled"] = False
    rep = af.analyze_requirement("Need a QA engineer for our team", ROOT, config=cfg, bundle=base)["capability_report"]
    assert rep["reused_by_id"] == []  # detection is data-driven: disabling it restores generation
