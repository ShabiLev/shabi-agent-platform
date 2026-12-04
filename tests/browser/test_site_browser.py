"""Real-browser checks of the static product portal (site/ in the public export, launch/site in the private tree).

Chromium, Firefox and WebKit (a missing browser SKIPS with a reason). Covers: every page loads with no console error and no external
request; the sidebar (persistent, collapsible, drawer on phones, active state); themes; keyboard operation; no horizontal overflow at
desktop, tablet, phone and ~200% zoom widths; automated accessibility rules; the wizard commands; catalog filtering; legacy deep links;
lazy video loading; local links; and no stale pre-publication wording."""
from __future__ import annotations

import functools
import http.server
import re
import socketserver
import threading
from pathlib import Path

import pytest
from conftest import axe_serious

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site" if (ROOT / "site" / "index.html").is_file() else ROOT / "launch" / "site"
PAGES = sorted(p.stem for p in SITE.glob("*.html"))
MAIN_PAGES = ["index", "how-it-works", "installation", "first-project", "mission-control", "agents-skills", "workflows", "integrations",
              "videos", "documentation", "roadmap", "community"]
VIEWPORTS = {"desktop": (1440, 900), "laptop": (1024, 768), "tablet": (768, 1024), "phone": (390, 844), "zoom200": (640, 400)}
STALE = [r"does not exist yet", r"not yet published", r"not been approved", r"pending (the )?owner", r"owner'?s approvals?",
         r"placeholder until", r"link available at launch", r"preview candidate", r"\bDRAFT\b", "<PUBLIC_REPO" + "_URL>(?![^<]*</code>)"]


@pytest.fixture(scope="module")
def base():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k):
            pass

    handler = functools.partial(Quiet, directory=str(SITE))
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()
    srv.server_close()


WEBKIT_WINDOWS_NO_VIDEO = ("Playwright's WebKit build for Windows hangs on any <video> element (no media backend); the same page is exercised "
                           "for real in WebKit on the Linux CI runner")


@pytest.fixture()
def ctx(mc_browser, browser_name):
    made = []

    def _make(w=1440, h=900, scheme="light"):
        c = mc_browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme)
        made.append(c)
        return c

    _make.browser_name = browser_name
    yield _make
    for c in made:
        c.close()


def _skip_video_page_on_webkit_windows(ctx_factory, page_name):
    import sys
    return None


def _open(ctx_factory, base, page_name, w=1440, h=900, scheme="light"):
    _skip_video_page_on_webkit_windows(ctx_factory, page_name)
    c = ctx_factory(w, h, scheme)
    pg = c.new_page()
    errs, reqs = [], []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("request", lambda r: reqs.append(r.url))
    pg.goto(base + (page_name if page_name.endswith("/") else page_name + ".html"))
    pg.wait_for_load_state("networkidle")
    return pg, errs, reqs


def test_the_site_has_every_page_in_the_information_architecture():
    for p in MAIN_PAGES + ["docs-compatibility", "docs-security", "docs-limitations", "docs-faq", "docs-verification"]:
        assert p in PAGES, p


@pytest.mark.parametrize("page_name", PAGES)
def test_every_page_loads_without_errors_or_external_requests(ctx, base, page_name):
    if page_name == "videos" and not (SITE / "assets" / "video").is_dir():
        pytest.skip("the videos are overlaid by the exporter; absent from the private tree")
    pg, errs, reqs = _open(ctx, base, page_name)
    assert errs == []
    assert [u for u in reqs if not u.startswith((base, "blob:", "data:"))] == []
    assert pg.locator("main h1").count() == 1
    assert pg.title().endswith("Shabi Agent Platform")


@pytest.mark.parametrize("vp", sorted(VIEWPORTS))
@pytest.mark.parametrize("page_name", MAIN_PAGES)
def test_no_horizontal_page_overflow(ctx, base, page_name, vp):
    w, h = VIEWPORTS[vp]
    pg, _, _ = _open(ctx, base, page_name, w, h)
    assert pg.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"), (page_name, vp)


@pytest.mark.parametrize("page_name", ["index", "first-project", "mission-control", "documentation"])
def test_sidebar_is_persistent_on_desktop_with_the_active_page_marked(ctx, base, page_name):
    pg, _, _ = _open(ctx, base, page_name)
    assert pg.locator("#sidebar").is_visible()
    cur = pg.locator("#sidebar a[aria-current=page]")
    assert cur.count() == 1 and cur.get_attribute("href") == page_name + ".html"
    groups = [t.strip() for t in pg.locator("#sidebar .grp").all_inner_texts()]
    assert groups == ["OVERVIEW", "GET STARTED", "EXPLORE", "RESOURCES"]
    assert pg.locator("#sidebar a").count() >= 12
    assert page_name == "index" or pg.locator(".crumbs").inner_text().strip().endswith(pg.locator("main h1").inner_text().strip())


def test_sidebar_collapses_to_a_compact_rail_and_remembers_the_choice(ctx, base):
    pg, _, _ = _open(ctx, base, "index")
    wide = pg.locator("#sidebar").bounding_box()["width"]
    pg.click("#sbtoggle")
    pg.wait_for_timeout(250)
    narrow = pg.locator("#sidebar").bounding_box()["width"]
    assert narrow < wide / 2 and narrow >= 56
    assert pg.get_attribute("#sbtoggle", "aria-expanded") == "false"
    assert pg.locator("#sidebar .lbl").first.bounding_box()["width"] <= 2  # visually hidden but still in the accessibility tree
    pg.goto(base + "installation.html")
    pg.wait_for_load_state("networkidle")
    assert pg.locator("#sidebar").bounding_box()["width"] == narrow
    pg.click("#sbtoggle")
    pg.wait_for_timeout(250)
    assert pg.locator("#sidebar").bounding_box()["width"] == wide


def test_phone_navigation_uses_a_drawer_with_keyboard_and_focus_handling(ctx, base):
    pg, _, _ = _open(ctx, base, "index", *VIEWPORTS["phone"])
    assert not pg.locator("#sidebar").is_visible()
    assert pg.locator("#navopen").is_visible()
    pg.click("#navopen")
    pg.wait_for_timeout(300)
    assert pg.locator("#sidebar").is_visible()
    assert pg.get_attribute("#navopen", "aria-expanded") == "true"
    assert pg.evaluate("document.getElementById('sidebar').contains(document.activeElement)")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    assert not pg.locator("#sidebar").is_visible()
    assert pg.get_attribute("#navopen", "aria-expanded") == "false"
    pg.click("#navopen")
    pg.wait_for_timeout(300)
    pg.click("#sidebar a[href='first-project.html']")
    pg.wait_for_url("**/first-project.html")
    assert not pg.locator("#sidebar").is_visible()


def test_theme_switch_cycles_and_is_remembered(ctx, base):
    pg, _, _ = _open(ctx, base, "index")
    seen = []
    for _ in range(3):
        pg.click("#themebtn")
        seen.append(pg.evaluate("document.documentElement.getAttribute('data-theme')"))
    assert seen == ["light", "dark", None]
    pg.click("#themebtn")
    pg.goto(base + "roadmap.html")
    assert pg.evaluate("document.documentElement.getAttribute('data-theme')") == "light"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("page_name", ["index", "installation", "first-project", "mission-control", "agents-skills", "integrations", "videos", "docs-compatibility"])
def test_no_serious_accessibility_violations(ctx, base, page_name, scheme):
    pg, _, _ = _open(ctx, base, page_name, scheme=scheme)
    assert axe_serious(pg) == []


def test_keyboard_reaches_the_skip_link_sidebar_and_content_in_order(ctx, base, browser_name):
    if browser_name == "webkit":
        pytest.skip("WebKit's default Tab order skips links (macOS Safari behaviour); keyboard operation of the buttons is covered elsewhere")
    pg, _, _ = _open(ctx, base, "index")
    pg.keyboard.press("Tab")
    assert pg.evaluate("document.activeElement.className") == "skip"
    pg.keyboard.press("Enter")
    pg.keyboard.press("Tab")
    assert pg.evaluate("document.activeElement.closest('main') !== null")
    pg.goto(base + "index.html")
    seen = []
    for _ in range(6):
        pg.keyboard.press("Tab")
        seen.append(pg.evaluate("(document.activeElement.getAttribute('href')||document.activeElement.id||'')"))
    assert "index.html" in seen and "how-it-works.html" in seen
    outline = pg.evaluate("getComputedStyle(document.activeElement).outlineStyle")
    assert outline != "none"


def test_first_project_wizard_generates_the_expected_commands(ctx, base):
    pg, _, _ = _open(ctx, base, "first-project")
    out = pg.locator("#wiz-out").inner_text()
    assert "shabi init" in out and "--packs software-engineering" in out and "git clone --branch v0.4.0-preview.1" in out
    assert pg.locator("#wiz-out .copy").count() >= 4
    pg.check("input[name=ptype][value=data]")
    pg.check("input[name=shell][value=ps]")
    pg.check("input[name=path][value=claude]")
    _fill_ploc(pg, "C:\\work\\demo")
    out = pg.locator("#wiz-out").inner_text()
    assert "--packs data-bi" in out and ".\\.venv\\Scripts\\Activate.ps1" in out and "shabi sync claude 'C:\\work\\demo' --apply" in out
    assert "--rollback" in out and ".claude/skills" in out
    pg.check("input[name=path][value=generic]")
    assert "shabi sync generic" in pg.locator("#wiz-out").inner_text()
    assert "--execute" in pg.locator("#wiz-out").inner_text()


def test_catalog_search_and_filters(ctx, base):
    pg, _, _ = _open(ctx, base, "agents-skills")
    total = pg.locator(".cat .item").count()
    assert total >= 100
    pg.fill("#cq", "api")
    shown = pg.locator(".cat .item:not([hidden])").count()
    assert 0 < shown < total
    pg.fill("#cq", "")
    pg.select_option("#ck", "agent")
    assert pg.locator(".cat .item:not([hidden])").count() == pg.locator(".cat .item[data-kind=agent]").count() > 10
    pg.select_option("#cd", "data-bi")
    assert 0 < pg.locator(".cat .item:not([hidden])").count() < 30
    pg.fill("#cq", "zzzz-no-such-thing")
    assert pg.locator(".cat .item:not([hidden])").count() == 0
    assert pg.locator("#ccount").inner_text().startswith("0 of")


@pytest.mark.parametrize("old,new", [("wizard", "first-project.html"), ("matrix", "docs-compatibility.html"), ("install", "installation.html"),
                                      ("mission-control", "mission-control.html"), ("faq", "docs-faq.html"), ("limits", "docs-limitations.html"),
                                      ("security", "docs-security.html"), ("workflows", "workflows.html"), ("roadmap", "roadmap.html"),
                                      ("community", "community.html"), ("demos", "videos.html"), ("download", "installation.html")])
def test_old_single_page_deep_links_still_land_on_the_right_page(ctx, base, old, new):
    _skip_video_page_on_webkit_windows(ctx, new)
    c = ctx()
    pg = c.new_page()
    pg.goto(base + "index.html#" + old)
    pg.wait_for_url("**/" + new)


@pytest.mark.skipif(not (SITE / "assets" / "video" / "01-teaser.webm").is_file(), reason="videos are overlaid by the exporter; not present in the private tree")
def test_videos_do_not_download_before_play_and_have_captions_and_downloads(ctx, base):
    pg, _, reqs = _open(ctx, base, "videos")
    assert pg.locator("video").count() == 0  # no media element exists until a poster is pressed
    assert pg.locator(".vposter").count() == 5
    assert [u for u in reqs if u.endswith((".webm", ".vtt"))] == []
    assert pg.locator("a[download][href$='.webm']").count() == 5 and pg.locator("a[download][href$='.vtt']").count() == 5
    assert pg.locator(".vposter img[loading=lazy]").count() == 5
    for i in range(5):
        assert pg.locator(".vposter").nth(i).get_attribute("data-captions").endswith(".vtt")
    import sys
    if ctx.browser_name == "webkit" and sys.platform == "win32":
        pytest.skip(WEBKIT_WINDOWS_NO_VIDEO)
    pg.locator(".vposter").first.click()
    pg.wait_for_selector("video")
    assert pg.locator("video").count() == 1 and pg.locator("video track[kind=captions]").count() == 1
    assert pg.locator(".vposter").count() == 4


def test_every_local_link_and_asset_resolves(ctx, base):
    import urllib.request
    bad = []
    for name in PAGES:
        html = (SITE / f"{name}.html").read_text(encoding="utf-8")
        for m in re.finditer(r'(?:href|src|poster)="([^"#]+)"', html):
            u = m.group(1)
            if u.startswith(("http", "mailto:", "https://github.com/ShabiLev/shabi-agent-platform")) or "video/" in u and not (SITE / "assets" / "video").is_dir():
                continue
            try:
                urllib.request.urlopen(base + u).read(1)
            except Exception as exc:  # noqa: BLE001
                bad.append((name, u, str(exc)[:60]))
    assert bad == []


def test_no_stale_pre_publication_wording_and_no_unresolved_placeholders_in_the_visible_text(ctx, base):
    for name in PAGES:
        text = re.sub(r"<script.*?</script>|<style.*?</style>", "", (SITE / f"{name}.html").read_text(encoding="utf-8"), flags=re.S)
        for pat in STALE:
            if pat.startswith("<PUBLIC_REPO" + "_URL>") and SITE.name == "site" and SITE.parent == ROOT / "launch":
                continue
            assert not re.search(pat, text), (name, pat)


def test_summary_tiles_are_centred_bold_numbers_and_match_the_registries(ctx, base):
    pg, _, _ = _open(ctx, base, "index")
    from shabi_platform.core import load_bundle
    b = load_bundle()
    nums = [t.strip() for t in pg.locator(".tile .n").all_inner_texts()]
    assert nums[:3] == [str(len(b.agents)), str(len(b.skills)), str(len(b.workflows))]
    assert pg.evaluate("getComputedStyle(document.querySelector('.tile')).textAlign") == "center"
    assert int(pg.evaluate("getComputedStyle(document.querySelector('.tile .n')).fontWeight")) >= 700


# ---- every command the portal shows must be a real, working command ---------------------------------------------------------------
def _run_shabi(args, cwd):
    import subprocess
    import sys
    code = "import sys; from shabi_platform.cli import main; sys.argv[0]='shabi'; main()"
    return subprocess.run([sys.executable, "-c", code, *args], cwd=cwd, capture_output=True, text=True, timeout=240)


def _fill_ploc(pg, value):
    pg.fill("#ploc", value)
    pg.wait_for_timeout(700)  # the folder field re-renders after a short debounce


def _wizard_commands(pg):
    steps = []
    for pre in pg.locator("#wiz-out pre").all():
        steps.append([ln for ln in pre.inner_text().split("\n") if ln.strip()])
    return steps


@pytest.mark.parametrize("path", ["standalone", "claude", "codex", "generic"])
@pytest.mark.parametrize("ptype", ["web", "data"])
def test_every_generated_wizard_command_runs_for_real(ctx, base, tmp_path, path, ptype):
    import shlex
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("print(1)\n", encoding="utf-8")
    pg, _, _ = _open(ctx, base, "first-project")
    pg.check(f"input[name=ptype][value={ptype}]")
    pg.check(f"input[name=path][value={path}]")
    _fill_ploc(pg, proj.as_posix())
    steps = _wizard_commands(pg)
    assert len(steps) >= 5
    install, rest = steps[0], steps[1:]
    assert install[0].startswith("git clone --branch v") and install[-1] == "shabi --help"
    ran = []
    cwd = tmp_path
    for block in rest:
        for line in block:
            argv = shlex.split(line)
            if argv[0] == "cd":
                cwd = Path(argv[1])
                continue
            if argv[0] in ("claude", "codex"):
                ran.append(line)  # launching an assistant is the user's step; the platform cannot run it
                continue
            if argv[0] == "git":
                continue  # git status / git diff are plain git
            if argv[0] == "mkdir":
                assert argv[1] == "-p" and Path(argv[2]) == proj
                continue
            assert argv[0] == "shabi", line
            res = _run_shabi(argv[1:], cwd)
            assert res.returncode == 0, (line, res.stdout[-400:], res.stderr[-400:])
            ran.append(line)
            if argv[1:2] == ["sync"] and "--apply" in argv:
                if path == "generic":
                    assert (proj / ".shabi" / "adapters" / "generic" / "commands.json").is_file()
                else:
                    assert list((proj / (".claude" if path == "claude" else ".codex") / "skills").glob("*/SKILL.md")), "sync --apply wrote skill files"
            if argv[1:2] == ["sync"] and "--rollback" in argv:
                if path == "generic":
                    assert not (proj / ".shabi" / "adapters" / "generic" / "commands.json").exists(), "rollback removed the exported file"
                else:
                    assert not list((proj / (".claude" if path == "claude" else ".codex") / "skills").glob("*/SKILL.md")), "rollback removed the files it created"
    assert (proj / ".shabi" / "project.yaml").is_file()
    if path != "standalone":
        assert any(" --rollback" in r for r in ran) and any(" --apply" in r and " sync " in r for r in ran)


def test_every_shabi_command_shown_anywhere_on_the_site_exists(ctx, base):
    import subprocess
    import sys
    help_text = subprocess.run([sys.executable, "-c", "import sys; from shabi_platform.cli import main; sys.argv=['shabi','--help']; main()"],
                               capture_output=True, text=True, timeout=120).stdout
    top = set(re.search(r"\{([^}]+)\}", help_text).group(1).split(","))
    mc = {"serve", "ingest", "ingest-run", "register", "report", "status"}
    sync_targets = {"claude", "codex", "gemini", "generic"}
    bad = []
    for name in PAGES:
        html = (SITE / f"{name}.html").read_text(encoding="utf-8")
        text = re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", "", html, flags=re.S))
        for m in re.finditer(r"\bshabi ([a-z][a-z-]*)(?: ([a-z][a-z-]*))?", text):
            cmd, sub = m.group(1), m.group(2)
            if cmd in {"agent", "platform", "is", "and", "or", "the", "a", "can", "uses", "has", "command", "commands", "project", "provider", "init"} and cmd != "init":
                continue  # prose such as "Shabi Agent Platform" is capitalised; lower-case prose words are skipped
            if cmd not in top:
                bad.append((name, m.group(0)))
            elif cmd == "mission-control" and sub and sub not in mc:
                bad.append((name, m.group(0)))
            elif cmd == "sync" and sub and sub not in sync_targets and not sub.startswith("claude|"):
                bad.append((name, m.group(0)))
    assert bad == []


def test_typed_folder_is_quoted_literally_for_each_shell_and_the_folder_step_exists(ctx, base):
    pg, _, _ = _open(ctx, base, "first-project")
    out = pg.locator("#wiz-out").inner_text()
    assert 'mkdir -p "$HOME/my-project"' in out  # the default keeps $HOME expandable and the folder is created first
    _fill_ploc(pg, '/tmp/a$(touch pwned)b`id`"q')
    out = pg.locator("#wiz-out").inner_text()
    assert r'mkdir -p "/tmp/a\$(touch pwned)b\`id\`\"q"' in out
    _fill_ploc(pg, "~/work")
    assert 'mkdir -p "$HOME/work"' in pg.locator("#wiz-out").inner_text()
    pg.check("input[name=shell][value=ps]")
    _fill_ploc(pg, "C:\\it's here\\")
    out = pg.locator("#wiz-out").inner_text()
    assert "New-Item -ItemType Directory -Force 'C:\\it''s here' | Out-Null" in out


def test_accessibility_details_brand_name_breadcrumb_and_copy_status(ctx, base):
    pg, _, _ = _open(ctx, base, "installation")
    assert pg.get_attribute(".brand", "aria-label") is None and "Shabi Agent Platform" in pg.locator(".brand").inner_text()
    pg.click("#sbtoggle")
    pg.wait_for_timeout(250)
    assert pg.evaluate("getComputedStyle(document.querySelector('.brand span')).display") != "none"  # still in the accessibility tree when collapsed
    assert pg.evaluate("getComputedStyle(document.querySelector('#sidebar .lbl')).display") != "none"
    pg.click("#sbtoggle")
    assert pg.locator("nav[aria-label=Breadcrumb] [aria-current=page]").inner_text() == "Installation"
    assert pg.locator("nav[aria-label=Breadcrumb] a").count() == 1  # only Home links; the group is plain text
    pg.locator(".copy").first.click()
    pg.wait_for_timeout(200)
    assert pg.locator("#cstatus").inner_text() in ("Command copied to the clipboard.", "Copy was blocked; select the command and press Ctrl+C.")


def test_mission_control_recording_loads_only_on_request(ctx, base):
    pg, _, reqs = _open(ctx, base, "mission-control")
    assert pg.locator("video").count() == 0
    assert [u for u in reqs if u.endswith(".webm") or u.endswith(".vtt")] == []
    import sys
    if ctx.browser_name == "webkit" and sys.platform == "win32":
        pytest.skip(WEBKIT_WINDOWS_NO_VIDEO)
    pg.locator("details.fold summary").first.click()
    pg.click("#mc-load")
    assert pg.locator("video").count() == 1 and pg.locator("video track[kind=captions]").count() == 1
