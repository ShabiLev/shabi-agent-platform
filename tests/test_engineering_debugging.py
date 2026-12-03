"""Systematic-debugging record validator."""
import copy

import pytest

from shabi_platform.engineering import debugging as dbg
from shabi_platform.execution.evidence import EvidenceStore

CAS = "sha256:" + "a" * 64


def exp(kind="read-only", **kw):
    e = {"kind": kind, "experiment": "inspect the value passed into layer 2", "expected": "non-null", "observed": "null",
         "evidence_ref": "ev/inspect-1"}
    e.update(kw)
    return e


def good_record():
    r = dbg.new_record("BUG-1", "orders export drops the last row")
    r["status"] = "resolved"
    r["reproduction"] = {"steps": ["export 3 orders", "count rows in csv"], "reproducible": True, "observed": "2 rows",
                         "evidence_ref": "ev/repro-1", "command": ["python", "-m", "pytest", "tests/test_export.py"]}
    r["trace"] = [{"layer": "query", "input": "3 orders", "output": "3 rows", "evidence_ref": "ev/trace-q"},
                  {"layer": "writer", "input": "3 rows", "output": "2 rows", "evidence_ref": "ev/trace-w"}]
    r["hypotheses"] = [
        {"id": "H1", "statement": "query drops a row", "status": "falsified", "falsification": exp(experiment="count rows from query")},
        {"id": "H2", "statement": "writer off-by-one", "status": "confirmed",
         "confirmation": {"kind": "test-only", "experiment": "write 3 rows in a unit test", "observed": "2 rows", "evidence_ref": "ev/confirm-2"}}]
    r["attempts"] = [{"id": "A1", "kind": "fix", "hypothesis_id": "H2", "outcome": "pass", "evidence_ref": "ev/fix-1"}]
    r["root_cause"] = {"hypothesis_id": "H2", "statement": "range excludes the last index"}
    r["impact"] = {"files": ["export/writer.py"], "consumers": ["nightly report"], "summary": "all CSV exports"}
    r["regression_test"] = {"test_id": "tests/test_export.py::test_last_row", "command": ["python", "-m", "pytest", "-q"],
                            "red_evidence_ref": "ev/red-1", "green_evidence_ref": "ev/green-1", "tdd_validation": "VALID"}
    return r


def codes(res):
    return {v["code"] for v in res["violations"]}


def test_good_record_is_valid():
    res = dbg.validate_record(good_record())
    assert res["status"] == dbg.VALID and res["violations"] == [], res


def test_investigating_record_with_partial_data_is_valid():
    r = dbg.new_record("B", "x fails")
    r["reproduction"] = {"steps": ["run x"], "reproducible": True, "observed": "boom", "evidence_ref": "ev/r"}
    r["trace"] = good_record()["trace"]
    r["hypotheses"] = [{"id": "H1", "statement": "s", "status": "open"}]
    assert dbg.validate_record(r)["status"] == dbg.VALID


@pytest.mark.parametrize("mutate,code", [
    (lambda r: r["reproduction"].update(steps=[]), "NO_REPRODUCTION"),
    (lambda r: r["reproduction"].pop("evidence_ref"), "NO_REPRODUCTION"),
    (lambda r: r["reproduction"].update(observed=" "), "NO_REPRODUCTION"),
    (lambda r: r["reproduction"].update(reproducible="yes"), "NO_REPRODUCTION"),
    (lambda r: r["reproduction"].update(reproducible=False, justification="flaky on CI only, never locally"), "NO_REPRODUCTION"),
    (lambda r: r["reproduction"].update(command="pytest -q"), "BAD_COMMAND"),
    (lambda r: r.update(trace=r["trace"][:1]), "NO_TRACE"),
    (lambda r: r["trace"][0].pop("output"), "BAD_TRACE"),
    (lambda r: r["trace"][1].update(evidence_ref=""), "BAD_TRACE"),
    (lambda r: r.update(hypotheses=r["hypotheses"][1:]), "NO_HYPOTHESES"),
    (lambda r: r["hypotheses"][0].pop("falsification"), "UNFALSIFIED_HYPOTHESIS"),
    (lambda r: r["hypotheses"][0]["falsification"].pop("evidence_ref"), "MISSING_EVIDENCE"),
    (lambda r: r["hypotheses"][0]["falsification"].update(observed=""), "MISSING_EVIDENCE"),
    (lambda r: r["hypotheses"][1].pop("confirmation"), "MISSING_EVIDENCE"),
    (lambda r: r["root_cause"].update(hypothesis_id="H1"), "NO_ROOT_CAUSE"),
    (lambda r: r.update(impact={"files": ["a"], "consumers": []}), "NO_IMPACT"),
    (lambda r: r.update(impact={"files": [], "consumers": [], "summary": "none"}), "NO_IMPACT"),
    (lambda r: r["regression_test"].pop("test_id"), "NO_REGRESSION_TEST"),
    (lambda r: r["regression_test"].update(command="pytest"), "NO_REGRESSION_TEST"),
    (lambda r: r["regression_test"].pop("red_evidence_ref"), "NO_REGRESSION_TEST"),
    (lambda r: r["regression_test"].update(green_evidence_ref="ev/red-1"), "NO_REGRESSION_TEST"),
    (lambda r: r["regression_test"].update(tdd_validation="INVALID"), "NO_REGRESSION_TEST"),
    (lambda r: r.update(status="done"), "BAD_STATUS"),
    (lambda r: r.update(symptom=""), "MISSING_FIELD"),
    (lambda r: r.update(schema="x"), "BAD_SCHEMA"),
])
def test_resolved_record_rejections(mutate, code):
    r = good_record()
    mutate(r)
    res = dbg.validate_record(r)
    assert res["status"] != dbg.VALID and code in codes(res), res["violations"]


def test_speculative_production_edit_is_not_evidence_for_falsification():
    r = good_record()
    r["hypotheses"][0]["falsification"]["kind"] = "production-edit"
    res = dbg.validate_record(r)
    assert "SPECULATIVE_PRODUCTION_EDIT" in codes(res) and "UNFALSIFIED_HYPOTHESIS" in codes(res)
    assert res["status"] == dbg.INVALID


def test_speculative_production_edit_is_not_evidence_for_confirmation():
    r = good_record()
    r["hypotheses"][1]["confirmation"]["kind"] = "production-edit"
    assert "SPECULATIVE_PRODUCTION_EDIT" in codes(dbg.validate_record(r))


def test_probe_attempt_editing_production_is_rejected():
    r = good_record()
    r["attempts"].insert(0, {"id": "P1", "kind": "probe", "edits_production": True})
    assert "SPECULATIVE_PRODUCTION_EDIT" in codes(dbg.validate_record(r))


def test_unknown_experiment_kind_rejected():
    r = good_record()
    r["hypotheses"][0]["falsification"]["kind"] = "vibes"
    assert "BAD_EXPERIMENT_KIND" in codes(dbg.validate_record(r))


@pytest.mark.parametrize("kind", ["read-only", "test-only", "instrumentation", "characterization"])
def test_non_destructive_experiment_kinds_are_accepted(kind):
    r = good_record()
    r["hypotheses"][0]["falsification"]["kind"] = kind
    assert dbg.validate_record(r)["status"] == dbg.VALID


def test_open_hypothesis_in_resolved_record_is_unfalsified():
    r = good_record()
    r["hypotheses"].append({"id": "H3", "statement": "cache is stale", "status": "open"})
    res = dbg.validate_record(r)
    assert "UNFALSIFIED_HYPOTHESIS" in codes(res) and "still open" in str(res["violations"])


def test_confirmation_with_open_alternatives_rejected_even_while_investigating():
    r = good_record()
    r["status"] = "investigating"
    r["hypotheses"].append({"id": "H3", "statement": "cache is stale", "status": "open"})
    assert "UNFALSIFIED_HYPOTHESIS" in codes(dbg.validate_record(r))


def test_confirmation_with_no_falsified_alternative_rejected():
    r = good_record()
    r["hypotheses"][0] = {"id": "H1", "statement": "q", "status": "open"}
    r["hypotheses"][0]["status"] = "confirmed"
    r["hypotheses"][0]["confirmation"] = r["hypotheses"][1]["confirmation"]
    r["hypotheses"].pop(1)
    r["hypotheses"].append({"id": "H9", "statement": "x", "status": "confirmed", "confirmation": r["hypotheses"][0]["confirmation"]})
    assert "BAD_HYPOTHESIS" in codes(dbg.validate_record(r))


def test_duplicate_hypothesis_ids_rejected():
    r = good_record()
    r["hypotheses"][0]["id"] = "H2"
    assert "BAD_HYPOTHESIS" in codes(dbg.validate_record(r))


def test_fix_must_target_confirmed_hypothesis():
    r = good_record()
    r["attempts"][0]["hypothesis_id"] = "H1"
    assert "FIX_WITHOUT_CONFIRMED_HYPOTHESIS" in codes(dbg.validate_record(r))
    r["attempts"][0]["hypothesis_id"] = None
    assert "FIX_WITHOUT_CONFIRMED_HYPOTHESIS" in codes(dbg.validate_record(r))


def failing_fixes(n):
    return [{"id": f"F{i}", "kind": "fix", "hypothesis_id": "H2", "outcome": "fail", "evidence_ref": f"ev/f{i}"} for i in range(n)]


def test_escalation_required_after_configured_failed_fixes():
    cfg = dbg.load_debug_config()
    n = cfg["escalate_after_failed_fixes"]
    r = good_record()
    r["status"] = "investigating"
    r["attempts"] = failing_fixes(n - 1)
    assert dbg.validate_record(r)["status"] == dbg.VALID
    r["attempts"] = failing_fixes(n)
    res = dbg.validate_record(r)
    assert res["status"] == dbg.ESCALATE and "ESCALATION_REQUIRED" in codes(res) and dbg.needs_escalation(r)


def test_escalated_record_is_valid_but_needs_reason_and_target():
    n = dbg.load_debug_config()["escalate_after_failed_fixes"]
    r = good_record()
    r["status"] = "investigating"
    r["attempts"] = failing_fixes(n)
    esc = dbg.escalate(r, "two fixes failed; architecture question", "tech-lead")
    assert dbg.validate_record(esc)["status"] == dbg.VALID and esc["escalation"]["failed_fixes"] == n
    esc["escalation"] = {}
    assert "MISSING_FIELD" in codes(dbg.validate_record(esc))


def test_no_more_fixes_after_threshold():
    n = dbg.load_debug_config()["escalate_after_failed_fixes"]
    r = good_record()
    r["status"] = "escalated"
    r["escalation"] = {"reason": "stuck", "to": "lead"}
    r["attempts"] = failing_fixes(n) + [{"id": "F9", "kind": "fix", "hypothesis_id": "H2", "outcome": "pass", "evidence_ref": "ev/f9"}]
    res = dbg.validate_record(r)
    assert res["status"] == dbg.ESCALATE and "FIX_AFTER_ESCALATION_THRESHOLD" in codes(res)


def test_threshold_comes_from_config():
    cfg = dict(dbg.load_debug_config(), escalate_after_failed_fixes=5)
    r = good_record()
    r["status"] = "investigating"
    r["attempts"] = failing_fixes(4)
    assert dbg.validate_record(r, config=cfg)["status"] == dbg.VALID
    assert dbg.validate_record(r)["status"] == dbg.ESCALATE


def test_bad_config_fails_loudly(tmp_path, monkeypatch):
    monkeypatch.setattr(dbg, "load_config", lambda *a, **k: {"escalate_after_failed_fixes": 0, "min_trace_layers": 1,
                                                               "min_hypotheses": 1, "min_reason_length": 1})
    with pytest.raises(dbg.DebugConfigError):
        dbg.load_debug_config()


def test_evidence_store_refs_must_resolve(tmp_path):
    store = EvidenceStore(tmp_path / "ev")
    ref = store.put({"x": 1})
    r = good_record()
    r["reproduction"]["evidence_ref"] = ref
    assert dbg.validate_record(r, evidence_store=store)["status"] == dbg.VALID
    r["reproduction"]["evidence_ref"] = CAS  # well-formed but not in the store
    res = dbg.validate_record(r, evidence_store=store)
    assert "NO_REPRODUCTION" in codes(res) and "not found" in str(res["violations"])


def test_irreproducible_investigation_needs_justification():
    r = dbg.new_record("B", "flaky")
    r["reproduction"] = {"steps": ["run 100x"], "reproducible": False}
    assert "NO_REPRODUCTION" in codes(dbg.validate_record(r))
    r["reproduction"]["justification"] = "1 in 200 runs on CI, never reproduced locally in 400 tries"
    assert "NO_REPRODUCTION" not in codes(dbg.validate_record(r))


def test_non_mapping_and_garbage_records():
    assert dbg.validate_record("x")["status"] == dbg.INVALID
    assert dbg.validate_record({})["status"] == dbg.INVALID
    r = good_record()
    r["hypotheses"] = "nope"
    r["trace"] = None
    assert dbg.validate_record(r)["status"] == dbg.INVALID


def test_validation_does_not_mutate_input():
    r = good_record()
    before = copy.deepcopy(r)
    dbg.validate_record(r)
    assert r == before


def test_failed_fix_count():
    r = good_record()
    r["attempts"] = failing_fixes(3) + [{"id": "p", "kind": "probe"}]
    assert dbg.failed_fix_count(r) == 3
