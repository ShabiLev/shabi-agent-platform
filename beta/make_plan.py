"""Writes plan.json for the beta sample project (one task: make tests/test_calc.py::test_add pass, touching calc.py only).

    python make_plan.py <path-to-your-copy-of-sample-project> <output-plan.json> [plan-id]

A failed task is terminal for its plan id, so after you fix the code write a new plan with a new plan-id (for example beta-sample-2).

It runs nothing and contacts nothing. Requires the platform to be installed (pip install -e .)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from shabi_platform import plan_lifecycle as pl

TEST_ID = "tests/test_calc.py::test_add"


def main(repo: Path, out: Path, plan_id: str = "beta-sample-1") -> int:
    repo = repo.resolve()
    if not (repo / "calc.py").is_file():
        print("refusing: calc.py not found; pass the sample project folder")
        return 2
    plan = pl.new_plan(plan_id, str(repo), [{
        "id": "fix-add", "owner": "dev", "risk": "low", "max_retries": 0,
        "acceptance_criteria": [f"{TEST_ID} passes", "only calc.py is modified"],
        "allowed_paths": ["calc.py"], "expected_evidence": ["green_run"],
        "commands": [{"name": "run_test", "argv": ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_ID],
                      "expect": "zero", "evidence": "green_run"}]}])
    out.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(f"plan written: {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:]))
