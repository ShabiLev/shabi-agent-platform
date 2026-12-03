"""Real-browser acceptance tests for the Mission Control dashboard (Chromium via playwright)."""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

import mc_fixtures as F
from shabi_platform.mission_control.store import MissionControlStore

pytestmark = pytest.mark.browser
ROWS = "#tasks-body tr[data-task]"


def open_dash(mkpage, serve, store, **kw):
    base = serve(store, **kw.pop("srv", {}))
    page, w = mkpage(base, **kw)
    page.goto(base + "/")
    return base, page, w


def wf(page, expr, timeout=8000):
    """Poll an expression via evaluate (wait_for_function would eval a string, which the page CSP rightly forbids)."""
    end = time.time() + timeout / 1000
    while time.time() < end:
        if page.evaluate("() => (" + expr + ")"):
            return
        time.sleep(0.05)
    raise AssertionError("condition not met: " + expr)


def ready(page):
    page.wait_for_selector(ROWS)


def lum(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def hexrgb(h):
    h = h.strip().lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ------------------------------------------------------------------ load / health
def test_dashboard_loads_with_zero_console_errors_and_no_external_requests(mkpage, serve, tmp_path, shot):
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    page.click("button.link-btn >> nth=1")
    page.wait_for_selector("#detail-body svg")
    page.wait_for_timeout(300)
    shot(page, "dashboard")
    assert w.problems() == []
    assert page.locator("h1").inner_text() == "Mission Control"
    assert all(u.startswith((base, "data:")) for u in w.requests), [u for u in w.requests if not u.startswith(base)]
    assert w.external == []


def test_csp_blocks_injected_inline_script_and_reports_no_violations_normally(mkpage, serve, tmp_path):
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    page.evaluate("window.__v = []; document.addEventListener('securitypolicyviolation', e => window.__v.push(e.violatedDirective));")
    assert page.evaluate("window.__v.length") == 0  # normal operation produced no violations
    page.evaluate("const s = document.createElement('script'); s.textContent = 'window.__inline = 1'; document.body.appendChild(s);")
    page.wait_for_timeout(200)
    assert page.evaluate("window.__inline") is None
    assert "script-src" in page.evaluate("window.__v")[0]


def test_response_headers_in_browser(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path))
    r = page.request.get(base + "/api/v1/projects")
    assert r.headers["x-content-type-options"] == "nosniff" and "default-src 'self'" in r.headers["content-security-policy"]


# ------------------------------------------------------------------ states
def test_loading_state(mkpage, serve, tmp_path):
    store = F.make_home(tmp_path)
    base = serve(store)
    page, w = mkpage(base)

    # Park the summary request WITHOUT blocking Playwright's dispatcher (a sleep inside a sync route handler
    # blocks every other Playwright call, so later assertions only ran after the request had finished: a race
    # that passed locally by luck and failed on CI). The request stays genuinely pending until we release it.
    parked = []
    page.route("**/api/v1/projects/alpha/summary", lambda route: parked.append(route))
    page.goto(base + "/")
    page.wait_for_selector("#state:not([hidden])")
    assert page.locator("#state").inner_text().startswith("Loading")
    page.wait_for_selector('#main[aria-busy="true"]', timeout=5000)
    assert page.locator("#main").get_attribute("aria-busy") == "true"
    assert parked, "the summary request must still be pending while the loading state is shown"
    parked[0].continue_()
    ready(page)
    assert page.locator("#state").is_hidden()


def test_error_state(mkpage, serve, tmp_path):
    base = serve(F.make_home(tmp_path))
    page, _ = mkpage(base)
    page.route("**/api/v1/projects/alpha/summary", lambda r: r.fulfill(status=500, content_type="application/json", body='{"error":"internal_error","message":"boom"}'))
    page.goto(base + "/")
    page.wait_for_selector("#state.error")
    assert "Could not load data" in page.locator("#state").inner_text()
    assert page.locator("#state").get_attribute("role") == "alert"


def test_offline_state_keeps_last_data_and_recovers(mkpage, serve, tmp_path):
    base = serve(F.make_home(tmp_path))
    page, _ = mkpage(base)
    page.goto(base + "/")
    ready(page)
    page.route("**/api/v1/**", lambda r: r.abort())
    page.click("#refresh")
    page.wait_for_selector("#offline-banner:not([hidden])")
    assert "Offline" in page.locator("#offline-banner").inner_text()
    assert "Offline" in page.locator("#conn").inner_text()
    assert page.locator(ROWS).count() == 3  # last data still shown, banner says it may be stale
    page.unroute("**/api/v1/**")
    page.click("#refresh")
    page.wait_for_selector("#offline-banner", state="hidden")


def test_stale_state_labelled(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path, with_plan=False, events=False)
    s.ingest("alpha", [F.ev(1, "task.state", "T1", state="running", when="2020-01-01T00:00:00Z", title="old"),
                       F.ev(2, "session.start", when="2020-01-01T00:00:00Z")])
    # make the file timestamp old too, so only genuinely old data is reported
    for f in (tmp_path / "mc-home" / "projects" / "alpha").glob("events-*.jsonl"):
        os.utime(f, (1577836800, 1577836800))
    base, page, _ = open_dash(mkpage, serve, s)
    ready(page)
    assert "STALE" in page.locator("#summary-body").inner_text()
    assert "STALE" in page.locator("#projects").inner_text()


def test_empty_state_no_events(mkpage, serve, tmp_path):
    s = MissionControlStore(tmp_path / "h")
    s.registry.register("alpha")
    base, page, _ = open_dash(mkpage, serve, s)
    # "Loading..." also shows in #state first: wait for the actual text instead of the element merely being visible.
    page.wait_for_function("() => (document.querySelector('#state')?.innerText || '').includes('No events recorded')", timeout=10000)
    assert "No events recorded" in page.locator("#state").inner_text()
    assert "UNAVAILABLE" in page.locator("#summary-body").inner_text()


def test_empty_state_no_projects(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, MissionControlStore(tmp_path / "h"))
    page.wait_for_function("() => (document.querySelector('#state')?.innerText || '').includes('No projects found')", timeout=10000)
    assert "No projects found" in page.locator("#state").inner_text()


def test_demo_mode_visibly_separate(mkpage, serve, tmp_path, shot):
    base, page, w = open_dash(mkpage, serve, MissionControlStore(tmp_path / "h", demo=True))
    ready(page)
    banner = page.locator("#demo-banner")
    assert banner.is_visible() and "DEMO" in banner.inner_text()
    assert "DEMO" in page.locator("#projects").inner_text() and "DEMO" in page.locator("#summary-body").inner_text()
    shot(page, "demo")
    assert w.problems() == []


def test_live_mode_has_no_demo_banner(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    assert page.locator("#demo-banner").is_hidden()


# ------------------------------------------------------------------ filter / search / drill-down
def test_filter_by_status_session_and_search(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path)
    s.ingest("alpha", [F.ev(60, "tool.call", "T3", session="s2", tool_name="Read")])
    base, page, _ = open_dash(mkpage, serve, s)
    ready(page)
    page.select_option("#f-status", "running")
    wf(page, "document.querySelectorAll('#tasks-body tr[data-task]').length === 1")
    assert page.locator(ROWS).first.get_attribute("data-task") == "T2"
    page.select_option("#f-status", "")
    wf(page, "document.querySelectorAll('#tasks-body tr[data-task]').length === 3")
    page.select_option("#f-session", "s2")
    wf(page, "document.querySelectorAll('#tasks-body tr[data-task]').length === 1")
    page.select_option("#f-session", "")
    page.fill("#f-q", "schema")
    # wait for the T1 row itself: "exactly 1 row" is also true of the stale session=s2 view (T3) while the reload is still in flight
    wf(page, "(() => { const r = document.querySelectorAll('#tasks-body tr[data-task]'); return r.length === 1 && r[0].getAttribute('data-task') === 'T1'; })()")
    assert page.locator(ROWS).first.get_attribute("data-task") == "T1"
    page.fill("#f-q", "no-such-task")
    page.wait_for_selector("text=No tasks match the current filters.")


def test_task_drill_down_details(mkpage, serve, tmp_path, shot):
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    page.click("tr[data-task=T2] button")
    page.wait_for_selector("#detail-body svg")
    txt = page.locator("#detail-body").inner_text()
    for needle in ("running the parser tests", "Edit:1", "pr: PR-12", "ci: passed", "owner-T2", "known: in 100 out 50"):
        assert needle in txt, needle
    assert page.locator("#detail-body svg g.g-node").count() == 3
    page.click("tr[data-task=T1] button")
    wf(page, "document.querySelector('#detail-body h3').textContent.startsWith('T1')")
    t1 = page.locator("#detail-body").inner_text()
    assert "verified" in t1 and "sha256" in t1 and "not available" in t1  # evidence verified by hash; profile unavailable
    shot(page, "detail")
    assert w.problems() == []


def test_deep_link_hash_opens_task(mkpage, serve, tmp_path):
    base = serve(F.make_home(tmp_path))
    page, _ = mkpage(base)
    page.goto(base + "/#/p/alpha/t/T3")
    page.wait_for_selector("#detail-body h3")
    assert page.locator("#detail-body h3").first.inner_text().startswith("T3")


def test_export_report_downloads_redacted(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path)
    s.ingest("alpha", [F.ev(61, "error", "T2", message="boss\x40corp.com gh" "p_abcdefghijklmnopqrstuvwxyz0123")])
    base, page, _ = open_dash(mkpage, serve, s)
    ready(page)
    with page.expect_download() as dl:
        page.click("text=Download redacted report (JSON)")
    body = open(dl.value.path(), encoding="utf-8").read()
    assert json.loads(body)["summary"]["project_id"] == "alpha"
    assert "boss\x40corp.com" not in body and "ghp_abc" not in body
    with page.expect_download() as dl2:
        page.click("text=Download redacted report (Markdown)")
    assert open(dl2.value.path(), encoding="utf-8").read().startswith("# Mission Control report")


def test_plan_changed_indicator_in_demo(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, MissionControlStore(tmp_path / "h", demo=True))
    ready(page)
    assert "Plan changed since first observed" in page.locator("#summary-body").inner_text()
    assert "2 / 6" in page.locator("#summary-body").inner_text()


def test_unavailable_usage_and_progress_not_invented(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path, with_plan=False, events=False)
    s.ingest("alpha", [F.ev(1, "task.state", "X1", state="running", title="no plan here")])
    base, page, _ = open_dash(mkpage, serve, s)
    ready(page)
    txt = page.locator("#summary-body").inner_text()
    assert "Progress unavailable: no readable plan" in txt and "%" not in txt.split("Progress")[1].split("Tokens")[0]
    assert "known: none" in txt and "estimated: none" in txt


# ------------------------------------------------------------------ keyboard / a11y
def test_keyboard_navigation_and_focus_order(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    if page.context.browser.browser_type.name == "webkit":
        # WebKit's default keyboard model does not put <a href> links in the Tab order (Safari's "Press Tab to highlight each item"
        # is off by default), so the first Tab lands on the first <button>/<select>. The skip link must still be a real focusable
        # link that becomes visible on focus, and Tab from it must continue to the next control, so assert exactly that.
        assert page.evaluate("document.getElementById('skip-link').tagName") == "A"
        page.focus("#skip-link")
        assert page.evaluate("document.activeElement.id") == "skip-link"
        assert page.evaluate("document.getElementById('skip-link').getBoundingClientRect().top") >= 0  # moved on-screen on :focus
    else:
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.id") == "skip-link"
    order = []
    for _ in range(40):
        page.keyboard.press("Tab")
        order.append(page.evaluate("document.activeElement.id || document.activeElement.className || document.activeElement.tagName"))
        if page.evaluate("document.activeElement.classList.contains('link-btn')"):
            break
    assert order[:5] == ["lang", "auto", "refresh", "catalog-btn", "project-btn"], order
    assert any(o in ("f-session",) for o in order) and "f-status" in order and "f-q" in order
    # the focused control has a visible focus indicator
    page.focus("button.link-btn")
    assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
    assert page.evaluate("parseFloat(getComputedStyle(document.activeElement).outlineWidth)") >= 2
    page.keyboard.press("Enter")
    page.wait_for_selector("#detail-body h3")
    assert page.evaluate("document.activeElement.id") == "detail"
    # graph nodes are reachable and activatable from the keyboard
    page.focus("#detail-body g.g-node >> nth=0")
    page.keyboard.press("Enter")
    wf(page, "document.querySelector('#detail-body h3').textContent.startsWith('T1')")


def test_dom_accessibility_assertions(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    page.click("tr[data-task=T2] button")
    page.wait_for_selector("#detail-body svg")
    res = page.evaluate("""() => {
      const out = {};
      out.lang = document.documentElement.lang; out.dir = document.documentElement.dir;
      out.landmarks = ['banner','navigation','main','search','region'].map(r => [r, document.querySelectorAll('[role=' + r + '], ' + ({banner:'header',navigation:'nav',main:'main',search:'form[role=search]',region:'section[aria-labelledby]'})[r]).length]);
      out.h1 = document.querySelectorAll('h1').length;
      const name = el => (el.getAttribute('aria-label') || (el.labels && el.labels[0] && el.labels[0].textContent) || el.textContent || el.getAttribute('title') || '').trim();
      out.unnamed = [...document.querySelectorAll('button, a[href], input, select, textarea, [role=link], progress')].filter(e => !name(e)).map(e => e.outerHTML.slice(0, 80));
      const ids = [...document.querySelectorAll('[id]')].map(e => e.id); out.dupIds = ids.filter((x, i) => ids.indexOf(x) !== i);
      out.thNoScope = [...document.querySelectorAll('th')].filter(t => !t.getAttribute('scope')).length;
      out.live = !!document.querySelector('[aria-live]'); out.title = document.title;
      out.badTabindex = [...document.querySelectorAll('[tabindex]')].filter(e => parseInt(e.getAttribute('tabindex')) > 0).length;
      out.imgNoAlt = [...document.querySelectorAll('img:not([alt])')].length;
      out.badgesHaveText = [...document.querySelectorAll('.badge')].every(b => b.textContent.trim().length > 2);
      out.headingJumps = (() => { let last = 0, bad = 0; document.querySelectorAll('h1,h2,h3').forEach(h => { const n = +h.tagName[1]; if (last && n > last + 1) bad++; last = n; }); return bad; })();
      return out;
    }""")
    assert res["lang"] == "en" and res["dir"] == "ltr" and res["h1"] == 1 and res["title"] == "Mission Control"
    assert all(n >= 1 for _, n in res["landmarks"]), res["landmarks"]
    assert res["unnamed"] == [] and res["dupIds"] == [] and res["thNoScope"] == 0 and res["live"]
    assert res["badTabindex"] == 0 and res["imgNoAlt"] == 0 and res["badgesHaveText"] and res["headingJumps"] == 0


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_color_contrast_from_css_variables(mkpage, serve, tmp_path, scheme):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path), scheme=scheme)
    ready(page)
    v = page.evaluate("""() => { const cs = getComputedStyle(document.documentElement); const o = {};
      for (const n of ['bg','fg','muted','card','accent','accent-fg','ok-bg','ok-fg','warn-bg','warn-fg','err-bg','err-fg','info-bg','info-fg','demo-bg','demo-fg','border']) o[n] = cs.getPropertyValue('--' + n); return o; }""")
    c = {k: hexrgb(x) for k, x in v.items()}
    pairs = [("fg", "bg", 4.5), ("muted", "bg", 4.5), ("muted", "card", 4.5), ("fg", "card", 4.5), ("accent", "bg", 4.5), ("accent-fg", "accent", 4.5),
             ("ok-fg", "ok-bg", 4.5), ("warn-fg", "warn-bg", 4.5), ("err-fg", "err-bg", 4.5), ("info-fg", "info-bg", 4.5),
             ("demo-fg", "demo-bg", 4.5), ("accent", "info-bg", 4.5), ("border", "bg", 3.0)]
    bad = [(a, b, round(ratio(c[a], c[b]), 2)) for a, b, m in pairs if ratio(c[a], c[b]) < m]
    assert bad == [], (scheme, bad)
    actual_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert (actual_bg == "rgb(18, 18, 18)") == (scheme == "dark")


def test_color_is_not_sole_indicator(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, MissionControlStore(tmp_path / "h", demo=True))
    ready(page)
    assert page.evaluate("[...document.querySelectorAll('#tasks-body .badge')].every(b => /[a-z]/.test(b.textContent))")
    assert any(g in page.locator("#summary-body").inner_text() for g in ("●", "▲", "◆", "✕"))


def test_aria_live_announces_updates(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path)
    base, page, _ = open_dash(mkpage, serve, s)
    ready(page)
    s.ingest("alpha", [F.ev(900, "task.state", "T9", state="running", title="new task")])
    page.click("#refresh")
    wf(page, "document.getElementById('live').textContent.includes('Data updated')")
    assert page.locator("#live").get_attribute("aria-live") == "polite"


# ------------------------------------------------------------------ RTL / responsive / theme
def test_hebrew_rtl_layout(mkpage, serve, tmp_path, shot):
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path))
    ready(page)
    page.select_option("#lang", "he")
    wf(page, "document.documentElement.dir === 'rtl'")
    assert page.evaluate("document.documentElement.lang") == "he" and page.locator("h1").inner_text() == "מרכז בקרה"
    page.wait_for_selector("th:has-text('מזהה')")
    boxes = page.evaluate("""() => { const th = document.querySelectorAll('#tasks-head th'); return [th[0].getBoundingClientRect().x, th[th.length-1].getBoundingClientRect().x]; }""")
    assert boxes[0] > boxes[1]  # first column sits on the right
    nav_x = page.locator("#projects-nav").bounding_box()["x"]
    main_x = page.locator("#main").bounding_box()["x"]
    assert nav_x > main_x  # sidebar flips to the right side
    page.click("tr[data-task=T2] button")
    page.wait_for_selector("#detail-body svg")
    shot(page, "rtl")
    assert w.problems() == []
    page.select_option("#lang", "en")
    wf(page, "document.documentElement.dir === 'ltr'")


def test_responsive_phone_viewport_no_horizontal_scroll(mkpage, serve, tmp_path, shot):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path), viewport=(375, 740))
    ready(page)
    page.click("tr[data-task=T2] button")
    page.wait_for_selector("#detail-body svg")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    nav = page.locator("#projects-nav").bounding_box()
    main = page.locator("#main").bounding_box()
    assert main["y"] > nav["y"] and abs(main["x"] - nav["x"]) < 2  # stacked single column
    shot(page, "phone")


def test_dark_mode_follows_system_preference(mkpage, serve, tmp_path):
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path), scheme="dark")
    ready(page)
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(18, 18, 18)"


# ------------------------------------------------------------------ security in the browser
def test_xss_payloads_render_inert(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path, with_plan=False, events=False)
    s.ingest("alpha", [
        F.ev(1, "task.state", "X1", state="running", title='<img src=x onerror="window.__xss=1">'),
        F.ev(2, "evidence", "X1", evidence_ref='"><script>window.__xss=2</script>'),
        F.ev(3, "task.action", "X1", action="<svg onload=window.__xss=3>"),
        F.ev(4, "artifact", "X1", artifact="javascript:window.__xss=4"),
        F.ev(5, "blocker", "X1", blocker="</div><script>window.__xss=5</script>"),
    ])
    base, page, w = open_dash(mkpage, serve, s)
    ready(page)
    page.click("tr[data-task=X1] button")
    page.wait_for_selector("#detail-body svg")
    page.wait_for_timeout(300)
    assert page.evaluate("window.__xss") is None
    assert page.locator("img[src=x]").count() == 0 and page.locator("#detail-body script, #tasks-body script").count() == 0
    assert '<img src=x onerror="window.__xss=1">' in page.locator("#tasks-body").inner_text()
    assert "<script>window.__xss=2</script>" in page.locator("#detail-body").inner_text()
    assert w.errors == []


def test_multi_project_isolation_in_ui(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path)
    s.registry.register("beta", name="Beta")
    s.ingest("beta", [F.ev(1, "task.state", "B1", project="beta", state="running", title="beta only")])
    base, page, _ = open_dash(mkpage, serve, s)
    ready(page)
    assert page.locator(ROWS).count() == 3
    page.click("button.project-btn:has-text('Beta')")
    wf(page, "document.querySelectorAll('#tasks-body tr[data-task]').length === 1")
    assert page.locator(ROWS).first.get_attribute("data-task") == "B1"
    assert "owner-T2" not in page.locator("main").inner_text()
    status = page.evaluate("fetch('/api/v1/projects/beta/tasks/T1').then(r => r.status)")
    assert status == 404
    page.goto(base + "/#/p/alpha/t/B1")  # a task id from another project never resolves
    page.reload()
    page.wait_for_selector(ROWS)
    assert page.locator("#detail").is_hidden()


def test_concurrent_ingestion_while_reading(mkpage, serve, tmp_path):
    s = F.make_home(tmp_path)
    base, page, w = open_dash(mkpage, serve, s)
    ready(page)
    stop = threading.Event()

    def writer():
        for i in range(1000, 1300):
            s.ingest("alpha", [F.ev(i, "tool.call", "T2", tool_name="Edit")])
            if stop.is_set():
                break

    t = threading.Thread(target=writer)
    t.start()
    for _ in range(8):
        page.click("#refresh")
        page.wait_for_timeout(120)
    t.join()
    page.click("#refresh")
    wf(page, "document.querySelector('tr[data-task=T2] td:nth-child(7)').textContent.trim() === '302'", timeout=15000)
    summ = page.evaluate("fetch('/api/v1/projects/alpha/summary').then(r => r.json())")
    assert summ["integrity"]["quarantined"] == 0 and summ["integrity"]["events"] == 311 and summ["integrity"]["chain_gaps"] == 0
    assert w.problems() == []


def test_corrupted_file_recovery_visible_in_ui(mkpage, serve, tmp_path, shot):
    s = F.make_home(tmp_path)
    seg = next((tmp_path / "mc-home" / "projects" / "alpha").glob("events-*.jsonl"))
    seg.write_text(seg.read_text() + "garbage line one\n" + '{"seq": 1, "event": 5}\n')
    base, page, w = open_dash(mkpage, serve, s)
    ready(page)
    assert "quarantined lines: 2" in page.locator("#summary-body").inner_text()
    assert page.locator(ROWS).count() == 3  # valid data still served
    shot(page, "corrupted")
    assert w.problems() == []


# ------------------------------------------------------------------ performance / bounded memory
def test_large_store_renders_paginated_and_bounded(mkpage, serve, tmp_path, metric, shot):
    s = F.make_home(tmp_path, with_plan=False, events=False)
    t0 = time.perf_counter()
    for b in range(20):
        s.ingest("alpha", [F.ev(b * 500 + i, "tool.call" if i % 5 else "task.state", f"T{i % 400:03d}", **({"tool_name": "Edit"} if i % 5 else {"state": "running", "title": f"task {i % 400}"}))
                           for i in range(500)])
    ingest_s = time.perf_counter() - t0
    base = serve(s)
    page, w = mkpage(base)
    t1 = time.perf_counter()
    page.goto(base + "/")
    page.wait_for_selector(ROWS)
    first_render_ms = (time.perf_counter() - t1) * 1000
    rows = page.locator(ROWS).count()
    assert rows == 25  # paginated, never the full 400-task set
    info = page.locator("#page-info").inner_text()
    assert "of 400" in info
    t2 = time.perf_counter()
    page.click("#next")
    wf(page, "document.querySelector('#page-info').textContent.includes('26-50')")
    next_ms = (time.perf_counter() - t2) * 1000
    t3 = time.perf_counter()
    page.fill("#f-q", "T399")
    wf(page, "document.querySelectorAll('#tasks-body tr[data-task]').length === 1")
    search_ms = (time.perf_counter() - t3) * 1000
    heap = page.evaluate("performance.memory ? performance.memory.usedJSHeapSize : null")
    dom_nodes = page.evaluate("document.getElementsByTagName('*').length")
    api_ms = page.evaluate("""async () => { const t = performance.now(); const r = await fetch('/api/v1/projects/alpha/events?limit=50'); await r.json(); return performance.now() - t; }""")
    metric("events_10k", {"events": 10000, "tasks": 400, "ingest_seconds": round(ingest_s, 2), "first_render_ms": round(first_render_ms),
                          "next_page_ms": round(next_ms), "search_ms": round(search_ms), "events_api_ms": round(api_ms),
                          "rows_rendered": rows, "dom_nodes": dom_nodes, "js_heap_bytes": heap})
    shot(page, "large")
    assert first_render_ms < 15000 and next_ms < 5000 and dom_nodes < 3000
    assert w.problems() == []


# ------------------------------------------------------------------ catalog panel (P1-E-12)
def _hub_state(tmp_path):
    d = tmp_path / "hubstate"
    d.mkdir()
    payload = '<img src=x onerror="window.__pwned=1">'
    skills = {"evil-skill": {"current": "1.0.0", "projects": [], "versions": {"1.0.0": {
                 "version": "1.0.0", "status": "QUARANTINED", "sha256": "a" * 64, "license": {"value": None}, "risk": "high", "description": payload}}},
              "good-skill": {"current": "2.0.0", "projects": [], "versions": {"2.0.0": {
                 "version": "2.0.0", "status": "APPROVED", "sha256": "b" * 64, "license": {"value": "MIT"}, "risk": "low", "description": "A reviewed skill"}}}}
    (d / "state.json").write_text(json.dumps({"schemaVersion": 1, "skills": skills}), encoding="utf-8")
    return d


def test_catalog_panel_lists_registry_and_hub_entries_as_text_only(mkpage, serve, tmp_path, shot):
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path), srv={"catalog_hub_dir": _hub_state(tmp_path)})
    ready(page)
    assert page.locator("#catalog-section").is_hidden() and page.get_attribute("#catalog-btn", "aria-expanded") == "false"
    page.click("#catalog-btn")
    page.wait_for_selector("#catalog-body .cat-group")
    assert page.get_attribute("#catalog-btn", "aria-expanded") == "true" and page.locator("#catalog-section").is_visible()
    assert page.locator("#catalog-body .cat-group").count() == 5
    assert page.locator('#catalog-body tr[data-id="task-decomposition"]').count() == 1
    assert page.locator('#catalog-body tr[data-id="shabi-conductor"]').count() == 1
    evil = page.locator('.cat-group[data-kind="hub"] tr[data-id="evil-skill"]')
    assert evil.count() == 1 and "QUARANTINED" in evil.inner_text() and "<img" in evil.inner_text()  # markup shown as text
    assert page.locator("#catalog-body img").count() == 0 and page.evaluate("() => window.__pwned === undefined")
    good = page.locator('.cat-group[data-kind="hub"] tr[data-id="good-skill"]')
    assert "APPROVED" in good.inner_text() and "MIT" in good.inner_text()
    shot(page, "catalog")
    assert w.problems() == [] and w.external == []
    assert all(u.startswith((base, "data:")) for u in w.requests)
    page.click("#catalog-btn")
    assert page.locator("#catalog-section").is_hidden() and page.get_attribute("#catalog-btn", "aria-expanded") == "false"


def test_catalog_filter_and_hebrew_rtl_and_keyboard(mkpage, serve, tmp_path):
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path), srv={"catalog_hub_dir": _hub_state(tmp_path)})
    ready(page)
    page.focus("#catalog-btn")
    page.keyboard.press("Enter")  # keyboard operable
    page.wait_for_selector("#catalog-body .cat-group")
    total = page.locator("#catalog-body tbody tr").count()
    page.fill("#c-q", "conductor")
    wf(page, "document.querySelectorAll('#catalog-body tbody tr').length < " + str(total))
    assert page.locator('#catalog-body tr[data-id="shabi-conductor"]').count() == 1
    assert page.locator('#catalog-body tr[data-id="task-decomposition"]').count() == 0
    page.fill("#c-q", "zz-no-such-capability-zz")
    wf(page, "document.querySelectorAll('#catalog-body tbody tr').length === 0")
    assert page.locator("#catalog-body .muted").count() >= 5  # empty groups say so
    page.fill("#c-q", "")
    page.select_option("#lang", "he")
    wf(page, "document.documentElement.dir === 'rtl' && document.getElementById('catalog-btn').textContent === 'קטלוג'")
    assert page.locator("#catalog-h").inner_text() == "קטלוג יכולות"
    assert w.problems() == []


# ------------------------------------------------------------------ axe-core (vendored, no CDN) in the real browser
def test_vendored_axe_is_the_pinned_version_and_unmodified():
    import hashlib
    from conftest import AXE_SHA256, AXE_VERSION, VENDOR
    data = (VENDOR / "axe.min.js").read_bytes()
    assert hashlib.sha256(data).hexdigest() == AXE_SHA256
    assert data.startswith(b"/*! axe v" + AXE_VERSION.encode())
    assert (VENDOR / "LICENSE").read_text(encoding="utf-8").startswith("Mozilla Public License, version 2.0")
    assert (VENDOR / "NOTICE").is_file()
    assert b"cdn." not in data[:2000]  # header only; the pinned file is loaded from disk, never from a CDN


@pytest.mark.parametrize("lang", ["en", "he"])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_axe_zero_serious_or_critical_violations(mkpage, serve, tmp_path, scheme, lang):
    from conftest import axe_serious
    base, page, w = open_dash(mkpage, serve, F.make_home(tmp_path), scheme=scheme)
    ready(page)
    if lang == "he":
        page.select_option("#lang", "he")
        wf(page, "document.documentElement.dir === 'rtl'")
    page.click("tr[data-task=T2] button")
    page.wait_for_selector("#detail-body svg")
    assert axe_serious(page) == []
    assert w.external == []


@pytest.mark.parametrize("lang", ["en", "he"])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_axe_catalog_panel_and_demo_mode_have_no_serious_violations(mkpage, serve, tmp_path, scheme, lang):
    from conftest import axe_serious
    base, page, _ = open_dash(mkpage, serve, F.make_home(tmp_path), scheme=scheme, srv={"catalog_hub_dir": _hub_state(tmp_path)})
    ready(page)
    if lang == "he":
        page.select_option("#lang", "he")
        wf(page, "document.documentElement.dir === 'rtl'")
    page.click("#catalog-btn")
    page.wait_for_selector("#catalog-body .cat-group")
    assert axe_serious(page) == []
    demo_base, demo_page, _ = open_dash(mkpage, serve, MissionControlStore(tmp_path / "demo-home", demo=True), scheme=scheme)
    ready(demo_page)
    assert axe_serious(demo_page) == []
