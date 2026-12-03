import copy

import pytest

from shabi_platform.tdd_evidence import (
    EXCEPTION_APPROVED, INVALID, VALID, TddConfigError, load_config, validate_cycle,
)

BASE = "a" * 40
TARGET = "b" * 40
REFAC = "c" * 40
TEST_ID = "tests/test_x.py::test_feature"
CMD = ["python", "-m", "pytest", TEST_ID]


def red(**kw):
    r = dict(test_id=TEST_ID, base_sha=BASE, target_sha=TARGET, executed_sha=BASE, command=list(CMD),
             exit_status=1, outcome="failed", phase="RED", failure_reason="assertion_failure")
    r.update(kw)
    return r


def green(**kw):
    r = dict(test_id=TEST_ID, base_sha=BASE, target_sha=TARGET, executed_sha=TARGET, command=list(CMD),
             exit_status=0, outcome="passed", phase="GREEN",
             tests_before=3, tests_after=4, assertions_before=5, assertions_after=7)
    r.update(kw)
    return r


def refactor(**kw):
    r = green(phase="REFACTOR", executed_sha=REFAC)
    for k in ("tests_before", "tests_after", "assertions_before", "assertions_after"):
        r.pop(k)
    r.update(kw)
    return r


def broader(**kw):
    r = refactor(phase="BROADER")
    r.update(kw)
    return r


@pytest.fixture(autouse=True)
def _tdd_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))


def exc(**kw):
    """An attested exception (HMAC by the platform key): an approver typed into a file is not verified (round-10)."""
    from shabi_platform.tdd_evidence import sign_exception
    e = dict(category="documentation-only", reason="README wording change only", approver="bob", author="alice", expires="2999-12-31",
             scope=["docs/*", "README.md"])
    e.update(kw)
    return sign_exception(e)


def codes(result):
    return {v["code"] for v in result["violations"]}


# ---------------------------------------------------------------- positive paths

def test_valid_red_green():
    res = validate_cycle([red(), green()])
    assert res["status"] == VALID and res["violations"] == []


def test_valid_with_refactor_and_broader():
    assert validate_cycle([red(), green(), refactor(), broader()])["status"] == VALID


def test_valid_multiple_tests():
    other = "tests/test_x.py::test_other"
    recs = [red(), red(test_id=other, command=["pytest", other]), green(),
            green(test_id=other, command=["pytest", other])]
    assert validate_cycle(recs)["status"] == VALID


def test_valid_equal_counts_ok():
    assert validate_cycle([red(), green(tests_after=3, assertions_after=5)])["status"] == VALID


def test_config_file_loads_and_declares_categories():
    cfg = load_config()
    assert {"documentation-only", "config-only", "non-behavioral", "environment-unavailable"} <= set(
        cfg["exceptions"]["categories"])


def test_deterministic():
    recs = [red(), green()]
    assert validate_cycle(recs) == validate_cycle(copy.deepcopy(recs))


def test_inputs_not_mutated():
    recs = [red(), green()]
    snap = copy.deepcopy(recs)
    validate_cycle(recs)
    assert recs == snap


# ---------------------------------------------------------------- RED rules

def test_green_only_rejected():
    res = validate_cycle([green()])
    assert res["status"] == INVALID and "MISSING_RED" in codes(res)


def test_empty_records_rejected():
    res = validate_cycle([])
    assert res["status"] == INVALID and {"MISSING_RED", "MISSING_GREEN"} <= codes(res)


def test_post_fix_only_evidence_red_on_target_sha():
    res = validate_cycle([red(executed_sha=TARGET), green()])
    assert "SHA_MISMATCH" in codes(res)


def test_fake_red_passing_outcome():
    res = validate_cycle([red(exit_status=0, outcome="passed"), green()])
    assert res["status"] == INVALID and "WRONG_PHASE_OUTCOME" in codes(res)


@pytest.mark.parametrize("reason", ["collection_error", "import_error", "missing_dependency",
                                    "syntax_error", "timeout", "environment_error", "unknown"])
def test_red_wrong_reason_rejected(reason):
    res = validate_cycle([red(failure_reason=reason), green()])
    assert res["status"] == INVALID and "RED_WRONG_REASON" in codes(res)


def test_red_missing_reason_rejected():
    r = red()
    del r["failure_reason"]
    assert "RED_MISSING_REASON" in codes(validate_cycle([r, green()]))


def test_red_unrecognized_reason_rejected():
    assert "RED_WRONG_REASON" in codes(validate_cycle([red(failure_reason="vibes"), green()]))


def test_red_error_outcome_rejected():
    res = validate_cycle([red(outcome="error", exit_status=2), green()])
    assert "WRONG_PHASE_OUTCOME" in codes(res)


# ---------------------------------------------------------------- binding

def test_different_test_identity_rejected():
    res = validate_cycle([red(), green(test_id="tests/test_x.py::test_renamed")])
    assert res["status"] == INVALID and "GREEN_WITHOUT_RED" in codes(res)


def test_different_command_rejected():
    res = validate_cycle([red(), green(command=["python", "-m", "pytest", "-k", "nothing"])])
    assert "COMMAND_MISMATCH" in codes(res)


def test_same_sha_red_and_green_rejected():
    res = validate_cycle([red(target_sha=BASE), green(target_sha=BASE, executed_sha=BASE)])
    assert "BASE_EQUALS_TARGET" in codes(res)


def test_green_on_base_rejected():
    assert "SHA_MISMATCH" in codes(validate_cycle([red(), green(executed_sha=BASE)]))


def test_mixed_target_shas_rejected():
    assert "SHA_MISMATCH" in codes(validate_cycle([red(), green(), green(target_sha="d" * 40, executed_sha="d" * 40)]))


def test_bad_sha_format_rejected():
    res = validate_cycle([red(), green(base_sha="not-a-sha")])
    assert "BAD_SHA" in codes(res)


# ---------------------------------------------------------------- GREEN rules

def test_green_failed_outcome_rejected():
    res = validate_cycle([red(), green(exit_status=1, outcome="failed")])
    assert "WRONG_PHASE_OUTCOME" in codes(res)


def test_skip_as_pass_outcome_skipped():
    res = validate_cycle([red(), green(outcome="skipped")])
    assert res["status"] == INVALID and "SKIPPED_AS_PASS" in codes(res)


def test_xfail_as_pass_outcome():
    assert "SKIPPED_AS_PASS" in codes(validate_cycle([red(), green(outcome="xfailed")]))


def test_skip_counter_with_pass_rejected():
    assert "SKIPPED_AS_PASS" in codes(validate_cycle([red(), green(skipped=1)]))


def test_xfail_counter_with_pass_rejected():
    assert "SKIPPED_AS_PASS" in codes(validate_cycle([red(), green(xfailed=2)]))


def test_zero_skip_counter_ok():
    assert validate_cycle([red(), green(skipped=0, xfailed=0)])["status"] == VALID


def test_weakened_assertions_rejected():
    res = validate_cycle([red(), green(assertions_after=2)])
    assert res["status"] == INVALID and "WEAKENED_ASSERTIONS" in codes(res)


def test_removed_tests_rejected():
    assert "TESTS_REMOVED" in codes(validate_cycle([red(), green(tests_after=1)]))


def test_missing_counts_rejected():
    g = green()
    for k in ("tests_before", "tests_after", "assertions_before", "assertions_after"):
        del g[k]
    assert "MISSING_COUNTS" in codes(validate_cycle([red(), g]))


def test_missing_counts_allowed_when_config_relaxes():
    cfg = load_config()
    cfg["require_counts"] = False
    g = green()
    del g["tests_before"]
    assert validate_cycle([red(), g], config=cfg)["status"] == VALID


def test_bad_counter_type_rejected():
    assert "BAD_COUNTER" in codes(validate_cycle([red(), green(assertions_before="5")]))


# ---------------------------------------------------------------- refactor

def test_missing_broader_after_refactor_rejected():
    res = validate_cycle([red(), green(), refactor()])
    assert res["status"] == INVALID and "MISSING_FOLLOW_UP" in codes(res)


def test_broader_on_other_sha_than_refactor_rejected():
    assert "MISSING_FOLLOW_UP" in codes(validate_cycle([red(), green(), refactor(), broader(executed_sha=TARGET)]))


def test_broader_before_refactor_rejected():
    assert "MISSING_FOLLOW_UP" in codes(validate_cycle([red(), green(), broader(), refactor()]))


def test_refactor_failing_rejected():
    res = validate_cycle([red(), green(), refactor(exit_status=1, outcome="failed"), broader()])
    assert "WRONG_PHASE_OUTCOME" in codes(res)


def test_refactor_on_base_rejected():
    assert "SHA_MISMATCH" in codes(validate_cycle([red(), green(), refactor(executed_sha=BASE), broader(executed_sha=BASE)]))


def test_broader_without_refactor_ok():
    assert validate_cycle([red(), green(), broader(executed_sha=TARGET)])["status"] == VALID


# ---------------------------------------------------------------- fabrication

@pytest.mark.parametrize("field", ["test_id", "base_sha", "target_sha", "executed_sha",
                                   "command", "exit_status", "outcome", "phase"])
def test_missing_field_rejected(field):
    r = red()
    del r[field]
    res = validate_cycle([r, green()])
    assert res["status"] == INVALID and "MISSING_FIELD" in codes(res)


def test_bool_exit_status_rejected():
    res = validate_cycle([red(), green(exit_status=False)])
    assert "BAD_EXIT_STATUS" in codes(res)


def test_bool_true_exit_for_red_rejected():
    assert "BAD_EXIT_STATUS" in codes(validate_cycle([red(exit_status=True), green()]))


def test_string_exit_status_rejected():
    assert "BAD_EXIT_STATUS" in codes(validate_cycle([red(), green(exit_status="0")]))


def test_float_exit_status_rejected():
    assert "BAD_EXIT_STATUS" in codes(validate_cycle([red(), green(exit_status=0.0)]))


def test_outcome_exit_mismatch_rejected():
    assert "OUTCOME_EXIT_MISMATCH" in codes(validate_cycle([red(), green(exit_status=3)]))


def test_failed_with_zero_exit_rejected():
    assert "OUTCOME_EXIT_MISMATCH" in codes(validate_cycle([red(exit_status=0), green()]))


def test_command_string_rejected():
    assert "BAD_COMMAND" in codes(validate_cycle([red(command="pytest x"), green()]))


def test_command_empty_list_rejected():
    assert "BAD_COMMAND" in codes(validate_cycle([red(command=[]), green()]))


def test_unknown_phase_and_outcome_rejected():
    res = validate_cycle([red(phase="PURPLE"), green(outcome="great")])
    assert {"UNKNOWN_PHASE", "UNKNOWN_OUTCOME"} <= codes(res)


def test_non_dict_record_rejected():
    assert "INVALID_RECORD" in codes(validate_cycle(["RED passed trust me", green()]))


def test_malformed_record_cannot_be_waived_by_exception():
    res = validate_cycle([red(exit_status=True)], exceptions=[exc()])
    assert res["status"] == INVALID and "BAD_EXIT_STATUS" in codes(res)


# ---------------------------------------------------------------- exceptions

@pytest.mark.parametrize("cat", ["documentation-only", "config-only", "non-behavioral", "environment-unavailable"])
def test_approved_exception_categories(cat):
    res = validate_cycle([], exceptions=[exc(category=cat)])
    assert res["status"] == EXCEPTION_APPROVED and res["violations"] == []
    assert res["exceptions"][0]["approver"] == "bob"


def test_exception_self_approved_rejected():
    res = validate_cycle([], exceptions=[exc(approver="Alice ", author="alice")])
    assert res["status"] == INVALID and "BAD_EXCEPTION" in codes(res)


@pytest.mark.parametrize("field", ["reason", "approver", "author", "category"])
def test_exception_missing_field_rejected(field):
    e = exc()
    del e[field]
    assert validate_cycle([], exceptions=[e])["status"] == INVALID


def test_exception_blank_reason_rejected():
    assert validate_cycle([], exceptions=[exc(reason="   ")])["status"] == INVALID


def test_exception_short_reason_rejected():
    assert validate_cycle([], exceptions=[exc(reason="ok")])["status"] == INVALID


def test_exception_undeclared_category_rejected():
    assert validate_cycle([], exceptions=[exc(category="trust-me")])["status"] == INVALID


def test_exception_non_dict_rejected():
    assert validate_cycle([], exceptions=["approved"])["status"] == INVALID


def test_exception_does_not_waive_weakened_assertions():
    res = validate_cycle([red(), green(assertions_after=1)], exceptions=[exc()])
    assert res["status"] == INVALID and "WEAKENED_ASSERTIONS" in codes(res)


def test_exception_does_not_waive_wrong_reason_red():
    res = validate_cycle([red(failure_reason="import_error"), green()], exceptions=[exc()])
    assert res["status"] == INVALID


def test_exception_waives_green_only():
    res = validate_cycle([green()], exceptions=[exc(category="environment-unavailable")])
    assert res["status"] == EXCEPTION_APPROVED and "MISSING_RED" in res["waived"]


def test_invalid_exception_alongside_valid_cycle_fails_loudly():
    res = validate_cycle([red(), green()], exceptions=[exc(approver="alice")])
    assert res["status"] == INVALID


def test_unused_valid_exception_keeps_valid():
    assert validate_cycle([red(), green()], exceptions=[exc()])["status"] == VALID


# ---------------------------------------------------------------- config is data

def test_malformed_config_fails_loudly():
    with pytest.raises(TddConfigError):
        validate_cycle([red()], config={"phases": {}})


def test_config_can_change_intended_reasons():
    cfg = load_config()
    cfg["failure_reason_classes"]["intended"] = ["assertion_failure", "timeout"]
    assert validate_cycle([red(failure_reason="timeout"), green()], config=cfg)["status"] == VALID


# ---- P1-D2-03: assertion weakening detected from the real test source (AST)
from shabi_platform.tdd_evidence import detect_assertion_weakening

_BEFORE = "def test_add():\n    assert add(1, 2) == 3\n    assert add(0, 0) == 0\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n"


def _wk(after):
    return {v["code"] for v in detect_assertion_weakening(_BEFORE, after)}


def test_assert_true_replacement_is_detected():
    assert _wk("def test_add():\n    assert True\n    assert add(0, 0) == 0\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n") == {"WEAKENED_ASSERTIONS"}
    assert "WEAKENED_ASSERTIONS" in _wk("def test_add():\n    assert 1\n    assert 'x'\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n")


def test_removed_assert_and_removed_test_are_detected():
    assert "WEAKENED_ASSERTIONS" in _wk("def test_add():\n    assert add(1, 2) == 3\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n")
    assert "TESTS_REMOVED" in _wk("def test_add():\n    assert add(1, 2) == 3\n    assert add(0, 0) == 0\n")


def test_pass_body_is_weakening_and_unchanged_or_stronger_is_clean():
    assert "WEAKENED_ASSERTIONS" in _wk("def test_add():\n    pass\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n")
    assert _wk(_BEFORE) == set()
    assert _wk(_BEFORE + "    assert sub(5, 1) == 4\n") == set()


def test_unparseable_source_is_reported_not_trusted():
    assert _wk("def test_add(:\n") == {"UNPARSEABLE_TEST_SOURCE"}


def test_trivial_asserts_do_not_count_as_assertions(tmp_path):
    from shabi_platform.execution.evidence import count_assertions
    (tmp_path / "test_x.py").write_text("def test_a():\n    assert True\n    assert 1\n    assert x == 1\n", encoding="utf-8")
    assert count_assertions(tmp_path) == 1


# ---- P1-D2-04: exceptions need an expiry and (optionally) a verified approver
import datetime as _dtm


def test_exception_without_expiry_is_rejected():
    e = exc()
    del e["expires"]
    res = validate_cycle([], exceptions=[e])
    assert res["status"] == INVALID and "BAD_EXCEPTION" in codes(res)


def test_expired_exception_is_rejected_and_does_not_waive():
    res = validate_cycle([], exceptions=[exc(expires="2020-01-01")], now=_dtm.date(2026, 6, 1))
    assert res["status"] == INVALID and any("expired" in v["message"] for v in res["violations"])


def test_non_iso_expiry_is_rejected():
    assert validate_cycle([], exceptions=[exc(expires="next week")])["status"] == INVALID


def test_unexpired_exception_is_accepted():
    assert validate_cycle([], exceptions=[exc(expires="2026-12-31")], now=_dtm.date(2026, 6, 1))["status"] == EXCEPTION_APPROVED


def test_unverified_approver_is_rejected_via_authority_hook():
    res = validate_cycle([], exceptions=[exc()], approver_check=lambda a: a == "carol")
    assert res["status"] == INVALID and any("not a verified approver" in v["message"] for v in res["violations"])
    assert validate_cycle([], exceptions=[exc(approver="carol")], approver_check=lambda a: a == "carol")["status"] == EXCEPTION_APPROVED


def test_approver_check_can_use_plan_lifecycle_authority():
    from shabi_platform.plan_lifecycle import ApprovalAuthority
    auth = ApprovalAuthority.token_only_for_tests(lambda ident: b"k" * 24 if ident == "bob" else None)
    ok = auth.knows
    assert validate_cycle([], exceptions=[exc(approver="bob")], approver_check=ok)["status"] == EXCEPTION_APPROVED
    assert validate_cycle([], exceptions=[exc(approver="mallory")], approver_check=ok)["status"] == INVALID
