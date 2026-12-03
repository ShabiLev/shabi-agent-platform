"""Round-11 closure A: mandatory source-verification gate (P2-4-01 / P2-4.5-01 / P1-I-04), routing-derived context budget on the
production plan path (P1-D1-05), signed provider-switch approval (P1-I-07). Each test fails if its guard is removed."""
import argparse
import json

import pytest
import yaml

from shabi_platform import cli
from shabi_platform import context_policy as cp
from shabi_platform import plan_lifecycle as pl
from shabi_platform.registry import load_bundle, platform_root
from shabi_platform.routing import build_plan

SRC = "def caller():\n    helper_fn()\n"
GOOD = {"kind": "CALLS", "source_file": "a.py", "source_line": 2, "target_symbol": "helper_fn"}
BAD = {"kind": "CALLS", "source_file": "a.py", "source_line": 2, "target_symbol": "ghost_fn"}


# ------------------------------------------------ source verification in plan_context_policy

def test_high_risk_plan_with_contradicted_index_claim_is_blocked_with_reason():
    sv = cp.plan_context_policy(["x"], "high", {}, [], index_claims=[BAD], source_files={"a.py": SRC})["source_verification"]
    assert sv["required"] is True and sv["status"] == "BLOCKED"
    assert any("ghost_fn" in r and "UNSUPPORTED" in r for r in sv["reasons"])


def test_high_risk_plan_with_missing_source_file_is_blocked_not_verified():
    sv = cp.plan_context_policy(["x"], "critical", {}, [], index_claims=[GOOD], source_files={})["source_verification"]
    assert sv["status"] == "BLOCKED" and "not supplied" in " ".join(sv["reasons"])


def test_verified_claim_passes_and_no_claim_is_not_applicable():
    ok = cp.plan_context_policy(["x"], "high", {}, [], index_claims=[GOOD], source_files={"a.py": SRC})["source_verification"]
    assert ok["status"] == "VERIFIED" and ok["trusted"] == 1
    none = cp.plan_context_policy(["x"], "high", {}, [])["source_verification"]
    assert none["status"] == "NOT_APPLICABLE" and none["required"] is True


def test_unknown_risk_counts_as_high_and_low_risk_is_labelled_not_blocked():
    assert cp.plan_context_policy(["x"], "bogus", {}, [], index_claims=[BAD], source_files={"a.py": SRC})["source_verification"]["status"] == "BLOCKED"
    low = cp.plan_context_policy(["x"], "low", {}, [], index_claims=[BAD], source_files={"a.py": SRC})["source_verification"]
    assert low["status"] == "NOT_VERIFIED" and low["required"] is False


def test_routing_plan_adds_blocking_gate_for_unverified_claims_on_high_risk():
    bundle = load_bundle()
    task = "fix security vulnerability in authentication token handling"
    plan = build_plan(task, {}, bundle, validate=False, index_claims=[BAD], source_files={"a.py": SRC})
    assert plan["risk"] in ("high", "critical")
    assert plan["context_policy"]["source_verification"]["status"] == "BLOCKED"
    assert "source-verification:blocked" in plan["gates"]


# ------------------------------------------------ enforcement through the real plan lifecycle

def _task(**kw):
    t = {"id": "t1", "owner": "alice", "reviewer": "bob", "risk": "high", "deps": [], "acceptance_criteria": ["works"],
         "allowed_paths": ["a.py"], "allowed_resources": [], "test_refs": [], "expected_evidence": ["tests"]}
    t.update(kw)
    return t


def _root(tmp_path):
    (tmp_path / "a.py").write_text(SRC, encoding="utf-8")
    return tmp_path


def test_plan_creation_and_validation_refuse_high_risk_task_with_unverified_index_claim(tmp_path):
    root = _root(tmp_path)
    with pytest.raises(pl.PlanError, match="unverified index/graph/memory claim"):
        pl.new_plan("p", str(root), [_task(index_claims=[BAD])])
    good = pl.new_plan("p", str(root), [_task(index_claims=[GOOD])])
    assert pl.validate_plan(good) == []
    (root / "a.py").write_text("def caller():\n    other()\n", encoding="utf-8")  # source changed after the claim was made
    assert any("unverified index/graph/memory claim" in e for e in pl.validate_plan(good))


def test_high_risk_task_cannot_be_consumed_or_approved_on_unverified_claim(tmp_path):
    root = _root(tmp_path)
    plan = pl.new_plan("p", str(root), [_task(index_claims=[GOOD])])
    started = pl.transition_task(plan, "t1", "running", expected_revision=1, actor="alice")
    (root / "a.py").write_text("def caller():\n    other()\n", encoding="utf-8")  # claim no longer supported by the source
    run = pl.run_plan(started)
    assert run["status"] == "INVALID" and any("unverified index" in e for e in run.get("errors", []))
    with pytest.raises(pl.PlanError, match="source verification gate"):
        pl.transition_task(started, "t1", "review-needed", expected_revision=started["revision"], actor="alice",
                           evidence={"tests": {"passed": True, "ref": "sha256:" + "a" * 64}})


def test_claim_pointing_outside_the_root_is_not_trusted(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "a.py").write_text(SRC, encoding="utf-8")
    escape = dict(GOOD, source_file="../a.py")
    with pytest.raises(pl.PlanError, match="unverified index"):
        pl.new_plan("p", str(root), [_task(allowed_paths=[], index_claims=[escape])])


def test_low_risk_task_claims_do_not_block(tmp_path):
    root = _root(tmp_path)
    plan = pl.new_plan("p", str(root), [_task(risk="low", reviewer=None, index_claims=[BAD])])
    assert pl.validate_plan(plan) == []


# ------------------------------------------------ P1-D1-05: budget derived from the routing plan, end to end

TASK = "fix a failing test in the parser"


def _project(tmp_path, budgets=None):
    base = yaml.safe_load((platform_root() / "examples" / "agent-platform-self" / ".shabi" / "project.yaml").read_text(encoding="utf-8"))
    if budgets:
        base["budgets"] = budgets
    d = tmp_path / "proj" / ".shabi"
    d.mkdir(parents=True)
    (d / "project.yaml").write_text(yaml.safe_dump(base), encoding="utf-8")
    return tmp_path / "proj", base


def _plan_file(tmp_path):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(pl.new_plan("p", str(tmp_path), [_task(risk="low", reviewer=None)])), encoding="utf-8")
    return p


def test_derive_plan_policy_from_routing_plan_blocks_when_routing_budget_blocked(tmp_path):
    _, base = _project(tmp_path, {"max_tokens_per_task": 1, "on_violation": "block"})
    bundle = load_bundle()
    routing_plan = build_plan(TASK, base, bundle)
    d = pl.derive_plan_policy(pl.new_plan("p", str(tmp_path), [_task(risk="low", reviewer=None)]), bundle, routing_plan=routing_plan)
    assert d["context_budget"]["status"] == "BLOCKED" and d["context_budget"]["source"].startswith("routing_plan")
    assert any("context budget" in e for e in pl.validate_plan(d))


def test_derive_plan_policy_fails_closed_without_a_usable_routing_budget(tmp_path):
    d = pl.derive_plan_policy(pl.new_plan("p", str(tmp_path), [_task(risk="low", reviewer=None)]), routing_plan={"context_loading": {}})
    assert d["context_budget"]["status"] == "BLOCKED"


def test_shabi_run_task_rejects_an_over_budget_plan_end_to_end(tmp_path, monkeypatch, capsys):
    proj, _ = _project(tmp_path, {"max_tokens_per_task": 1, "on_violation": "block"})
    monkeypatch.chdir(proj)
    plan = _plan_file(tmp_path)
    args = cli.build_parser().parse_args(["run", str(plan), "--task", TASK])
    assert args.func(args) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "INVALID" and any("context budget" in e for e in out["errors"])


def test_shabi_run_task_within_budget_stays_plan_only(tmp_path, monkeypatch, capsys):
    proj, _ = _project(tmp_path)
    monkeypatch.chdir(proj)
    args = cli.build_parser().parse_args(["run", str(_plan_file(tmp_path)), "--task", TASK])
    assert args.func(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PLAN_ONLY"


# ------------------------------------------------ P1-I-07: signed approval record for a provider switch

def _project_cfg(**routing):
    return {"model_routing": {"allowed_providers": ["a", "b"], "provider_kinds": {"a": "api", "b": "api"},
                              "allow_cross_provider_fallback": True, **routing}}


def _req(**kw):
    base = {"provider": "b", "provider_kind": "api", "model_tier": "high-reasoning", "risk": "low", "task": "t",
            "fallback_from_tier": "high-reasoning", "fallback_provider_changed": True, "fallback_from_provider": "a"}
    base.update(kw)
    return base


def _switch_denied(d):
    return any("signed approval" in r for r in d["reasons"])


def test_provider_switch_without_signed_record_is_denied_even_when_project_allows_fallback():
    d = cp.model_policy_decision(_req(), _project_cfg())
    assert d["decision"] == "DENY" and _switch_denied(d)


def test_provider_switch_with_valid_signed_record_has_no_switch_denial():
    rec = cp.provider_switch_approval("a", "b", "carol", "primary outage, reviewed")
    d = cp.model_policy_decision(_req(provider_switch_approval=rec), _project_cfg())
    assert not _switch_denied(d)


@pytest.mark.parametrize("mutate", [
    lambda r: {**r, "to_provider": "c"},          # tampered after signing
    lambda r: {**r, "sig": "0" * 64},             # forged signature
    lambda r: {k: v for k, v in r.items() if k != "sig"},
])
def test_tampered_or_forged_switch_record_is_denied(mutate):
    rec = cp.provider_switch_approval("a", "b", "carol", "reviewed")
    assert _switch_denied(cp.model_policy_decision(_req(provider_switch_approval=mutate(rec)), _project_cfg()))


def test_record_for_a_different_provider_pair_does_not_authorise_this_switch():
    rec = cp.provider_switch_approval("a", "c", "carol", "reviewed")
    assert _switch_denied(cp.model_policy_decision(_req(provider_switch_approval=rec), _project_cfg()))


def test_switch_approval_needs_distinct_providers_and_all_fields():
    with pytest.raises(ValueError):
        cp.provider_switch_approval("a", "a", "carol", "x")
    with pytest.raises(ValueError):
        cp.provider_switch_approval("a", "b", "", "x")


# ------------------------------------------------ P1-D3-01: behavioural evals are NOT live; the evidence must say so

def test_root_cause_behavioural_evals_are_honestly_offline_and_blocked_on_a_live_harness():
    """The prompts in tests/test_root_cause_behavioral_evals.py are never run against any agent. This guard keeps that honest:
    the file must stay labelled ``offline-fixture`` / never live certification and must not import any execution provider or
    process runner; a live behavioural eval is BLOCKED on a live agent harness (B2) and is not claimed by this repository."""
    from pathlib import Path
    text = (Path(__file__).parent / "test_root_cause_behavioral_evals.py").read_text(encoding="utf-8")
    assert "offline-fixture" in text and "never live certification" in text
    for forbidden in ("execution.provider", "subprocess", "build_provider", "anthropic", "openai"):
        assert forbidden not in text, f"a live harness call ({forbidden}) would make the offline label dishonest"
