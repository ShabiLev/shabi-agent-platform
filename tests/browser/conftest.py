"""Real-browser fixtures for Mission Control. Auto-skips (with a reason) when playwright or Chromium is unavailable."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mc_fixtures as F  # noqa: E402

from shabi_platform.mission_control.server import make_server, serve_in_thread  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / ".mc-shots"
EVIDENCE = ROOT / "docs" / "release" / "v0.4.0" / "evidence" / "mission-control-browser.json"
RESULTS: dict = {"tests": {}, "metrics": {}, "browsers": {}, "nav_retries": []}
BROWSER_NAMES = ("chromium", "firefox", "webkit")
VENDOR = Path(__file__).resolve().parent / "vendor"
# Vendored axe-core (MPL-2.0), exact pin from the npm registry tarball; see docs/release/v0.4.0/intake/axe-core.md. NEVER loaded from a CDN.
AXE_VERSION = "4.14.0"
AXE_SHA256 = "20c09fe157a8a34a30e241aaa1fcdade657734f08ab379ecfbeb7d45cc46e878"


def pytest_addoption(parser):
    parser.addoption("--browser-name", action="store", default="all", choices=(*BROWSER_NAMES, "all"),
                     help="browser(s) for the Mission Control tests: chromium|firefox|webkit|all (default all; browsers that are not "
                          "installed locally SKIP with a reason -- CI runs one matrix job per browser)")


def pytest_generate_tests(metafunc):
    if "mc_browser" in metafunc.fixturenames:
        sel = metafunc.config.getoption("--browser-name")
        metafunc.parametrize("browser_name", BROWSER_NAMES if sel == "all" else (sel,), scope="session")


def pytest_collection_modifyitems(items):
    for it in items:
        if "tests/browser" in str(it.fspath).replace("\\", "/"):
            it.add_marker(pytest.mark.browser)


@pytest.fixture(scope="session")
def _pw():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright package is not installed (pip install -e '.[browser]')")
    p = sync_playwright().start()
    yield p
    p.stop()


@pytest.fixture(scope="session")
def browser(_pw):
    try:
        b = _pw.chromium.launch()
    except Exception as exc:  # browser binary missing or revision mismatch
        pytest.skip(f"Chromium is not available to playwright ({str(exc).splitlines()[0][:160]}); run 'playwright install chromium'")
    RESULTS["browser"] = {"name": "chromium", "version": b.version}
    yield b
    b.close()


@pytest.fixture(scope="session")
def mc_browser(_pw, browser_name):
    """The browser the Mission Control tests run on (parametrized by --browser-name). Missing binaries SKIP with a reason, never silently pass."""
    try:
        b = getattr(_pw, browser_name).launch()
    except Exception as exc:  # browser binary missing or revision mismatch
        pytest.skip(f"{browser_name} is not available to playwright locally ({str(exc).splitlines()[0][:140]}); "
                    f"CI installs it with 'playwright install --with-deps {browser_name}' -- local run does not establish {browser_name} behaviour")
    RESULTS["browsers"][browser_name] = b.version
    if browser_name == "chromium":
        RESULTS["browser"] = {"name": "chromium", "version": b.version}
    yield b
    b.close()


def axe_source() -> str:
    data = (VENDOR / "axe.min.js").read_bytes()
    got = hashlib.sha256(data).hexdigest()
    assert got == AXE_SHA256, f"vendored axe.min.js was modified: sha256 {got} != pinned {AXE_SHA256}"
    return data.decode("utf-8")


def axe_serious(page, *, selector=None) -> list[dict]:
    """Serious/critical axe-core violations (with selectors) via shabi_platform.browser.a11y.run_axe and the hash-pinned vendored copy."""
    from shabi_platform.browser.a11y import load_axe_source, run_axe
    res = run_axe(page, load_axe_source(VENDOR / "axe.min.js", AXE_SHA256), selector=selector)
    assert res["engine"] == f"axe-core {AXE_VERSION}", res["engine"]
    return res["violations"]


@pytest.fixture
def serve():
    started = []

    def _serve(store, **kw):
        h = make_server(store, port=0, **kw)
        serve_in_thread(h)
        started.append(h)
        return f"http://127.0.0.1:{h.server_address[1]}"

    yield _serve
    for h in started:
        h.shutdown()
        h.server_close()


_SHOT_CSP = "Refused to apply a stylesheet because its hash, its nonce, or"


class Watch:
    def __init__(self, page, base):
        self.base = base
        self.console, self.errors, self.failed, self.requests, self.csp = [], [], [], [], []
        self.external = []
        page._mc_shooting = False
        page.on("console", lambda m: None if (page._mc_shooting and m.type == "error" and m.text.startswith(_SHOT_CSP)) else self.console.append((m.type, m.text)))
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("requestfailed", lambda r: self.failed.append((r.url, r.failure)))
        page.on("request", lambda r: self.requests.append(r.url))
        page.on("response", lambda r: self.failed.append((r.url, r.status)) if r.status >= 400 and "/api/v1/" not in r.url else None)

    def problems(self):
        bad = [c for c in self.console if c[0] in ("error", "warning")]
        return bad + self.errors + [f for f in self.failed if "expected-abort" not in str(f)]


@pytest.fixture
def mkpage(mc_browser):
    browser = mc_browser
    ctxs = []

    def _mk(base, *, viewport=(1200, 900), scheme="light", abort_external=True):
        ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, color_scheme=scheme, accept_downloads=True)
        ext = []

        def gate(route):
            u = route.request.url
            if u.startswith(("http://127.0.0.1", "http://localhost", "data:", "blob:")):
                route.continue_()
            else:
                ext.append(u)
                route.abort()

        if abort_external:
            ctx.route("**/*", gate)
        page = ctx.new_page()
        # Firefox (Playwright 1.62) drops the context-level colour-scheme emulation when it navigates to a page served with
        # Cross-Origin-Opener-Policy: same-origin (the dashboard sends it; reproduced with a bare http.server). Re-apply the
        # same emulation after every goto so the engine really renders the requested scheme. Chromium/WebKit: a no-op.
        _goto = page.goto
        inflight: set[str] = set()
        page.on("request", lambda rq: inflight.add(rq.url))
        page.on("requestfinished", lambda rq: inflight.discard(rq.url))
        page.on("requestfailed", lambda rq: inflight.discard(rq.url))

        def goto(url, **kw):
            try:
                r = _goto(url, **kw)
            except Exception as exc:  # noqa: BLE001 - only a navigation TIMEOUT is retried, once, and always recorded
                if type(exc).__name__ != "TimeoutError":
                    raise
                rec = {"browser": browser_name_of(page), "url": url.split("?")[0][-80:], "in_flight": sorted(inflight)[:10],
                       "first_error": str(exc).splitlines()[0][:160]}
                RESULTS["nav_retries"].append(rec)
                print("NAVIGATION TIMEOUT (retrying once; recorded in the evidence):", json.dumps(rec, sort_keys=True))
                inflight.clear()
                try:
                    _goto("about:blank", timeout=10000)
                except Exception:  # noqa: BLE001
                    pass
                r = _goto(url, **kw)  # a second timeout propagates and fails the test
            page.emulate_media(color_scheme=scheme)
            return r
        page.goto = goto
        w = Watch(page, base)
        w.external = ext
        ctxs.append(ctx)
        return page, w

    yield _mk
    for c in ctxs:
        c.close()


def browser_name_of(page) -> str:
    try:
        return page.context.browser.browser_type.name
    except Exception:  # noqa: BLE001
        return "unknown"


@pytest.fixture
def shot(request):
    def _s(page, name):
        SHOTS.mkdir(exist_ok=True)
        # WebKit's screenshot path injects a stylesheet into the page; the strict style-src 'self' CSP refuses it and WebKit logs a
        # console error. That message is produced by the screenshot harness, not by the product, so it is ignored ONLY while a
        # screenshot is in flight (a real CSP violation from app code at any other time still fails the zero-console-errors gates).
        page._mc_shooting = True
        try:
            page.screenshot(path=str(SHOTS / f"{request.node.name}-{name}.png"), full_page=True)
            page.wait_for_timeout(150)
        finally:
            page._mc_shooting = False
    return _s


@pytest.fixture
def metric():
    def _m(key, value):
        RESULTS["metrics"][key] = value
    return _m


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    if "tests/browser" in str(item.fspath).replace("\\", "/") and (rep.when == "call" or (rep.when == "setup" and rep.skipped)):
        from check_evidence import attribute_browser
        cs = getattr(item, "callspec", None)
        bn = attribute_browser(cs.params if cs else None, item.config.getoption("--browser-name"))
        RESULTS["tests"][item.name] = {"outcome": rep.outcome, "seconds": round(rep.duration, 3), "browser": bn}
        if rep.skipped:
            RESULTS["tests"][item.name]["skip_reason"] = str(rep.longrepr[-1] if isinstance(rep.longrepr, tuple) else rep.longrepr)[:200]


def _head():
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def evidence_path(name: str) -> Path:
    return EVIDENCE if name == "chromium" else EVIDENCE.with_name(f"mission-control-browser-{name}.json")


def pytest_sessionfinish(session, exitstatus):
    if os.environ.get("SHABI_MC_WRITE_EVIDENCE") != "1" or not RESULTS["tests"]:
        return
    try:
        from importlib.metadata import version
        pwv = version("playwright")
    except Exception:
        pwv = "unknown"
    for name, bver in RESULTS["browsers"].items():  # one evidence file per browser that actually launched
        tests = {k: v for k, v in RESULTS["tests"].items() if v["browser"] == name}
        doc = {"schema": "shabi-mission-control-browser-evidence/1", "generated_at": F.ts(), "platform": platform.platform(), "python": platform.python_version(),
               "playwright": pwv, "browser": {"name": name, "version": bver}, "axe_core": AXE_VERSION, "head_sha": _head(),
               "summary": {k: sum(1 for t in tests.values() if t["outcome"] == k) for k in ("passed", "failed", "skipped")},
               "metrics": RESULTS["metrics"] if name == "chromium" else {}, "tests": tests,
               "navigation_retries": [r for r in RESULTS["nav_retries"] if r.get("browser") == name],
               "note": "Produced by tests/browser against the real localhost server and a real event store; screenshots are not committed."}
        from check_evidence import seal  # same directory; records content_sha256 so a hand-edited file fails the CI gate
        seal(doc)
        path = evidence_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
