"""P1-P-04 / P1-P-06 / P1-P-08: handoff writer + checkpoint triggers + kill-during-write atomicity, compaction and provider-handoff
resume, and budget_pressure wired into the parallel scheduler so EXHAUSTED really checkpoints and stops."""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from shabi_platform.engineering import checkpoint as cp
from shabi_platform.execution import runner as rn
from shabi_platform.observability import ledger_cost as lc
from execution_fixtures import git, needs_git
from test_engineering_checkpoint import env, make_plan  # noqa: F401  (fixture re-use)
from test_engineering_parallel import make_multi_repo, make_plan as par_plan, sched, task

pytestmark = needs_git


@pytest.fixture
def par_env(tmp_path):
    return make_multi_repo(tmp_path / "repo"), tmp_path / "state"


SRC = str(Path(__file__).resolve().parent.parent / "src")


def _cp(env, trigger="after_verified_task", **kw):
    repo, state, store = env
    plan = make_plan(store, git(repo, "rev-parse", "HEAD"))
    return cp.checkpoint_on(trigger, repo, state, plan=plan, evidence_store=store, next_action="run T2",
                            gates={"tests": "PASSED", "review": "PENDING"}, **kw)


# ------------------------------------------------------------------ P1-P-04 handoff + triggers

@pytest.mark.parametrize("trigger", cp.TRIGGERS)
def test_every_trigger_writes_checkpoint_and_handoff(env, trigger):
    res = _cp(env, trigger)
    text = Path(res["handoff"]).read_text(encoding="utf-8")
    assert res["trigger"] == trigger and trigger in text and "run T2" in text
    assert "completed: T1" in text and "pending: T2" in text and "blocked: T3" in text
    assert cp.load_checkpoint(res["path"])["label"] == trigger


def test_unknown_trigger_is_refused_and_writes_nothing(env):
    repo, state, store = env
    with pytest.raises(cp.CheckpointError):
        cp.checkpoint_on("whenever", repo, state)
    assert not list(state.rglob("*.json")) and not list(state.rglob("*.md"))


def test_handoff_is_redacted_and_never_written_for_a_tampered_checkpoint(env):
    res = _cp(env)
    text = Path(res["handoff"]).read_text(encoding="utf-8")
    assert "sk-" not in text and "[REDACTED]" not in text  # nothing secret-shaped was ever in the source
    body = Path(res["path"]).read_text(encoding="utf-8").replace("run T2", "run T9")
    Path(res["path"]).write_text(body, encoding="utf-8")
    Path(res["handoff"]).unlink()
    with pytest.raises(cp.CheckpointError):
        cp.write_handoff(res["path"])
    assert not Path(res["handoff"]).exists()


def test_checkpoint_with_a_secret_in_next_action_is_rejected_so_no_handoff_can_leak_it(env):
    repo, state, store = env
    with pytest.raises(cp.CheckpointError):
        cp.checkpoint_on("before_risky_step", repo, state, next_action="use sk-" + "a" * 30)


KILL_SCRIPT = textwrap.dedent("""
    import os, sys
    sys.path.insert(0, sys.argv[1])
    from shabi_platform.engineering import common, checkpoint as cp
    common.replace_retry = lambda tmp, dst: os._exit(9)   # the process dies after the temp file is complete, before the replace
    cp.write_handoff(sys.argv[2], trigger="killed")
""")


def test_kill_during_handoff_write_leaves_old_handoff_intact_and_no_partial_final_file(env, tmp_path):
    res = _cp(env)
    target = Path(res["handoff"])
    before = target.read_text(encoding="utf-8")
    script = tmp_path / "kill.py"
    script.write_text(KILL_SCRIPT, encoding="utf-8")
    cpl = subprocess.run([sys.executable, str(script), SRC, res["path"]], capture_output=True, text=True, timeout=120)
    assert cpl.returncode == 9, cpl.stderr
    assert target.read_text(encoding="utf-8") == before  # the previous handoff is whole
    leftovers = [p for p in target.parent.iterdir() if p.name.endswith(".tmp")]
    assert all(p.stat().st_size > 0 for p in leftovers)  # only a COMPLETE temp file can remain; never a truncated final


def test_kill_when_no_prior_handoff_exists_leaves_no_final_file(env, tmp_path):
    res = _cp(env)
    target = Path(res["handoff"])
    target.unlink()
    script = tmp_path / "kill.py"
    script.write_text(KILL_SCRIPT, encoding="utf-8")
    assert subprocess.run([sys.executable, str(script), SRC, res["path"]], capture_output=True, timeout=120).returncode == 9
    assert not target.exists()
    assert cp.load_checkpoint(res["path"])  # the checkpoint itself is untouched and valid


# ------------------------------------------------------------------ P1-P-06 compaction + provider handoff resume

def test_resume_after_context_compaction_uses_only_the_persisted_checkpoint(env):
    repo, state, store = env
    res = _cp(env, "before_compaction")
    saved_path = res["path"]
    del res  # "compaction": every in-memory object is gone; only files remain
    out = cp.resume_check(repo, saved_path, state_root=state, evidence_store=store)
    assert out["can_resume"] and out["next_action"] == "run T2"
    assert out["pending_tasks"] == ["T2", "T3"] and out["gates"] == {"tests": "PASSED", "review": "PENDING"}


def test_resume_by_a_different_provider_is_allowed_once_and_checked(env):
    repo, state, store = env
    res = _cp(env, "provider_handoff")
    first = cp.resume_check(repo, res["path"], state_root=state, evidence_store=store)  # provider B picks up
    second = cp.resume_check(repo, res["path"], state_root=state, evidence_store=store)  # provider A also tries
    assert first["can_resume"] and first["claimed"]
    assert not second["can_resume"] and second["problems"][0]["code"] == "DUPLICATE_RESUME"


def test_provider_handoff_after_head_moved_requires_revalidation_not_blind_resume(env):
    repo, state, store = env
    res = _cp(env, "provider_handoff")
    (repo / "extra.txt").write_text("x\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "moved")
    out = cp.resume_check(repo, res["path"], state_root=state, evidence_store=store)
    assert out["status"] == cp.REVALIDATE and out["stale_evidence"]


# ------------------------------------------------------------------ P1-P-08 budget pressure wired into the scheduler

def _two_wave_plan(repo):
    return par_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch", deps=["A"])])


def test_exhausted_budget_checkpoints_and_stops_before_the_next_wave(par_env):
    repo, state = par_env
    calls = []

    def pressure():
        calls.append(1)
        return lc.budget_pressure(quota_remaining_tokens=100 if len(calls) == 1 else 0, projected_remaining_tokens=10 if len(calls) == 1 else 50)

    res = sched(par_env).run(_two_wave_plan(repo), budget_pressure=pressure)
    assert res["status"] == rn.INCOMPLETE and res["tasks"] == {"A": "verified", "B": "planned"}, res
    stop = res["budget_stop"]
    assert stop["stopped"] and stop["pending"] == ["B"] and [w["tasks"] for w in res["waves"]] == [["A"]]
    body = cp.load_checkpoint(stop["checkpoint"])
    assert body["label"] == "budget_exhausted" and body["gates"]["mandatory_gates"] == "PENDING"
    assert body["plan"]["tasks"]["completed"] == ["A"] and body["plan"]["tasks"]["pending"] == ["B"]
    assert "operator decision" in Path(stop["handoff"]).read_text(encoding="utf-8")
    assert [e["status"] for e in res["budget_log"]] == ["OK", "EXHAUSTED"]


def test_exhausted_before_start_runs_nothing(par_env):
    repo, state = par_env
    res = sched(par_env).run(_two_wave_plan(repo), budget_pressure=lambda: lc.budget_pressure(quota_remaining_tokens=0, projected_remaining_tokens=5))
    assert res["status"] == rn.INCOMPLETE and res["tasks"] == {"A": "planned", "B": "planned"} and res["waves"] == []
    assert res["budget_stop"]["checkpoint"] and not (state / "runs").exists()


def test_tight_budget_reduces_wave_size(par_env):
    repo, _ = par_env
    plan = par_plan(repo, [task("A", "a", "fix_a.patch"), task("B", "b", "fix_b.patch")])
    res = sched(par_env).run(plan, budget_pressure=lambda: lc.budget_pressure(quota_remaining_tokens=100, projected_remaining_tokens=85, parallelism=2),
                                 accept_unisolated=True, accept_untrusted_code=True)  # wave 2 runs on the untrusted integration tree
    assert res["status"] == rn.EXECUTED_UNISOLATED and res["effective_max_parallel"] == 1 and res["peak_concurrency"] == 1
    assert [w["tasks"] for w in res["waves"]] == [["A"], ["B"]]


def test_unknown_or_failing_pressure_assumes_no_pressure_and_is_logged(par_env):
    repo, _ = par_env
    plan = par_plan(repo, [task("A", "a", "fix_a.patch")])

    def boom():
        raise RuntimeError("ledger offline")

    res = sched(par_env).run(plan, budget_pressure=boom)
    assert res["status"] == rn.EXECUTED_VERIFIED and res["budget_stop"] is None and res["budget_log"][0]["status"] == "UNKNOWN"


def test_without_a_budget_callable_behaviour_is_unchanged(par_env):
    repo, _ = par_env
    res = sched(par_env).run(par_plan(repo, [task("A", "a", "fix_a.patch")]))
    assert res["status"] == rn.EXECUTED_VERIFIED and res["budget_stop"] is None and res["budget_log"] == []
