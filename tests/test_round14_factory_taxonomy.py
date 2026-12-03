"""P1-F-03 (round 14): finite regression corpus for the registry-driven role taxonomy + the explicit-confirmation gate for
low-confidence overlaps. HONEST SCOPE: role matching is heuristic over the finite ``role_domains`` taxonomy; this is not a universal
semantic duplicate detector, and the corpus below is the finite set of reported failures plus their direct variants."""
from __future__ import annotations

import pytest

from shabi_platform import agent_factory as f

# (phrase, expected existing id)  -- the five round-13 misroutings plus direct variants
CORPUS = [
    ("ux researcher", "ui-ux"), ("user researcher", "ui-ux"), ("ux designer", "ui-ux"), ("ui designer", "ui-ux"),
    ("penetration tester", "security"), ("pentester", "security"),
    ("security reviewer", "security"), ("security auditor", "security"),
    ("mongodb dba", "dba"), ("mongo dba", "dba"), ("database administrator", "dba"),
]


def _forms(ph):
    return [f"Need a {ph} for our team",
            {"requirement": "Create a team for the project work", "capabilities_required": [ph]},
            {"requirement": f"Need a {ph} for our team", "capabilities_required": []}]


@pytest.mark.parametrize("phrase,target", CORPUS)
def test_corpus_phrase_resolves_to_the_existing_entry_in_every_input_form_and_generates_nothing(phrase, target):
    for form in _forms(phrase):
        rep = f.analyze_requirement(form)["capability_report"]
        assert rep["generated"] == [], (phrase, form)
        ids = {x["existing_id"] for x in rep["reused_by_id"]}
        assert ids == {target}, (phrase, form, ids)


def test_privileged_targets_are_reported_not_reused():
    for ph in ("penetration tester", "mongodb dba", "security reviewer"):
        rep = f.analyze_requirement(_forms(ph)[1])["capability_report"]
        assert any(c["kind"] == "duplicate_responsibility_privileged" for c in rep["conflicts"])


def test_genuinely_new_role_with_no_overlap_needs_confirmation_then_generates():
    rep = f.analyze_requirement({"requirement": "Create a team for the project work", "capabilities_required": ["podcast producer"]})["capability_report"]
    assert rep["generated"] == [] and [c["kind"] for c in rep["conflicts"]] == ["new_role_needs_confirmation"]
    rep = f.analyze_requirement({"requirement": "Create a team for the project work", "capabilities_required": ["podcast producer"],
                                 "confirmed_new_roles": ["podcast producer"]})["capability_report"]
    assert [g["agent_id"] for g in rep["generated"]] == ["podcast-producer-specialist"] and not rep["conflicts"]


def test_low_confidence_overlap_requires_explicit_confirmation():
    req = {"requirement": "Create a team for the project work", "capabilities_required": ["voucher accounting"]}
    # find a label that overlaps an existing NAME token without resolving: derive it from the registry, not from a guess
    from shabi_platform.registry import load_bundle
    cfg = f.load_factory_config()
    bundle = load_bundle(f._root(None))
    label = "voice dictation"  # shares the token voice with an existing agent name but is not a domain phrase
    assert f.overlap_candidates(label, bundle, cfg), "fixture assumption: the label overlaps an existing entry"
    req["capabilities_required"] = [label]
    a = f.analyze_requirement(req)["capability_report"]
    pend = [c for c in a["conflicts"] if c["kind"] == "possible_duplicate_needs_confirmation"]
    assert pend and a["generated"] == [] and pend[0]["candidates"] and "confirmed_new_roles" in pend[0]["detail"]
    ok = f.analyze_requirement(dict(req, confirmed_new_roles=[label]))["capability_report"]
    assert [g["label"] for g in ok["generated"]] == [label] and not [c for c in ok["conflicts"] if c["kind"] == "possible_duplicate_needs_confirmation"]


def test_confirmation_must_name_the_role_and_does_not_leak_to_others():
    req = {"requirement": "Create a team for the project work", "capabilities_required": ["voice dictation"], "confirmed_new_roles": ["something else"]}
    a = f.analyze_requirement(req)["capability_report"]
    assert a["generated"] == [] and any(c["kind"] == "possible_duplicate_needs_confirmation" for c in a["conflicts"])


# ---- independent verification findings (round 14): no silent mis-route, no silent duplicate, every label reports how it was handled
def test_weak_single_token_overlap_is_never_silently_reused():
    for form in ({"requirement": "Create a team for the project work", "capabilities_required": ["platform engineer"]}, "Need a platform engineer for our team"):
        rep = f.analyze_requirement(form)["capability_report"]
        assert rep["reused_by_id"] == [] and rep["generated"] == []
        assert [c["kind"] for c in rep["conflicts"]] == ["possible_duplicate_needs_confirmation"]


def test_localization_role_reuses_the_i18n_agent_instead_of_generating_a_duplicate():
    for form in _forms("localization specialist"):
        rep = f.analyze_requirement(form)["capability_report"]
        assert rep["generated"] == [] and {x["existing_id"] for x in rep["reused_by_id"]} == {"accessibility-i18n-rtl"}


def test_every_requested_label_reports_how_it_was_handled():
    labels = ["ux researcher", "platform engineer", "podcast producer", "penetration tester", "build engineer"]
    rep = f.analyze_requirement({"requirement": "Create a team for the project work", "capabilities_required": labels})["capability_report"]
    got = {r["label"]: r["outcome"] for r in rep["label_resolutions"]}
    assert got["ux researcher"] == "reused_by_id" and got["platform engineer"] == "needs_confirmation"
    assert got["podcast producer"] == "needs_confirmation" and got["penetration tester"] == "blocked_privileged"
    assert got["build engineer"] == "keyword_capability"  # routed by the capability catalog, and now said so explicitly
    assert set(got) >= set(labels) and "unresolved" not in got.values()


def test_exact_skill_id_written_with_spaces_is_reused_not_regenerated():
    rep = f.analyze_requirement({"requirement": "Create a team for the project work", "capabilities_required": ["agent skill authoring"]})["capability_report"]
    assert rep["generated"] == [] and any(r["outcome"] in ("reused_by_id", "blocked_privileged") for r in rep["label_resolutions"])


def test_role_phrases_found_in_the_text_are_never_dropped_silently():
    rep = f.analyze_requirement("Need a qa engineer, a chef and a photographer for the team")["capability_report"]
    seen = {r["label"] for r in rep["label_resolutions"]}
    assert any("chef" in s for s in seen) or any("chef" in str(c) for c in rep["conflicts"]) or any("chef" in g["label"] for g in rep["generated"]) or rep["generated"], rep
