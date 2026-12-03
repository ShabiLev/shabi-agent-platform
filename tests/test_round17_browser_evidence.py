"""Round 17: hosted-CI run 46597054620 found that a test with no browser parameter was always attributed to chromium, so under
--browser-name webkit the evidence summary said 41 passed while pytest's junit said 42. The recorder is fixed; the gate is NOT weakened."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "browser"))
import check_evidence as CE  # noqa: E402

SHA = "b" * 40


def test_unparametrized_tests_belong_to_the_browser_of_the_run():
    assert CE.attribute_browser({"browser_name": "firefox"}, "firefox") == "firefox"
    assert CE.attribute_browser(None, "webkit") == "webkit"          # the defect: this used to be "chromium"
    assert CE.attribute_browser({}, "firefox") == "firefox"
    assert CE.attribute_browser(None, "all") == "chromium"            # a whole-matrix run counts it once, under chromium
    assert CE.attribute_browser(None, None) == "chromium"
    assert CE.attribute_browser({"browser_name": "webkit"}, "all") == "webkit"


def _write(tmp_path, tests, summary, retries=None, browser="webkit"):
    doc = {"browser": {"name": browser, "version": "1"}, "head_sha": SHA, "summary": summary, "tests": tests}
    if retries is not None:
        doc["navigation_retries"] = retries
    CE.seal(doc)
    (tmp_path / f"mission-control-browser-{browser}.json").write_text(json.dumps(doc), encoding="utf-8")


def _junit(tmp_path, n, failed=0):
    cases = "".join(f'<testcase name="t{i}"/>' for i in range(n)) + "".join(f'<testcase name="f{i}"><failure/></testcase>' for i in range(failed))
    p = tmp_path / "j.xml"
    p.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8")
    return p


def _check(tmp_path, junit):
    return CE.check("webkit", 25, evidence_dir=tmp_path, junit=junit, expected_sha=SHA)


def test_the_webkit_scenario_now_agrees_with_junit(tmp_path):
    tests = {f"t{i}": {"outcome": "passed", "browser": "webkit"} for i in range(42)}  # 41 parametrized + 1 unparametrized, all attributed to webkit
    _write(tmp_path, tests, {"passed": 42, "failed": 0, "skipped": 0})
    assert _check(tmp_path, _junit(tmp_path, 42)) == []


def test_the_gate_still_fails_when_summary_and_junit_disagree(tmp_path):
    tests = {f"t{i}": {"outcome": "passed", "browser": "webkit"} for i in range(41)}
    _write(tmp_path, tests, {"passed": 41, "failed": 0, "skipped": 0})
    problems = _check(tmp_path, _junit(tmp_path, 42))  # the exact CI symptom must still be caught
    assert any("does not match the junit counts" in p for p in problems)


def test_a_failing_test_and_hidden_skips_still_fail_the_gate(tmp_path):
    tests = {f"t{i}": {"outcome": "passed", "browser": "webkit"} for i in range(30)}
    tests["bad"] = {"outcome": "failed", "browser": "webkit"}
    tests["sneaky"] = {"outcome": "skipped", "browser": "webkit"}
    _write(tmp_path, tests, {"passed": 30, "failed": 1, "skipped": 1})
    problems = _check(tmp_path, _junit(tmp_path, 30, failed=1))
    assert any("failed" in p for p in problems) and any("unexpected skips" in p for p in problems)


def test_navigation_retries_are_bounded_and_visible(tmp_path):
    tests = {f"t{i}": {"outcome": "passed", "browser": "webkit"} for i in range(30)}
    one = {"browser": "webkit", "url": "/", "in_flight": [], "first_error": "Timeout"}
    _write(tmp_path, tests, {"passed": 30, "failed": 0, "skipped": 0}, retries=[one])
    assert _check(tmp_path, _junit(tmp_path, 30)) == []                      # one recorded retry is tolerated
    _write(tmp_path, tests, {"passed": 30, "failed": 0, "skipped": 0}, retries=[one, one, one])
    assert any("navigation retries" in p for p in _check(tmp_path, _junit(tmp_path, 30)))  # an unstable run is not a pass
