from __future__ import annotations

import math

import pytest

from shabi_platform.evals import (
    compare_baseline,
    grade_output,
    load_baselines,
    load_definitions,
    pass_at_k,
    pass_power_k,
    run_definition,
)


def _definition(grader=None):
    return {
        "schemaVersion": 1,
        "id": "bounded-eval",
        "version": 2,
        "title": "Bounded deterministic evaluation",
        "evaluationType": "capability",
        "runner": "literal",
        "grader": grader or {"type": "exact", "caseSensitive": True},
        "cases": [{"id": "case-one", "input": "x", "expected": "ok"}],
    }


def test_pass_at_k_uses_unbiased_estimator():
    assert pass_at_k(10, 2, 1) == pytest.approx(0.2)
    assert pass_at_k(10, 2, 2) == pytest.approx(1 - (math.comb(8, 2) / math.comb(10, 2)))
    assert pass_at_k(3, 2, 2) == 1.0
    assert pass_at_k(3, 0, 3) == 0.0


@pytest.mark.parametrize("args", [(0, 0, 1), (2, 3, 1), (2, 1, 0), (2, 1, 3)])
def test_pass_at_k_rejects_invalid_domain(args):
    with pytest.raises(ValueError):
        pass_at_k(*args)


def test_pass_at_k_rejects_boolean_integer_alias():
    with pytest.raises(TypeError):
        pass_at_k(True, 1, 1)


def test_pass_power_k_math_and_validation():
    assert pass_power_k(0.8, 3) == pytest.approx(0.512)
    with pytest.raises(ValueError):
        pass_power_k(1.01, 1)
    with pytest.raises(TypeError):
        pass_power_k(True, 1)


def test_graders_are_deterministic_and_allow_listed():
    assert grade_output({"type": "exact", "caseSensitive": False}, "YES", "yes")
    assert grade_output({"type": "contains"}, "needle", "a needle here")
    assert grade_output({"type": "regex"}, r"[a-z]{2}", "ok")
    assert grade_output({"type": "json_field", "field": "result.status"}, "PASS", '{"result":{"status":"PASS"}}')
    assert not grade_output({"type": "json_field", "field": "result.status"}, "PASS", "not json")
    with pytest.raises(ValueError):
        grade_output({"type": "python_eval"}, "", "")


def test_run_records_repeated_metrics_and_is_deterministic_with_timestamp():
    definition = _definition()
    outputs = {"case-one": ["ok", "bad", "ok"]}
    first = run_definition(definition, outputs, k=2, created_at="2026-08-16T00:00:00+00:00")
    second = run_definition(definition, outputs, k=2, created_at="2026-08-16T00:00:00+00:00")
    assert first == second
    assert first["status"] == "PASSED"
    assert first["metrics"]["passAt1"] == 1.0
    assert first["metrics"]["passAtK"] == 1.0
    assert first["metrics"]["passPowerK"] == pytest.approx((2 / 3) ** 2)


def test_missing_outputs_are_not_verified_and_not_zero_scored():
    run = run_definition(_definition(), {}, created_at="2026-08-16T00:00:00+00:00")
    assert run["status"] == "NOT_VERIFIED"
    assert run["metrics"] == {"passAt1": None, "passAtK": None, "passPowerK": None}


def test_partial_case_evidence_never_reports_passed():
    definition = _definition()
    definition["cases"].append({"id": "case-two", "input": "x", "expected": "ok"})
    run = run_definition(definition, {"case-one": ["ok"]})
    assert run["status"] == "NOT_VERIFIED"


def test_fewer_attempts_than_k_are_not_mislabeled_as_pass_at_k():
    run = run_definition(_definition(), {"case-one": ["ok"]}, k=2, created_at="2026-08-16T00:00:00+00:00")
    assert run["status"] == "NOT_VERIFIED"
    assert run["cases"][0]["reason"] == "insufficient_attempts_for_k"
    assert run["metrics"]["passAtK"] is None


def test_baseline_requires_same_definition_version():
    run = run_definition(_definition(), {"case-one": ["ok"]}, created_at="2026-08-16T00:00:00+00:00")
    baseline = {**run, "metrics": {"passAt1": 0.5, "passAtK": 0.5, "passPowerK": 0.5}}
    assert compare_baseline(run, baseline)["deltas"]["passAt1"] == 0.5
    with pytest.raises(ValueError):
        compare_baseline(run, {**baseline, "definitionVersion": 1})


def test_seed_definitions_are_schema_valid():
    definitions = load_definitions()
    assert len(definitions) == 10
    assert {definition["evaluationType"] for definition in definitions} == {
        "capability", "workflow-task", "regression", "safety"
    }
    assert {"exact-answer-smoke", "promotion-governance", "adapter-rollback"}.issubset(
        {definition["id"] for definition in definitions}
    )
    baselines = load_baselines()
    assert {baseline["definitionId"] for baseline in baselines} >= {"exact-answer-smoke", "security-secret-detection"}


def test_all_seed_definitions_execute_native_behavior():
    from shabi_platform.evals import execute_definition
    runs = [execute_definition(definition) for definition in load_definitions()]
    assert len(runs) == 10
    assert {run["status"] for run in runs} == {"PASSED"}
