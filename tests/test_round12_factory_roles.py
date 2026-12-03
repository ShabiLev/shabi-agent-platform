"""P1-F-03 (round 12): role phrases resolve to EXISTING agents through the config domain-synonym table (``role_domains``) plus token
coverage, identically for a plain sentence, a capabilities_required list and a mapping. None of the phrases below appear in
tests/test_round12_factory_dedup.py or were used to tune the table; genuinely new roles must still generate exactly one specialist."""
from __future__ import annotations

import copy

import pytest

from shabi_platform import agent_factory as af
from shabi_platform.registry import load_bundle, platform_root

ROOT = platform_root()

# phrase -> (existing id, blocked_privileged); AMBIGUOUS -> conflict with candidates and no generation; None -> new role
AMBIGUOUS = "ambiguous"
EXPECT = {
    "software architect": ("solution-architect", True),
    "enterprise architect": ("solution-architect", True),
    "technical architect": ("solution-architect", True),
    "agent architect": ("agent-system-architect", True),
    "prompt architect": ("agent-system-architect", True),
    "system architect": AMBIGUOUS,
    "bluetooth audio specialist": ("voice-bluetooth-integration", False),
    "TTS engineer": ("voice-bluetooth-integration", False),
    "speech recognition specialist": ("voice-bluetooth-integration", False),
    "headset connectivity engineer": ("voice-bluetooth-integration", False),
    "code reviewer": ("senior-qa", False),
    "peer reviewer": ("senior-qa", False),
    "pull request reviewer": ("senior-qa", False),
    "database administrator": ("dba", True),
    "performance engineer": ("performance-observability", True),
    "accessibility specialist": ("accessibility-i18n-rtl", False),
    "Android developer": ("android-mobile", False),
    "MongoDB specialist": ("mongodb", True),
    "API test automation engineer": ("api-test-automation-engineer", False),
    "knowledge graph architect": ("knowledge-architect", True),
    # genuinely new roles: nothing in the registry covers them
    "tax advisor": None,
    "sommelier": None,
    "kubernetes cost analyst": None,
    "wine buyer": None,
    "veterinary nurse": None,
    "choreographer": None,
    "patent attorney": None,
    "supply chain planner": None,
    "voice actor": None,
    "audio video editor": None,
    "landscape architect": None,
    "naval architect": None,
    "tour guide": None,
    "mechanical engineer": None,
}


CONFIRM = {"landscape architect", "naval architect", "voice actor", "audio video editor", "tour guide"}


@pytest.fixture(scope="module")
def base():
    return load_bundle(ROOT)


def _forms(phrase):
    sentence = f"We need a {phrase} for the team"
    return {
        "sentence": sentence,
        "bare-sentence": f"Need a {phrase}",
        "list": {"requirement": sentence, "capabilities_required": [phrase]},
        "list-other-wording": {"requirement": f"Looking for a {phrase} to help us", "capabilities_required": [phrase]},
        "named-mapping": {"requirement": f"Please set up a {phrase} on our side", "capabilities_required": [phrase], "name": "role-team"},
    }


def _outcome(request, base, cfg=None):
    rep = af.analyze_requirement(request, ROOT, bundle=base, config=cfg)["capability_report"]
    return {
        "reused": sorted({(r["existing_id"], bool(r.get("blocked_privileged"))) for r in rep["reused_by_id"]}),
        "generated": len(rep["generated"]),
        "conflicts": sorted({c["kind"] for c in rep["conflicts"]}),
        "candidates": sorted({x for c in rep["conflicts"] if c["kind"] == "ambiguous_role" for x in c.get("candidates", [])}),
    }


def test_held_out_set_is_large_and_covers_reuse_new_and_ambiguous():
    assert len(EXPECT) >= 30
    assert any(v is None for v in EXPECT.values()) and any(v == AMBIGUOUS for v in EXPECT.values())
    assert sum(1 for v in EXPECT.values() if isinstance(v, tuple)) >= 15


@pytest.mark.parametrize("phrase", sorted(EXPECT))
def test_every_input_form_gives_the_same_outcome_and_it_is_the_expected_one(base, phrase):
    outs = {name: _outcome(req, base) for name, req in _forms(phrase).items()}
    first = next(iter(outs.values()))
    for name, out in outs.items():
        assert out == first, f"{phrase!r}: form {name} differs: {out} vs {first}"
    want = EXPECT[phrase]
    if phrase in CONFIRM:  # round 14: shares a registry NAME token with an existing entry but is not in the taxonomy -> explicit confirmation
        assert first["reused"] == [] and first["generated"] == 0 and first["conflicts"] == ["possible_duplicate_needs_confirmation"], first
        return
    if want is None:  # round 17: no reliable match => ask, do not create
        assert first["reused"] == [] and first["generated"] == 0 and first["conflicts"] == ["new_role_needs_confirmation"], first
    elif want == AMBIGUOUS:
        assert first["reused"] == [] and first["generated"] == 0 and first["conflicts"] == ["ambiguous_role"], first
        assert first["candidates"] == ["agent-system-architect", "solution-architect"]
    else:
        eid, blocked = want
        assert first["reused"] == [(eid, blocked)], first
        assert first["generated"] == 0, f"{phrase!r} must not generate a duplicate agent: {first}"
        assert ("duplicate_responsibility_privileged" in first["conflicts"]) is blocked


def test_code_reviewer_step_keeps_the_review_skill(base):
    for req in _forms("code reviewer").values():
        steps = [s for s in af.analyze_requirement(req, ROOT, bundle=base)["step_plan"] if s["role"] == "producer"]
        assert [s["owner"] for s in steps] == ["senior-qa"] and "code-review-practice" in steps[0]["skills"]


def test_qualifier_word_selects_between_sibling_targets(base):
    assert _outcome("Need a software architect", base)["reused"] == [("solution-architect", True)]
    assert _outcome("Need an agent architect", base)["reused"] == [("agent-system-architect", True)]
    assert _outcome("Need a system architect", base)["conflicts"] == ["ambiguous_role"]


def test_uncovered_extra_word_keeps_a_phrase_out_of_the_domain(base):
    """'audio' and 'architect' are triggers, but a phrase with another uncovered content word is a different role."""
    for phrase in ("landscape architect", "audio video editor", "voice actor"):
        out = _outcome(f"Need a {phrase}", base)
        assert out["reused"] == []  # never forced into the architecture/voice domain
        # a possible overlap is surfaced and needs explicit confirmation (round 14); nothing is generated silently
        assert out["generated"] == 0 and out["conflicts"] == ["possible_duplicate_needs_confirmation"]


def test_domain_synonyms_are_data_not_code(base):
    req = {"requirement": "Need a TTS engineer for the app", "capabilities_required": ["TTS engineer"]}
    assert _outcome(req, base)["reused"] == [("voice-bluetooth-integration", False)]
    cfg = copy.deepcopy(af.load_factory_config(ROOT))
    cfg["duplicate_detection"]["role_domains"] = [d for d in cfg["duplicate_detection"]["role_domains"] if d["id"] != "voice-bluetooth"]
    assert _outcome(req, base, cfg)["reused"] != [("voice-bluetooth-integration", False)]  # the table row, not Python, produced the answer
    cfg2 = copy.deepcopy(af.load_factory_config(ROOT))
    cfg2["duplicate_detection"]["role_domains"].append({"id": "sommelier-demo", "triggers": ["sommelier"], "targets": ["technical-documentation"]})
    assert _outcome("Need a sommelier", base, cfg2)["reused"][0][0] == "technical-documentation"


def test_unknown_target_in_the_table_fails_loudly(base):
    cfg = copy.deepcopy(af.load_factory_config(ROOT))
    cfg["duplicate_detection"]["role_domains"].append({"id": "bad", "triggers": ["sommelier"], "targets": ["no-such-agent"]})
    with pytest.raises(af.FactoryError, match="no-such-agent"):
        af.analyze_requirement("Need a sommelier", ROOT, bundle=base, config=cfg)


def test_detection_can_be_disabled_in_config(base):
    cfg = copy.deepcopy(af.load_factory_config(ROOT))
    cfg["duplicate_detection"]["enabled"] = False
    assert _outcome("Need a software architect", base, cfg)["reused"] == []
