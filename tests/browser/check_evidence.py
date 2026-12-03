"""CI no-skip gate for the browser evidence files: ``python tests/browser/check_evidence.py <browser> [min_passed] [--junit FILE]``.

Fails when the evidence for <browser> is missing, any test failed, any skipped test is not on the documented allow-list
(tests/browser/allowed_skips.yaml), fewer than min_passed tests passed, or the evidence is not BOUND to this run:

* ``head_sha`` must equal the current ``git rev-parse HEAD`` (or the CI-provided ``SHABI_EXPECTED_SHA``), so a committed or stale
  evidence file from another commit cannot satisfy the gate;
* ``content_sha256`` (written by the runner, tests/browser/conftest.py) must match the evidence body, so a hand-edited file fails;
* ``summary`` must equal the counts derived from ``tests`` and, when ``--junit`` is given, the pytest junit XML counts for the same run.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVIDENCE = ROOT / "docs" / "release" / "v0.4.0" / "evidence"


MAX_NAVIGATION_RETRIES = 2  # a run that needed more than this many navigation retries is reported as failed, never as a pass


def attribute_browser(params: dict | None, selected: str) -> str:
    """Which browser's evidence a test result belongs to. A test parametrized by ``browser_name`` belongs to that browser. A test that
    is NOT parametrized (it never launches a browser) ran as part of the ``--browser-name`` run, so it belongs to THAT run's browser;
    only when the run selected "all" is it attributed to chromium. (Defect found in hosted CI run 46597054620: such a test was always
    attributed to chromium, so under --browser-name webkit the summary said 41 passed while pytest's junit said 42, and the gate,
    correctly, failed.)"""
    named = (params or {}).get("browser_name")
    if named:
        return str(named)
    return "chromium" if selected in (None, "", "all") else str(selected)


def content_sha256(doc: dict) -> str:
    """sha256 over the canonical JSON of the evidence body (everything except the checksum field itself)."""
    body = {k: v for k, v in doc.items() if k != "content_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).hexdigest()


def seal(doc: dict) -> dict:
    """Write the body checksum. NOT a security control: anyone who can run this repo's code can re-seal edited evidence. It only
    catches accidental/stale edits; the independent leg is the CI-built pytest junit XML (``--junit``, REQUIRED when env CI is set)."""
    doc["content_sha256"] = content_sha256(doc)
    return doc


def git_head(root: Path = ROOT) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def junit_counts(path: Path) -> dict[str, int]:
    root = ET.parse(path).getroot()
    c = {"passed": 0, "failed": 0, "skipped": 0}
    for case in root.iter("testcase"):
        if case.find("skipped") is not None:
            c["skipped"] += 1
        elif case.find("failure") is not None or case.find("error") is not None:
            c["failed"] += 1
        else:
            c["passed"] += 1
    return c


def check(browser: str, min_passed: int = 25, evidence_dir: Path = EVIDENCE, allow_file: Path = HERE / "allowed_skips.yaml", *,
          junit: Path | None = None, expected_sha: str | None = None, require_binding: bool = True) -> list[str]:
    name = "mission-control-browser.json" if browser == "chromium" else f"mission-control-browser-{browser}.json"
    path = evidence_dir / name
    if not path.is_file():
        return [f"evidence file missing: {path}"]
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        s = doc["summary"]
        tests = doc["tests"]
    except (ValueError, KeyError, TypeError) as exc:
        return [f"evidence file unreadable or malformed ({type(exc).__name__}): {path.name}"]
    allow = (yaml.safe_load(allow_file.read_text(encoding="utf-8")) or {}).get(browser) or {}
    problems: list[str] = []
    if (doc.get("browser") or {}).get("name") != browser:
        problems.append(f"evidence is for {(doc.get('browser') or {}).get('name')!r}, expected {browser!r}")
    if require_binding:
        exp = {x for x in (expected_sha or os.environ.get("SHABI_EXPECTED_SHA"), git_head()) if x}
        got = doc.get("head_sha")
        if not got:
            problems.append("evidence has no head_sha: it is not bound to a commit")
        elif not exp:
            problems.append("cannot determine the current commit (git rev-parse HEAD failed and SHABI_EXPECTED_SHA is unset)")
        elif got not in exp:
            problems.append(f"stale evidence: head_sha {str(got)[:12]} is not the current commit {sorted(e[:12] for e in exp)}")
        if not doc.get("content_sha256"):
            problems.append("evidence has no content_sha256 recorded by the runner")
        elif doc["content_sha256"] != content_sha256(doc):
            problems.append("content_sha256 does not match the evidence body (edited after the run)")
    try:
        derived = {k: sum(1 for t in tests.values() if t.get("outcome") == k) for k in ("passed", "failed", "skipped")}
    except AttributeError:
        return problems + ["evidence 'tests' entries are malformed"]
    if any(s.get(k) != derived[k] for k in derived):
        problems.append(f"summary {({k: s.get(k) for k in derived})} does not match the per-test outcomes {derived}")
    if junit is not None:
        try:
            jc = junit_counts(junit)
        except (OSError, ET.ParseError) as exc:
            problems.append(f"junit file unreadable ({type(exc).__name__}): {junit}")
        else:
            if any(s.get(k) != jc[k] for k in jc):
                problems.append(f"summary {({k: s.get(k) for k in jc})} does not match the junit counts {jc}")
    retries = doc.get("navigation_retries") or []
    if len(retries) > MAX_NAVIGATION_RETRIES:
        problems.append(f"{len(retries)} navigation retries were needed (> {MAX_NAVIGATION_RETRIES}): the browser run is unstable, not passing")
    if s.get("failed"):
        problems.append(f"{s['failed']} test(s) failed")
    skipped = [k for k, v in tests.items() if v.get("outcome") == "skipped"]
    bad = [k for k in skipped if k not in allow]
    if bad:
        problems.append(f"unexpected skips (not on the documented allow-list): {bad}")
    if (s.get("passed") or 0) < min_passed:
        problems.append(f"only {s.get('passed')} passed (< {min_passed})")
    return problems


if __name__ == "__main__":
    args = sys.argv[1:]
    junit_path = None
    if "--junit" in args:
        i = args.index("--junit")
        junit_path = Path(args[i + 1])
        del args[i:i + 2]
    if junit_path is None and os.environ.get("CI"):
        print("FAIL: --junit FILE is required when CI is set (the junit XML is the independent leg; seal() is not a security control)")
        sys.exit(1)
    found = check(args[0], int(args[1]) if len(args) > 1 else 25, junit=junit_path)
    try:  # navigation retries are never hidden: print each one so it is visible in the CI log
        name = "mission-control-browser.json" if args[0] == "chromium" else f"mission-control-browser-{args[0]}.json"
        for r in json.loads((EVIDENCE / name).read_text(encoding="utf-8")).get("navigation_retries") or []:
            print("NOTE: navigation retry:", json.dumps(r, sort_keys=True))
    except (OSError, ValueError):
        pass
    for p in found:
        print("FAIL:", p)
    sys.exit(1 if found else 0)
