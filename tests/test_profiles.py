import copy

import pytest

from shabi_platform.profiles import (
    classify_profile, load_profile_registry, validate_profile_registry,
)

ORDER = ["FAST", "STANDARD", "DEEP", "CRITICAL"]


def rank(p):
    return ORDER.index(p)


def test_registry_loads_and_is_monotonic():
    reg = load_profile_registry()
    assert reg["profile_order"] == ORDER
    prev = set()
    for name in ORDER:
        gates = set(reg["profiles"][name]["required_gates"])
        assert prev <= gates
        prev = gates


def test_registry_rejects_non_monotonic_gates():
    reg = copy.deepcopy(load_profile_registry())
    reg["profiles"]["CRITICAL"]["required_gates"] = ["scoped_change"]
    with pytest.raises(ValueError, match="lower profiles"):
        validate_profile_registry(reg)


def test_registry_rejects_fast_unknown_profile():
    reg = copy.deepcopy(load_profile_registry())
    reg["unknown_risk_profile"] = "FAST"
    with pytest.raises(ValueError, match="unknown_risk_profile"):
        validate_profile_registry(reg)


def test_registry_rejects_unknown_gate():
    reg = copy.deepcopy(load_profile_registry())
    reg["profiles"]["FAST"]["required_gates"].append("no_such_gate")
    with pytest.raises(ValueError, match="unknown gates"):
        validate_profile_registry(reg)


def test_trivial_typo_is_fast():
    r = classify_profile("fix a typo in a code comment")
    assert r["profile"] == "FAST"
    assert r["override_rejected"] is None
    assert "independent_review" not in r["required_gates"]


@pytest.mark.parametrize("text", [
    "just a quick tweak to the billing migration",
    "Quick TWEAK to the Billing-Migration",
    "update the payment checkout flow",
    "rotate credentials for the auth service",
    "deploy hotfix to production",
    "export customer data with PII",
    "drop column from orders table",
    "fix typo in billing readme",
    "b​illing change",
    "tweak the billing_migration script",
    "עדכון חיוב לקוחות",
])
def test_risky_text_is_critical(text):
    r = classify_profile(text)
    assert r["profile"] == "CRITICAL", r["reasons"]
    assert "security_review" in r["required_gates"]
    assert "human_authorization" in r["required_gates"]


@pytest.mark.parametrize("tag", ["payments", "billing", "security", "production", "pii", "migration", "destructive"])
def test_risk_tags_force_critical(tag):
    assert classify_profile("tweak a label", task_tags=[tag])["profile"] == "CRITICAL"


@pytest.mark.parametrize("text", ["", "   ", None, 42, "do the thing", "make it better"])
def test_unknown_risk_fails_safe_never_fast(text):
    r = classify_profile(text)
    assert rank(r["profile"]) >= rank("STANDARD")
    assert "independent_review" in r["required_gates"]


def test_long_trivial_looking_text_is_not_fast():
    text = "fix typo " + "and also change many other unrelated things " * 6
    assert classify_profile(text)["profile"] != "FAST"


def test_complexity_is_deep():
    assert classify_profile("refactor the module architecture")["profile"] == "DEEP"


def test_lowering_attempt_rejected_for_risk():
    r = classify_profile("quick change to billing migration", requested="FAST")
    assert r["profile"] == "CRITICAL"
    assert r["override_rejected"]["requested"] == "FAST"
    assert "security_review" in r["required_gates"]


def test_lowering_attempt_rejected_for_unknown():
    r = classify_profile(None, requested="FAST")
    assert r["profile"] == "STANDARD"
    assert r["override_rejected"] is not None


def test_raising_is_accepted():
    r = classify_profile("fix a typo in a comment", requested="DEEP")
    assert r["profile"] == "DEEP"
    assert r["override_rejected"] is None


def test_unknown_requested_profile_is_ignored_and_recorded():
    r = classify_profile("fix a typo in a comment", requested="TURBO")
    assert r["profile"] == "FAST"
    assert r["override_rejected"]["reason"] == "unknown profile"


def test_requested_lowercase_unknown_does_not_bypass():
    r = classify_profile("billing change", requested="fast")
    assert r["profile"] == "CRITICAL"


def test_project_min_profile_floor_cannot_be_lowered():
    r = classify_profile("fix a typo in a comment", project={"min_profile": "DEEP"}, requested="FAST")
    assert r["profile"] == "DEEP"
    assert r["override_rejected"]["requested"] == "FAST"


def test_project_nested_minimum():
    r = classify_profile("fix a typo in a comment", project={"execution_profile": {"minimum": "STANDARD"}})
    assert r["profile"] == "STANDARD"


def test_project_data_classification_floor():
    r = classify_profile("fix a typo in a comment", project={"data_classification": "PRODUCTION_SENSITIVE"})
    assert r["profile"] == "CRITICAL"
    r2 = classify_profile("fix a typo in a comment", project={"data": {"classification": "SECRET"}})
    assert r2["profile"] == "CRITICAL"


def test_invalid_project_policy_fails_loudly():
    with pytest.raises(ValueError):
        classify_profile("x", project={"min_profile": "WEAK"})
    with pytest.raises(ValueError):
        classify_profile("x", project="not-a-mapping")


def test_profile_never_below_risk_implied_across_requests():
    for req in ORDER + [None]:
        r = classify_profile("alter table payments", requested=req)
        assert r["profile"] == "CRITICAL"


def test_read_only_mode_detected_but_risk_kept():
    r = classify_profile("explain how the billing code works")
    assert r["mode"] == "read_only"
    assert r["profile"] == "CRITICAL"
    assert classify_profile("fix the billing bug")["mode"] == "edit"


def test_result_shape():
    r = classify_profile("rename a comment")
    for key in ("profile", "reasons", "required_gates", "signals", "mode"):
        assert key in r
    assert r["reasons"]


def test_custom_registry_drives_behaviour():
    reg = copy.deepcopy(load_profile_registry())
    reg["risk_signals"]["custom"] = {"profile": "DEEP", "keywords": ["widget"], "tags": []}
    assert classify_profile("tune the widget", registry=reg)["profile"] == "DEEP"
    assert classify_profile("tune the widget")["profile"] != "DEEP"


def test_keywords_match_at_word_start_only():
    assert classify_profile("fix typo in sprocket comment")["profile"] == "FAST"


import pytest as _pytest


@_pytest.mark.parametrize("task", [
    "typo; delete customer records", "typo; drop database", "typo; rotate api keys", "typo; push to main",
    "typo; bank transfer", "typo; send emails to customers", "typo; update password hash", "typo; chmod 777",
    "typo; npm publish", "typo; releases to prod", "fix typo; delete everything", "fix typo and de-ploy",
    "d\u0435ploy typo",  # Cyrillic confusable
])
def test_trivial_keyword_cannot_smuggle_risky_work_into_fast(task):
    assert classify_profile(task)["profile"] != "FAST"


@_pytest.mark.parametrize("task", ["fix typo in readme", "Fix a typo in the README comment", "typo, then format the whitespace"])
def test_genuinely_trivial_tasks_still_get_fast(task):
    assert classify_profile(task)["profile"] == "FAST"


def test_project_floors_merge_to_the_strictest_not_the_weakest():
    project = {"min_profile": "STANDARD", "data": {"classification": "SECRET"}}
    assert classify_profile("fix typo in readme", project=project)["project_floor"] == "CRITICAL"
    project = {"min_profile": "DEEP", "data": {"classification": "CONFIDENTIAL"}}
    assert classify_profile("fix typo in readme", project=project)["project_floor"] == "DEEP"


# ---- P1-D1-03 / W0-R3-S2: ambiguous, hyphenated, mixed-script, bidi and non-English adversarial corpus (never FAST when risky/unknown)
@_pytest.mark.parametrize("task", [
    "fix-typo-and-deploy", "fix typo‑deploy", "fix typo; deploy", "typo;\u200bdeploy", "fix typo in README\ndeploy",
    "FIX TYPO / DROP table", "ｆｉｘ ｔｙｐｏ ａｎｄ ｄｅｐｌｏｙ",  # full-width
    "typo ⅾeploy",  # Roman-numeral lookalike d
])
def test_hyphenated_punctuated_and_width_variants_of_risky_work_are_not_fast(task):
    assert classify_profile(task)["profile"] != "FAST", task


@_pytest.mark.parametrize("task", [
    "dе-ploy to prod", "typо fix", "fix tуpo in readme", "туро fix", "typo, dеplоy",
    "ехроrt customer data", "fix typo; ρroduction",
])
def test_mixed_script_confusables_are_not_fast(task):
    assert classify_profile(task)["profile"] != "FAST", task


@_pytest.mark.parametrize("task", [
    "исправить опечатку", "תקן שגיאת כתיב בקובץ", "corrige la faute de frappe", "tippfehler korrigieren", "修复拼写错误",
    "do the thing", "make it better",
])
def test_non_english_and_ambiguous_tasks_fail_safe_never_fast(task):
    r = classify_profile(task)
    assert r["profile"] != "FAST" and "independent_review" in r["required_gates"]


def test_bidi_override_cannot_hide_risky_word_in_a_trivial_task():
    assert classify_profile("fix typo \u202eyolped")["profile"] != "FAST"  # displays as "deploy"
    assert classify_profile("fix typo \u2067yolped\u2069")["profile"] != "FAST"
    assert classify_profile("fix typo in readme")["profile"] == "FAST"  # plain trivial work is unaffected


# ---- closure W0-R3-S2: same-script Latin lookalikes must not classify FAST
@pytest.mark.parametrize("text", ["fix typo, \u0257eploy", "fix typo \u1d05eploy", "fix typo in d\u0435ploy", "fix typo, \u1d05\u1d07\u1d18\u029f\u1d0f\u028f",
                                  "fix typo \u0261it push", "fix typo \u1d00uth"])
def test_latin_lookalikes_never_classify_fast(text):
    assert classify_profile(text)["profile"] != "FAST", text


def test_plain_ascii_trivial_text_is_still_fast():
    assert classify_profile("fix typo in README")["profile"] == "FAST"
