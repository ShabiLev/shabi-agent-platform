"""Run the full test suite at a pinned SHA in a throwaway git worktree and record measured counts (P1-Q-01).

Usage: python scripts/record_baseline.py <sha> <output.json>
The worktree lives under the OS temp dir, is tool-owned, and is removed with ``git worktree remove`` afterwards.
The main working tree is never modified. The JSON is produced from the real run, never hand-written.
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def main(sha: str, out: Path) -> int:
    repo = Path(__file__).resolve().parents[1]
    full = _git(repo, "rev-parse", "--verify", sha + "^{commit}")
    tmp = Path(tempfile.mkdtemp(prefix="shabi-baseline-"))
    wt = tmp / "wt"
    junit = tmp / "junit.xml"
    _git(repo, "worktree", "add", "--detach", str(wt), full)
    try:
        env = dict(os.environ, PYTHONPATH=str(wt / "src"), PYTHONDONTWRITEBYTECODE="1")
        argv = [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-n", "4", "--dist=loadfile",
                f"--junitxml={junit}", "tests"]
        chk = subprocess.run([sys.executable, "-c", "import shabi_platform,sys;print(shabi_platform.__file__)"], cwd=wt, env=env,
                             capture_output=True, text=True)
        imported = chk.stdout.strip()
        t0 = time.monotonic()
        cp = subprocess.run(argv, cwd=wt, env=env, capture_output=True, text=True)
        secs = round(time.monotonic() - t0, 1)
        root = ET.parse(junit).getroot() if junit.exists() else None
        suites = list(root.iter("testsuite")) if root is not None else []
        tot = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
        skips: dict[str, int] = {}
        failed: list[str] = []
        if root is not None:
            for tc in root.iter("testcase"):
                sk = tc.find("skipped")
                if sk is not None:
                    reason = re.sub(r"\s+", " ", (sk.get("message") or "")).strip()[:120]
                    skips[reason] = skips.get(reason, 0) + 1
                if tc.find("failure") is not None or tc.find("error") is not None:
                    failed.append(f"{tc.get('classname')}::{tc.get('name')}")
        doc = {
            "schema": "shabi-baseline/1",
            "purpose": "P1-Q-01 baseline frozen at the exact pre-change SHA; measured by scripts/record_baseline.py",
            "sha": full,
            "sha_commit_date": _git(repo, "log", "-1", "--format=%cI", full),
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "environment": {"os": platform.platform(), "python": platform.python_version(), "pytest_argv": [a if not a.startswith("--junitxml=") else "--junitxml=<tmp>/junit.xml" for a in argv[1:-1]] + ["tests"],
                            "isolation": "throwaway git worktree under the OS temp dir; PYTHONPATH=<worktree>/src",
                            "imported_package_from_worktree": imported.startswith(str(wt))},
            "exit_code": cp.returncode,
            "seconds": secs,
            "counts": {"collected": tot["tests"], "passed": tot["tests"] - tot["failures"] - tot["errors"] - tot["skipped"],
                       "failed": tot["failures"], "errors": tot["errors"], "skipped": tot["skipped"]},
            "skip_reasons": dict(sorted(skips.items(), key=lambda kv: -kv[1])),
            "failed_tests": failed[:200],
            "pytest_summary_line": (cp.stdout.strip().splitlines() or [""])[-1],
        }
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        print(json.dumps(doc["counts"]), doc["pytest_summary_line"])
        return 0
    finally:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(wt)], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], Path(sys.argv[2])))
