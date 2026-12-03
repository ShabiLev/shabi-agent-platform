"""Real-browser tests for Browser Intelligence and artifact render checks (Chromium via Playwright; auto-skipped when unavailable)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from shabi_platform.artifacts import create_artifact
from shabi_platform.artifacts.render_check import render_check
from shabi_platform.browser import load_scenario
from shabi_platform.browser.runner import run_scenario, update_baselines
from shabi_platform.browser.visual import BaselineError

pytestmark = pytest.mark.browser
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "browser"
pytest.importorskip("PIL", reason="Pillow not installed (pip install -e '.[browser]')")


@pytest.fixture
def pw(_pw, browser):  # `browser` skips the module when Chromium is unavailable
    return _pw


def scenario(tmp_path, steps, checks=None, name="sc", **kw):
    if not (tmp_path / "site").exists():
        shutil.copytree(FIXTURES / "site", tmp_path / "site")
    data = {"id": f"t-{name}", "version": 1, "description": "test scenario", "target": {"dir": "site"}, "steps": steps, "timeout_ms": 15000,
            "viewports": [{"name": "desktop", "width": 800, "height": 600}], "checks": checks or {}, **kw}
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_scenario(p)


def run(sc, tmp_path, pw, **kw):
    return run_scenario(sc, evidence_dir=tmp_path / "ev", pw=pw, **kw)


def goto(path):
    return {"action": "goto", "path": path}


def res(doc, i=0):
    return doc["results"][i]


# ------------------------------------------------------------------ happy path + evidence
def test_smoke_scenario_passes_on_chromium_and_marks_missing_browsers_not_verified(tmp_path, pw):
    sc = load_scenario(FIXTURES / "smoke.yaml")
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev", pw=pw)
    chromium = [r for r in doc["results"] if r["browser"] == "chromium"]
    assert len(chromium) == 2 and all(r["status"] == "PASS" for r in chromium)
    others = [r for r in doc["results"] if r["browser"] != "chromium"]
    assert others and all(r["status"] in ("PASS", "NOT_VERIFIED") for r in others)
    if any(r["status"] == "NOT_VERIFIED" for r in others):
        assert doc["status"] == "PARTIAL" and all("not" in r["reason"] for r in others if r["status"] == "NOT_VERIFIED")


def test_evidence_files_are_hash_recorded_and_match(tmp_path, pw):
    import hashlib
    doc = run(scenario(tmp_path, [goto("/index.html"), {"action": "screenshot", "name": "home"}]), tmp_path, pw)
    ev = json.loads((tmp_path / "ev" / "evidence.json").read_text(encoding="utf-8"))
    # diagnostics (round 15): when no file was recorded, show WHY (browser launch / step results), not an opaque empty dict
    assert ev["schema"] == "shabi-browser-evidence/1" and ev["files"], {"status": doc["status"], "results": [{k: r.get(k) for k in ("browser", "status", "reason")} for r in ev["results"]]}
    for name, h in ev["files"].items():
        assert hashlib.sha256((tmp_path / "ev" / name).read_bytes()).hexdigest() == h
    assert ev["scenario"]["sha256"] and doc["status"] == "PASS" and ev["versions"]["browsers"]["chromium"]
    assert res(ev)["screenshots"][0]["non_blank"] is True


def test_evidence_never_contains_cookie_or_header_fields(tmp_path, pw):
    run(scenario(tmp_path, [goto("/set-state.html")]), tmp_path, pw)
    text = (tmp_path / "ev" / "evidence.json").read_text(encoding="utf-8")
    assert "SECRET-COOKIE-VALUE" not in text and "SECRET-LOCAL-VALUE" not in text
    for key in ('"cookies"', '"headers"', '"set-cookie"', '"authorization"', '"storage_state"'):
        assert key not in text.lower()


def test_form_scenario(tmp_path, pw):
    doc = run_scenario(load_scenario(FIXTURES / "form.yaml"), evidence_dir=tmp_path / "ev", pw=pw)
    assert doc["status"] == "PASS" and res(doc)["checks"]["accessibility"]["status"] == "PASS"
    steps = res(doc)["steps"]
    assert steps[1]["value"] == "[omitted]"  # typed values are not recorded


def test_multi_viewport_screenshots_differ_in_size(tmp_path, pw):
    from PIL import Image
    sc = scenario(tmp_path, [goto("/index.html"), {"action": "screenshot", "name": "home"}], viewports=[{"name": "wide", "width": 900, "height": 500}, {"name": "narrow", "width": 320, "height": 480}])
    run(sc, tmp_path, pw)
    sizes = {p.name: Image.open(p).size for p in (tmp_path / "ev").glob("*.png")}
    assert sizes["chromium-wide-home.png"] == (900, 500) and sizes["chromium-narrow-home.png"] == (320, 480)


def test_dark_color_scheme_is_applied(tmp_path, pw):
    sc = scenario(tmp_path, [goto("/index.html"), {"action": "screenshot", "name": "dark"}], color_scheme="dark")
    assert run(sc, tmp_path, pw)["status"] == "PASS"


# ------------------------------------------------------------------ step failures and timeouts
def test_timeout_on_missing_element_fails_quickly_and_stops(tmp_path, pw):
    import time
    sc = scenario(tmp_path, [goto("/index.html"), {"action": "wait_for", "selector": "#nope"}, {"action": "screenshot", "name": "after"}], timeout_ms=3000)  # 3 s (was 0.8 s): navigation alone exceeds 0.8 s on a loaded host; still far below the 15 s default
    t = time.time()
    doc = run(sc, tmp_path, pw)
    elapsed = time.time() - t
    assert elapsed < 15 and doc["status"] == "FAIL", {"elapsed_s": round(elapsed, 1), "status": doc["status"], "steps": [s.get("status") for s in res(doc).get("steps", [])]}
    steps = res(doc)["steps"]
    assert steps[1]["status"] == "FAIL" and len(steps) == 2 and not res(doc)["screenshots"]


@pytest.mark.parametrize("step", [{"action": "expect_text", "selector": "h1", "text": "Wrong title"}, {"action": "expect_count", "selector": "li", "count": 9},
                                  {"action": "expect_visible", "selector": "#absent"}, {"action": "click", "selector": "#absent"}])
def test_failed_expectations_fail_the_run(tmp_path, pw, step):
    doc = run(scenario(tmp_path, [goto("/index.html"), step], timeout_ms=700), tmp_path, pw)
    assert doc["status"] == "FAIL" and res(doc)["steps"][-1]["status"] == "FAIL"


def test_navigation_to_missing_page_is_a_network_failure(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/does-not-exist.html")], checks={"network_errors": True}), tmp_path, pw)
    assert doc["status"] == "FAIL" and res(doc)["checks"]["network_errors"]["status"] == "FAIL"


# ------------------------------------------------------------------ console / network / external / isolation
def test_console_error_fails_and_secret_in_message_is_redacted(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/console-error.html")]), tmp_path, pw)
    c = res(doc)["checks"]["console_errors"]
    assert doc["status"] == "FAIL" and c["status"] == "FAIL"
    assert "abcdef0123456789abcdef0123456789" not in json.dumps(doc) and "REDACTED" in json.dumps(c)


def test_external_requests_are_blocked_reported_and_urls_redacted(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/external.html"), {"action": "wait_for", "selector": "h1"}]), tmp_path, pw)
    r = res(doc)
    assert doc["status"] == "FAIL" and r["checks"]["external_requests"]["status"] == "FAIL"
    blocked = " ".join(r["blocked_requests"])
    assert "example.invalid" in blocked and "example.com" in blocked
    text = json.dumps(doc)
    assert "SECRET123" not in text and "abc123" not in text and "SECRET456" not in text


def test_clicking_external_link_is_blocked(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/external.html"), {"action": "click", "selector": "#ext"}]), tmp_path, pw)
    assert any("landing" in b for b in res(doc)["blocked_requests"]) and "SECRET456" not in json.dumps(doc)


def test_external_check_can_be_disabled_but_requests_still_blocked(tmp_path, pw):
    sc = scenario(tmp_path, [goto("/external.html")], checks={"external_requests": False, "network_errors": False, "console_errors": False})
    doc = run(sc, tmp_path, pw)
    assert res(doc)["blocked_requests"] and doc["status"] == "PASS"  # blocked either way; only the verdict is configurable


def test_browser_state_is_isolated_between_runs(tmp_path, pw):
    run(scenario(tmp_path, [goto("/set-state.html")], name="a"), tmp_path / "r1", pw)
    doc = run(scenario(tmp_path, [goto("/read-state.html"), {"action": "expect_text", "selector": "#out", "text": "empty"}], name="b"), tmp_path / "r2", pw)
    assert doc["status"] == "PASS"


def test_service_workers_and_permissions_not_granted(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/index.html")]), tmp_path, pw)
    assert "no permissions" in doc["isolation"] and "service workers blocked" in doc["isolation"] and "no CDP" in doc["isolation"]


# ------------------------------------------------------------------ accessibility
def test_accessibility_rules_flag_a_bad_page(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/bad-a11y.html")], checks={"accessibility": True}), tmp_path, pw)
    a = res(doc)["checks"]["accessibility"]
    rules = {e["rule"] for e in a["errors"]}
    assert a["status"] == "FAIL" and {"html-lang", "document-title", "img-alt", "form-label", "button-name", "color-contrast", "page-h1"} <= rules
    assert "not axe-core" in a["engine"]


def test_accessibility_passes_a_good_page(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/index.html")], checks={"accessibility": True}), tmp_path, pw)
    a = res(doc)["checks"]["accessibility"]
    assert a["status"] == "PASS" and a["contrast_checked"] > 0


# ------------------------------------------------------------------ non-blank + visual regression with reviewed baselines
def test_blank_page_fails_non_blank_check(tmp_path, pw):
    doc = run(scenario(tmp_path, [goto("/blank.html"), {"action": "screenshot", "name": "blank"}]), tmp_path, pw)
    assert res(doc)["checks"]["non_blank"]["status"] == "FAIL" and doc["status"] == "FAIL"


def test_committed_baseline_matches_rendering(tmp_path, pw):
    sc = load_scenario(FIXTURES / "visual.yaml")
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev", baseline_root=FIXTURES / "baselines", pw=pw)
    vr = res(doc)["checks"]["visual_regression"]
    assert vr["status"] == "PASS", vr


def vis_setup(tmp_path):
    shutil.copytree(FIXTURES / "site", tmp_path / "site")
    shutil.copytree(FIXTURES / "baselines", tmp_path / "baselines")
    shutil.copy(FIXTURES / "visual.yaml", tmp_path / "visual.yaml")
    return load_scenario(tmp_path / "visual.yaml")


def test_visual_mismatch_fails_and_never_updates_baseline(tmp_path, pw):
    sc = vis_setup(tmp_path)
    b = tmp_path / "baselines" / "fixture-visual"
    before = {p.name: p.read_bytes() for p in b.iterdir()}
    page = tmp_path / "site" / "blocks.html"
    page.write_text(page.read_text(encoding="utf-8").replace("#0b4f8a", "#ff00ff"), encoding="utf-8")
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev", baseline_root=tmp_path / "baselines", pw=pw)
    vr = res(doc)["checks"]["visual_regression"]
    assert doc["status"] == "FAIL" and vr["items"][0]["status"] == "FAIL" and "differ" in vr["items"][0]["reason"]
    assert (tmp_path / "ev" / "chromium-desktop-blocks.diff.png").is_file()
    assert {p.name: p.read_bytes() for p in b.iterdir()} == before  # a failing run never touches the baseline
    doc2 = run_scenario(sc, evidence_dir=tmp_path / "ev2", baseline_root=tmp_path / "baselines", pw=pw)
    assert doc2["status"] == "FAIL"  # still failing: nothing was auto-accepted


def test_missing_manifest_and_tampered_baseline_fail(tmp_path, pw):
    sc = vis_setup(tmp_path)
    b = tmp_path / "baselines" / "fixture-visual"
    (b / "chromium-desktop-blocks.png").write_bytes((b / "chromium-desktop-blocks.png").read_bytes() + b"x")
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev", baseline_root=tmp_path / "baselines", pw=pw)
    assert "BASELINE_TAMPERED" in json.dumps(res(doc)["checks"]["visual_regression"])
    (b / "baseline.json").unlink()
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev2", baseline_root=tmp_path / "baselines", pw=pw)
    assert "BASELINE_NOT_REVIEWED" in json.dumps(res(doc)["checks"]["visual_regression"]) and doc["status"] == "FAIL"


def test_no_baseline_dir_means_failure_not_silent_pass(tmp_path, pw):
    sc = vis_setup(tmp_path)
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev", baseline_root=tmp_path / "empty", pw=pw)
    assert doc["status"] == "FAIL"


def test_explicit_baseline_update_with_reason_then_passes(tmp_path, pw):
    sc = vis_setup(tmp_path)
    page = tmp_path / "site" / "blocks.html"
    page.write_text(page.read_text(encoding="utf-8").replace("#0b4f8a", "#ff00ff"), encoding="utf-8")
    out = update_baselines(sc, baseline_root=tmp_path / "baselines", evidence_dir=tmp_path / "ev", reason="accept the new magenta block", reviewer="qa-reviewer", pw=pw)
    assert out["history_len"] >= 2
    man = json.loads((tmp_path / "baselines" / "fixture-visual" / "baseline.json").read_text(encoding="utf-8"))
    assert man["history"][-1]["reason"] == "accept the new magenta block" and man["history"][-1]["reviewer"] == "qa-reviewer"
    doc = run_scenario(sc, evidence_dir=tmp_path / "ev2", baseline_root=tmp_path / "baselines", pw=pw)
    assert doc["status"] == "PASS"


def test_baseline_update_refused_for_failing_page(tmp_path, pw):
    shutil.copytree(FIXTURES / "site", tmp_path / "site")
    sc = scenario(tmp_path, [goto("/console-error.html"), {"action": "screenshot", "name": "bad"}], checks={"visual_regression": {}}, name="vis")
    with pytest.raises(BaselineError, match="refusing"):
        update_baselines(sc, baseline_root=tmp_path / "bl", evidence_dir=tmp_path / "ev", reason="trying to bless a broken page", reviewer="qa", pw=pw)
    assert not (tmp_path / "bl").exists()


# ------------------------------------------------------------------ artifact render checks
def test_render_check_html_report_passes_in_real_chromium(tmp_path, pw):
    res_ = create_artifact(kind="report", fmt="html", spec={"title": "Rendered", "blocks": [{"type": "heading", "level": 1, "text": "A"}, {"type": "paragraph", "text": "text"}]}, out_root=tmp_path)
    rc = render_check(res_.path, out_dir=tmp_path / "ev", pw=pw)
    assert rc["status"] == "PASS" and {r["viewport"] for r in rc["results"]} == {"desktop", "mobile"} and "rendered in Chromium" in rc["claim"]
    assert all(r["checks"]["non_blank"]["status"] == "PASS" and r["checks"]["external_requests"]["status"] == "PASS" for r in rc["results"])


def test_render_check_hebrew_rtl_html(tmp_path, pw):
    res_ = create_artifact(kind="report", fmt="html", spec={"title": "דוח", "language": "he", "blocks": [{"type": "heading", "level": 1, "text": "כותרת"}, {"type": "paragraph", "text": "טקסט בעברית"}]}, out_root=tmp_path)
    rc = render_check(res_.path, out_dir=tmp_path / "ev", pw=pw)
    assert rc["status"] == "PASS" and all(r["checks"]["accessibility"]["status"] == "PASS" for r in rc["results"])


def test_render_check_dashboard_with_svg_chart(tmp_path, pw):
    spec = {"title": "D", "blocks": [{"type": "kpi", "items": [{"label": "A", "value": 1}]}, {"type": "bars", "title": "B", "items": [{"label": "x", "value": 2}]}]}
    res_ = create_artifact(kind="dashboard", fmt="html", spec=spec, out_root=tmp_path)
    assert render_check(res_.path, out_dir=tmp_path / "ev", pw=pw)["status"] == "PASS"


def test_render_check_svg_diagram(tmp_path, pw):
    pytest.importorskip("lxml")
    res_ = create_artifact(kind="diagram", fmt="svg", spec={"title": "G", "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}], "edges": [{"from": "A", "to": "B"}]}, out_root=tmp_path)
    rc = render_check(res_.path, out_dir=tmp_path / "ev", pw=pw)
    assert rc["status"] == "PASS" and "accessibility" not in rc["results"][0]["checks"]


def test_render_check_refuses_unsafe_html_without_running_it(tmp_path, pw):
    rc = render_check(Path(__file__).resolve().parents[1] / "fixtures" / "artifacts" / "adversarial" / "evil.html", out_dir=tmp_path / "ev", pw=pw)
    assert rc["status"] == "FAIL" and "refusing to render" in rc["reason"] and not (tmp_path / "ev").exists()


@pytest.mark.parametrize("name", ["report-en.docx", "deck-en.pptx", "budget-en.xlsx", "report-he.pdf", "report-he.md"])
def test_render_check_office_pdf_md_are_not_verified(name, pw):
    rc = render_check(Path(__file__).resolve().parents[1] / "fixtures" / "artifacts" / name)
    assert rc["status"] == "NOT_VERIFIED" and rc["reason"]
    if name.endswith(".pdf"):
        assert "reliable" in rc["reason"]


def test_render_check_missing_file(tmp_path):
    assert render_check(tmp_path / "nope.html")["status"] == "FAIL"


# ------------------------------------------------------------------ axe-core (vendored) on generated HTML artifacts
AXE_SPECS = {
    "report-en": ("report", {"title": "Rendered", "blocks": [{"type": "heading", "level": 1, "text": "A"}, {"type": "paragraph", "text": "text"},
                                                             {"type": "table", "header": ["a", "b"], "rows": [["1", "2"]]}]}),
    "report-he": ("report", {"title": "דוח", "language": "he", "blocks": [{"type": "heading", "level": 1, "text": "כותרת"}, {"type": "paragraph", "text": "טקסט בעברית"}]}),
    "dashboard": ("dashboard", {"title": "D", "blocks": [{"type": "kpi", "items": [{"label": "A", "value": 1}]}, {"type": "bars", "title": "B", "items": [{"label": "x", "value": 2}]}]}),
}


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("name", sorted(AXE_SPECS))
def test_axe_zero_serious_violations_on_generated_html(tmp_path, browser, name, scheme):
    from conftest import axe_serious
    kind, spec = AXE_SPECS[name]
    res_ = create_artifact(kind=kind, fmt="html", spec=spec, out_root=tmp_path)
    assert res_.status == "PASS", res_.message
    ctx = browser.new_context(color_scheme=scheme)
    try:
        page = ctx.new_page()
        page.goto(Path(res_.path).resolve().as_uri())
        assert axe_serious(page) == []
    finally:
        ctx.close()


def test_axe_detects_violations_on_a_known_bad_page(browser):
    """Guards against a vacuous axe run: the deliberately inaccessible fixture must produce violations."""
    from conftest import axe_serious
    ctx = browser.new_context()
    try:
        page = ctx.new_page()
        page.goto((FIXTURES / "site" / "bad-a11y.html").resolve().as_uri())
        found = axe_serious(page)
        assert found and {v["id"] for v in found} & {"image-alt", "button-name", "label", "link-name", "color-contrast", "html-has-lang"}, found
    finally:
        ctx.close()
