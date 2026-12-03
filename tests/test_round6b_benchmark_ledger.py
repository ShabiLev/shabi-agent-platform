"""Round 6b regression tests: A/B adoption evaluator hardening (review B #3) and cost-ledger labelling (#12)."""
from __future__ import annotations

import copy

import pytest

from shabi_platform import benchmark_ab as ab
from shabi_platform.observability import ledger_cost as lc

SHAPES = ["legacy-csharp", "react-typescript", "python-api", "shabi-platform"]


def rec(task, shape, variant, repeat=0, **kw):
    r = {"task_id": task, "shape": shape, "variant": variant, "repeat": repeat, "correct": True, "unsupported_high_risk_claims": 0,
         "tool_calls": 10 if variant == "BASELINE" else 5, "wall_clock_ms": 1000, "source_files": ["a.py"],
         "input_tokens": 1000 if variant == "BASELINE" else 500, "output_tokens": 100, "token_measurement": "provider-reported",
         "result_type": "native-live", "evidence_ref": "sha256:" + "a" * 64}
    r.update(kw)
    return r


def dataset(n_tasks=4, **kw):
    out = []
    for i in range(n_tasks):
        shape = SHAPES[i % 4]
        for v in ("BASELINE", "CBM"):
            out.append(rec(f"t{i}", shape, v, **kw))
    return out


def sign_all(recs):
    for r in recs:
        if isinstance(r, dict) and r.get("result_type") == "native-live":
            r["live_marker"] = ab.sign_live_record(r)
    return recs


YES = lambda ref: True  # noqa: E731


# --------------------------------------------------------------- invalid inputs
@pytest.mark.parametrize("field", ["tool_calls", "wall_clock_ms", "input_tokens", "output_tokens", "cost_usd"])
@pytest.mark.parametrize("bad", [float("inf"), float("nan"), -float("inf")])
def test_non_finite_numbers_are_invalid(field, bad):
    recs = dataset()
    recs[1][field] = bad
    rep = ab.evaluate_adoption(recs, evidence_resolver=YES, min_n=1)
    assert rep["status"] == "INVALID" and rep["certifiable"] is False


def test_infinity_json_literal_is_invalid():
    import json
    recs = json.loads(json.dumps(dataset()).replace('"tool_calls": 5', '"tool_calls": Infinity', 1))
    assert ab.evaluate_adoption(recs, evidence_resolver=YES, min_n=1)["status"] == "INVALID"


@pytest.mark.parametrize("claims", [0.9, 0.1, 1.5, True, "0", -1, float("nan")])
def test_claim_counts_must_be_integers_not_truncated(claims):
    recs = dataset()
    recs[1]["unsupported_high_risk_claims"] = claims
    rep = ab.evaluate_adoption(recs, evidence_resolver=YES, min_n=1)
    assert rep["status"] == "INVALID" and any("unsupported_high_risk_claims" in e for e in rep["errors"])


@pytest.mark.parametrize("field,bad", [("variant", ["CBM"]), ("variant", {"a": 1}), ("shape", ["python-api"]), ("shape", {"x": 1}), ("task_id", ["t"]),
                                       ("result_type", ["native-live"]), ("evidence_ref", ["x"])])
def test_wrong_types_are_invalid_not_typeerror(field, bad):
    recs = dataset()
    recs[1][field] = bad
    assert ab.evaluate_adoption(recs, evidence_resolver=YES, min_n=1)["status"] == "INVALID"
    assert ab.compare(recs)["status"] == "INVALID"


def test_bad_policy_parameters_are_invalid():
    assert ab.evaluate_adoption(dataset(), float("nan"))["status"] == "INVALID"
    assert ab.evaluate_adoption(dataset(), 0.1, min_n=0)["status"] == "INVALID"


# --------------------------------------------------------------- evidence resolves
def test_unresolved_evidence_ref_blocks_the_improvement_claim_and_adoption(tmp_path, monkeypatch):
    recs = sign_all(dataset(n_tasks=30))
    rep = ab.evaluate_adoption(recs, evidence_resolver=lambda ref: False, min_n=30)
    v = rep["verdicts"]["CBM"]
    assert v["verdict"] == "REJECT_OR_KEEP_OPTIONAL" and v["improvement_basis"] == [] and any("evidence" in r for r in v["reasons"])


def test_default_resolver_uses_the_real_evidence_store(tmp_path, monkeypatch):
    from shabi_platform.evidence_refs import EvidenceRefStore
    monkeypatch.setenv("SHABI_EVIDENCE_HOME", str(tmp_path))
    store = EvidenceRefStore(tmp_path)
    handle = store.put("raw run output", kind="other")["ref"]
    assert ab.default_evidence_resolver("sha256:" + "f" * 64) is False  # not in any store
    assert ab.default_evidence_resolver("raw/x.json") is False
    assert store.exists(handle)


def test_fabricated_evidence_ref_rejected_by_default_resolver():
    recs = sign_all(dataset(n_tasks=30, evidence_ref="raw/x.json"))
    v = ab.evaluate_adoption(recs, min_n=30)["verdicts"]["CBM"]  # default resolver, default store: this ref cannot resolve
    assert v["verdict"] != "ADOPT_ELIGIBLE" and v["improvement_basis"] == []


# --------------------------------------------------------------- minimum n
def test_n_below_minimum_is_descriptive_only_never_adopt_eligible():
    recs = sign_all(dataset(n_tasks=4))
    rep = ab.evaluate_adoption(recs, evidence_resolver=YES)  # default min_n=30
    v = rep["verdicts"]["CBM"]
    assert v["verdict"] == "DESCRIPTIVE_ONLY" and rep["certifiable"] is False and rep["min_n"] == 30
    assert any("minimum 30" in r for r in v["reasons"])


def test_n_at_minimum_can_be_adopt_eligible():
    recs = sign_all(dataset(n_tasks=30))
    rep = ab.evaluate_adoption(recs, evidence_resolver=YES)
    assert rep["verdicts"]["CBM"]["verdict"] == "ADOPT_ELIGIBLE" and rep["certifiable"] is True


def test_n_29_is_still_descriptive():
    recs = sign_all(dataset(n_tasks=29))
    assert ab.evaluate_adoption(recs, evidence_resolver=YES)["verdicts"]["CBM"]["verdict"] == "DESCRIPTIVE_ONLY"


# --------------------------------------------------------------- signed live marker
def test_native_live_without_signed_marker_is_not_certifiable():
    recs = dataset(n_tasks=30)  # claims native-live but nobody signed it
    rep = ab.evaluate_adoption(recs, evidence_resolver=YES)
    assert rep["certifiable"] is False and rep["verdicts"]["CBM"]["verdict"] == "FIXTURE_ONLY_NOT_CERTIFIABLE"
    assert "native-live-unverified" in rep["result_types"] and "marker" in rep["certification_note"]


def test_forged_or_stale_marker_rejected():
    recs = sign_all(dataset(n_tasks=30))
    recs[3]["live_marker"] = "0" * 64
    assert ab.evaluate_adoption(recs, evidence_resolver=YES)["certifiable"] is False
    recs = sign_all(dataset(n_tasks=30))
    recs[4]["tool_calls"] = 1  # edited after signing
    assert ab.evaluate_adoption(recs, evidence_resolver=YES)["certifiable"] is False


def test_signed_marker_accepted():
    recs = sign_all(dataset(n_tasks=30))
    assert ab.evaluate_adoption(recs, evidence_resolver=YES)["result_types"] == ["native-live"]


def test_live_marker_cannot_be_copied_between_rows():
    recs = sign_all(dataset(n_tasks=30))
    recs[2]["live_marker"] = recs[0]["live_marker"]
    assert ab.evaluate_adoption(recs, evidence_resolver=YES)["certifiable"] is False


# --------------------------------------------------------------- cost ledger
def test_native_usage_is_labelled_native_declared_not_live(tmp_path):
    r = lc.usage_record(source="native", model="m", input_uncached_tokens=10, output_tokens=5)
    assert r["label"] == "native-declared" and r["label"] != "native-live"
    r2 = lc.usage_record(source="estimate", model="m", input_uncached_tokens=10)
    assert r2["label"] == "offline-fixture"


def test_ledger_summary_never_claims_native_live(tmp_path):
    lc.append(lc.usage_record(source="native", model="m", input_uncached_tokens=10, output_tokens=5), home=tmp_path)
    s = lc.summarize(lc.read(home=tmp_path))
    assert s["result_type"] == "native-declared-ledger" and "live" not in s["result_type"]


@pytest.mark.parametrize("bad", ["sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3", "gh" + "p_" + "A" * 36, "AKIA" + "ABCDEFGHIJKLMNOP", "eyJhbGciOiJIUzI1NiJ9." + "x" * 20],
                         ids=["openai-style", "github-style", "aws-style", "jwt-style"])
def test_secret_filter_refuses_credentials_in_model_names(bad):
    with pytest.raises(lc.CostLedgerError):
        lc.usage_record(source="estimate", model=bad, input_uncached_tokens=1)


def test_secret_filter_uses_shared_looks_secret(monkeypatch):
    called = []
    import shabi_platform.observability.ledger_cost as m
    monkeypatch.setattr(m, "looks_secret", lambda v: called.append(v) or v == "model-flagged-by-shared-redactor")
    with pytest.raises(lc.CostLedgerError):
        lc.usage_record(source="estimate", model="model-flagged-by-shared-redactor", input_uncached_tokens=1)
    assert called
