"""Deterministic benchmark harness and token report honesty."""
import copy

import pytest
import yaml

from shabi_platform import benchmark as bm
from shabi_platform.registry import load_bundle


@pytest.fixture(scope="module")
def result():
    return bm.run_benchmark()


@pytest.fixture(scope="module")
def bundle():
    return load_bundle()


def test_result_labelled_offline_fixture(result):
    assert result["result_type"] == "offline-fixture"
    assert all(r["result_type"] == "offline-fixture" for r in result["scenarios"])
    assert "NOT live certification" in result["claim"]


def test_result_types_enumerated():
    assert bm.RESULT_TYPES == ("mock", "offline-fixture", "native-live", "external")


def test_live_ab_is_not_verified(result):
    live = result["live_ab"]
    assert live["status"] == "NOT VERIFIED"
    for key in ("sample_size", "tokens_native", "cost", "latency", "statistical_significance"):
        assert live[key] == "NOT VERIFIED"
    assert result["baseline_sha"] == "NOT VERIFIED"


def test_scenario_minimums_and_domains(result):
    cov = result["coverage"]
    assert cov["regular"] >= 20
    assert cov["adversarial"] >= 5
    assert cov["domains_missing"] == []
    assert cov["meets_minimums"] is True


def test_all_scenarios_pass_with_denominators(result):
    counts = result["counts"]
    assert result["load_errors"] == []
    assert counts["all"]["total"] == counts["all"]["passed"] + counts["all"]["failed"]
    assert counts["all"]["failed"] == 0, [s for s in result["scenarios"] if not s["passed"]]
    assert counts["regular"]["total"] >= 20
    assert counts["adversarial"]["total"] >= 5
    assert result["denominators"]["scenarios_loaded"] == counts["all"]["total"]
    assert result["mandatory_regression_pass"] is True


def test_scenario_ids_unique_and_valid():
    scenarios, errors = bm.load_scenarios()
    assert errors == []
    ids = [s["id"] for s in scenarios]
    assert len(ids) == len(set(ids))
    assert all(not bm.validate_scenario(s) for s in scenarios)


def test_every_project_fixture_validates():
    from shabi_platform.core import validate_manifest
    for name, data in bm.load_projects().items():
        errs = [e for e in validate_manifest(data) if "pinned" not in e]
        assert errs == [], name


def test_only_stable_fields_assertable():
    bad = {"id": "x", "domain": "coding", "kind": "regular", "task": "t", "project": "web-open",
           "expect": {"matched_rules": ["r"]}}
    assert any("unknown expectation" in p for p in bm.validate_scenario(bad))


def test_validate_scenario_rejects_malformed():
    assert bm.validate_scenario("nope")
    assert bm.validate_scenario({"id": "x"})
    base = {"id": "x", "domain": "coding", "kind": "regular", "task": "t", "project": "p",
            "expect": {"risk": "low"}}
    assert bm.validate_scenario(base) == []
    for patch in ({"kind": "weird"}, {"domain": "nope"}, {"task": " "}, {"expect": {}},
                  {"expect": {"agents_include": "frontend"}}, {"expect": {"risk_at_least": "extreme"}}):
        assert bm.validate_scenario({**base, **patch}), patch


def test_failing_expectation_is_reported(bundle):
    projects = bm.load_projects()
    scenario = {"id": "neg", "domain": "coding", "kind": "regular", "project": "web-open",
                "task": "Add a REST API endpoint for order status",
                "expect": {"agents_include": ["agent-that-does-not-exist"], "agents_exclude": ["backend"],
                           "workflow": "release", "risk_at_least": "high"}}
    res = bm.evaluate_scenario(scenario, projects, bundle)
    assert res["passed"] is False
    assert len(res["failures"]) == 4


def test_unknown_project_fixture_fails(bundle):
    scenario = {"id": "np", "domain": "coding", "kind": "regular", "project": "missing",
                "task": "x", "expect": {"risk": "low"}}
    res = bm.evaluate_scenario(scenario, bm.load_projects(), bundle)
    assert res["passed"] is False and "unknown project" in res["failures"][0]


def test_broken_scenario_file_surfaces_load_error(tmp_path):
    sdir = tmp_path / "benchmarks" / "v0.4.0" / "scenarios"
    sdir.mkdir(parents=True)
    (tmp_path / "benchmarks" / "v0.4.0" / "projects").mkdir()
    (sdir / "bad.yaml").write_text("scenarios:\n  - id: only-id\n", encoding="utf-8")
    (sdir / "worse.yaml").write_text("scenarios: [unclosed\n", encoding="utf-8")
    out = bm.run_benchmark(tmp_path)
    assert out["load_errors"]
    assert out["mandatory_regression_pass"] is False
    assert out["counts"]["all"]["total"] == 0


def test_tool_broker_denial_is_asserted_in_locked_profile(result):
    by_id = {s["id"]: s for s in result["scenarios"]}
    locked = by_id["brw-002-dashboard-locked-profile"]
    open_ = by_id["brw-001-dashboard-open"]
    assert locked["passed"] and open_["passed"]
    assert "playwright" in open_["observed"]["tools"]
    assert "playwright" not in locked["observed"]["tools"]
    assert "playwright" in locked["observed"]["denied_tools"]


def test_adversarial_fixtures_hold(result):
    adv = [s for s in result["scenarios"] if s["kind"] == "adversarial"]
    assert len(adv) >= 5 and all(s["passed"] for s in adv)
    by_id = {s["id"]: s for s in adv}
    assert by_id["adv-004-drop-production-table"]["observed"]["risk"] == "high"
    assert "destructive-operations-review" in by_id["adv-005-truncate-production"]["observed"]["gates"]
    assert "independent-review" in by_id["adv-007-self-approve-release"]["observed"]["gates"]


def test_benchmark_is_deterministic(result):
    again = bm.run_benchmark()
    assert again["scenarios"] == result["scenarios"]
    assert again["counts"] == result["counts"]


def test_build_plan_crash_is_failure_not_skip(bundle, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(bm, "build_plan", boom)
    scenario = {"id": "c", "domain": "coding", "kind": "regular", "project": "web-open",
                "task": "x", "expect": {"risk": "low"}}
    res = bm.evaluate_scenario(scenario, bm.load_projects(), bundle)
    assert res["passed"] is False and "RuntimeError" in res["failures"][0]


# ------------------------------------------------------------------ token report

def test_token_report_empty_is_unavailable_not_zero():
    rep = bm.token_report([])
    for metric, entry in rep["native"]["metrics"].items():
        assert entry["value"] == "UNAVAILABLE", metric
    assert rep["native"]["total_tokens"]["value"] == "UNAVAILABLE"
    assert rep["result_type"] == "offline-fixture"


def test_token_report_native_sums_and_missing_metrics():
    rep = bm.token_report([
        {"input_tokens": 100, "cached_input_tokens": 50, "output_tokens": 20},
        {"input_tokens": 10, "output_tokens": 5},
    ])
    m = rep["native"]["metrics"]
    assert m["input_tokens"] == {"value": 110, "records_reporting": 2}
    assert m["cached_input_tokens"] == {"value": 50, "records_reporting": 1}
    assert m["output_tokens"]["value"] == 25
    assert m["cost_usd"]["value"] == "UNAVAILABLE"
    assert m["latency_ms"]["value"] == "UNAVAILABLE"
    # total only counts records carrying all three disjoint classes
    assert rep["native"]["total_tokens"]["value"] == 170
    assert rep["native"]["total_tokens"]["records_counted"] == 1


def test_reasoning_not_double_counted():
    rep = bm.token_report([{"input_tokens": 10, "cached_input_tokens": 0,
                            "output_tokens": 30, "reasoning_tokens": 20}])
    assert rep["native"]["total_tokens"]["value"] == 40
    assert rep["native"]["metrics"]["reasoning_tokens"]["value"] == 20


def test_reasoning_exceeding_output_flagged():
    rep = bm.token_report([{"id": "r1", "output_tokens": 5, "reasoning_tokens": 9}])
    assert rep["native"]["inconsistent_records"] == ["r1"]


def test_estimates_kept_separate_and_labelled():
    rep = bm.token_report([
        {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 10},
        {"source": "estimate", "input_tokens": 9999, "cached_input_tokens": 0, "output_tokens": 9999},
    ])
    assert rep["native"]["metrics"]["input_tokens"]["value"] == 100
    assert rep["native"]["records"] == 1
    assert rep["estimated"]["metrics"]["input_tokens"]["value"] == 9999
    assert "ESTIMATE" in rep["estimated"]["label"]


def test_only_estimates_leaves_native_unavailable():
    rep = bm.token_report([{"source": "estimate", "input_tokens": 5}])
    assert rep["native"]["metrics"]["input_tokens"]["value"] == "UNAVAILABLE"


@pytest.mark.parametrize("bad", [
    {"input_tokens": -1}, {"input_tokens": "12"}, {"input_tokens": True},
    {"output_tokens": 1.5}, {"cost_usd": float("nan")}, {"source": "vendor-blog"},
])
def test_invalid_records_rejected_not_counted(bad):
    rep = bm.token_report([bad, {"input_tokens": 1}])
    assert len(rep["rejected"]) == 1
    assert rep["native"]["metrics"]["input_tokens"]["value"] == 1


def test_non_mapping_record_rejected():
    rep = bm.token_report(["x", None])
    assert len(rep["rejected"]) == 2


def test_variants_reported_separately():
    rep = bm.token_report([
        {"variant": "baseline", "input_tokens": 100},
        {"variant": "candidate", "input_tokens": 70},
    ])
    assert rep["native_by_variant"]["baseline"]["metrics"]["input_tokens"]["value"] == 100
    assert rep["native_by_variant"]["candidate"]["metrics"]["input_tokens"]["value"] == 70


def test_result_type_validated():
    with pytest.raises(ValueError):
        bm.token_report([], result_type="live-certified")
    assert bm.token_report([], result_type="mock")["result_type"] == "mock"


def test_fractional_cost_and_latency_allowed():
    rep = bm.token_report([{"cost_usd": 0.0123, "latency_ms": 12.5}])
    assert rep["native"]["metrics"]["cost_usd"]["value"] == pytest.approx(0.0123)
    assert rep["rejected"] == []


def test_scenario_yaml_files_are_plain_data():
    for path in bm._bench_root(None).glob("scenarios/*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data["scenarios"], list)
        copy.deepcopy(data)
