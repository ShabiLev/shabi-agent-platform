"""Shared helpers for the execution-runtime tests (real git repos, real processes)."""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution.provider import load_execution_config

GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git not installed")

BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
TEST_ID = "tests/test_calc.py::test_add"
PYTEST_ARGV = ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_ID]


def git(cwd, *args, check=True):
    cp = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                         "-c", "core.autocrlf=false", *args], cwd=str(cwd), capture_output=True, text=True)
    if check and cp.returncode != 0:
        raise RuntimeError(cp.stderr)
    return cp.stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def make_repo(root, classification=None, trusted=True):
    """Fixture repo: calc.py with a bug, a failing test, and fix.patch (the real fix)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    git(root, "config", "core.autocrlf", "false")
    write(root / "calc.py", BUGGY)
    write(root / "tests" / "test_calc.py", TEST)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    write(root / "calc.py", FIXED)
    patch = git(root, "diff", "--no-color") + "\n"
    git(root, "checkout", "--", "calc.py")
    write(root / "fix.patch", patch)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "add fix.patch")
    # Test setup uses the OPERATOR API (never anything the repo or plan contains): the fixture repo is explicitly
    # trusted at its current tree (so EXECUTED_VERIFIED is reachable) and, when asked, given an operator
    # classification floor. Tests of the UNTRUSTED path pass trusted=False.
    from shabi_platform.execution import trust
    if trusted:
        trust.add(root)
    if classification:
        trust.set_classification(root, classification)
    return root


def tree_snapshot(root):
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def red_green_plan(root):
    tasks = [
        {"id": "red", "owner": "dev", "risk": "low", "acceptance_criteria": ["test fails on base for the intended reason"],
         "expected_evidence": ["red_run"], "allowed_paths": ["calc.py", "tests"],
         "commands": [{"name": "run_test", "argv": PYTEST_ARGV, "expect": "nonzero", "evidence": "red_run",
                       "tdd_phase": "RED", "test_id": TEST_ID}]},
        {"id": "green", "owner": "dev", "risk": "low", "deps": ["red"],
         "acceptance_criteria": ["patch applies and the test passes"], "expected_evidence": ["green_run"],
         "allowed_paths": ["calc.py", "tests"],
         "commands": [{"name": "apply_patch", "argv": ["git", "apply", "fix.patch"], "expect": "zero"},
                      {"name": "run_test", "argv": PYTEST_ARGV, "expect": "zero", "evidence": "green_run",
                       "tdd_phase": "GREEN", "test_id": TEST_ID}]},
    ]
    return pl.new_plan("e2e-plan", str(root), tasks)


# TEST-ONLY policy template: lets adversarial/process tests run `{python} -c ...`. The shipped
# config/execution.yaml deliberately has no such template (see test_policy_denies_eval_flags).
TEST_ONLY_TEMPLATE = {"id": "test-only-python-eval", "kind": "generic", "argv": ["{python}", "-c", "{any}", "{rest}"]}


def expire_trust(repo):
    """Test helper: re-issue the (signed) trust record for `repo` already expired. trust.add() itself refuses ttl <= 0."""
    import time
    from shabi_platform.execution import keys, trust
    data = trust._load()
    rid = trust.repo_identity(repo)["repo_id"]
    rec = dict(data["trust"][rid])
    rec["expires"] = time.time() - 10
    data["trust"][rid] = keys.sign_record("trust", rec)
    trust._save(data)


def cfg_with(permissive=True, **limits):
    cfg = copy.deepcopy(load_execution_config())
    cfg["limits"].update(limits)
    if permissive:
        cfg["command_policy"]["templates"].append(dict(TEST_ONLY_TEMPLATE))
    return cfg


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True
