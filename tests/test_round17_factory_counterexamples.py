"""Round 17 (P1-F-03): the counterexamples an independent verifier found in round 16 are fixed and stay fixed. Matching stays heuristic over a
finite taxonomy; the rule is: no reliable match => ask for explicit confirmation, never route silently and never create silently."""
from __future__ import annotations

import pytest

from shabi_platform import agent_factory as f

NONSENSE = ["api gardener", "contract lawyer", "frontend chef", "sql poet", "design pattern chef", "kubernetes tester", "bluetooth baker"]


def _rep(label, **extra):
    req = {"requirement": "Create a team for the project work", "capabilities_required": [label], **extra}
    a = f.analyze_requirement(req)
    return a, a["capability_report"]


@pytest.mark.parametrize("label", NONSENSE)
def test_nonsense_role_is_never_routed_silently_nor_created_unconfirmed(label):
    a, rep = _rep(label)
    outcome = next(r["outcome"] for r in rep["label_resolutions"] if r["label"] == label)
    assert outcome in ("needs_confirmation", "ambiguous", "blocked_privileged"), (label, outcome)
    assert rep["generated"] == []
    assert outcome != "keyword_capability" and not any(r.get("outcome") == "reused_by_id" for r in rep["label_resolutions"] if r["label"] == label)


@pytest.mark.parametrize("label", ["api gardener", "podcast producer", "speech coach"])
def test_explicit_confirmation_creates_the_role(label):
    a, rep = _rep(label, confirmed_new_roles=[label])
    assert len(rep["generated"]) == 1 and not [c for c in rep["conflicts"] if c.get("capability") == label]


@pytest.mark.parametrize("label,expected", [("api testing", "keyword_capability"), ("performance testing", "keyword_capability"), ("build engineer", "keyword_capability"),
                                            ("ux researcher", "reused_by_id")])
def test_legitimate_labels_still_route_or_reuse(label, expected):
    a, rep = _rep(label)
    assert next(r["outcome"] for r in rep["label_resolutions"] if r["label"] == label) == expected


def test_a_privileged_agent_is_still_not_obtained_by_a_role_phrase():
    a, rep = _rep("release manager")
    assert [r["outcome"] for r in rep["label_resolutions"] if r["label"] == "release manager"] == ["blocked_privileged"] and rep["generated"] == []


def test_unconfirmed_new_role_writes_no_agent_or_skill(tmp_path):
    from pathlib import Path
    res = f.generate({"requirement": "Create a team for the project work", "capabilities_required": ["api gardener"]}, draft_root=tmp_path, write=False)
    bundle = res.get("bundle") or res
    assert not [p for p in (bundle.get("files") or {}) if p.startswith(("agents/", "skills/"))]
    assert not [c for c in bundle["analysis"]["capability_report"]["generated"]]


@pytest.mark.parametrize("label", ["sql poet", "frontend chef", "contract lawyer", "api gardener"])
def test_sentence_form_does_not_route_a_nonsense_role_through_a_single_keyword(label):
    a = f.analyze_requirement(f"Need a {label} for our team")
    rep = a["capability_report"]
    assert rep["generated"] == [] and not any(r["outcome"] in ("keyword_capability", "reused_by_id") for r in rep["label_resolutions"])
    producers = [s for s in a["step_plan"] if s["role"] == "producer"]
    assert not any(s.get("capability") in ("database-testing", "ui-testing", "api-testing") for s in producers), (label, producers)
