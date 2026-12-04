"""The static product portal: generated output is current, built from the real registries, and consistent (no browser needed)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "launch" / "site-src" / "build_site.py"
SITE = ROOT / "site" if (ROOT / "site" / "index.html").is_file() else ROOT / "launch" / "site"


@pytest.mark.skipif(not BUILD.is_file(), reason="the portal sources are private; the public export ships only the generated site")
def test_generated_site_is_current_with_its_sources_and_registries():
    res = subprocess.run([sys.executable, str(BUILD), "--check"], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert res.returncode == 0, res.stdout + res.stderr


def test_home_counts_match_the_real_registries():
    from shabi_platform.core import load_bundle
    b = load_bundle()
    html = (SITE / "index.html").read_text(encoding="utf-8")
    nums = re.findall(r'<span class="n">(\d+)</span><span class="t">([^<]+)</span>', html)
    got = {label: int(n) for n, label in nums}
    assert got["Agents"] == len(b.agents) and got["Skills"] == len(b.skills) and got["Workflows"] == len(b.workflows)
    assert got["Governed tools"] == len(b.tools) and got["Policies"] == len(b.policies)


def test_catalogs_list_every_registered_definition_and_nothing_else():
    from shabi_platform.core import load_bundle
    b = load_bundle()
    a = (SITE / "agents-skills.html").read_text(encoding="utf-8")
    w = (SITE / "workflows.html").read_text(encoding="utf-8")
    assert sorted(re.findall(r'data-kind="agent"[^>]*><h3>([^<]+)</h3>', a)) == sorted(b.agents)
    assert sorted(re.findall(r'data-kind="skill"[^>]*><h3>([^<]+)</h3>', a)) == sorted(b.skills)
    assert sorted(re.findall(r'data-kind="workflow"[^>]*><h3>([^<]+)</h3>', w)) == sorted(b.workflows)


def test_the_published_version_matches_the_platform_version_files():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert re.search(r"v0\.4\.0-preview\.\d+", html)
    cfg = ROOT / "launch" / "site-src" / "site.config.json"
    if cfg.is_file():
        c = json.loads(cfg.read_text(encoding="utf-8"))
        assert c["release_tag"] in html and c["package_version"] in (SITE / "index.html").read_text(encoding="utf-8")


def test_every_page_has_the_sidebar_groups_in_order_and_one_h1():
    for p in SITE.glob("*.html"):
        html = p.read_text(encoding="utf-8")
        assert html.count("<h1") == 1, p.name
        assert re.findall(r'<div class="grp">([^<]+)</div>', html) == ["OVERVIEW", "GET STARTED", "EXPLORE", "RESOURCES"], p.name
        assert 'href="assets/site.css"' in html and 'src="assets/site.js"' in html
        assert "http://" not in re.sub(r"<script.*?</script>", "", html, flags=re.S).replace("http://127.0.0.1", "")


def test_no_stale_publication_wording_anywhere_in_the_public_getting_started_docs():
    # Licence sentences in README section 20 and the release notes are rewritten by the exporter (the private root LICENSE is a placeholder
    # by owner instruction), so only publication-state wording is checked there.
    stale = re.compile(r"does not exist yet|placeholder \(the public repository|placeholder (?:because|until) the public|not yet published|Not approved or published", re.I)
    licence = re.compile(r"owner'?s approvals?|pending the owner|preview candidate", re.I)
    for rel, check_licence in (("docs/public/QUICKSTARTS.md", True), ("docs/public/FAQ_TROUBLESHOOTING.md", True),
                               ("docs/public/RELEASE_NOTES_v0.4.0-preview.1.md", False), ("README.md", False)):
        f = ROOT / rel
        if f.is_file():
            text = f.read_text(encoding="utf-8")
            assert not stale.search(text), rel
            if check_licence:
                assert not licence.search(text), rel
