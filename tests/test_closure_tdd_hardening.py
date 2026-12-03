"""v0.4.0 closure: tdd_evidence assertion-weakening detection, strict expiry, scoped/attested exceptions, characterization path."""
import datetime as dt

import pytest

from shabi_platform import tdd_evidence as te


@pytest.fixture(autouse=True)
def _keys(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))


GOOD = "def test_a():\n    x = f()\n    assert x == 2\n"


@pytest.mark.parametrize("weak", [
    "def test_a():\n    x = f()\n    assert (x == 2, 'msg')\n",                       # tuple assert is always true
    "def test_a():\n    x = f()\n    assert x == 2 or True\n",                       # or-True
    "def test_a():\n    x = f()\n    assert 1 == 1\n",                               # constant-true
    "def test_a():\n    x = f()\n    assert not False\n",
    "def test_a():\n    return\n    x = f()\n    assert x == 2\n",                   # early return makes the assert dead
    "import pytest\n\x40pytest.mark.skip\ndef test_a():\n    assert f() == 2\n",
    "import pytest\n\x40pytest.mark.xfail\ndef test_a():\n    assert f() == 2\n",
    "import pytest\n\x40pytest.mark.skipif(True, reason='x')\ndef test_a():\n    assert f() == 2\n",
    "import pytest\npytestmark = pytest.mark.skip\ndef test_a():\n    assert f() == 2\n",
])
def test_weakening_is_detected(weak):
    res = te.detect_assertion_weakening(GOOD, weak)
    assert any(v["code"] == "WEAKENED_ASSERTIONS" for v in res), weak


@pytest.mark.parametrize("fine", [
    "def test_a():\n    x = f()\n    assert x == 2\n    assert x\n",
    "import pytest\n\x40pytest.mark.skipif(False, reason='x')\ndef test_a():\n    assert f() == 2\n",
    "def test_a():\n    if x:\n        return\n    assert f() == 2\n",                # conditional return is not dead code
])
def test_legitimate_after_source_is_not_flagged(fine):
    assert te.detect_assertion_weakening(GOOD, fine) == []


def test_pathological_source_fails_closed(monkeypatch):
    deep = "def test_a():\n    assert " + "(" * 400 + "1" + ")" * 400 + "\n"
    res = te.detect_assertion_weakening(GOOD, deep)
    assert res and res[0]["code"] == "UNPARSEABLE_TEST_SOURCE"

    def boom(_src):
        raise RecursionError("deep")
    monkeypatch.setattr(te, "_test_functions", boom)
    assert te.detect_assertion_weakening(GOOD, GOOD)[0]["code"] == "UNPARSEABLE_TEST_SOURCE"
    monkeypatch.setattr(te, "_test_functions", lambda s: (_ for _ in ()).throw(MemoryError()))
    assert te.detect_assertion_weakening(GOOD, GOOD)[0]["code"] == "UNPARSEABLE_TEST_SOURCE"


@pytest.mark.parametrize("value", ["2999-01-01junk", "2999-01-01 ", "2999-01-01T00:00", " 2999-01-01", "2999-1-1", "٢٩٩٩-٠١-٠١"])
def test_expiry_has_no_trailing_junk(value):
    assert te._expiry_problem(value, dt.date(2026, 1, 1)) is not None


def test_expiry_plain_iso_ok():
    assert te._expiry_problem("2999-01-01", dt.date(2026, 1, 1)) is None


def _exc(**kw):
    e = dict(category="documentation-only", reason="README wording change only", approver="bob", author="alice",
             expires="2999-12-31", scope=["docs/*"])
    e.update(kw)
    return te.sign_exception(e)


def test_unattested_approver_is_not_verified():
    e = _exc()
    e.pop("attestation")
    res = te.validate_cycle([], exceptions=[e])
    assert res["status"] == te.INVALID and any("not verified" in v["message"] for v in res["violations"])


def test_attestation_covers_every_field():
    for field, value in (("scope", ["*.md"]), ("reason", "something else entirely"), ("approver", "mallory")):
        res = te.validate_cycle([], exceptions=[{**_exc(), field: value}])
        assert res["status"] == te.INVALID, field


def test_scope_is_required_and_not_a_bare_wildcard():
    for bad in (None, [], ["*"], ["**"], [""]):
        assert te.validate_cycle([], exceptions=[_exc(scope=bad)])["status"] == te.INVALID, bad


def test_scope_must_cover_changed_paths():
    ok = te.validate_cycle([], exceptions=[_exc()], changed_paths=["docs/a.md"])
    assert ok["status"] == te.EXCEPTION_APPROVED
    bad = te.validate_cycle([], exceptions=[_exc()], changed_paths=["docs/a.md", "src/x.py"])
    assert bad["status"] == te.INVALID and any("does not cover" in v["message"] for v in bad["violations"])


def _rec(phase, outcome, exit_status, test_id="legacy::pin", executed="b" * 40):
    return {"test_id": test_id, "base_sha": "a" * 40, "target_sha": "b" * 40, "executed_sha": executed, "command": ["pytest"],
            "exit_status": exit_status, "outcome": outcome, "phase": phase, "tests_before": 1, "tests_after": 1,
            "assertions_before": 1, "assertions_after": 1}


def test_characterization_exception_needs_tests_and_passing_green():
    exc = _exc(category="legacy-characterization", reason="legacy module has no seam for a failing test", scope=["legacy/*"],
               characterization_tests=["legacy::pin"])
    res = te.validate_cycle([_rec("GREEN", "passed", 0)], exceptions=[exc])
    assert res["status"] == te.EXCEPTION_APPROVED and "MISSING_RED" in res["waived"]
    # no GREEN pinning the named characterization test: the exception does not apply
    assert te.validate_cycle([_rec("GREEN", "passed", 0, test_id="other")], exceptions=[exc])["status"] == te.INVALID
    # the category without characterization_tests is refused
    no_tests = _exc(category="legacy-characterization", reason="legacy module has no seam for a failing test", scope=["legacy/*"])
    assert te.validate_cycle([_rec("GREEN", "passed", 0)], exceptions=[no_tests])["status"] == te.INVALID
