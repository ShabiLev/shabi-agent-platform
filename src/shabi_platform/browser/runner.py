"""Typed scenario runner on top of the existing Playwright dependency (no new framework).

Safety model: each (browser, viewport) run gets a fresh ephemeral context (no shared profile, no storage state, service workers
blocked, no permissions); every request is gated: only data:/blob:/about:, the served loopback origin and allowlisted loopback hosts are
continued, everything else is aborted and reported. No CDP sessions are opened. Evidence never contains cookies or headers."""
from __future__ import annotations

import functools
import hashlib
import json
import platform
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from . import a11y, visual
from .redact import redact_text, redact_url
from .scenario import ScenarioError

PASS, FAIL, NOT_VERIFIED, PARTIAL = "PASS", "FAIL", "NOT_VERIFIED", "PARTIAL"

# Chromium paths that BYPASS Playwright's request routing: WebRTC (UDP/STUN can reach non-allowlisted hosts and leak the
# local IP) and DNS prefetch / preconnect. Unknown switches are ignored by Chromium, so listing both spellings is safe.
CHROMIUM_ARGS = [
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--dns-prefetch-disable",
    "--disable-features=NetworkPrediction,PreconnectToSearch,WebRtcHideLocalIpsWithMdns",
    "--disable-background-networking",
]


class _Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):  # silence
        pass

    def do_GET(self):
        if self.path.split("?")[0] == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


class Site:
    """Loopback-only static server for ``target.dir`` (ephemeral port, torn down after the run)."""

    def __init__(self, root: Path):
        self.root = root
        handler = functools.partial(_Handler, directory=str(root))
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


def _confine(sc: dict, rel: str) -> Path:
    base = Path(sc["_path"]).parent.resolve()
    p = (base / rel).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        raise ScenarioError(f"target path {rel!r} escapes the scenario directory") from None
    return p


def _versions(pw, browsers: dict) -> dict:
    try:
        from importlib.metadata import version
        pwv = version("playwright")
    except Exception:
        pwv = "unknown"
    return {"playwright": pwv, "browsers": browsers, "python": platform.python_version(), "platform": platform.platform()}


def run_scenario(sc: dict, *, evidence_dir, baseline_root=None, pw=None, update_only: bool = False) -> dict[str, Any]:
    """Run the scenario for every declared browser x viewport and write evidence. Returns the evidence document."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ScenarioError("playwright is not installed (pip install -e '.[browser]')") from None
    evidence_dir = Path(evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    own = pw is None
    pw_ctx = sync_playwright().start() if own else pw
    site: Site | None = None
    try:
        t = sc["target"]
        root: Path | None = None
        if "dir" in t:
            root = _confine(sc, t["dir"])
            if not root.is_dir():
                raise ScenarioError(f"target dir not found: {t['dir']}")
            site = Site(root).__enter__()
            base = f"http://127.0.0.1:{site.port}"
            origins = {("127.0.0.1", site.port)}
        elif "file" in t:
            f = _confine(sc, t["file"])
            if not f.is_file():
                raise ScenarioError(f"target file not found: {t['file']}")
            root = f.parent
            base = root.as_uri()
            origins = set()
        else:
            u = urlsplit(t["url"])
            base = f"{u.scheme}://{u.netloc}"
            origins = {(u.hostname, u.port or (443 if u.scheme == "https" else 80))}
        from .scenario import parse_allowed_host
        for h in sc["allowed_hosts"]:
            origins.add(parse_allowed_host(h))  # explicit ports only: there is no any-port entry
        results: list[dict] = []
        files: dict[str, str] = {}
        shots_for_baseline: dict[str, Path] = {}
        browser_versions: dict[str, str] = {}
        for bname in sc["browsers"]:
            try:
                browser = getattr(pw_ctx, bname).launch(headless=True, **({"args": list(CHROMIUM_ARGS)} if bname == "chromium" else {}))
            except Exception as exc:
                msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                why = f"browser executable is not installed (playwright install {bname})" if "doesn't exist" in msg else redact_text(msg.split(" at ")[0], 140)
                reason = f"{bname} is not available to Playwright here ({why}); not run"
                for vp in sc["viewports"]:
                    results.append({"browser": bname, "viewport": vp["name"], "status": NOT_VERIFIED, "reason": reason})
                continue
            browser_versions[bname] = browser.version
            try:
                for vp in sc["viewports"]:
                    res = _run_one(sc, browser, bname, vp, base, root, origins, evidence_dir, baseline_root, update_only)
                    results.append(res)
                    for s in res.get("screenshots", []):
                        files[s["file"]] = s["sha256"]
                        if s.get("_path"):
                            shots_for_baseline[s["key"]] = Path(s.pop("_path"))
                        s.pop("_path", None)
            finally:
                browser.close()
        statuses = [r["status"] for r in results]
        overall = FAIL if FAIL in statuses else (PARTIAL if NOT_VERIFIED in statuses else PASS)
        doc = {"schema": "shabi-browser-evidence/1", "scenario": {"id": sc["id"], "version": sc["version"], "sha256": sc["_sha256"]},
               "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "status": overall, "versions": _versions(pw_ctx, browser_versions),
               "isolation": "fresh ephemeral browser context per run; no shared profile/storage; service workers blocked; no permissions; no CDP session",
               "redaction": "cookies, headers, request/response bodies and form values are never recorded; URLs/console text are redacted",
               "results": results, "files": files, "_shots": {k: str(v) for k, v in shots_for_baseline.items()}}
        out = {k: v for k, v in doc.items() if k != "_shots"}
        (evidence_dir / "evidence.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return doc
    finally:
        if site:
            site.__exit__()
        if own:
            pw_ctx.stop()


def _run_one(sc, browser, bname, vp, base, root, origins, evidence_dir: Path, baseline_root, update_only) -> dict:
    timeout = sc["timeout_ms"]
    checks = sc["checks"]
    key_prefix = f"{bname}-{vp['name']}"
    blocked: list[str] = []
    console: list[tuple[str, str]] = []
    page_errors: list[str] = []
    net_failed: list[str] = []
    steps_log: list[dict] = []
    status = PASS
    t0 = time.time()
    ctx = browser.new_context(viewport={"width": vp["width"], "height": vp["height"]}, color_scheme=sc["color_scheme"], locale=sc["locale"],
                              accept_downloads=False, service_workers="block", permissions=[], java_script_enabled=True, ignore_https_errors=False)

    def allowed(u: str) -> bool:
        try:
            p = urlsplit(u)
            pport = p.port
        except ValueError:
            return False  # malformed URL / port out of range: never continue it
        if p.scheme in ("data", "blob", "about"):
            return True
        if p.scheme in ("http", "https"):
            if "@" in p.netloc or "\\" in u.split("?")[0].split("#")[0]:
                return False  # userinfo / backslash host-confusion
            port = pport or (443 if p.scheme == "https" else 80)
            return (p.hostname, port) in origins
        if p.scheme == "file" and root is not None:
            try:
                Path(url2pathname(unquote(p.path))).resolve().relative_to(root.resolve())
                return True
            except (ValueError, OSError):
                return False
        return False

    def gate(route):
        u = route.request.url
        if allowed(u):
            route.continue_()
        else:
            blocked.append(redact_url(u))
            route.abort("blockedbyclient")

    ctx.route("**/*", gate)
    try:
        ctx.route_web_socket("**/*", lambda ws: ws.close())
    except Exception:  # older playwright
        pass
    page = ctx.new_page()
    page.set_default_timeout(timeout)
    page.set_default_navigation_timeout(timeout)
    page.on("console", lambda m: console.append((m.type, redact_text(m.text))))
    page.on("pageerror", lambda e: page_errors.append(redact_text(str(e))))
    page.on("requestfailed", lambda r: net_failed.append(f"{redact_url(r.url)} {redact_text(str(r.failure))}") if "BLOCKED_BY_CLIENT" not in str(r.failure) else None)
    page.on("response", lambda r: net_failed.append(f"{redact_url(r.url)} HTTP {r.status}") if r.status >= 400 else None)
    shots: list[dict] = []
    check_results: dict[str, Any] = {}
    try:
        for i, st in enumerate(sc["steps"]):
            a = st["action"]
            rec = {"i": i, "action": a}
            try:
                if a == "goto":
                    if not st["path"].startswith("/"):
                        raise ScenarioError("goto path must start with '/'")
                    page.goto(base + st["path"], wait_until="load")
                elif a == "click":
                    page.locator(st["selector"]).first.click()
                elif a == "fill":
                    page.locator(st["selector"]).first.fill(st["value"])
                    rec["value"] = "[omitted]"
                elif a == "press":
                    page.keyboard.press(st["key"])
                elif a == "wait_for":
                    page.locator(st["selector"]).first.wait_for(state="visible")
                elif a == "expect_text":
                    txt = page.locator(st["selector"]).first.inner_text()
                    if st["text"] not in txt:
                        raise AssertionError(f"text {st['text']!r} not found in {st['selector']!r}")
                elif a == "expect_visible":
                    page.locator(st["selector"]).first.wait_for(state="visible")
                elif a == "expect_hidden":
                    page.locator(st["selector"]).first.wait_for(state="hidden")
                elif a == "expect_count":
                    n = page.locator(st["selector"]).count()
                    if n != st["count"]:
                        raise AssertionError(f"{st['selector']!r} matched {n} elements, expected {st['count']}")
                elif a == "screenshot":
                    key = f"{key_prefix}-{st['name']}"
                    path = evidence_dir / f"{key}.png"
                    page.screenshot(path=str(path), animations="disabled", caret="hide", scale="css")
                    sha = hashlib.sha256(path.read_bytes()).hexdigest()
                    shots.append({"name": st["name"], "key": key, "file": path.name, "sha256": sha, "_path": str(path), **visual.non_blank(path)})
                rec["status"] = PASS
            except Exception as exc:
                rec["status"] = FAIL
                rec["error"] = redact_text(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, 200)
                status = FAIL
            steps_log.append(rec)
            if rec["status"] == FAIL:
                break
        if status == PASS or True:
            if checks["console_errors"]:
                errs = [t for ty, t in console if ty == "error"] + page_errors
                check_results["console_errors"] = {"status": FAIL if errs else PASS, "errors": errs[:5], "warnings": sum(1 for ty, _ in console if ty == "warning")}
            if checks["network_errors"]:
                check_results["network_errors"] = {"status": FAIL if net_failed else PASS, "failures": net_failed[:5]}
            if checks["external_requests"]:
                check_results["external_requests"] = {"status": FAIL if blocked else PASS, "blocked": sorted(set(blocked))[:10]}
            if checks["accessibility"] and not any(s["status"] == FAIL and s["action"] == "goto" for s in steps_log):
                r = a11y.run_a11y(page)
                check_results["accessibility"] = {"status": FAIL if r["errors"] else PASS, "errors": r["errors"][:10], "warnings": len(r["violations"]) - len(r["errors"]),
                                                  "contrast_checked": r["contrast_checked"], "engine": r["engine"]}
            blank = [s["key"] for s in shots if not s["non_blank"]]
            if shots:
                check_results["non_blank"] = {"status": FAIL if blank else PASS, "blank": blank}
            vr = checks.get("visual_regression")
            if vr is not None and not update_only:
                items = []
                bdir = visual.baseline_dir(Path(baseline_root), sc["id"]) if baseline_root else None
                for s in shots:
                    if bdir is None:
                        items.append({"key": s["key"], "status": FAIL, "reason": "no baseline directory configured"})
                        continue
                    bpath, why = visual.check_baseline(bdir, s["key"])
                    if bpath is None:
                        items.append({"key": s["key"], "status": FAIL, "reason": why})
                        continue
                    cmp = visual.compare(evidence_dir / s["file"], bpath, tolerance=vr.get("tolerance", 8), threshold=vr.get("threshold", 0.001),
                                         diff_out=evidence_dir / f"{s['key']}.diff.png")
                    items.append({"key": s["key"], **cmp})
                check_results["visual_regression"] = {"status": FAIL if any(i["status"] == FAIL for i in items) else PASS, "items": items}
            if any(c["status"] == FAIL for c in check_results.values()):
                status = FAIL
    finally:
        ctx.close()
    for s in shots:
        s["_path"] = s.get("_path")
    return {"browser": bname, "viewport": vp["name"], "size": [vp["width"], vp["height"]], "status": status, "seconds": round(time.time() - t0, 2),
            "steps": steps_log, "checks": check_results, "screenshots": shots, "blocked_requests": sorted(set(blocked))[:20]}


def update_baselines(sc: dict, *, baseline_root, evidence_dir, reason: str, reviewer: str, pw=None, actor: str | None = None,
                     confirm: bool = False) -> dict[str, Any]:
    """Explicit baseline (re)generation. Never called by ``run``; refuses to bless a page whose functional checks fail.
    ``reviewer`` must differ from the invoking ``actor`` label unless ``confirm`` (an explicit, recorded acknowledgement)."""
    if not isinstance(reason, str) or len(reason.strip()) < 10:
        raise visual.BaselineError("a baseline update needs --reason (at least 10 characters)")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise visual.BaselineError("a baseline update needs --reviewer")
    visual.check_reviewer(reviewer, actor, confirm)  # before running anything
    sc2 = dict(sc)
    sc2["checks"] = {**sc["checks"]}
    doc = run_scenario(sc2, evidence_dir=evidence_dir, baseline_root=baseline_root, pw=pw, update_only=True)
    bad = [r for r in doc["results"] if r["status"] == FAIL]
    if bad:
        raise visual.BaselineError("refusing to record a baseline from a failing run: " + "; ".join(f"{r['browser']}/{r['viewport']}" for r in bad))
    shots = {k: Path(v) for k, v in doc["_shots"].items()}
    if not shots:
        raise visual.BaselineError("scenario produced no screenshots to baseline")
    man = visual.write_baselines(visual.baseline_dir(Path(baseline_root), sc["id"]), shots, reason=reason, reviewer=reviewer, scenario_sha=sc["_sha256"], versions=doc["versions"], actor=actor, confirm=confirm)
    return {"baseline_dir": str(visual.baseline_dir(Path(baseline_root), sc["id"])), "keys": sorted(shots), "history_len": len(man["history"]), "evidence": doc}


def report_markdown(ev: dict) -> str:
    lines = [f"# Browser evidence: {ev['scenario']['id']} (v{ev['scenario']['version']})", "", f"Overall: **{ev['status']}**  generated {ev['generated_at']}",
             f"Playwright {ev['versions']['playwright']}; browsers run: {ev['versions']['browsers'] or 'none'}; {ev['versions']['platform']}", "", f"Isolation: {ev['isolation']}", f"Redaction: {ev['redaction']}", "",
             "| browser | viewport | status | notes |", "|---|---|---|---|"]
    for r in ev["results"]:
        note = r.get("reason") or "; ".join(f"{k}={v['status']}" for k, v in r.get("checks", {}).items())
        if r.get("status") == FAIL:
            fail_steps = [f"step {s['i']} {s['action']}: {s.get('error')}" for s in r.get("steps", []) if s["status"] == FAIL]
            note = "; ".join(fail_steps + [note])
        lines.append(f"| {r['browser']} | {r['viewport']} | {r['status']} | {note} |")
    lines += ["", "NOT_VERIFIED means that browser was not installed or not run; it is not a pass.", "", "## Evidence files (sha256)", ""]
    lines += [f"- `{n}` {h}" for n, h in sorted(ev.get("files", {}).items())]
    return "\n".join(lines) + "\n"
