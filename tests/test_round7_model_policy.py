"""Round 7 (P2-15-01): model policy evaluates AND records every spec-15 input; unknown facts fail closed for corporate."""
import pytest

from shabi_platform.context_policy import model_policy_decision, plan_context_policy

DENY, ALLOW = "DENY", "ALLOW"
FACTS = {"approved-a": {"region": "eu", "retention": "zero", "training_use": "no_training"}}


def mr_project(**over):
    mr = {"allowed_providers": ["approved-a"], "max_data_classification": "INTERNAL"}
    mr.update(over)
    return {"schemaVersion": 3, "data": {"classification": "INTERNAL"}, "model_routing": mr}


def req(**over):
    base = {"provider": "approved-a", "provider_kind": "api", "model_tier": "high-reasoning", "risk": "low",
            "data_classification": "INTERNAL"}
    base.update(over)
    return base


def mp(**over):
    return mr_project(**{"provider_facts": FACTS, "allowed_regions": ["eu", "il"], **over})


SPEC_INPUTS = ["project", "task", "risk", "data_classification", "provider", "model", "region", "retention", "training_use",
               "required_capabilities", "reasoning_level", "estimated_cost", "cost_budget", "context_tokens",
               "fallback_from_tier", "fallback_equivalent"]
SPEC_CHECKS = {"project", "task", "risk", "data_classification", "provider", "model", "region", "retention", "training_use",
               "tool_capability", "reasoning_requirement", "cost_budget", "context_requirement", "fallback_equivalence"}
MODEL_FACTS = {"approved-a": {**FACTS["approved-a"], "models": {"m1": {"context_window": 8000, "capabilities": ["tools"]}}}}


def test_decision_records_every_spec_input_and_every_check():
    d = model_policy_decision(req(model="m1", task="T1", reasoning_level="high", estimated_cost=1.0, cost_budget=5,
                                  context_tokens=1000, required_capabilities=["tools"]), mp(provider_facts=MODEL_FACTS))
    assert d["decision"] == ALLOW, d["reasons"]
    assert set(SPEC_INPUTS) <= set(d["inputs"])
    assert SPEC_CHECKS <= {c["check"] for c in d["checks"]}
    assert d["inputs"]["region"] == "eu" and d["inputs"]["retention"] == "zero" and d["inputs"]["model"] == "m1"
    assert all(c["result"] in ("PASS", "FAIL", "N/A", "NOT_PROVIDED", "NOT_VERIFIED") and c["reason"] for c in d["checks"])
    assert d["actual_model_verified"] is False


@pytest.mark.parametrize("missing", ["region", "retention", "training_use"])
def test_unknown_region_retention_or_training_policy_denies_a_corporate_project(missing):
    facts = {"approved-a": {k: v for k, v in FACTS["approved-a"].items() if k != missing}}
    d = model_policy_decision(req(), mp(provider_facts=facts))
    assert d["decision"] == DENY
    assert any(c["check"] == missing and c["result"] == "FAIL" and "fail closed" in c["reason"] for c in d["checks"])


@pytest.mark.parametrize("value", ["unknown", "unspecified", "", "  "])
def test_placeholder_unknown_values_are_not_approvals(value):
    facts = {"approved-a": {**FACTS["approved-a"], "region": value}}
    assert model_policy_decision(req(), mp(provider_facts=facts))["decision"] == DENY


def test_unapproved_region_retention_and_training_values_deny():
    for key, bad in (("region", "us"), ("retention", "indefinite"), ("training_use", "may_train")):
        facts = {"approved-a": {**FACTS["approved-a"], key: bad}}
        d = model_policy_decision(req(), mp(provider_facts=facts))
        assert d["decision"] == DENY and any(c["check"] == key and c["result"] == "FAIL" for c in d["checks"]), key


def test_corporate_project_without_declared_regions_denies_even_a_known_region():
    assert model_policy_decision(req(), mr_project(provider_facts=FACTS))["decision"] == DENY


def test_request_values_can_supply_the_facts_and_local_providers_skip_egress_facts():
    ok = model_policy_decision(req(region="il", retention="zero", training_use="none"), mp(provider_facts={}))
    assert ok["decision"] == ALLOW
    local = model_policy_decision(req(provider_kind="local"), mr_project())
    assert local["decision"] == ALLOW
    assert {c["check"]: c["result"] for c in local["checks"]}["region"] == "N/A"


def test_private_profile_records_unknown_facts_as_not_verified_but_does_not_deny():
    p = mr_project()
    p["tool_policy"] = {"profile": "private"}
    d = model_policy_decision(req(), p)
    assert d["decision"] == ALLOW and {"region", "retention", "training_use"} <= set(d["unverified_inputs"])


@pytest.mark.parametrize("override,check", [
    ({"estimated_cost": 10, "cost_budget": 5}, "cost_budget"),
    ({"context_tokens": 99999, "model": "m1"}, "context_requirement"),
    ({"required_capabilities": ["vision"], "model": "m1"}, "tool_capability"),
    ({"reasoning_level": "high", "model_tier": "standard"}, "reasoning_requirement"),
    ({"reasoning_level": "bogus"}, "reasoning_requirement"),
    ({"model": "m-unapproved"}, "model"),
    ({"fallback_from_tier": "high-reasoning", "model_tier": "economy", "risk": "low"}, "fallback_equivalence"),
    ({"fallback_from_tier": "high-reasoning", "fallback_equivalent": False, "risk": "high"}, "fallback_equivalence"),
])
def test_each_model_policy_check_can_deny(override, check):
    d = model_policy_decision(req(**override), mp(provider_facts=MODEL_FACTS, allowed_models=["m1"]))
    assert d["decision"] == DENY and any(c["check"] == check and c["result"] == "FAIL" for c in d["checks"]), d["checks"]


def test_plan_context_policy_records_the_full_decision_per_provider():
    cp = plan_context_policy(["x"], "high", mp(provider_kinds={"approved-a": "api"}), [])
    dec = cp["model_routing"]["decisions"][0]
    assert dec["decision"] == ALLOW and set(SPEC_INPUTS) <= set(dec["inputs"]) and dec["checks"]
