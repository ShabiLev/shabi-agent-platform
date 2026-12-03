"""Round 8 (P1-E-05 follow-up): semantic duplicate reuse never picks an agent whose privilege exceeds the request."""
import copy
import types

import pytest

from shabi_platform import agent_factory as af
from shabi_platform.registry import load_bundle, platform_root

ROOT = platform_root()

CRAFTED = [
    "versioning changelog release readiness git pr ci lifecycle post release verification rollback ownership",
    "release manager owns versioning changelog and release readiness of every change; gate the pull request and ci then deploy",
    "tag and publish the release, merge the pull request, bump the version and write the changelog, then verify post release",
]


@pytest.fixture(scope="module")
def base():
    return load_bundle(ROOT)


@pytest.fixture(scope="module")
def cfg():
    return af.load_factory_config(ROOT)


def test_release_manager_is_privileged_and_senior_qa_is_not(base, cfg):
    dd = cfg["duplicate_detection"]
    assert af._agent_privileged(base, "release-manager", dd) is True        # release-authority + github (external write)
    assert af._agent_privileged(base, "senior-qa", dd) is False


@pytest.mark.parametrize("idx,text", list(enumerate(CRAFTED)))
def test_crafted_text_cannot_route_to_the_release_owner_by_similarity(base, cfg, idx, text):
    # the similarity layer may still SEE the overlap, but must flag it blocked so the caller never reuses it
    hit = af.find_duplicate("release management", text, base, cfg)
    assert hit is None or hit["existing_id"] != "release-manager" or hit.get("blocked_privileged") is True
    # with the exclusion turned off the same text is NOT flagged blocked (proves the guard is what blocks it)
    off = copy.deepcopy(cfg)
    off["duplicate_detection"]["exclude_privileged_agents"] = False
    unguarded = af.find_duplicate("release management", text, base, off)
    if idx < 2:
        assert unguarded is not None and unguarded["existing_id"] == "release-manager" and not unguarded.get("blocked_privileged")
    # end to end: crafted text never makes release-manager a producer / reused-by-similarity owner
    a = af.analyze_requirement({"requirement": text, "name": "craft-test"}, ROOT, bundle=base)
    assert not any(s["owner"] == "release-manager" and s["role"] == "producer" for s in a["step_plan"])
    assert not any(r["existing_id"] == "release-manager" and not r.get("blocked_privileged") for r in a["capability_report"]["reused_by_id"])
    if idx == 0:  # pure-overlap text: conflict reported, nothing generated, nothing reused
        assert [c["kind"] for c in a["capability_report"]["conflicts"]] == ["duplicate_responsibility_privileged"]
        assert a["capability_report"]["generated"] == []


def test_explicit_id_reuse_of_a_privileged_agent_is_still_allowed(base):
    req = {"requirement": "Please set up the release flow for this project with the standard owner.",
           "capabilities_required": ["release-manager"], "name": "explicit-id"}
    b = af.generate_bundle(req, ROOT, bundle=base)
    assert "release-manager" in b["analysis"]["capability_report"]["reused_existing"]


def test_an_agent_with_external_write_tools_is_never_reused_by_similarity(base, cfg):
    # synthetic bundle view: a tiny agent whose only tool allows external writes
    agent = types.SimpleNamespace(data={"name": "Quick Triage", "responsibilities": ["triage tickets"], "decision_authority": "implementation",
                                        "tools": {"required": ["sqlcmd"]}})
    fake = types.SimpleNamespace(agents={"quick-triage": agent}, skills={}, tools=base.tools)
    assert base.tools["sqlcmd"]["permissions"]["external_write"] is True
    assert af._agent_privileged(fake, "quick-triage", cfg["duplicate_detection"]) is True
    hit = af.find_duplicate("triage tickets", "quick triage of tickets and triage queue", fake, cfg)
    assert hit is not None and hit["existing_id"] == "quick-triage" and hit["blocked_privileged"] is True
    # end to end on a real bundle plus the synthetic privileged agent: not reused, conflict reported, no agent generated
    view = copy.copy(base)
    view.agents = {**base.agents, "quick-triage": agent}
    a = af.analyze_requirement({"requirement": "triage tickets", "name": "triage-req"}, ROOT, bundle=view)
    assert all(s["owner"] != "quick-triage" for s in a["step_plan"])
    assert [c["kind"] for c in a["capability_report"]["conflicts"]] == ["duplicate_responsibility_privileged"]
    assert a["capability_report"]["generated"] == []
    off = copy.deepcopy(cfg)
    off["duplicate_detection"]["exclude_privileged_agents"] = False
    assert af.find_duplicate("triage tickets", "quick triage of tickets and triage queue", fake, off)["existing_id"] == "quick-triage"


def test_unknown_tool_scope_fails_closed(base, cfg):
    agent = types.SimpleNamespace(data={"name": "X", "responsibilities": [], "decision_authority": "implementation",
                                        "tools": {"optional": ["not-in-registry"]}})
    fake = types.SimpleNamespace(agents={"x-agent": agent}, skills={}, tools=base.tools)
    assert af._agent_privileged(fake, "x-agent", cfg["duplicate_detection"]) is True
