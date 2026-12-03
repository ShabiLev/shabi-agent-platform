"""Captured per-case evidence for the 22 adversarial cases (P2-39-01): runs exactly the tests named in ADVERSARIAL_MATRIX.md with
``--junitxml`` and records one outcome per case and test, bound to HEAD and the tested ``code_tree_id``.

    python -m shabi_platform.adversarial_evidence --write      # writes docs/release/v0.4.0/evidence/adversarial-cases.json

The outcomes are copied from the junit file this command produced; nothing is edited by hand."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from . import evidence_summary as es

MATRIX = "docs/release/v0.4.0/ADVERSARIAL_MATRIX.md"
OUT = "docs/release/v0.4.0/evidence/adversarial-cases.json"
_REF = re.compile(r"`(tests/[\w./-]+\.py)::(test_\w+)`")


def matrix_cases(root: Path) -> list[dict]:
    rows = []
    for line in (root / MATRIX).read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|", line)
        if m:
            rows.append({"case": int(m.group(1)), "name": m.group(2), "tests": [f"{a}::{b}" for a, b in _REF.findall(line)]})
    return rows


def _agg(outcome: dict[str, str], test: str) -> str:
    """Outcome of ``test``; a parametrized test (``name[...]``) passes only if every parameter set passed."""
    parts = [v for k, v in outcome.items() if k == test or k.startswith(test + "[")]
    if not parts:
        return "not_run"
    return "failed" if "failed" in parts else "skipped" if "skipped" in parts else "passed"


def record(root: Path) -> dict:
    cases = matrix_cases(root)
    ids = sorted({t for c in cases for t in c["tests"]})
    with tempfile.TemporaryDirectory() as td:
        junit = Path(td) / "j.xml"
        cp = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", f"--junitxml={junit}", *ids], cwd=str(root), capture_output=True, text=True)
        outcome: dict[str, str] = {}
        for tc in ET.parse(junit).getroot().iter("testcase"):
            cls = tc.get("classname", "").replace(".", "/")
            status = "failed" if tc.find("failure") is not None or tc.find("error") is not None else "skipped" if tc.find("skipped") is not None else "passed"
            outcome[f"{cls}.py::{tc.get('name')}"] = status
    for c in cases:
        c["results"] = [{"test": t, "outcome": _agg(outcome, t)} for t in c["tests"]]
        c["outcome"] = "passed" if c["results"] and all(r["outcome"] == "passed" for r in c["results"]) else "NOT_PASSED"
    rc, head = es._git(root, "rev-parse", "HEAD")
    return {"schema": "shabi-adversarial-evidence/1", "head_sha": head if rc == 0 else None, "code_tree_id": es.code_tree_id(root),
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "pytest_exit_code": cp.returncode,
            "cases": cases, "all_passed": len(cases) >= 22 and all(c["outcome"] == "passed" for c in cases),
            "note": "Outcomes are copied from the junit file produced by this command; never edit by hand."}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="adversarial_evidence")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    doc = record(root)
    if a.write:
        (root / OUT).parent.mkdir(parents=True, exist_ok=True)
        (root / OUT).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{sum(1 for c in doc['cases'] if c['outcome'] == 'passed')}/{len(doc['cases'])} cases passed; all_passed={doc['all_passed']}")
    return 0 if doc["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
