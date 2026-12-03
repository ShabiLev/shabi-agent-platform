"""P1-L-11: the CI browser matrix gate applies per browser and allows skips only for the documented list."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent / "browser"))
import check_evidence as CE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


SHA = "a" * 40


def _doc(browser, passed=30, failed=0, skipped=(), sha=SHA, seal=True):
    tests = {f"t{i}[{browser}]": {"outcome": "passed", "browser": browser} for i in range(passed)}
    tests.update({k: {"outcome": "skipped", "browser": browser} for k in skipped})
    tests.update({f"f{i}[{browser}]": {"outcome": "failed", "browser": browser} for i in range(failed)})
    doc = {"browser": {"name": browser, "version": "1"}, "head_sha": sha, "summary": {"passed": passed, "failed": failed, "skipped": len(skipped)}, "tests": tests}
    return CE.seal(doc) if seal else doc


def _write(d: Path, browser, doc):
    name = "mission-control-browser.json" if browser == "chromium" else f"mission-control-browser-{browser}.json"
    (d / name).write_text(json.dumps(doc), encoding="utf-8")


def _allow(tmp_path, data):
    f = tmp_path / "allow.yaml"
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    return f


def test_clean_run_passes_per_browser(tmp_path):
    for b in ("chromium", "firefox", "webkit"):
        _write(tmp_path, b, _doc(b))
        assert CE.check(b, 25, tmp_path, _allow(tmp_path, {b: {}}), expected_sha=SHA) == []


def test_missing_evidence_and_wrong_browser_fail(tmp_path):
    allow = _allow(tmp_path, {"firefox": {}})
    assert "evidence file missing" in CE.check("firefox", 25, tmp_path, allow, expected_sha=SHA)[0]
    _write(tmp_path, "firefox", _doc("webkit"))
    assert any("expected 'firefox'" in p for p in CE.check("firefox", 25, tmp_path, allow, expected_sha=SHA))


def test_failures_few_passes_and_undocumented_skips_fail(tmp_path):
    allow = _allow(tmp_path, {"webkit": {"documented[webkit]": "engine limitation"}})
    _write(tmp_path, "webkit", _doc("webkit", failed=1))
    assert any("failed" in p for p in CE.check("webkit", 25, tmp_path, allow, expected_sha=SHA))
    _write(tmp_path, "webkit", _doc("webkit", passed=3))
    assert any("only 3 passed" in p for p in CE.check("webkit", 25, tmp_path, allow, expected_sha=SHA))
    _write(tmp_path, "webkit", _doc("webkit", skipped=["surprise[webkit]"]))
    assert any("unexpected skips" in p for p in CE.check("webkit", 25, tmp_path, allow, expected_sha=SHA))
    _write(tmp_path, "webkit", _doc("webkit", skipped=["documented[webkit]"]))
    assert CE.check("webkit", 25, tmp_path, allow, expected_sha=SHA) == []


def _run(tmp_path, doc, browser="chromium", **kw):
    _write(tmp_path, browser, doc)
    kw.setdefault("expected_sha", SHA)
    return CE.check(browser, 25, tmp_path, _allow(tmp_path, {browser: {}}), **kw)


def test_stale_evidence_from_another_commit_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(CE, "git_head", lambda root=CE.ROOT: "c" * 40)
    probs = _run(tmp_path, _doc("chromium", sha="b" * 40), expected_sha=SHA)
    assert any("stale evidence" in p for p in probs)
    assert _run(tmp_path, _doc("chromium", sha=SHA), expected_sha=SHA) == []
    assert _run(tmp_path, _doc("chromium", sha="c" * 40), expected_sha=None) == []  # git HEAD fallback


def test_missing_head_sha_or_checksum_is_rejected(tmp_path):
    d = _doc("chromium")
    d.pop("head_sha")
    CE.seal(d)
    assert any("no head_sha" in p for p in _run(tmp_path, d))
    d = _doc("chromium")
    d.pop("content_sha256")
    assert any("no content_sha256" in p for p in _run(tmp_path, d))


def test_forged_evidence_edited_after_the_run_is_rejected(tmp_path):
    d = _doc("chromium", passed=10)  # honest run: 10 passed, gate wants 25
    d["summary"]["passed"] = 30  # forge the summary only
    assert any("content_sha256 does not match" in p for p in _run(tmp_path, d))
    d = _doc("chromium", failed=2)
    for k in [k for k, v in d["tests"].items() if v["outcome"] == "failed"]:
        d["tests"][k]["outcome"] = "passed"
    d["summary"].update(passed=32, failed=0)  # forge consistently but without resealing
    assert any("content_sha256 does not match" in p for p in _run(tmp_path, d))
    d = CE.seal(d)  # reseal after forging: the SHA binding still holds, and a forged-consistent doc is what junit catches
    assert _run(tmp_path, d) == []


def test_summary_must_match_per_test_outcomes(tmp_path):
    d = _doc("chromium")
    d["summary"]["passed"] = 40
    CE.seal(d)
    assert any("does not match the per-test outcomes" in p for p in _run(tmp_path, d))


def _junit(path, passed, failed=0, skipped=0):
    cases = "".join(f'<testcase name="p{i}"/>' for i in range(passed)) + "".join(f'<testcase name="f{i}"><failure/></testcase>' for i in range(failed))         + "".join(f'<testcase name="s{i}"><skipped/></testcase>' for i in range(skipped))
    path.write_text(f'<testsuites><testsuite name="x">{cases}</testsuite></testsuites>', encoding="utf-8")
    return path


def test_summary_must_match_junit_counts(tmp_path):
    d = _doc("chromium", passed=30)
    assert _run(tmp_path, d, junit=_junit(tmp_path / "j.xml", 30)) == []
    assert any("junit counts" in p for p in _run(tmp_path, d, junit=_junit(tmp_path / "j.xml", 30, failed=1)))
    assert any("junit counts" in p for p in _run(tmp_path, d, junit=_junit(tmp_path / "j.xml", 12)))
    assert any("junit file unreadable" in p for p in _run(tmp_path, d, junit=tmp_path / "missing.xml"))


def test_malformed_evidence_fails_cleanly(tmp_path):
    (tmp_path / "mission-control-browser.json").write_text("{not json", encoding="utf-8")
    assert any("unreadable or malformed" in p for p in CE.check("chromium", 25, tmp_path, _allow(tmp_path, {"chromium": {}}), expected_sha=SHA))


def test_workflow_passes_junit_to_the_gate():
    wf = (ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")
    assert "--junitxml=browser-junit-${{ matrix.browser }}.xml" in wf and "--junit browser-junit-${{ matrix.browser }}.xml" in wf


def test_workflow_has_a_three_browser_matrix_with_per_browser_gate():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8"))
    job = wf["jobs"]["browser"]
    assert job["strategy"]["matrix"]["browser"] == ["chromium", "firefox", "webkit"] and job["runs-on"] == "ubuntu-latest"
    steps = json.dumps(job["steps"])
    assert "playwright install --with-deps ${{ matrix.browser }}" in steps and "check_evidence.py ${{ matrix.browser }}" in steps


def test_shipped_allow_list_is_explicit_and_empty():
    allow = yaml.safe_load((ROOT / "tests" / "browser" / "allowed_skips.yaml").read_text(encoding="utf-8"))
    assert set(allow) == {"chromium", "firefox", "webkit"} and all(not v for v in allow.values())
