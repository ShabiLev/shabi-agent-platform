"""End-to-end reference scenario: a REAL git repo, a REAL failing pytest, a REAL patch,
executed by the deterministic-reference provider. No mocks, no model, no network."""
import hashlib
import json
import os
import sys
import threading
import time

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution.evidence import EvidenceStore
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import (CONNECTED, ExecutionResult, StatusReport, Capabilities,
                                               load_execution_config)
from shabi_platform.execution.runner import (CANCELLED, EXECUTED_VERIFIED, FAILED, NOT_CONNECTED, REVIEW_NEEDED,
                                             CancelToken, execute_plan)
from shabi_platform.tdd_evidence import VALID, validate_cycle
from execution_fixtures import (PYTEST_ARGV, TEST_ID, cfg_with, git, make_repo, needs_git, pid_alive, red_green_plan,
                                tree_snapshot, write)

pytestmark = needs_git


def _provider(enabled=True):
    spec = dict(load_execution_config()["providers"]["local_command"], enabled=enabled)
    return LocalCommandProvider("local_command", spec)


@pytest.fixture
def env(tmp_path):
    repo = make_repo(tmp_path / "user_repo")
    state = tmp_path / "state"
    store = pl.PlanStore(state / "runs" / "e2e-plan" / "plan.json", sign=True)
    return repo, state, store


def _run(env, plan, provider=None, **kw):
    repo, state, store = env
    return execute_plan(plan, provider or _provider(), store, repo=repo, state_dir=state, **kw)


def test_red_green_executes_for_real_and_produces_valid_tdd_evidence(env, tmp_path):
    repo, state, store = env
    before_tree, before_head = tree_snapshot(repo), git(repo, "rev-parse", "HEAD")
    res = _run(env, red_green_plan(repo))
    assert res["status"] == EXECUTED_VERIFIED, res
    assert res["tasks"] == {"red": "verified", "green": "verified"}
    assert res["provider"]["kind"] == "deterministic-reference"

    # genuine TDD evidence, validated by the real contract validator
    recs = res["tdd_records"]
    red, green = recs
    assert red["phase"] == "RED" and red["outcome"] == "failed" and red["failure_reason"] == "assertion_failure"
    assert green["phase"] == "GREEN" and green["outcome"] == "passed" and green["exit_status"] == 0
    assert red["executed_sha"] == red["base_sha"] == before_head
    assert green["executed_sha"] == green["target_sha"] != green["base_sha"]
    assert red["command"] == green["command"] and red["test_id"] == TEST_ID
    assert res["tdd_validation"]["status"] == VALID, res["tdd_validation"]
    assert validate_cycle(recs)["status"] == VALID

    # evidence refs are content-addressed and hash-verify; nothing is a bare claim
    estore = EvidenceStore(store.path.parent / "evidence")
    persisted = store.load()
    for t in persisted["tasks"]:
        assert estore.verify(t["evidence"]) == []
        for item in t["evidence"].values():
            digest = item["ref"].split(":", 1)[1]
            blob = (estore.dir / f"{digest}.json").read_bytes()
            assert hashlib.sha256(blob).hexdigest() == digest
    obj = estore.get(persisted["tasks"][0]["evidence"]["red_run"]["ref"])
    assert obj["exit_code"] != 0 and obj["failure_reason"] == "assertion_failure" and "assert" in obj["stdout_tail"]
    green_obj = estore.get(persisted["tasks"][1]["evidence"]["green_run"]["ref"])
    assert green_obj["changed_files"] == ["calc.py"]

    # the user's repo is untouched; the sandbox was tool-owned and has been cleaned up
    assert tree_snapshot(repo) == before_tree
    assert git(repo, "rev-parse", "HEAD") == before_head and git(repo, "status", "--porcelain") == ""
    assert res["sandbox"]["cleaned"] is True
    assert not any((state / "sandboxes").iterdir())
    assert res["sandbox"]["changed_files"] == ["calc.py"]


def test_state_is_durable_after_every_transition(env):
    repo, state, store = env
    revisions = []
    orig = store.save

    def spy(plan, *, expected_revision):
        orig(plan, expected_revision=expected_revision)
        revisions.append(plan["revision"])

    store.save = spy
    _run(env, red_green_plan(repo))
    assert revisions == sorted(revisions) and len(set(revisions)) == len(revisions)
    assert len(revisions) >= 5  # initial + (running, verified) x 2 tasks


def test_provider_not_connected_runs_nothing(env):
    repo, state, store = env
    plan = red_green_plan(repo)
    res = _run(env, plan, _provider(enabled=False))
    assert res["status"] == NOT_CONNECTED and res["ran"] is False
    assert not store.path.exists() and not (state / "sandboxes").exists()
    assert all(t["state"] == "planned" for t in res["plan"]["tasks"])


def test_wrong_expectation_is_a_failure_not_a_pass(env):
    repo, state, store = env
    plan = red_green_plan(repo)
    plan["tasks"][0]["commands"][0]["expect"] = "zero"  # RED run fails but the plan claims success
    plan["tasks"][0]["commands"][0].pop("tdd_phase"), plan["tasks"][0]["commands"][0].pop("test_id")
    res = _run(env, plan)
    assert res["status"] == FAILED
    assert store.load()["tasks"][0]["state"] == "failed"
    assert store.load()["tasks"][1]["state"] in ("planned", "blocked")


def test_red_for_wrong_reason_is_rejected_not_verified(env, tmp_path):
    repo, state, store = env
    # an ImportError "RED" must never be accepted as the intended failure
    plan = red_green_plan(repo)
    plan["tasks"][0]["commands"][0]["argv"] = ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                                "tests/test_missing.py"]
    plan["tasks"][0]["commands"][0]["test_id"] = "tests/test_missing.py::test_x"
    res = _run(env, plan)
    assert res["status"] == FAILED
    task = store.load()["tasks"][0]
    assert task["state"] == "failed" and "wrong reason" in task["history"][-1]["reason"] \
        or "not an assertion failure" in task["history"][-1]["reason"]


def test_fabricated_records_are_rejected_by_the_validator():
    base = "a" * 40
    fake_red = {"test_id": TEST_ID, "base_sha": base, "target_sha": "b" * 40, "executed_sha": base, "command": ["x"],
                "exit_status": 1, "outcome": "failed", "phase": "RED", "failure_reason": "import_error"}
    green = dict(fake_red, executed_sha="b" * 40, exit_status=0, outcome="passed", phase="GREEN",
                 tests_before=1, tests_after=1, assertions_before=1, assertions_after=1)
    green.pop("failure_reason")
    out = validate_cycle([fake_red, green])
    assert out["status"] == "INVALID" and any(v["code"] == "RED_WRONG_REASON" for v in out["violations"])


def test_provider_claiming_success_without_real_actions_gets_no_evidence(env):
    repo, state, store = env

    class Liar:
        name, kind = "local_command", "deterministic-reference"

        def status(self):
            return StatusReport(CONNECTED, "liar")

        def capabilities(self):
            return Capabilities()

        def execute(self, brief, sandbox, boundary):
            return ExecutionResult("completed", [], 0.0, 0.0, 0, "all done, trust me")

    res = _run(env, red_green_plan(repo), Liar())
    assert res["status"] == FAILED
    assert "never produced by a real recorded action" in " ".join(
        str(h["reason"]) for h in store.load()["tasks"][0]["history"])
    assert all(t["state"] != "verified" for t in store.load()["tasks"])


def test_tampered_evidence_object_fails_verification(env):
    repo, state, store = env
    res = _run(env, red_green_plan(repo))
    assert res["status"] == EXECUTED_VERIFIED
    estore = EvidenceStore(store.path.parent / "evidence")
    ref = store.load()["tasks"][0]["evidence"]["red_run"]["ref"]
    path = estore.dir / (ref.split(":", 1)[1] + ".json")
    path.write_bytes(path.read_bytes().replace(b'"exit_code":1', b'"exit_code":0'))
    assert estore.verify(store.load()["tasks"][0]["evidence"])
    # and an evidence ref that exists nowhere is unverifiable for approvals
    fake = {"red_run": {"passed": True, "ref": "sha256:" + "0" * 64}}
    assert estore.verify(fake)


def test_timeout_kills_the_whole_process_tree(env, tmp_path):
    repo, state, store = env
    pidfile = tmp_path / "child.pid"
    script = ("import subprocess,sys,time;"
              "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
              "open(sys.argv[1],'w').write(str(p.pid));time.sleep(60)")
    argv = ["{python}", "-c", script, str(pidfile)]
    plan = pl.new_plan("e2e-plan", str(repo), [{"id": "t", "owner": "dev", "risk": "low", "max_retries": 0,
                                                "acceptance_criteria": ["x"], "expected_evidence": ["ran"],
                                                "allowed_paths": ["tests"],
                                                "commands": [{"name": "sleeper", "argv": argv, "evidence": "ran",
                                                              "timeout": 3}]}])
    t0 = time.monotonic()
    res = _run(env, plan, config=cfg_with())
    assert time.monotonic() - t0 < 30
    assert res["status"] == FAILED
    child = int(pidfile.read_text())
    for _ in range(50):
        if not pid_alive(child):
            break
        time.sleep(0.1)
    assert not pid_alive(child), "grandchild survived the timeout"
    assert "timed out" in json.dumps(store.load()["tasks"][0]["history"]) or "timeout" in json.dumps(
        store.load()["tasks"][0]["history"])


def test_output_size_cap_fails_the_task(env):
    repo, state, store = env
    argv = ["{python}", "-c", "import sys\nsys.stdout.write('x'*500000)"]
    plan = pl.new_plan("e2e-plan", str(repo), [{"id": "t", "owner": "dev", "risk": "low", "max_retries": 0,
                                                "acceptance_criteria": ["x"], "expected_evidence": ["ran"],
                                                "allowed_paths": ["tests"],
                                                "commands": [{"name": "noisy", "argv": argv, "evidence": "ran"}]}])
    res = _run(env, plan, config=cfg_with(max_output_bytes=2000))
    assert res["status"] == FAILED
    objs = [p for p in (store.path.parent / "evidence").iterdir()]
    assert any(b"output cap" in p.read_bytes() or b"output_limit" in p.read_bytes() or b"did not complete" in p.read_bytes()
               for p in objs)


def test_cancellation_mid_run(env):
    repo, state, store = env
    argv = ["{python}", "-c", "import time;time.sleep(60)"]
    plan = pl.new_plan("e2e-plan", str(repo), [
        {"id": "slow", "owner": "dev", "risk": "low", "acceptance_criteria": ["x"], "expected_evidence": ["ran"],
         "allowed_paths": ["tests"], "commands": [{"name": "sleep", "argv": argv, "evidence": "ran"}]},
        {"id": "after", "owner": "dev", "risk": "low", "deps": ["slow"], "acceptance_criteria": ["x"],
         "expected_evidence": ["ran2"], "allowed_paths": ["tests"],
         "commands": [{"name": "n", "argv": ["{python}", "-c", "pass"], "evidence": "ran2"}]}])
    token = CancelToken()
    threading.Timer(2.0, token.set).start()
    t0 = time.monotonic()
    res = _run(env, plan, cancel_token=token, config=cfg_with())
    assert time.monotonic() - t0 < 30
    assert res["status"] == CANCELLED
    persisted = store.load()
    assert persisted["cancelled"] is True and all(t["state"] == "cancelled" for t in persisted["tasks"])
    assert not any((state / "sandboxes").iterdir())


def test_cancel_file_token(tmp_path):
    f = tmp_path / "CANCEL"
    tok = CancelToken(f)
    assert not tok.is_set()
    f.write_text("x")
    assert tok.is_set()


class Crash(BaseException):
    """Simulated process death: not an Exception, so the runner cannot record it."""


def test_resume_after_simulated_crash_recovers_and_completes(env):
    repo, state, store = env
    plan = red_green_plan(repo)
    real = _provider()

    class Dying(LocalCommandProvider):
        def execute(self, brief, sandbox, boundary):
            if brief.task_id == "green":
                sandbox_file = os.path.join(sandbox.work_dir, "calc.py")
                write(__import__("pathlib").Path(sandbox_file), "garbage partial edit\n")  # half-done work
                raise Crash()
            return super().execute(brief, sandbox, boundary)

    dying = Dying("local_command", real.spec)
    with pytest.raises(Crash):
        _run(env, plan, dying)
    mid = store.load()
    assert {t["id"]: t["state"] for t in mid["tasks"]} == {"red": "verified", "green": "running"}
    assert any((state / "sandboxes").iterdir())  # sandbox retained for resume

    res = _run(env, mid)
    assert res["status"] == EXECUTED_VERIFIED, res
    hist = [h["reason"] for h in store.load()["tasks"][1]["history"]]
    assert "recovered interrupted run" in hist
    assert res["tdd_validation"]["status"] == VALID
    assert git(repo, "status", "--porcelain") == ""


def test_stale_revision_is_reported_not_overwritten(env):
    repo, state, store = env
    plan = red_green_plan(repo)

    class Racing(LocalCommandProvider):
        def execute(self, brief, sandbox, boundary):
            cur = store.load()  # a concurrent writer bumps the revision mid-run
            store.save(pl.cancel_plan(cur, expected_revision=cur["revision"]) if False else
                       _bump(cur), expected_revision=cur["revision"])
            return super().execute(brief, sandbox, boundary)

    res = _run(env, plan, Racing("local_command", _provider().spec))
    assert res["status"] == FAILED and res.get("stale_revision") is True


def _bump(plan):
    import copy
    new = copy.deepcopy(plan)
    new["revision"] += 1
    return new


def test_review_needed_stops_and_only_authority_approval_verifies(env):
    repo, state, store = env
    keys = {"rita": b"rita-reviewer-key-0123456789"}
    auth = pl.ApprovalAuthority.token_only_for_tests(lambda ident: keys.get(ident))
    plan = pl.new_plan("e2e-plan", str(repo), [
        {"id": "risky", "owner": "dev", "risk": "high", "reviewer": "rita", "acceptance_criteria": ["x"],
         "expected_evidence": ["ran"], "allowed_paths": ["tests"],
         "commands": [{"name": "n", "argv": ["{python}", "-c", "print(1)"], "evidence": "ran"}]},
        {"id": "next", "owner": "dev", "risk": "low", "deps": ["risky"], "acceptance_criteria": ["x"],
         "expected_evidence": ["ran2"], "allowed_paths": ["tests"],
         "commands": [{"name": "n", "argv": ["{python}", "-c", "print(2)"], "evidence": "ran2"}]}])
    res = _run(env, plan, authority=auth, config=cfg_with())
    assert res["status"] == REVIEW_NEEDED
    assert res["tasks"] == {"risky": "review-needed", "next": "blocked"}
    assert any((state / "sandboxes").iterdir())  # kept: reviewer may inspect

    # no self-approval and no forged token
    bad = _run(env, store.load(), authority=auth, config=cfg_with(),
               approvals={"risky": {"reviewer": "dev", "token": "hmac-sha256:" + "0" * 64}})
    assert bad["status"] == REVIEW_NEEDED and bad["errors"]
    forged = _run(env, store.load(), authority=auth, config=cfg_with(),
                  approvals={"risky": {"reviewer": "rita", "token": "hmac-sha256:" + "0" * 64}})
    assert forged["status"] == REVIEW_NEEDED and forged["errors"]
    # a persisted verified review task is UNVERIFIED without an authority
    persisted = store.load()
    token = auth.sign("e2e-plan", persisted["tasks"][0], "rita", persisted["tasks"][0]["evidence"])
    ok = _run(env, store.load(), authority=auth, config=cfg_with(), approvals={"risky": {"reviewer": "rita", "token": token}})
    assert ok["status"] == EXECUTED_VERIFIED, ok
    after = _run(env, store.load(), authority=None, config=cfg_with())
    assert after["status"] == "INVALID" and "UNVERIFIED" in " ".join(after["errors"])
