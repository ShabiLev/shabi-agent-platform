"""Real render check. Only HTML and SVG artifacts are rendered (Chromium via the existing Playwright dependency).
DOCX/PPTX/XLSX/PDF visual rendering is reported NOT_VERIFIED: no renderer is installed, and Chromium's PDF viewer is not reliable."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from .types import FAIL, NOT_AVAILABLE, NOT_VERIFIED, PASS, lib_version
from .validate import detect_format, validate_file

REASONS = {
    "docx": "no DOCX renderer is installed (LibreOffice/Word are not used); layout and pagination were not rendered",
    "pptx": "no PPTX renderer is installed; slide layout and text overflow were not rendered",
    "xlsx": "no spreadsheet renderer is installed; appearance was not rendered",
    "pdf": "PDF rasterization is not available (Chromium's PDF viewer is not a reliable headless renderer); pages were not rendered",
    "md": "Markdown has no intrinsic rendering; render its HTML export with 'shabi artifact new --format html' and check that",
    "mmd": "Mermaid is not installed, so the source was not rendered",
}
UNSAFE_CHECKS = ("sanitized_no_unsafe_execution", "no_external_resources")


def render_check(path, *, out_dir=None, pw=None) -> dict[str, Any]:
    p = Path(path).resolve()
    fmt = detect_format(p)
    base = {"path": str(p), "format": fmt}
    if fmt is None or not p.is_file():
        return {**base, "status": FAIL, "reason": "file not found or unknown format"}
    if fmt not in ("html", "svg"):
        return {**base, "status": NOT_VERIFIED, "reason": REASONS.get(fmt, "no renderer for this format")}
    if lib_version("playwright") is None or lib_version("PIL") is None:
        return {**base, "status": NOT_AVAILABLE, "reason": "playwright/Pillow not installed (pip install -e '.[browser]')"}
    rep = validate_file(p, fmt)
    unsafe = [f.to_dict() for c in rep.checks if c.name in UNSAFE_CHECKS for f in c.findings if f.severity == "error"]
    if unsafe:
        return {**base, "status": FAIL, "reason": "refusing to render: static validation found unsafe content (scripts/handlers/external resources)", "findings": unsafe[:10]}
    from ..browser.runner import run_scenario
    out = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="shabi-render-check-"))
    sc = {"id": "render-check", "version": 1, "description": "render check", "target": {"file": p.name}, "allowed_hosts": [], "timeout_ms": 15000,
          "browsers": ["chromium"], "viewports": [{"name": "desktop", "width": 1280, "height": 800}, {"name": "mobile", "width": 375, "height": 667}],
          "color_scheme": "light", "locale": "en-US", "_path": str(p.parent / "render-check.yaml"), "_sha256": "0" * 64,
          "steps": [{"action": "goto", "path": "/" + p.name}, {"action": "screenshot", "name": "render"}],
          "checks": {"console_errors": True, "network_errors": True, "external_requests": True, "accessibility": fmt == "html"}}
    ev = run_scenario(sc, evidence_dir=out, pw=pw)
    ev.pop("_shots", None)
    return {**base, "status": ev["status"], "evidence_dir": str(out), "results": ev["results"], "files": ev["files"], "versions": ev["versions"],
            "claim": "rendered in Chromium (desktop+mobile): non-blank, console, network, external-request and DOM accessibility checks" if ev["status"] == PASS else None}
