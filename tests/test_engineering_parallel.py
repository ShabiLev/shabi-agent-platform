"""Deterministic tests for the parallel scheduler using the real local_command reference provider."""
import copy
import os
import threading
from pathlib import Path

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.engineering import parallel as par
from shabi_platform.engineering import worktrees as wt
from shabi_platform.execution import runner as rn
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import load_execution_config
from execution_fixtures import git, needs_git, write

pytestmark = needs_git


def provider(enabled=True, cls=LocalCommandProvider):
    spec = dict(load_execution_config()["providers"]["local_command"], enabled=enabled)
    return cls("local_command", spec)


def make_multi_repo(root: Path, trusted: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    git(root, "config", "core.autocrlf", "false")
    for n in "abc":
        write(root / f"{n}.py", "def f():\n    return 0\n")
        write(root / "tests" / f"test_{n}.py", f"from {n} import f\n\n\ndef test_{n}():\n    assert f() == 1\n")
    write(root / "tests" / "test_d.py", "from a import g\n\n\ndef test_d():\n    assert g() == 2\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    for n in "abc":
        write(root / f"{n}.py", "def f():\n    return 1\n")
        write(root / f"fix_{n}.patch", git(root, "diff", "--no-color", "--", f"{n}.py") + "\n")
        if n == "a":
            git(root, "add", "a.py")
            write(root / "a.py", "def f():\n    return 1\n\n\ndef g():\n    return 2\n")
            write(root / "fix_d.patch", git(root, "diff", "--no-color", "--", "a.py") + "\n")
        git(root, "checkout", "HEAD", "--", f"{n}.py")
        git(root, "reset", "-q", "--hard")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "patches")
    assert git(root, "status", "--porcelain") == ""
    if trusted:  # OPERATOR API, exactly like tests/execution_fixtures.make_repo(trusted=True)
        from shabi_platform.execution import trust
        trust.add(root)
    return root


def pytest_argv(n):
    return ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"tests/test_{n}.py"]


def task(tid, n, patch, deps=(), paths=None, **kw):
    t = {"id": tid, "owner": "dev", "risk": "low", "deps": list(deps), "max_retries": 0,
         "acceptance_criteria": [f"{tid} passes"], "expected_evidence": ["run"],
         "allowed_paths": paths if paths is not None else [f"{n}.py", f"tests/test_{n}.py"],
         "commands": [{"name": "apply", "argv": ["git", "apply", patch], "expect": "zero"},
                      {"name": "run", "argv": pytest_argv(n), "expect": "zero", "evidence": "run"}]}
    t.update(kw)
    return t


def make_plan(root, tasks):
    return pl.new_plan("par-plan", str(root), tasks)


@pytest.fixture
def env(tmp_path):
    repo = make_multi_repo(tmp_path / "repo")
    return repo, tmp_path / "state"


def sched(env, prov=None, **kw):
    repo, state = env
    return par.ParallelScheduler(repo, state, prov or provider(), **kw)


# ------------------------------------------------------------------ pure scheduling

def test_ready_tasks_respect_dependencies(env):
    repo, _ = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch"),
                            task("C", "c", "fix_c.patch", deps=["A"])])
    assert par.ready_tasks(plan) == ["A", "B"]
    st = {"A": "verified", "B": "planned", "C": "planned"}
    assert par.ready_tasks(plan, st) == ["B", "C"]
    assert par.ready_tasks(plan, {"A": "failed", "B": "planned", "C": "planned"}) == ["B"]


def test_select_wave_prevents_path_collisions_and_caps_parallelism(env):
    repo, _ = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("D", "a", "fix_d.patch", paths=["a.py"]),
                            task("B", "b", "fix_b.patch"), task("C", "c", "fix_c.patch")])
    wave, deferred = par.select_wave(plan, ["A", "D", "B", "C"], 2)
    assert wave == ["A", "B"]
    assert deferred[0]["task"] == "D" and "overlapping allowed paths" in deferred[0]["reason"]
    assert deferred[1] == {"task": "C", "reason": "max_parallel_implementers=2 reached"}
    wave3, _ = par.select_wave(plan, ["A", "D", "B", "C"], 3)
    assert wave3 == ["A", "B", "C"]


def test_select_wave_serializes_shared_declarations(env):
    repo, _ = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch", conflict_declarations={"ports": [5432]}),
                            task("B", "b", "fix_b.patch", conflict_declarations={"ports": [5432]})])
    wave, deferred = par.select_wave(plan, ["A", "B"], 4)
    assert wave == ["A"] and "port" in deferred[0]["reason"]


def test_default_parallelism_is_two_from_config(env):
    assert sched(env).max_parallel == 2


def test_parallelism_validated_and_capped(env):
    with pytest.raises(par.ParallelError):
        sched(env, max_parallel=0)
    assert sched(env, max_parallel=999).max_parallel == 8


# ------------------------------------------------------------------ honest states

def test_not_connected_creates_nothing(env):
    repo, state = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch")])
    res = sched(env, provider(enabled=False)).run(plan)
    assert res["status"] == rn.NOT_CONNECTED and res["ran"] is False
    assert not (state / "worktrees").exists() and not (state / "runs").exists()
    assert git(repo, "worktree", "list").count("\n") == 0


def test_invalid_plan_reported(env):
    repo, _ = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch")])
    plan["tasks"][0]["owner"] = ""
    assert sched(env).run(plan)["status"] == rn.INVALID


def test_cancel_before_start_runs_nothing(env):
    repo, _ = env
    token = rn.CancelToken()
    token.set()
    res = sched(env).run(make_plan(repo, [task("A", "a", "fix_a.patch")]), cancel_token=token)
    assert res["status"] == rn.CANCELLED and res["tasks"] == {"A": "planned"} and res["waves"] == []


# ------------------------------------------------------------------ real parallel runs

def test_full_run_dependencies_collisions_and_integration(env):
    repo, state = env
    head = git(repo, "rev-parse", "HEAD")
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch"),
                            task("C", "c", "fix_c.patch", deps=["A"]),
                            task("D", "a", "fix_d.patch", paths=["a.py", "tests/test_d.py"])])
    s = sched(env)
    # wave 2 runs on an integration tree the operator never trusted -> only self-reported; accept explicitly
    res = s.run(plan, accept_unisolated=True, accept_untrusted_code=True)
    assert res["status"] == rn.EXECUTED_UNISOLATED, res
    assert res["tasks"] == {"A": "verified", "B": "verified", "C": par.ACCEPTED_UNISOLATED, "D": par.ACCEPTED_UNISOLATED}
    assert res["integration"]["trust"] == par.TRUST_SELF and res["task_info"]["C"]["trust"] == par.TRUST_SELF
    assert [w["tasks"] for w in res["waves"]] == [["A", "B"], ["C", "D"]]
    assert res["serialized"][0]["task"] == "D" and res["serialized"][0]["conflicts_with"] == ["A"]
    assert res["peak_concurrency"] <= 2
    integ = res["integration"]
    # integration branch has every fix; user's repo/branch untouched and clean
    assert "return 1" in git(repo, "show", f"{integ['branch']}:a.py") and "def g" in git(repo, "show", f"{integ['branch']}:a.py")
    assert "return 1" in git(repo, "show", f"{integ['branch']}:b.py")
    assert "return 1" in git(repo, "show", f"{integ['branch']}:c.py")
    assert git(repo, "rev-parse", "HEAD") == head and git(repo, "status", "--porcelain") == ""
    assert integ["base_sha"] == head and integ["head_sha"] != head
    # combined patch applies to the base through a normal git operation
    patch_file = state / "combined.patch"
    patch_file.write_bytes(integ["patch"])
    git(repo, "apply", "--check", str(patch_file))
    # per-task branches retained for review; task worktree dirs removed (only integration remains)
    branches = git(repo, "branch", "--list", "shabi/wt/*")
    assert branches.count("shabi/wt/") == 5  # 4 tasks + integration
    mgr = wt.WorktreeManager(repo, state / "worktrees", config=dict(wt.load_config("worktrees.yaml")))
    live = [m for m in mgr._load_all() if m["status"] not in ("removed",)]
    assert [m["task_id"] for m in live] == ["__integration__"]


def test_two_independent_tasks_really_run_concurrently(env):
    repo, _ = env
    barrier = threading.Barrier(2, timeout=60)

    class BarrierProvider(LocalCommandProvider):
        def execute(self, brief, sandbox, boundary):
            barrier.wait()  # both implementers must be inside execute() at the same time
            return super().execute(brief, sandbox, boundary)

    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch")])
    res = sched(env, provider(cls=BarrierProvider)).run(plan)
    assert res["status"] == rn.EXECUTED_VERIFIED, res
    assert res["peak_concurrency"] == 2


def test_conflicting_tasks_never_run_concurrently(env):
    repo, _ = env
    active, peak, lock = [0], [0], threading.Lock()

    class Probe(LocalCommandProvider):
        def execute(self, brief, sandbox, boundary):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            try:
                return super().execute(brief, sandbox, boundary)
            finally:
                with lock:
                    active[0] -= 1

    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("D", "a", "fix_d.patch", paths=["a.py", "tests/test_d.py"])])
    res = sched(env, provider(cls=Probe)).run(plan, accept_untrusted_code=True)  # wave 2 runs on an untrusted integration tree
    assert res["status"] == rn.EXECUTED_UNISOLATED and peak[0] == 1  # D ran on the untrusted integration tree
    assert [w["tasks"] for w in res["waves"]] == [["A"], ["D"]]


def test_dependent_task_sees_dependency_result(env):
    repo, _ = env
    # D (depends on A) needs A's change to a.py to exist because its patch is incremental
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"),
                            task("D", "a", "fix_d.patch", deps=["A"], paths=["a.py", "tests/test_d.py"])])
    res = sched(env).run(plan, accept_untrusted_code=True)  # D runs on an untrusted integration tree (self-reported)
    # D's incremental patch only applies if it really started from A's result
    assert res["task_info"]["D"]["runner_status"] == rn.EXECUTED_UNISOLATED
    assert res["tasks"] == {"A": "verified", "D": par.UNISOLATED} and [w["tasks"] for w in res["waves"]] == [["A"], ["D"]]


def test_max_parallel_one_is_fully_sequential(env):
    repo, _ = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch")])
    res = sched(env, max_parallel=1).run(plan)
    assert [w["tasks"] for w in res["waves"]] == [["A"], ["B"]] and res["peak_concurrency"] == 1


def test_failed_task_blocks_dependants_but_not_independents(env):
    repo, _ = env
    bad = task("A", "a", "fix_b.patch")  # wrong patch for a.py -> git apply changes b.py -> boundary violation / fail
    plan = make_plan(repo, [bad, task("B", "b", "fix_b.patch"), task("C", "c", "fix_c.patch", deps=["A"])])
    res = sched(env).run(plan)
    assert res["status"] == rn.FAILED
    assert res["tasks"] == {"A": "failed", "B": "verified", "C": "blocked"}
    assert "dependency not verified" in res["task_info"]["C"]["reason"]
    integ = res["integration"]
    assert "return 1" in git(repo, "show", f"{integ['branch']}:b.py")
    assert "return 0" in git(repo, "show", f"{integ['branch']}:a.py")


def test_review_needed_task_is_not_integrated(env):
    repo, _ = env
    risky = task("A", "a", "fix_a.patch", risk="high", reviewer="rev")
    plan = make_plan(repo, [risky, task("C", "c", "fix_c.patch", deps=["A"]), task("B", "b", "fix_b.patch")])
    res = sched(env).run(plan)
    assert res["status"] == rn.REVIEW_NEEDED
    assert res["tasks"] == {"A": "review-needed", "C": "blocked", "B": "verified"}
    assert "NOT integrated" in res["task_info"]["A"]["reason"]
    assert "return 0" in git(repo, "show", f"{res['integration']['branch']}:a.py")


def test_integration_conflict_marks_task_and_blocks_dependants(env, monkeypatch):
    repo, _ = env
    s = sched(env)
    real = s._apply

    calls = {"n": 0}

    def fake(mgr, h, patch):
        calls["n"] += 1
        if calls["n"] == 1:
            return False, "simulated conflict"
        return real(mgr, h, patch)

    monkeypatch.setattr(s, "_apply", fake)
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("C", "c", "fix_c.patch", deps=["A"])])
    res = s.run(plan)
    assert res["tasks"] == {"A": "conflict", "C": "blocked"} and res["status"] == rn.FAILED
    assert "does not apply" in res["task_info"]["A"]["reason"]


def test_apply_helper_rejects_non_applying_patch(env, tmp_path):
    repo, _ = env
    mgr = wt.WorktreeManager(repo, tmp_path / "s2", config=dict(wt.load_config("worktrees.yaml")))
    h = mgr.create("T", "o")
    ok, why = par.ParallelScheduler._apply(mgr, h, b"diff --git a/nope b/nope\n--- a/nope\n+++ b/nope\n@@ -1 +1 @@\n-x\n+y\n")
    assert not ok and why


def test_runs_are_deterministic_across_repeats(tmp_path):
    outs = []
    for i in range(2):
        repo = make_multi_repo(tmp_path / f"r{i}")
        plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch"),
                                task("C", "c", "fix_c.patch", deps=["A"])])
        res = par.ParallelScheduler(repo, tmp_path / f"s{i}", provider()).run(plan, accept_unisolated=True, accept_untrusted_code=True)
        assert res["status"] == rn.EXECUTED_UNISOLATED
        outs.append((res["integration"]["patch_sha256"], res["waves"], res["tasks"]))
    assert outs[0] == outs[1]


def test_dirty_user_repo_is_refused_and_untouched(env):
    repo, state = env
    write(repo / "notes.txt", "user scratch")
    res = sched(env).run(make_plan(repo, [task("A", "a", "fix_a.patch")]))
    assert res["status"] == rn.INVALID and res["ran"] is False and "uncommitted" in res["errors"][0]
    assert (repo / "notes.txt").read_text() == "user scratch"
    assert not (state / "runs").exists()


# ------------------------------------------------------------------ trust / isolation honesty

def test_trusted_single_wave_is_verified_success(env):
    repo, _ = env
    res = sched(env).run(make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch")]))
    assert res["status"] == rn.EXECUTED_VERIFIED and res["tasks"] == {"A": "verified", "B": "verified"}
    assert res["integration"]["trust"] == "verified-only"


def test_untrusted_repo_is_unisolated_and_not_integrated_by_default(tmp_path):
    repo = make_multi_repo(tmp_path / "repo", trusted=False)
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("C", "c", "fix_c.patch", deps=["A"])])
    res = par.ParallelScheduler(repo, tmp_path / "s", provider()).run(plan, accept_untrusted_code=True)
    assert res["status"] == rn.EXECUTED_UNISOLATED and res["status"] != rn.EXECUTED_VERIFIED
    assert res["tasks"] == {"A": par.UNISOLATED, "C": "blocked"}
    assert res["task_info"]["A"]["trust"] == par.TRUST_SELF and "NOT integrated" in res["task_info"]["A"]["reason"]
    assert "return 0" in git(repo, "show", f"{res['integration']['branch']}:a.py")  # nothing integrated
    assert res["integration"]["trust"] == "verified-only" and git(repo, "status", "--porcelain") == ""


def test_accept_unisolated_integrates_but_labels(tmp_path):
    repo = make_multi_repo(tmp_path / "repo", trusted=False)
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("C", "c", "fix_c.patch", deps=["A"])])
    res = par.ParallelScheduler(repo, tmp_path / "s", provider()).run(plan, accept_unisolated=True, accept_untrusted_code=True)
    assert res["status"] == rn.EXECUTED_UNISOLATED, res["task_info"]
    assert res["tasks"] == {"A": par.ACCEPTED_UNISOLATED, "C": par.ACCEPTED_UNISOLATED}
    assert "return 1" in git(repo, "show", f"{res['integration']['branch']}:a.py")
    assert res["integration"]["trust"] == par.TRUST_SELF and res["task_info"]["A"]["trust"] == par.TRUST_SELF
    assert res["task_info"]["A"]["state"] == par.ACCEPTED_UNISOLATED != "verified"


def test_unisolated_never_masks_a_failure(tmp_path):
    repo = make_multi_repo(tmp_path / "repo", trusted=False)
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "a", "fix_b.patch")])  # B's patch hits b.py: violation
    res = par.ParallelScheduler(repo, tmp_path / "s", provider()).run(plan, accept_unisolated=True, accept_untrusted_code=True)
    assert res["status"] == rn.FAILED


# ---------------------------------------------------------------- default-deny (round 5 review)
def test_untrusted_repo_with_the_default_is_blocked_and_no_code_runs(tmp_path):
    marker = tmp_path / "SCHEDULER_RAN_UNTRUSTED_CODE"
    repo = make_multi_repo(tmp_path / "repo", trusted=False)
    write(repo / "conftest.py", "open(%r, 'w').write('x')" % str(marker) + chr(10))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "conftest")
    plan = make_plan(repo, [task("A", "a", "fix_a.patch")])
    res = par.ParallelScheduler(repo, tmp_path / "s", provider()).run(plan)
    assert res["status"] == rn.BLOCKED_BY_POLICY and res["ran"] is False and not marker.exists()
    assert "not operator-trusted" in " ".join(res["errors"]) and not (tmp_path / "s" / "worktrees").exists()
    # the explicit override is the only way in
    res = par.ParallelScheduler(repo, tmp_path / "s2", provider()).run(plan, accept_untrusted_code=True)
    assert marker.exists() and res["status"] in (rn.EXECUTED_UNISOLATED, rn.FAILED)


def test_agent_kind_provider_with_the_default_is_blocked_even_on_a_trusted_repo(tmp_path):
    repo = make_multi_repo(tmp_path / "repo", trusted=True)
    agent = provider()
    agent.kind = "agent-harness"
    res = par.ParallelScheduler(repo, tmp_path / "s", agent).run(make_plan(repo, [task("A", "a", "fix_a.patch")]))
    assert res["status"] == rn.BLOCKED_BY_POLICY and "agent-authored" in " ".join(res["errors"])


def test_later_wave_on_an_untrusted_integration_tree_is_blocked_per_task_and_overall(env):
    repo, _ = env
    plan = make_plan(repo, [task("A", "a", "fix_a.patch"),
                            task("D", "a", "fix_d.patch", deps=["A"], paths=["a.py", "tests/test_d.py"])])
    res = sched(env).run(plan)  # trusted repo: wave 1 runs; wave 2 runs on a tree the operator never trusted
    assert res["tasks"]["A"] == "verified" and res["tasks"]["D"] == "blocked"
    assert res["task_info"]["D"]["policy_blocked"] is True and res["status"] == rn.BLOCKED_BY_POLICY
