"""Round 9 (HIGH): suppression parsing is linear and bounded; findings are capped per file/rule; the validator is cached;
suppression policy (expiry horizon, owner shape)."""
import time
from datetime import date, timedelta

from shabi_platform import security_scan as ss

SECRET = 'api_key = "' + "A1b2C3d4E5f6G7h8I9j0" + '"'  # concatenated fixture, not a real credential


def _soon(days=90):
    return (date.today() + timedelta(days=days)).isoformat()


def _supp(owner="platform-team", days=90, reason="synthetic fixture only"):
    return f"# shabi-security: ignore SEC-HARDCODED-SECRET reason={reason} owner={owner} expires={_soon(days)}\n"


def _count(tmp_path, text):
    (tmp_path / "a.py").write_text(text, encoding="utf-8")
    return ss.scan_path(tmp_path)["findingCount"]


def test_reviewers_100kb_and_200kb_suppression_lines_finish_fast():
    for size in (100_000, 200_000):
        line = "# shabi-security: ignore SEC-HARDCODED-SECRET reason=" + "a " * (size // 2) + "\n"
        t = time.perf_counter()
        assert ss._suppressed([line, "x"], 1, "SEC-HARDCODED-SECRET") is False
        assert time.perf_counter() - t < 1.0
    # hostile: many repeated prefixes within the cap
    line = ("shabi-security: ignore X reason=" * 60)[:1999]
    t = time.perf_counter()
    ss._suppressed([line], 0, "X")
    assert time.perf_counter() - t < 1.0


def test_hundred_kb_line_through_scan_path_is_fast(tmp_path):
    line = "# shabi-security: ignore SEC-HARDCODED-SECRET reason=" + "a " * 50_000 + "\n"
    (tmp_path / "a.py").write_text(line + SECRET + "\n", encoding="utf-8")
    t = time.perf_counter()
    res = ss.scan_path(tmp_path)
    assert time.perf_counter() - t < 1.0
    assert res["findingCount"] == 1


def test_over_long_line_is_never_a_valid_suppression(tmp_path):
    pad = "x" * 2500
    text = f"# {pad} shabi-security: ignore SEC-HARDCODED-SECRET reason=synthetic fixture only owner=platform-team expires={_soon()}\n"
    assert _count(tmp_path, text + SECRET + "\n") == 1


def test_valid_suppression_still_works(tmp_path):
    assert _count(tmp_path, _supp() + SECRET + "\n") == 0


def test_expiry_horizon_is_400_days(tmp_path):
    assert _count(tmp_path, _supp(days=399) + SECRET + "\n") == 0
    assert _count(tmp_path, _supp(days=401) + SECRET + "\n") == 1
    assert _count(tmp_path, _supp(days=-1) + SECRET + "\n") == 1


def test_owner_policy(tmp_path):
    for bad in ("-", "none", "None", "x", "n/a", "a", "o" * 41, "bad!owner"):
        assert _count(tmp_path, _supp(owner=bad) + SECRET + "\n") == 1, bad
    for good in ("qa", "platform-team", "a.b_c-9"):
        assert _count(tmp_path, _supp(owner=good) + SECRET + "\n") == 0, good


def test_one_mb_file_with_many_findings_is_capped_and_fast(tmp_path):
    line = SECRET + "\n"
    (tmp_path / "big.py").write_bytes((line * (900_000 // len(line))).encode("utf-8"))
    t = time.perf_counter()
    res = ss.scan_path(tmp_path)
    assert time.perf_counter() - t < 10.0
    cap = ss.scan_limits()["max_findings_per_file_rule"]
    assert cap == 200
    per_rule = {}
    for f in res["findings"]:
        per_rule[f["ruleId"]] = per_rule.get(f["ruleId"], 0) + 1
    assert max(per_rule.values()) <= cap
    assert res["status"] == "FAILED" and res["truncatedFindings"]
    assert res["truncatedFindings"][0]["cap"] == cap


def test_cap_is_configurable_per_call(tmp_path):
    (tmp_path / "a.py").write_text((SECRET + "\n") * 10, encoding="utf-8")
    res = ss.scan_path(tmp_path, max_findings_per_file_rule=3)
    assert res["findingCount"] == 3 and res["truncatedFindings"]


def test_finding_validator_is_cached():
    assert ss._finding_validator() is ss._finding_validator()
