"""Behavioural fidelity tests for the deterministic editorial checker (English and Hebrew).

The checker validates a rewrite; it never rewrites. Hebrew samples are written with explicit escapes so the
file stays encoding-safe, and the plain-text Hebrew below is also exercised directly."""
from __future__ import annotations

import pytest

from shabi_platform import editorial as ed
from shabi_platform.editorial import check_rewrite, dominant_language, extract_protected, safe_edit

EN = ('The Q3 report shows 1,200 users (up 3.5%) per [1] and "do not touch" in `config.yaml` at '
      "https://example.com/a?b=1 on v1.2.3. See src/app/main.py. Contact Dana.")
EN_OK = ('Per [1], the Q3 report shows 1,200 users, up 3.5%. Keep "do not touch" in `config.yaml`, at '
         "https://example.com/a?b=1 on v1.2.3. See src/app/main.py. Contact Dana.")
HE = 'הדוח מראה 1,200 משתמשים (עלייה של 3.5%) לפי [1], ו"אין לגעת" ב-`config.yaml` בגרסה v2.0.1 בקובץ src/app/main.py.'
HE_OK = 'לפי [1] הדוח מראה 1,200 משתמשים, עלייה של 3.5%, ו"אין לגעת" ב-`config.yaml` בגרסה v2.0.1 בקובץ src/app/main.py.'


def codes(result):
    return {v.code for v in result.violations}


# ---------------------------------------------------------------- happy path
def test_faithful_english_rewrite_passes_and_is_returned():
    r = check_rewrite(EN, EN_OK)
    assert r.ok and not r.fallback_used and r.final_text == EN_OK and r.violations == []


def test_faithful_hebrew_rewrite_passes():
    r = check_rewrite(HE, HE_OK)
    assert r.ok and r.final_text == HE_OK and r.source_language == "he" and r.rewrite_language == "he"


def test_identical_text_passes():
    assert check_rewrite(EN, EN).ok and check_rewrite(HE, HE).ok


def test_result_is_deterministic():
    assert check_rewrite(EN, EN_OK).to_dict() == check_rewrite(EN, EN_OK).to_dict()


def test_reordering_and_tightening_without_fact_change_passes():
    assert check_rewrite("We have 3 servers and 2 backups. It is possible that Bob will restart them.",
                         "We have 3 servers and 2 backups. Bob may restart them.").ok


# ---------------------------------------------------------------- numbers
@pytest.mark.parametrize("bad", [
    "The Q3 report shows 1200 users (up 3.5%) per [1] and \"do not touch\" in `config.yaml` at https://example.com/a?b=1 on v1.2.3. See src/app/main.py. Contact Dana.",
    "The Q3 report shows 1,200 users (up 3.6%) per [1] and \"do not touch\" in `config.yaml` at https://example.com/a?b=1 on v1.2.3. See src/app/main.py. Contact Dana.",
])
def test_changed_number_formatting_or_value_is_rejected(bad):
    r = check_rewrite(EN, bad)
    assert not r.ok and r.fallback_used and r.final_text == EN
    assert "number_missing_or_altered" in codes(r) and "added_number" in codes(r)


def test_dropped_number_is_rejected():
    r = check_rewrite("We served 42 customers in 2025.", "We served many customers in 2025.")
    assert "number_missing_or_altered" in codes(r)


def test_percentage_and_date_and_time_preserved_as_literals():
    t = extract_protected("On 2026-11-27 at 10:30 it rose 12.5% to 1,000.")["number"]
    assert t == ["2026-11-27", "10:30", "12.5%", "1,000"]


def test_added_number_is_unverifiable_claim():
    r = check_rewrite("The team shipped the fix.", "The team shipped the fix, cutting errors by 40%.")
    assert "added_number" in codes(r) and r.final_text == "The team shipped the fix."


# ---------------------------------------------------------------- quotes, citations, identifiers
def test_altered_quote_rejected():
    r = check_rewrite('He said "we ship on Friday" to all.', 'He said "we release on Friday" to all.')
    assert "quote_missing_or_altered" in codes(r) and "added_quote" in codes(r)


def test_curly_quotes_are_protected():
    src = "She wrote “do not delete” on the label."
    assert extract_protected(src)["quote"] == ["“do not delete”"]
    assert not check_rewrite(src, "On the label she wrote “do not remove”.").ok


def test_citation_removed_or_added_rejected():
    assert "citation_missing_or_altered" in codes(check_rewrite("Results hold [2] and (Smith, 2020).", "Results hold (Smith, 2020)."))
    assert "added_citation" in codes(check_rewrite("Results hold.", "Results hold [7]."))


def test_author_year_and_doi_citations_extracted():
    t = extract_protected("As shown (Smith et al., 2021) and doi 10.1000/xyz123.")
    assert t["citation"] == ["(Smith et al., 2021)"] and t["doi"] == ["10.1000/xyz123"]


def test_code_span_must_be_preserved_exactly():
    r = check_rewrite("Run `make build-all` first.", "Run `make build` first.")
    assert "code_missing_or_altered" in codes(r)


def test_url_must_be_preserved_and_trailing_punctuation_ignored():
    assert check_rewrite("Docs: https://example.com/x.", "See the docs at https://example.com/x.").ok
    assert "url_missing_or_altered" in codes(check_rewrite("Docs: https://example.com/x.", "See the docs at https://example.com/y."))


def test_added_url_rejected():
    assert "added_url" in codes(check_rewrite("Read the docs.", "Read the docs at https://evil.example/x."))


def test_path_and_version_preserved():
    src = "Edit src/shabi_platform/core.py for v0.4.0-rc1."
    assert check_rewrite(src, "For v0.4.0-rc1, edit src/shabi_platform/core.py.").ok
    r = check_rewrite(src, "Edit src/shabi_platform/cores.py for v0.4.0-rc1.")
    assert "path_missing_or_altered" in codes(r)
    assert "version_missing_or_altered" in codes(check_rewrite(src, "Edit src/shabi_platform/core.py for v0.4.1."))


def test_identifiers_snake_camel_and_calls():
    t = extract_protected("Set max_retries and call getUser() then read MAX_SIZE.")
    assert "max_retries" in t["identifier"] and "MAX_SIZE" in t["identifier"] and t["call"] == ["getUser()"]
    assert "identifier_missing_or_altered" in codes(check_rewrite("Set max_retries to three.", "Set the retry limit to three."))


def test_email_preserved():
    assert "email_missing_or_altered" in codes(check_rewrite("Write to ops@example.com today.", "Write to the ops team today."))


# ---------------------------------------------------------------- added claims / proper nouns
def test_new_proper_noun_is_flagged():
    r = check_rewrite("The tool was reviewed last week.", "The tool was reviewed last week by Google engineers.")
    assert "added_proper_noun" in codes(r) and r.final_text == "The tool was reviewed last week."


def test_sentence_initial_capital_is_not_a_proper_noun():
    assert check_rewrite("the tool is ready. we will ship.", "The tool is ready. We will ship.").ok


def test_known_proper_noun_may_move():
    assert check_rewrite("Dana approved it.", "It was approved by Dana.").ok


# ---------------------------------------------------------------- language and direction
def test_hebrew_source_translated_to_english_is_rejected():
    r = check_rewrite(HE, "The report shows 1,200 users, up 3.5% [1], \"אין לגעת\" `config.yaml` v2.0.1 src/app/main.py.")
    assert {"language_changed", "script_ratio_shift"} <= codes(r)
    assert r.final_text == HE


def test_english_source_translated_to_hebrew_is_rejected():
    r = check_rewrite("Please restart the service before Friday.", "אנא הפעל מחדש את השירות לפני יום שישי.")
    assert "language_changed" in codes(r) and r.final_text == "Please restart the service before Friday."


def test_rtl_marks_must_be_kept():
    src = "‏השרת חזר לפעול ב-12:30.‏"
    assert check_rewrite(src, "‏השרת חזר לפעול ב-12:30.‏").ok
    assert "rtl_marker_lost" in codes(check_rewrite(src, "השרת חזר לפעול ב-12:30."))


def test_paragraph_language_switch_rejected():
    src = "הפסקה הראשונה בעברית.\n\nThe second paragraph is English."
    r = check_rewrite(src, "הפסקה הראשונה בעברית.\n\nהפסקה השנייה עכשיו בעברית.")
    assert "paragraph_language_changed" in codes(r)


def test_hebrew_with_embedded_english_terms_keeps_terms():
    src = "יש לעדכן את ה-API לפני 15 במרץ."
    assert check_rewrite(src, "לפני 15 במרץ יש לעדכן את ה-API.").ok
    assert not check_rewrite(src, "לפני 16 במרץ יש לעדכן את ה-API.").ok


def test_hebrew_number_and_quote_changes_rejected():
    assert "number_missing_or_altered" in codes(check_rewrite(HE, HE_OK.replace("1,200", "1200")))
    assert "quote_missing_or_altered" in codes(check_rewrite(HE, HE_OK.replace('"אין לגעת"', '"לא לגעת"')))


def test_hebrew_gershayim_quote_protected():
    src = "הוא כתב ״לא למחוק״ על התווית."
    assert extract_protected(src)["quote"] == ["״לא למחוק״"]
    assert not check_rewrite(src, "על התווית הוא כתב ״לא להסיר״.").ok


def test_dominant_language_detection():
    assert dominant_language("שלום עולם") == "he" and dominant_language("hello world") == "en"
    assert dominant_language("1234 !!") == "none"


# ---------------------------------------------------------------- safe fallback and robustness
@pytest.mark.parametrize("bad", ["", "   \n", None, 42, ["x"]])
def test_empty_or_non_text_rewrite_falls_back(bad):
    r = check_rewrite(EN, bad)
    assert not r.ok and r.fallback_used and r.final_text == EN and "empty_rewrite" in codes(r)


def test_non_string_source_is_a_type_error():
    with pytest.raises(TypeError):
        check_rewrite(None, "x")


def test_safe_edit_returns_original_on_violation_and_rewrite_when_ok():
    assert safe_edit(EN, EN_OK) == EN_OK
    assert safe_edit(EN, EN_OK.replace("1,200", "1,300")) == EN


def test_fallback_never_returns_a_modified_original():
    r = check_rewrite(HE, "משהו אחר לגמרי 99")
    assert r.final_text is HE or r.final_text == HE


def test_dropped_hedge_is_a_violation_and_falls_back_to_the_original():
    src = "It may rain tomorrow, per the forecast."
    r = check_rewrite(src, "The forecast says rain tomorrow.")
    assert not r.ok and r.fallback_used and r.final_text == src
    assert [v.code for v in r.violations] == ["hedge_dropped"]


@pytest.mark.parametrize("src,rewrite", [
    ("The fix may land next week.", "The fix lands next week."),
    ("The fix might ship in the next release.", "The fix ships in the next release."),
    ("Roughly half of the sites are affected.", "Half of the sites are affected."),
    ("התיקון אולי ייצא בשבוע הבא.", "התיקון ייצא בשבוע הבא."),
    ("הבעיה ייתכן שנגרמה מהעדכון.", "הבעיה נגרמה מהעדכון."),
])
def test_hedge_drop_is_detected_in_english_and_hebrew(src, rewrite):
    r = check_rewrite(src, rewrite)
    assert not r.ok and r.final_text == src
    assert any(v.code in ("hedge_dropped", "hedge_flipped_to_certain") for v in r.violations)


def test_hedge_preserved_or_reworded_with_a_hedge_is_not_flagged():
    assert check_rewrite("The fix may land next week.", "The fix could land next week.").ok
    assert check_rewrite("The fix may land next week.", "Next week the fix may land.").ok


def test_result_dict_states_validator_only_and_no_bypass_claim():
    d = check_rewrite(EN, EN_OK).to_dict()
    assert "validator only" in d["note"] and "bypass" in d["note"]
    assert d["ok"] is True and isinstance(d["violations"], list)


def test_module_has_no_rewriting_api():
    public = {n for n in dir(ed) if not n.startswith("_")}
    assert not {n for n in public if n.startswith(("rewrite", "humanize", "paraphrase", "bypass"))}
    assert "check_rewrite" in public and "safe_edit" in public


def test_cli_editorial_check_exit_codes(tmp_path):
    import argparse

    from shabi_platform import factory_cli

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    factory_cli.register(sub)
    src, good, bad = tmp_path / "s.txt", tmp_path / "g.txt", tmp_path / "b.txt"
    src.write_text("Ship 3 items by Friday.", encoding="utf-8")
    good.write_text("By Friday, ship 3 items.", encoding="utf-8")
    bad.write_text("Ship 4 items by Friday.", encoding="utf-8")
    a = parser.parse_args(["editorial", "check", "--source", str(src), "--rewrite", str(good)])
    assert a.func(a) == 0
    a = parser.parse_args(["editorial", "check", "--source", str(src), "--rewrite", str(bad)])
    assert a.func(a) == 1


# ---------------------------------------------------------------- round 7: changed names and hedge flips (P1-G-16)
def test_hedge_flip_may_to_will_is_a_violation_en():
    r = check_rewrite("The migration may fail if the disk is full.", "The migration will fail if the disk is full.")
    assert not r.ok and "hedge_flipped_to_certain" in codes(r) and r.final_text == "The migration may fail if the disk is full."


def test_hedge_flip_might_to_must_and_always_en():
    assert "hedge_flipped_to_certain" in codes(check_rewrite("It might help users.", "It must help users."))
    assert "hedge_flipped_to_certain" in codes(check_rewrite("It could be slow.", "It is always slow."))


def test_certainty_reduction_will_to_may_is_a_violation_en():
    r = check_rewrite("The deploy will finish by noon.", "The deploy may finish by noon.")
    assert "assertion_flipped_to_hedged" in codes(r)


def test_hedge_flip_hebrew_both_directions():
    r = check_rewrite("ייתכן שהשירות ייפול בלילה.", "השירות בהחלט ייפול בלילה.")
    assert "hedge_flipped_to_certain" in codes(r) and not r.ok
    r2 = check_rewrite("השירות בהחלט ייפול בלילה.", "אולי השירות ייפול בלילה.")
    assert "assertion_flipped_to_hedged" in codes(r2)


def test_unchanged_certainty_and_same_hedge_passes():
    assert check_rewrite("It may rain on Friday.", "On Friday it may rain.").ok
    assert check_rewrite("ייתכן שירד גשם ביום שישי.", "ביום שישי ייתכן שירד גשם.").ok


def test_changed_sentence_initial_name_is_detected_en():
    r = check_rewrite("Dana approved the budget.", "Dina approved the budget.")
    codes_ = codes(r)
    assert not r.ok and {"proper_name_missing_or_altered", "added_proper_noun"} <= codes_


def test_dropped_name_is_detected_en():
    r = check_rewrite("The budget was approved by Dana Cohen on Monday.", "The budget was approved by management on Monday.")
    assert "proper_name_missing_or_altered" in codes(r)


def test_renamed_midsentence_name_is_detected_en():
    r = check_rewrite("We asked Jordan to review it.", "We asked Taylor to review it.")
    assert not r.ok and "added_proper_noun" in codes(r)


def test_legit_rewording_with_function_word_starters_still_passes():
    assert check_rewrite("Dana approved it. The team agreed.", "However, Dana approved it. Overall, the team agreed.").ok


def test_changed_hebrew_name_after_title_is_detected():
    src = "מר דוד כהן אישר את התוכנית."
    r = check_rewrite(src, "מר דן כהן אישר את התוכנית.")
    assert not r.ok and {"hebrew_name_missing_or_altered", "added_hebrew_name"} <= codes(r)


def test_hebrew_name_preserved_with_prefix_passes():
    assert check_rewrite("התוכנית נשלחה אל מר דוד.", "התוכנית נשלחה למר דוד.").ok
    assert check_rewrite("מר דוד אישר את התוכנית.", "התוכנית אושרה על ידי מר דוד.").ok


def test_editorial_config_is_data_and_validated(monkeypatch):
    cfg = ed.load_editorial_config()
    assert "may" in cfg["hedges"]["weak"]["en"] and "בהחלט" in cfg["hedges"]["strong"]["he"]


# ---- P1-G-17: optional styles (concise / formal); fidelity always applies; the original is the safe fallback
from shabi_platform.editorial import STYLES, check_rewrite as _chk, safe_edit as _safe

_SRC = "We can't ship v1.2.3 on 2024-05-01; the budget is 1,200 USD and \"quality first\" stays."


def test_styles_are_optional_and_default_behaviour_unchanged():
    assert STYLES == ("concise", "formal")
    r = "We cannot ship v1.2.3 on 2024-05-01; the budget is 1,200 USD and \"quality first\" stays."
    assert _chk(_SRC, r).ok and _chk(_SRC, r, style=None).ok


def test_concise_style_accepts_shorter_and_rejects_longer_rewrites():
    short = "Cannot ship v1.2.3 on 2024-05-01; budget is 1,200 USD; \"quality first\" stays."
    assert _chk(_SRC, short, style="concise").ok
    long_ = _SRC + " Furthermore, we really want to emphasise this point once again for clarity."
    res = _chk(_SRC, long_, style="concise")
    assert not res.ok and res.final_text == _SRC and any(v.code == "style_not_concise" for v in res.violations)


def test_formal_style_rejects_new_contractions_but_keeps_source_ones():
    res = _chk("The release is delayed.", "The release isn't ready.", style="formal")
    assert not res.ok and res.final_text == "The release is delayed." and any(v.code == "style_not_formal" for v in res.violations)
    assert _chk(_SRC, _SRC, style="formal").ok  # the source's own contraction is not "introduced"
    assert _chk("The release is delayed.", "The release is postponed.", style="formal").ok


def test_style_never_weakens_fidelity_checks():
    altered = "Cannot ship v1.2.4 on 2024-05-01; budget is 1,200 USD; \"quality first\" stays."
    res = _chk(_SRC, altered, style="concise")
    assert not res.ok and res.final_text == _SRC
    assert _safe(_SRC, altered, style="concise") == _SRC


def test_hebrew_source_with_style_keeps_direction_and_numbers():
    src = "התקציב הוא 1,200 ש\"ח והמועד 2024-05-01."
    assert _chk(src, "התקציב 1,200 ש\"ח, מועד 2024-05-01.", style="concise").ok
    res = _chk(src, "The budget is 1,200 and the date 2024-05-01.", style="concise")
    assert not res.ok and res.final_text == src


def test_unknown_style_fails_loudly():
    with pytest.raises(ValueError, match="unknown style"):
        _chk(_SRC, _SRC, style="poetic")
