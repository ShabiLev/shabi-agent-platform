"""Browser Intelligence unit tests that need no browser: scenario schema, redaction, image diff, baseline governance, A/B stub."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from shabi_platform.browser import ScenarioError, load_scenario
from shabi_platform.browser import ab, visual
from shabi_platform.browser.redact import redact_text, redact_url
from shabi_platform.browser.runner import _confine, report_markdown, update_baselines
from shabi_platform.artifacts.types import lib_version

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "browser"
needs_pil = pytest.mark.skipif(lib_version("PIL") is None, reason="Pillow not installed (pip install -e '.[browser]')")

BASE = {"id": "t-one", "version": 1, "description": "a scenario", "target": {"dir": "site"}, "steps": [{"action": "goto", "path": "/index.html"}]}


def write(tmp_path, data, name="s.yaml"):
    p = tmp_path / name
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


# ------------------------------------------------------------------ scenario schema
def test_committed_scenarios_load():
    for name in ("smoke.yaml", "form.yaml", "visual.yaml"):
        sc = load_scenario(FIXTURES / name)
        assert sc["timeout_ms"] and sc["viewports"] and len(sc["_sha256"]) == 64


def test_defaults_applied(tmp_path):
    sc = load_scenario(write(tmp_path, BASE))
    assert sc["browsers"] == ["chromium"] and sc["checks"]["console_errors"] and sc["checks"]["external_requests"] and not sc["checks"]["accessibility"]
    assert sc["color_scheme"] == "light" and sc["timeout_ms"] == 15000


@pytest.mark.parametrize("mut", [
    {"id": "Bad_Id"}, {"version": 0}, {"description": "x"}, {"steps": []}, {"steps": [{"action": "eval", "value": "alert(1)"}]}, {"steps": [{"action": "goto"}]},
    {"steps": [{"action": "fill", "selector": "#a"}]}, {"steps": [{"action": "click", "selector": "x" * 400}]}, {"steps": [{"action": "goto", "path": "https://evil.example/x"}]},
    {"target": {}}, {"target": {"dir": "a", "file": "b"}}, {"target": {"url": "ftp://x"}}, {"browsers": ["ie"]}, {"browsers": []}, {"timeout_ms": 10}, {"timeout_ms": 10**7},
    {"viewports": [{"name": "x", "width": 10, "height": 10}]}, {"viewports": [{"name": "Bad Name", "width": 300, "height": 300}]}, {"unknown": 1},
    {"checks": {"visual_regression": {"threshold": 5}}}, {"checks": {"bogus": True}}, {"allowed_hosts": ["evil.example.com"]}, {"allowed_hosts": ["bad host"]},
    {"target": {"url": "https://example.com/"}}, {"steps": [{"action": "screenshot", "name": "Bad Name"}]}, {"steps": [{"action": "expect_count", "selector": "x", "count": -1}]},
])
def test_invalid_scenarios_rejected(tmp_path, mut):
    with pytest.raises(ScenarioError):
        load_scenario(write(tmp_path, {**BASE, **mut}))


def test_scenario_error_is_a_value_error_so_cli_reports_it():
    assert issubclass(ScenarioError, ValueError)


def test_not_yaml_and_not_mapping_and_missing(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("a: [unclosed", encoding="utf-8")
    with pytest.raises(ScenarioError):
        load_scenario(p)
    p.write_text("- just\n- a list\n", encoding="utf-8")
    with pytest.raises(ScenarioError):
        load_scenario(p)
    with pytest.raises(ScenarioError):
        load_scenario(tmp_path / "missing.yaml")


def test_oversized_scenario_rejected(tmp_path):
    p = tmp_path / "big.yaml"
    p.write_text("x: " + "a" * 300_000, encoding="utf-8")
    with pytest.raises(ScenarioError, match="too large"):
        load_scenario(p)


def test_loopback_target_url_allowed(tmp_path):
    sc = load_scenario(write(tmp_path, {**BASE, "target": {"url": "http://127.0.0.1:9/"}, "allowed_hosts": ["127.0.0.1:9"]}))
    assert sc["target"]["url"].startswith("http://127.0.0.1")


def test_target_dir_cannot_escape_scenario_directory(tmp_path):
    sc = load_scenario(write(tmp_path, {**BASE, "target": {"dir": "../.."}}))
    with pytest.raises(ScenarioError, match="escapes"):
        _confine(sc, sc["target"]["dir"])
    assert _confine(sc, "site") == (tmp_path / "site").resolve()


def test_no_cdp_or_eval_apis_used_by_runner():
    src = (Path(__file__).resolve().parents[1] / "src" / "shabi_platform" / "browser" / "runner.py").read_text(encoding="utf-8").lower()
    for forbidden in ("new_cdp_session", "connect_over_cdp", "remote-debugging", "page.evaluate(", "launch_persistent_context", "storage_state"):
        assert forbidden not in src


# ------------------------------------------------------------------ redaction
@pytest.mark.parametrize("raw,secret", [
    ("Authorization: Bearer abcdefghijklmnop1234", "abcdefghijklmnop1234"), ("token=abcd1234efgh5678", "abcd1234efgh5678"), ("password: hunter2hunter2", "hunter2hunter2"),
    ("api_key=\"sk-abc123456789\"", "sk-abc123456789"), ("cookie: sid=abcdef123456", "abcdef123456"), ("jwt ey" + "JhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456", "eyJhbGci"),
    ("hash 0123456789abcdef0123456789abcdef01", "0123456789abcdef0123456789abcdef01"), ("blob " + "A" * 50, "A" * 50), ("session_id=xyz789xyz789", "xyz789xyz789"),
])
def test_redact_text_removes_secrets(raw, secret):
    out = redact_text(raw)
    assert secret not in out and "REDACTED" in out


def test_redact_text_keeps_ordinary_text_and_bounds_length():
    assert redact_text("Uncaught TypeError: x is undefined") == "Uncaught TypeError: x is undefined"
    assert len(redact_text("a b " * 500)) == 400


@pytest.mark.parametrize("url,expect_absent", [
    ("https://user:pass\x40example.com/a/b?token=abc&x=1#frag", ["pass", "abc", "frag", "user"]), ("http://127.0.0.1:8080/x?session=SECRET", ["SECRET"]),
    ("data:image/png;base64,AAAA", ["AAAA"]), ("blob:http://x/uuid", ["uuid"]),
])
def test_redact_url(url, expect_absent):
    out = redact_url(url)
    assert all(a not in out for a in expect_absent)


def test_redact_url_keeps_host_and_path():
    assert redact_url("http://127.0.0.1:8080/a/b?x=1") == "http://127.0.0.1:8080/a/b?[redacted]"
    assert redact_url("http://[bad") == "[unparseable-url]" or "bad" in redact_url("http://[bad")


# ------------------------------------------------------------------ image diff + baselines
def _png(path, color=(10, 20, 30), size=(20, 10), px=None):
    from PIL import Image
    im = Image.new("RGB", size, color)
    for xy, c in (px or {}).items():
        im.putpixel(xy, c)
    im.save(path)
    return path


@needs_pil
def test_compare_identical_passes(tmp_path):
    a, b = _png(tmp_path / "a.png"), _png(tmp_path / "b.png")
    assert visual.compare(a, b)["status"] == "PASS"


@needs_pil
def test_compare_detects_difference_and_writes_diff(tmp_path):
    a = _png(tmp_path / "a.png", px={(1, 1): (255, 0, 0), (2, 2): (255, 0, 0)})
    b = _png(tmp_path / "b.png")
    r = visual.compare(a, b, threshold=0.0, diff_out=tmp_path / "d.png")
    assert r["status"] == "FAIL" and r["diff_pixels"] == 2 and (tmp_path / "d.png").is_file()


@needs_pil
def test_compare_tolerance_and_threshold(tmp_path):
    a = _png(tmp_path / "a.png", color=(10, 20, 30))
    b = _png(tmp_path / "b.png", color=(13, 20, 30))
    assert visual.compare(a, b, tolerance=4)["status"] == "PASS"
    assert visual.compare(a, b, tolerance=2, threshold=0.5)["status"] == "FAIL"
    one = _png(tmp_path / "c.png", px={(0, 0): (255, 255, 255)})
    assert visual.compare(one, a, tolerance=0, threshold=0.01)["status"] == "PASS"  # 1/200 pixels < 1%


@needs_pil
def test_compare_size_mismatch_fails(tmp_path):
    r = visual.compare(_png(tmp_path / "a.png", size=(10, 10)), _png(tmp_path / "b.png", size=(11, 10)))
    assert r["status"] == "FAIL" and "size mismatch" in r["reason"]


@needs_pil
def test_non_blank_detection(tmp_path):
    assert not visual.non_blank(_png(tmp_path / "w.png", (255, 255, 255)))["non_blank"]
    assert visual.non_blank(_png(tmp_path / "x.png", px={(0, 0): (0, 0, 0)}))["non_blank"]


@needs_pil
def test_baseline_requires_manifest_then_passes_then_detects_tamper(tmp_path):
    d = tmp_path / "bl"
    d.mkdir()
    shot = _png(tmp_path / "shot.png")
    (d / "k.png").write_bytes(shot.read_bytes())
    p, why = visual.check_baseline(d, "k")
    assert p is None and why.startswith("BASELINE_NOT_REVIEWED")
    visual.write_baselines(d, {"k": shot}, reason="initial reviewed baseline", reviewer="qa", scenario_sha="0" * 64, versions={})
    p, why = visual.check_baseline(d, "k")
    assert p is not None and why is None
    (d / "k.png").write_bytes(_png(tmp_path / "other.png", (1, 2, 3)).read_bytes())
    p, why = visual.check_baseline(d, "k")
    assert p is None and why.startswith("BASELINE_TAMPERED")
    assert visual.check_baseline(d, "missing")[1].startswith("BASELINE_MISSING")


@needs_pil
@pytest.mark.parametrize("reason,reviewer", [("", "qa"), ("short", "qa"), ("   ", "qa"), ("a sufficiently long reason", ""), ("a sufficiently long reason", "  "), (None, "qa")])
def test_write_baselines_needs_reason_and_reviewer(tmp_path, reason, reviewer):
    shot = _png(tmp_path / "s.png")
    with pytest.raises(visual.BaselineError):
        visual.write_baselines(tmp_path / "bl", {"k": shot}, reason=reason, reviewer=reviewer, scenario_sha="0" * 64, versions={})
    assert not (tmp_path / "bl").exists()


@needs_pil
def test_baseline_history_is_appended_not_replaced(tmp_path):
    d = tmp_path / "bl"
    shot = _png(tmp_path / "s.png")
    visual.write_baselines(d, {"k": shot}, reason="first accepted baseline", reviewer="qa", scenario_sha="0" * 64, versions={})
    man = visual.write_baselines(d, {"k": _png(tmp_path / "s2.png", (9, 9, 9))}, reason="second accepted change", reviewer="qa2", scenario_sha="1" * 64, versions={})
    assert [h["reason"] for h in man["history"]] == ["first accepted baseline", "second accepted change"] and man["history"][1]["reviewer"] == "qa2"


def test_update_baselines_rejects_missing_reason_before_running_anything(tmp_path):
    sc = load_scenario(FIXTURES / "visual.yaml")
    with pytest.raises(visual.BaselineError):
        update_baselines(sc, baseline_root=tmp_path, evidence_dir=tmp_path / "ev", reason="no", reviewer="qa")
    with pytest.raises(visual.BaselineError):
        update_baselines(sc, baseline_root=tmp_path, evidence_dir=tmp_path / "ev", reason="a long enough reason", reviewer="")
    assert not (tmp_path / "ev").exists()


def test_committed_baseline_manifest_is_consistent():
    d = FIXTURES / "baselines" / "fixture-visual"
    man = json.loads((d / "baseline.json").read_text(encoding="utf-8"))
    assert man["history"] and all(len(h["reason"]) >= 10 and h["reviewer"] for h in man["history"])
    import hashlib
    for name, ent in man["files"].items():
        assert hashlib.sha256((d / name).read_bytes()).hexdigest() == ent["sha256"]


# ------------------------------------------------------------------ report + CLI + A/B
def _evidence(status="PARTIAL"):
    return {"scenario": {"id": "x", "version": 1}, "status": status, "generated_at": "2026-01-01T00:00:00Z", "versions": {"playwright": "1.62.0", "browsers": {"chromium": "1"}, "platform": "t"},
            "isolation": "i", "redaction": "r", "files": {"a.png": "ab" * 32},
            "results": [{"browser": "chromium", "viewport": "d", "status": "PASS", "checks": {"console_errors": {"status": "PASS"}}},
                        {"browser": "firefox", "viewport": "d", "status": "NOT_VERIFIED", "reason": "firefox is not available"}]}


def test_report_markdown_states_not_verified():
    md = report_markdown(_evidence())
    assert "NOT_VERIFIED" in md and "it is not a pass" in md and "a.png" in md and "**PARTIAL**" in md


def test_report_markdown_lists_failed_step():
    ev = _evidence("FAIL")
    ev["results"][0] = {"browser": "chromium", "viewport": "d", "status": "FAIL", "checks": {}, "steps": [{"i": 2, "action": "click", "status": "FAIL", "error": "timeout"}]}
    assert "step 2 click: timeout" in report_markdown(ev)


@pytest.mark.parametrize("status,code", [("PASS", 0), ("FAIL", 1), ("PARTIAL", 3)])
def test_cli_report_exit_codes(tmp_path, capsys, status, code):
    from shabi_platform.cli import build_parser
    p = tmp_path / "evidence.json"
    ev = _evidence(status)
    ev["schema"] = "shabi-browser-evidence/1"
    p.write_text(json.dumps(ev), encoding="utf-8")
    args = build_parser().parse_args(["browser", "report", str(tmp_path)])
    assert args.func(args) == code and "Browser evidence" in capsys.readouterr().out


def test_cli_report_rejects_other_json(tmp_path, capsys):
    from shabi_platform.cli import build_parser
    p = tmp_path / "x.json"
    p.write_text("{}", encoding="utf-8")
    args = build_parser().parse_args(["browser", "report", str(p)])
    assert args.func(args) == 2


def test_cli_baseline_requires_reason_and_reviewer():
    from shabi_platform.cli import build_parser
    with pytest.raises(SystemExit):
        build_parser().parse_args(["browser", "baseline", "x.yaml"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["browser", "baseline", "x.yaml", "--reason", "long enough reason"])


def test_cli_run_has_no_update_baseline_flag():
    from shabi_platform.cli import build_parser
    with pytest.raises(SystemExit):
        build_parser().parse_args(["browser", "run", "x.yaml", "--update-baseline"])


def test_cli_run_invalid_scenario_is_value_error(tmp_path):
    from shabi_platform.cli import build_parser
    p = write(tmp_path, {"id": "x"})
    args = build_parser().parse_args(["browser", "run", str(p)])
    with pytest.raises(ValueError):
        args.func(args)


def test_ab_harness_is_design_only_not_connected():
    s = ab.status()
    assert s["status"] == "NOT_CONNECTED" and not s["arm_B_available"] and s["arm_A_available"]
    proto = s["protocol"]
    assert {t["id"] for t in proto["tasks"]} == {"T1-title", "T2-form", "T3-count"}
    assert all(re.match(r"^tests/fixtures/browser/site/", t["fixture"]) for t in proto["tasks"])
    assert {"correct (exact match with expected)", "tool_calls (count)"} <= set(proto["metrics"][:2])


def test_ab_protocol_fixtures_exist_and_expected_answers_hold():
    for t in ab.PROTOCOL["tasks"]:
        assert (Path(__file__).resolve().parents[1] / t["fixture"]).is_file()
    html = (FIXTURES / "site" / "index.html").read_text(encoding="utf-8")
    assert "<h1>Fixture Home</h1>" in html and html.count("<li>") == 3


def test_playwright_mcp_is_not_installed_or_pinned():
    root = Path(__file__).resolve().parents[1]
    py = (root / "pyproject.toml").read_text(encoding="utf-8").lower()
    assert "playwright-mcp" not in py and "@playwright/mcp" not in py


# ------------------------------------------------------------------ axe-core loading (P1-H-11): local, hash-pinned, never fetched
def test_load_axe_source_verifies_sha256_and_never_fetches(tmp_path):
    import hashlib
    import inspect

    from shabi_platform.browser import a11y
    f = tmp_path / "axe.min.js"
    f.write_bytes(b"/*! axe v0 */ window.axe = {};")
    good = hashlib.sha256(f.read_bytes()).hexdigest()
    assert a11y.load_axe_source(f, good).startswith("/*! axe")
    with pytest.raises(a11y.AxeError, match="sha256 mismatch"):
        a11y.load_axe_source(f, "0" * 64)
    with pytest.raises(a11y.AxeError, match="not found"):
        a11y.load_axe_source(tmp_path / "nope.js", good)
    src = inspect.getsource(a11y)
    assert not any(w in src for w in ("urlopen", "import requests", "socket", "http.client", "add_script_tag"))  # local file only; no fetch, no page script tag


def test_vendored_axe_matches_the_pin_used_by_the_browser_suite():
    import hashlib
    import re
    root = Path(__file__).resolve().parent
    conf = (root / "browser" / "conftest.py").read_text(encoding="utf-8")
    pin = re.search(r'AXE_SHA256 = "([0-9a-f]{64})"', conf).group(1)
    assert hashlib.sha256((root / "browser" / "vendor" / "axe.min.js").read_bytes()).hexdigest() == pin
    intake = (root.parent / "docs" / "release" / "v0.4.0" / "intake" / "axe-core.md").read_text(encoding="utf-8")
    assert "MPL-2.0" in intake
    # two INDEPENDENT records must agree: the pin in conftest.py and the intake row (a PR must edit both), and the intake also
    # carries the npm-registry-published tarball digests (sha1 + sha512) that the pin was verified against
    row = re.search(r"\| `axe\.min\.js` sha256 \| `([0-9a-f]{64})`", intake)
    assert row and row.group(1) == pin, "intake axe.min.js sha256 row must equal AXE_SHA256 in conftest.py"
    sha1 = re.search(r"Registry `shasum` \(sha1, tarball\) \| `([0-9a-f]{40})`", intake)
    sha512 = re.search(r"Registry `integrity` \(sha512, tarball\) \| `sha512-([A-Za-z0-9+/]{86}==)`", intake)
    tar256 = re.search(r"\| Tarball sha256 \| `([0-9a-f]{64})`", intake)
    assert sha1 and sha512 and tar256, "intake must record the registry sha1/sha512 and the tarball sha256"
    import base64
    assert len(base64.b64decode(sha512.group(1))) == 64
    assert row.group(1) != tar256.group(1) and sha1.group(1) != pin
    assert (root / "browser" / "vendor" / "LICENSE").is_file() and (root / "browser" / "vendor" / "NOTICE").is_file()
