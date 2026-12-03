"""Builds the SYNTHETIC fixture used by the bounded live-verification scenarios (no real project, no personal data, no secrets).

    python scripts/make_fixture.py <empty-output-dir>

Creates <dir>/repo (a tiny git repo: calc.add() has a bug and tests/test_calc.py fails) and <dir>/plan.json (one task: make the test pass,
touching calc.py only). It runs nothing and contacts nothing."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from shabi_platform import plan_lifecycle as pl  # noqa: E402

BUGGY = "def add(a, b):\n    return a - b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
TEST_ID = "tests/test_calc.py::test_add"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                   cwd=str(cwd), check=True, capture_output=True)


def main(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        print("refusing: output directory is not empty")
        return 2
    repo = out / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text(BUGGY, encoding="utf-8", newline="\n")
    (repo / "tests" / "test_calc.py").write_text(TEST, encoding="utf-8", newline="\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "synthetic fixture: add() has a bug")
    plan = pl.new_plan("live-verify-1", str(repo), [{
        "id": "fix-add", "owner": "dev", "risk": "low", "max_retries": 0,
        "acceptance_criteria": ["tests/test_calc.py::test_add passes", "only calc.py is modified"],
        "allowed_paths": ["calc.py"], "expected_evidence": ["green_run"],
        "commands": [{"name": "run_test", "argv": ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_ID], "expect": "zero",
                      "evidence": "green_run", "tdd_phase": "GREEN", "test_id": TEST_ID}]}])
    (out / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(f"fixture repo: {repo}\nplan: {out / 'plan.json'}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1])))
