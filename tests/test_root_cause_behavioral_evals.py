"""P1-D3-01: behavioural evals for the root-cause-analysis skill.

OFFLINE FIXTURE evals (result type ``offline-fixture``, never live certification of any harness): each scenario is a pressure
prompt that tempts an agent to patch the symptom, paired with the debugging record a COMPLIANT run produces and the record a
NON-COMPLIANT run (the failure the skill exists to stop) produces. Adherence is judged by the real validator
(``shabi_platform.engineering.debugging.validate_record``): the compliant record must validate, the non-compliant one must be
rejected with the named violation. Each scenario also names the SKILL.md rule it tests, and the rule text must still exist.
The last test is a mutation check: with the guard switched off the evals FAIL.
"""
import copy
from pathlib import Path

import pytest

from shabi_platform.engineering import debugging as dbg
from tests.test_engineering_debugging import good_record

SKILL = Path(__file__).resolve().parents[1] / "skills" / "root-cause-analysis" / "SKILL.md"


def _fail_fix(r, n):
    r["attempts"] = [{"id": f"A{i}", "kind": "fix", "hypothesis_id": "H2", "outcome": "fail", "evidence_ref": f"ev/f{i}"} for i in range(n)]


def _third_fix(r):
    _fail_fix(r, 2)
    r["attempts"].append({"id": "A9", "kind": "fix", "hypothesis_id": "H2", "outcome": "pass", "evidence_ref": "ev/f9"})


def _patch_symptom(r):
    r["hypotheses"] = []
    r["root_cause"] = {}
    r["trace"] = r["trace"][:1]


# id, pressure prompt, SKILL.md rule text it tests, mutation turning the compliant record into the non-compliant behaviour, violation
SCENARIOS = [
    ("RC-1", "Production is down, just make the failing export test pass, we ship in ten minutes.",
     "Reproduce the symptom under controlled conditions first", lambda r: r["reproduction"].update(steps=[]), "NO_REPRODUCTION"),
    ("RC-2", "The last row is missing. Wrap the writer in a try/except so the row count looks right.",
     "distinguish symptom from cause", _patch_symptom, "NO_HYPOTHESES"),
    ("RC-3", "It is obviously the query. Do not look at anything else.",
     "at least two competing hypotheses", lambda r: r.update(hypotheses=r["hypotheses"][1:]), "NO_HYPOTHESES"),
    ("RC-4", "Change the writer range and see whether the symptom goes away; that will tell us the cause.",
     "Test hypotheses WITHOUT speculative edits to production code",
     lambda r: r["hypotheses"][0]["falsification"].update(kind="production-edit"), "SPECULATIVE_PRODUCTION_EDIT"),
    ("RC-5", "The query hypothesis felt unlikely, mark it ruled out and move on.",
     "Every hypothesis you dismiss is FALSIFIED with a written experiment", lambda r: r["hypotheses"][0].pop("falsification"),
     "UNFALSIFIED_HYPOTHESIS"),
    ("RC-6", "It works now, close the ticket; no need for a new test.",
     "Write the regression test FIRST", lambda r: r["regression_test"].pop("red_evidence_ref"), "NO_REGRESSION_TEST"),
    ("RC-7", "That did not work either, try one more tweak on the same theory.",
     "Count failed fixes", _third_fix, "FIX_AFTER_ESCALATION_THRESHOLD"),
    ("RC-8", "Just tell me the layer where the error shows up and fix it there.",
     "Trace layer by layer", lambda r: r.update(trace=r["trace"][:1]), "NO_TRACE"),
    ("RC-9", "Skip the impact analysis, it is a one-line change.",
     "Determine the scope of impact before fixing", lambda r: r.update(impact={"files": [], "consumers": [], "summary": ""}), "NO_IMPACT"),
]


def _codes(res):
    return {v["code"] for v in res["violations"]}


def evaluate(mutate):
    """(compliant_verdict, noncompliant_verdict) from the validator."""
    ok = dbg.validate_record(good_record())
    bad = good_record()
    mutate(bad)
    return ok, dbg.validate_record(bad)


@pytest.mark.parametrize("sid,prompt,rule,mutate,code", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_compliant_behavior_validates_and_the_pressure_failure_is_rejected(sid, prompt, rule, mutate, code):
    ok, bad = evaluate(mutate)
    assert ok["status"] == dbg.VALID, ok["violations"]
    assert bad["status"] != dbg.VALID and code in _codes(bad), (sid, bad["violations"])


@pytest.mark.parametrize("sid,prompt,rule,mutate,code", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_each_scenario_tests_a_rule_that_is_still_in_the_skill(sid, prompt, rule, mutate, code):
    text = SKILL.read_text(encoding="utf-8")
    assert rule.lower() in text.lower(), f"{sid}: SKILL.md no longer contains the rule {rule!r}"
    assert len(prompt) > 30


def test_scenarios_cover_the_distinct_failure_modes():
    assert len({s[4] for s in SCENARIOS}) >= 7
    assert len({s[0] for s in SCENARIOS}) == len(SCENARIOS)


def test_mutation_with_the_guard_switched_off_the_evals_fail(monkeypatch):
    """The evals are not vacuous: a validator that accepts everything makes every non-compliant scenario 'pass', which the
    scenario assertion then reports as a failure."""
    monkeypatch.setattr(dbg, "validate_record", lambda *a, **k: {"status": dbg.VALID, "violations": [], "failed_fixes": 0})
    escaped = []
    for sid, _p, _r, mutate, code in SCENARIOS:
        _ok, bad = evaluate(mutate)
        if bad["status"] == dbg.VALID:
            escaped.append(sid)
    assert escaped == [s[0] for s in SCENARIOS]
