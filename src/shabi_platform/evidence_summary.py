"""Suite-wide test-count evidence: ``docs/release/v0.4.0/evidence/test-summary.json``.

The file is written ONLY by ``shabi evidence-summary --run`` (runs the whole pytest suite with ``--junitxml``; roughly 10 minutes,
never invoked automatically) or ``shabi evidence-summary --from-junit FILE`` (ingests an existing junit file). The final report
reads the counts from this file and flags it ``STALE`` when its recorded head SHA differs from the repository HEAD. Counts are
copied from the junit XML; nothing is estimated.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from shabi_platform.fsutil import replace_retry

SUMMARY_RELPATH = "docs/release/v0.4.0/evidence/test-summary.json"
SCHEMA = "shabi-test-summary/1"
MAX_JUNIT_BYTES = 200 * 1024 * 1024
NOT_RECORDED = "NOT_RECORDED"


class EvidenceSummaryError(ValueError):
    pass


def _git(root: Path, *args: str) -> tuple[int, str]:
    try:
        cp = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return cp.returncode, cp.stdout.strip()


def _scrub_reason(text: str) -> str:
    """First line of a junit failure/skip message, bounded, with user-profile paths and e-mail-like text removed."""
    line = (str(text).strip().splitlines() or [""])[0][:200]
    line = re.sub(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s]+", "<user-profile>", line)
    return re.sub(r"\S+@\S+", "<redacted>", line)


def parse_junit(path: str | os.PathLike) -> dict[str, Any]:
    """Counts from a junit XML file (pytest's xunit2 layout: <testsuites><testsuite tests= failures= errors= skipped=>)."""
    p = Path(path)
    if not p.is_file():
        raise EvidenceSummaryError(f"junit file not found: {p}")
    if p.stat().st_size > MAX_JUNIT_BYTES:
        raise EvidenceSummaryError("junit file is too large to ingest")
    raw = p.read_bytes()
    if b"<!DOCTYPE" in raw[:4096] or b"<!ENTITY" in raw[:65536]:
        raise EvidenceSummaryError("junit file contains a DTD/entity declaration; refusing to parse")
    try:
        tree = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise EvidenceSummaryError(f"junit file is not valid XML: {exc}") from exc
    suites = [tree] if tree.tag == "testsuite" else list(tree.iter("testsuite"))
    if not suites:
        raise EvidenceSummaryError("junit file has no <testsuite>")
    tests = failures = errors = skipped = 0
    seconds = 0.0
    failed_names: list[str] = []
    failure_reasons: dict[str, str] = {}
    skip_reasons: dict[str, int] = {}
    for s in suites:
        tests += int(s.get("tests", 0))
        failures += int(s.get("failures", 0))
        errors += int(s.get("errors", 0))
        skipped += int(s.get("skipped", 0))
        seconds += float(s.get("time", 0) or 0)
    for case in tree.iter("testcase"):
        bad = case.find("failure") if case.find("failure") is not None else case.find("error")
        if bad is not None:
            if len(failed_names) < 50:
                name = f"{case.get('classname', '')}::{case.get('name', '')}"
                failed_names.append(name)
                failure_reasons[name] = _scrub_reason(bad.get("message") or (bad.text or ""))
        sk = case.find("skipped")
        if sk is not None:
            r = _scrub_reason(sk.get("message") or "no reason recorded")
            skip_reasons[r] = skip_reasons.get(r, 0) + 1
    passed = tests - failures - errors - skipped
    if passed < 0 or min(tests, failures, errors, skipped) < 0:
        raise EvidenceSummaryError("junit counts are inconsistent")
    return {"total": tests, "passed": passed, "failed": failures + errors, "errors": errors, "skipped": skipped,
            "seconds": round(seconds, 2), "failed_tests": failed_names, "failure_reasons": failure_reasons,
            "skip_reasons": dict(sorted(skip_reasons.items(), key=lambda kv: -kv[1])[:40]), "sha256": hashlib.sha256(raw).hexdigest()}


# Generated release records that are WRITTEN AFTER a test run from its results (or from the backlog). They are not part of the code
# tree a test run exercises, so regenerating them must not make the recorded run look stale (the endless HEAD/evidence mismatch).
# backlog.yaml is the VERDICT LEDGER: independent verdicts are applied to it (``backlog.mark``) after the run, so it is excluded too; the
# tests that read it (tests/test_backlog.py, the xref and traceability tests) are re-run targeted after every ledger update.
# Everything else -- source, tests, config, registries, docs -- is part of the tested tree.
# Narrow on purpose: only generated DATA files (*.json under the record directories) and the exact generated report files are excluded,
# so source, scripts and prompts cannot be hidden in an excluded path. The master prompt is the one intentionally untracked file.
RECORD_DIRS = ("docs/release/v0.4.0/evidence/", "docs/release/v0.4.0/sbom/", "docs/release/v0.4.0/verification-round-")
RECORD_FILES = frozenset({"docs/release/v0.4.0/TRACEABILITY.md", "docs/release/v0.4.0/GAP_MATRIX.yaml", "docs/release/v0.4.0/BLOCKED_EXTERNAL_INDEX.md",
                          "docs/release/v0.4.0/QA_REPORT.md", "docs/release/v0.4.0/PHASE0_BASELINE.md", "docs/release/v0.4.0/PUBLIC_READINESS_SUMMARY.md",
                          "docs/release/v0.4.0/release-record.yaml", "docs/release/v0.4.0/backlog.yaml", "benchmarks/v0.4.0/baseline-truth.yaml",
                          "prompts/Shabi_Agent_Platform_v0.4.0_MASTER_PROMPT.md",
                          "config/native-reviewers.yaml"})  # pinned reviewer keys: review-trust policy; pinning must not stale the record it authorizes


# Private release/launch preparation (drafts, audits, media sources, export tooling). It is not part of the product the tests exercise and is
# excluded from the public export (launch/export/export-rules.yaml), so editing it must not make a recorded test run look stale.
NON_PRODUCT_PREFIXES = ("launch/",)


_NATIVE_DATA = ("tests/native/",)
_NATIVE_DATA_SUFFIXES = (".yaml", ".json", ".txt")


def is_record(rel: str) -> bool:
    # tests/native/: harness evidence RECORDS (written after the run they describe). Only DATA files are excluded: any code file there
    # (a conftest.py or test_*.py) still counts as tested code.
    native = rel.startswith(_NATIVE_DATA) and rel.endswith(_NATIVE_DATA_SUFFIXES)
    return rel in RECORD_FILES or rel.startswith(NON_PRODUCT_PREFIXES) or native or (rel.startswith(RECORD_DIRS) and rel.endswith(".json"))


def code_tree_id(root: str | os.PathLike) -> str | None:
    """Content identity of the tested code tree: sha256 over (path, LF-normalised content hash) of every tracked or untracked-not-ignored
    file except the generated records in ``is_record``. It is computed from the WORKING files, so a tree that was tested dirty and
    then committed unchanged keeps the same id, and a later commit that only regenerates records keeps it too. None when not a git repo."""
    root = Path(root).resolve()
    rc, tracked = _git(root, "ls-files", "-z")
    rc2, others = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    if rc != 0 or rc2 != 0:
        return None
    nul, crlf, lf = chr(0), chr(13) + chr(10), chr(10)
    h = hashlib.sha256()
    for rel in sorted({x for x in (tracked + nul + others).split(nul) if x}):
        if is_record(rel):
            continue
        try:
            data = (root / rel).read_bytes()
        except OSError:
            continue  # deleted in the working tree
        h.update(rel.encode("utf-8") + b"|" + hashlib.sha256(data.replace(crlf.encode(), lf.encode())).digest())
    return h.hexdigest()


def _doc(root: Path, counts: dict[str, Any], source: str, command: list[str] | None) -> dict[str, Any]:
    rc, head = _git(root, "rev-parse", "HEAD")
    _, porcelain = _git(root, "status", "--porcelain")
    doc: dict[str, Any] = {
        "schema": SCHEMA, "head_sha": head if rc == 0 and head else None, "code_tree_id": code_tree_id(root), "tree_clean": (porcelain == "") if rc == 0 else None,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": source, "command": command,
        "platform": platform.platform(), "python": platform.python_version(),
        "summary": {"passed": counts["passed"], "failed": counts["failed"], "skipped": counts["skipped"], "total": counts["total"], "errors": counts["errors"]},
        "seconds": counts["seconds"], "failed_tests": counts["failed_tests"], "failure_reasons": counts.get("failure_reasons", {}),
        "skip_reasons": counts.get("skip_reasons", {}), "junit_sha256": counts["sha256"],
        "note": "Counts are copied from a pytest junit XML file; they describe the tree at head_sha only (see tree_clean). Never edit by hand.",
    }
    return doc


def write_summary(root: str | os.PathLike, doc: dict[str, Any]) -> Path:
    path = Path(root) / SUMMARY_RELPATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    replace_retry(tmp, path)
    return path


def from_junit(root: str | os.PathLike, junit: str | os.PathLike) -> dict[str, Any]:
    root = Path(root).resolve()
    doc = _doc(root, parse_junit(junit), "ingested junit XML (--from-junit); the run itself is not verified by this command", None)
    write_summary(root, doc)
    return doc


def run_suite(root: str | os.PathLike, extra_args: list[str] | None = None, timeout: int = 3600) -> dict[str, Any]:
    """Run the WHOLE suite with --junitxml (about 10 minutes) and record the counts. Explicit use only."""
    root = Path(root).resolve()
    with tempfile.TemporaryDirectory(prefix="shabi-junit-") as td:
        junit = Path(td) / "junit.xml"
        cmd = [sys.executable, "-m", "pytest", f"--junitxml={junit}", "-p", "no:cacheprovider", "-q"]
        if importlib.util.find_spec("xdist") is not None:
            # NOT "-n auto": on a many-core host that starts more workers than the real-browser tests tolerate (Chromium launches and navigations
            # then exceed their timeouts: observed on a 16-worker run, round 15). Eight workers with file-level distribution is the documented standard.
            cmd += ["-n", str(min(8, os.cpu_count() or 1)), "--dist=loadfile"]
        cmd += list(extra_args or [])
        t0 = time.monotonic()
        cp = subprocess.run(cmd, cwd=str(root), timeout=timeout)
        if not junit.is_file():
            raise EvidenceSummaryError(f"pytest produced no junit file (exit {cp.returncode})")
        counts = parse_junit(junit)
    doc = _doc(root, counts, "pytest --junitxml (shabi evidence-summary --run)", ["python", "-m", "pytest"] + [a for a in cmd[3:] if not a.startswith("--junitxml")])  # generic command: the interpreter path carries the user profile and is never recorded
    doc["pytest_exit_code"] = cp.returncode
    doc["wall_seconds"] = round(time.monotonic() - t0, 1)
    write_summary(root, doc)
    return doc


def read_summary(root: str | os.PathLike, head: str | None) -> dict[str, Any]:
    """State for the final report: NOT_RECORDED | INVALID | STALE | CURRENT, plus the recorded counts."""
    path = Path(root) / SUMMARY_RELPATH
    out: dict[str, Any] = {"state": NOT_RECORDED, "file": SUMMARY_RELPATH, "passed": NOT_RECORDED, "failed": NOT_RECORDED, "skipped": NOT_RECORDED,
                           "total": NOT_RECORDED, "recorded_sha": NOT_RECORDED, "reason": f"{SUMMARY_RELPATH} does not exist (run: shabi evidence-summary --run)"}
    if not path.is_file():
        return out
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        s = data["summary"]
        for k in ("passed", "failed", "skipped", "total"):
            if not isinstance(s[k], int) or isinstance(s[k], bool) or s[k] < 0:
                raise ValueError(k)
    except (OSError, ValueError, KeyError, TypeError):
        out.update(state="INVALID", reason=f"{SUMMARY_RELPATH} is unreadable or malformed")
        return out
    sha = data.get("head_sha")
    out.update({k: s[k] for k in ("passed", "failed", "skipped", "total")}, recorded_sha=sha or NOT_RECORDED, generated_at=data.get("generated_at", NOT_RECORDED),
               tree_clean=data.get("tree_clean"), source=data.get("source", NOT_RECORDED))
    same_head = bool(sha and head and (str(head).startswith(str(sha)) or str(sha).startswith(str(head))))
    tree = data.get("code_tree_id")
    if not same_head and tree and tree == code_tree_id(root):
        # HEAD moved but the TESTED code tree is byte-identical (only generated release records changed): the counts still describe it
        out.update(state="CURRENT", bound_by="code_tree_id", code_tree_id=tree,
                   reason=f"recorded at {str(sha)[:12]}; HEAD is {str(head)[:12]} but the tested code tree is identical (code_tree_id matches; only generated release records differ)")
    elif not same_head:
        out.update(state="STALE", reason=f"recorded for {str(sha)[:12] if sha else 'no SHA'}, HEAD is {str(head)[:12] if head else 'unknown'}; re-run shabi evidence-summary --run")
    elif same_head and tree and tree != code_tree_id(root):
        out.update(state="STALE", reason="head SHA matches but the working code tree differs from the tested tree (edited after the run)")
    elif data.get("tree_clean") is False:
        out.update(state="CURRENT_DIRTY", reason="head SHA matches but the working tree was dirty when recorded (counts may not describe the committed tree)")
    else:
        out.update(state="CURRENT", reason="recorded head SHA equals HEAD")
    return out
