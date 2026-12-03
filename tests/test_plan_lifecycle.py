import copy
import json
import os

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.plan_lifecycle import PlanError, PlanStore, StaleRevisionError


def task(tid, **kw):
    base = {
        "id": tid, "owner": "alice", "risk": "low", "deps": [],
        "acceptance_criteria": ["works"], "allowed_paths": ["src/a.py"],
        "test_refs": ["tests/test_a.py::test_x"], "expected_evidence": ["tests"],
    }
    base.update(kw)
    return base


class _Store:
    """Evidence store stand-in: every content address resolves (round 7: done-state refs must resolve at the transition)."""
    def exists(self, ref):
        return isinstance(ref, str) and ref.startswith("sha256:")


STORE = _Store()


def good():
    return {"tests": {"passed": True, "ref": "sha256:" + "b" * 64}}


def run_plan(*a, **kw):
    kw.setdefault("evidence_store", STORE)
    return pl.run_plan(*a, **kw)


# Test-only approval authority: per-reviewer keys live in the test, never in the repo.
KEYS = {"bob": b"bob-test-key-0123456789", "carol": b"carol-test-key-012345678"}
AUTH = pl.ApprovalAuthority.token_only_for_tests(lambda ident: KEYS.get(ident))


def addressed():
    return {"tests": {"passed": True, "ref": "sha256:" + "a" * 64}}


def mk(tmp_path, *tasks):
    return pl.new_plan("p1", str(tmp_path), list(tasks) or [task("t1")])


def go(plan, tid, to, **kw):
    kw.setdefault("evidence_store", STORE)
    return pl.transition_task(plan, tid, to, expected_revision=plan["revision"], **kw)


# ---- validation
def test_valid_plan_has_no_errors(tmp_path):
    assert pl.validate_plan(mk(tmp_path, task("a"), task("b", deps=["a"]))) == []


def test_cycle_detected(tmp_path):
    with pytest.raises(PlanError, match="cycle"):
        mk(tmp_path, task("a", deps=["b"]), task("b", deps=["a"]))


def test_self_dependency_detected(tmp_path):
    with pytest.raises(PlanError, match="itself"):
        mk(tmp_path, task("a", deps=["a"]))


def test_unknown_dependency(tmp_path):
    with pytest.raises(PlanError, match="unknown dependency"):
        mk(tmp_path, task("a", deps=["zzz"]))


def test_duplicate_ids(tmp_path):
    with pytest.raises(PlanError, match="duplicate"):
        mk(tmp_path, task("a"), task("a"))


@pytest.mark.parametrize("bad", ["../outside.py", "/etc/hosts", "C:\\win\\x", "src/../../x", "\\\\server\\share"])
def test_paths_must_stay_in_root(tmp_path, bad):
    with pytest.raises(PlanError, match="path"):
        mk(tmp_path, task("a", allowed_paths=[bad]))


def test_nested_path_with_dotdot_inside_root_ok(tmp_path):
    mk(tmp_path, task("a", allowed_paths=["src/x/../y.py", "src/**"]))


def test_missing_required_fields(tmp_path):
    with pytest.raises(PlanError) as e:
        mk(tmp_path, task("a", acceptance_criteria=[], expected_evidence=[], owner=""))
    msg = str(e.value)
    assert "acceptance_criteria" in msg and "expected_evidence" in msg and "owner" in msg


def test_invalid_risk_and_retry_cap(tmp_path):
    with pytest.raises(PlanError, match="risk"):
        mk(tmp_path, task("a", risk="meh"))
    with pytest.raises(PlanError, match="max_retries"):
        mk(tmp_path, task("a", max_retries=99))


def test_test_ref_must_not_be_a_command(tmp_path):
    with pytest.raises(PlanError, match="test_ref"):
        mk(tmp_path, task("a", test_refs=["pytest -q; echo hi"]))


def test_high_risk_requires_independent_reviewer(tmp_path):
    with pytest.raises(PlanError, match="reviewer required"):
        mk(tmp_path, task("a", risk="high"))


def test_reviewer_equals_owner_rejected(tmp_path):
    with pytest.raises(PlanError, match="self-approval"):
        mk(tmp_path, task("a", risk="critical", reviewer="alice"))


# ---- state machine
def test_legal_happy_path(tmp_path):
    p = mk(tmp_path)
    p = go(p, "t1", "running")
    p = go(p, "t1", "verified", evidence=good())
    p = go(p, "t1", "completed")
    assert p["tasks"][0]["state"] == "completed"
    assert p["revision"] == 4


@pytest.mark.parametrize("to", ["verified", "completed", "failed", "review-needed"])
def test_illegal_transitions_from_planned(tmp_path, to):
    with pytest.raises(PlanError, match="illegal transition"):
        go(mk(tmp_path), "t1", to, evidence=good())


def test_terminal_states_are_final(tmp_path):
    p = go(mk(tmp_path), "t1", "cancelled")
    for to in pl.STATES:
        with pytest.raises(PlanError):
            go(p, "t1", to)


def test_unknown_state_and_task(tmp_path):
    p = mk(tmp_path)
    with pytest.raises(PlanError):
        go(p, "t1", "done")
    with pytest.raises(PlanError, match="unknown task"):
        go(p, "nope", "running")


def test_cannot_start_before_deps_verified(tmp_path):
    p = mk(tmp_path, task("a"), task("b", deps=["a"]))
    with pytest.raises(PlanError, match="dependencies"):
        go(p, "b", "running")


def test_verified_requires_passing_evidence(tmp_path):
    p = go(mk(tmp_path), "t1", "running")
    with pytest.raises(PlanError, match="evidence"):
        go(p, "t1", "verified")
    with pytest.raises(PlanError, match="evidence"):
        go(p, "t1", "verified", evidence={"tests": {"passed": False, "ref": "r"}})
    with pytest.raises(PlanError, match="evidence"):
        go(p, "t1", "verified", evidence={"tests": {"passed": True}})
    with pytest.raises(PlanError, match="evidence"):
        go(p, "t1", "verified", evidence={"tests": {"passed": "yes", "ref": "r"}})


def test_transition_does_not_mutate_input(tmp_path):
    p = mk(tmp_path)
    snap = copy.deepcopy(p)
    go(p, "t1", "running")
    assert p == snap


def test_stale_revision_rejected(tmp_path):
    p = mk(tmp_path)
    p2 = go(p, "t1", "running")
    with pytest.raises(StaleRevisionError):
        pl.transition_task(p2, "t1", "failed", expected_revision=p["revision"])
    with pytest.raises(StaleRevisionError):
        pl.cancel_plan(p2, expected_revision=1)
    with pytest.raises(StaleRevisionError):
        pl.recover_interrupted(p2, expected_revision=1)


def test_bounded_retries(tmp_path):
    p = mk(tmp_path, task("a", max_retries=1))
    p = go(p, "a", "running")
    p = go(p, "a", "failed")
    p = go(p, "a", "planned")
    p = go(p, "a", "running")
    p = go(p, "a", "failed")
    with pytest.raises(PlanError, match="exhausted"):
        go(p, "a", "planned")


# ---- review / no self approval
def test_review_flow_and_self_approval_rejected(tmp_path):
    p = mk(tmp_path, task("a", risk="high", reviewer="bob"))
    p = go(p, "a", "running")
    with pytest.raises(PlanError, match="independent review"):
        go(p, "a", "verified", evidence=good())
    p = go(p, "a", "review-needed", evidence=good())
    with pytest.raises(PlanError, match="reviewer"):
        go(p, "a", "verified", actor="alice")
    with pytest.raises(PlanError, match="reviewer"):
        go(p, "a", "verified", actor=None)
    with pytest.raises(PlanError, match="reviewer"):
        go(p, "a", "verified", actor="mallory")
    ev = addressed()
    tok = AUTH.sign(p["id"], p["tasks"][0], "bob", ev)
    p = pl.approve_task(p, "a", "bob", expected_revision=p["revision"], evidence=ev,
                        approval_token=tok, authority=AUTH, evidence_store=STORE)
    assert p["tasks"][0]["state"] == "verified"


def test_review_needed_not_allowed_for_low_risk(tmp_path):
    p = go(mk(tmp_path), "t1", "running")
    with pytest.raises(PlanError, match="review not required"):
        go(p, "t1", "review-needed", evidence=good())


# ---- recovery / cancellation
def test_recover_interrupted_running_task(tmp_path):
    p = go(mk(tmp_path), "t1", "running")
    p = pl.recover_interrupted(p, expected_revision=p["revision"])
    t = p["tasks"][0]
    assert t["state"] == "planned" and t["attempts"] == 1
    assert t["history"][-1]["reason"] == "recovered interrupted run"


def test_recover_fails_task_when_retries_spent(tmp_path):
    p = mk(tmp_path, task("a", max_retries=0))
    p = go(p, "a", "running")
    p = pl.recover_interrupted(p, expected_revision=p["revision"])
    assert p["tasks"][0]["state"] == "failed"


def test_recover_leaves_other_states(tmp_path):
    p = mk(tmp_path, task("a"), task("b"))
    p = go(p, "a", "running")
    p = go(p, "a", "verified", evidence=good())
    p = pl.recover_interrupted(p, expected_revision=p["revision"])
    assert p["tasks"][0]["state"] == "verified" and p["tasks"][1]["state"] == "planned"


def _integrated(p):
    """Round 7 (D3-05): a plan with more than one task needs an approved integrator review record before completion."""
    chain = {"task": {"id": "a", "risk": "low"}, "implementer": "alice", "head_sha": "h1", "diff_hash": "d1", "reviews": [
        {"role": r, "reviewer": who, "verdict": "approved", "head_sha": "h1", "diff_hash": "d1"}
        for r, who in (("specification_reviewer", "r1"), ("code_quality_reviewer", "r2"), ("independent_qa", "r3"),
                       ("integrator", "ivy"))]}
    return pl.record_integration_review(p, chain, expected_revision=p["revision"])


def test_cancel_plan(tmp_path):
    p = mk(tmp_path, task("a"), task("b"))
    p = go(p, "a", "running")
    p = go(p, "a", "verified", evidence=good())
    p = _integrated(p)
    p = go(p, "a", "completed", signed=True)
    p = pl.cancel_plan(p, expected_revision=p["revision"], reason="stop")
    assert [t["state"] for t in p["tasks"]] == ["completed", "cancelled"]
    with pytest.raises(PlanError, match="cancelled"):
        go(p, "b", "running")


# ---- persistence / atomicity
def test_store_roundtrip_and_revision_check(tmp_path):
    s = PlanStore(tmp_path / "plans" / "p.json")
    p = mk(tmp_path)
    s.save(p, expected_revision=None)
    assert s.load() == p
    p2 = go(p, "t1", "running")
    s.save(p2, expected_revision=1)
    with pytest.raises(StaleRevisionError):
        s.save(go(p, "t1", "cancelled"), expected_revision=1)
    assert s.load()["revision"] == 2


def test_store_refuses_overwrite_without_revision(tmp_path):
    s = PlanStore(tmp_path / "p.json")
    s.save(mk(tmp_path), expected_revision=None)
    with pytest.raises(StaleRevisionError):
        s.save(mk(tmp_path), expected_revision=None)


def test_atomic_write_failure_keeps_old_file(tmp_path, monkeypatch):
    plans = tmp_path / "plans"
    s = PlanStore(plans / "p.json")
    p = mk(tmp_path)
    s.save(p, expected_revision=None)
    before = (plans / "p.json").read_bytes()

    def boom(*a, **k):
        raise OSError("disk died")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        s.save(go(p, "t1", "running"), expected_revision=1)
    monkeypatch.undo()
    assert (plans / "p.json").read_bytes() == before
    assert [f.name for f in plans.iterdir()] == ["p.json"]  # no tmp or lock residue
    assert s.load()["revision"] == 1


def test_corrupt_file_fails_loudly(tmp_path):
    f = tmp_path / "p.json"
    f.write_text("{not json", encoding="utf-8")
    with pytest.raises(PlanError):
        PlanStore(f).load()
    f.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(PlanError):
        PlanStore(f).load()


def test_existing_lock_blocks_writer(tmp_path):
    s = PlanStore(tmp_path / "p.json")
    (tmp_path / "p.json.lock").write_text("x")
    with pytest.raises(PlanError, match="locked"):
        s.save(mk(tmp_path), expected_revision=None)


def test_invalid_plan_not_persisted(tmp_path):
    p = mk(tmp_path)
    p["tasks"][0]["deps"] = ["t1"]
    with pytest.raises(PlanError):
        PlanStore(tmp_path / "p.json").save(p, expected_revision=None)
    assert not (tmp_path / "p.json").exists()


# ---- run_plan
def test_plan_only_when_no_executor(tmp_path):
    p = mk(tmp_path, task("a"), task("b", deps=["a"]))
    r = run_plan(p)
    assert r["status"] == "PLAN_ONLY" and r["connection"] == "NOT_CONNECTED"
    assert all(t["state"] == "planned" for t in r["plan"]["tasks"])
    assert r["plan"]["revision"] == p["revision"]


def test_run_plan_invalid_plan_reports_invalid(tmp_path):
    p = mk(tmp_path)
    p["tasks"][0]["owner"] = ""
    assert run_plan(p, executor=lambda t: {})["status"] == "INVALID"


def test_executor_runs_in_dependency_order(tmp_path):
    p = mk(tmp_path, task("c", deps=["b"]), task("b", deps=["a"]), task("a"))
    seen = []

    def ex(t):
        seen.append(t["id"])
        return {"evidence": good()}

    r = run_plan(p, ex)
    assert seen == ["a", "b", "c"]
    assert r["status"] == "ALL_VERIFIED"
    assert all(t["state"] == "verified" for t in r["plan"]["tasks"])  # never auto-completed


def test_executor_without_evidence_never_verifies(tmp_path):
    r = run_plan(mk(tmp_path, task("a", max_retries=1)), lambda t: {"evidence": {}})
    t = r["plan"]["tasks"][0]
    # P1-A1-03: the retry budget (1) is smaller than the same-cause limit: exhaustion is an ESCALATION, not a silent failure
    assert t["state"] == "blocked" and t["attempts"] == 2
    assert t["escalation"]["same_cause_failures"] == 2 and r["status"] == "INCOMPLETE"


def test_executor_exception_recorded_and_dependents_blocked(tmp_path):
    p = mk(tmp_path, task("a", max_retries=0), task("b", deps=["a"]))

    def ex(t):
        raise RuntimeError("provider down")

    r = run_plan(p, ex)
    states = {t["id"]: t["state"] for t in r["plan"]["tasks"]}
    assert states == {"a": "blocked", "b": "blocked"}  # max_retries=0: still escalated (record), never a silent failure
    assert r["plan"]["tasks"][0]["escalation"]["same_cause_failures"] == 1
    assert any("provider down" in str(h.get("reason")) for h in r["plan"]["tasks"][0]["history"])


def test_retry_then_success(tmp_path):
    calls = {"n": 0}

    def ex(t):
        calls["n"] += 1
        return {"evidence": good()} if calls["n"] == 2 else {"evidence": {}}

    r = run_plan(mk(tmp_path), ex)
    assert r["status"] == "ALL_VERIFIED" and calls["n"] == 2


def test_run_plan_stops_at_review_needed_never_self_approves(tmp_path):
    p = mk(tmp_path, task("a", risk="critical", reviewer="bob"), task("b", deps=["a"]))
    r = run_plan(p, lambda t: {"evidence": good()})
    states = {t["id"]: t["state"] for t in r["plan"]["tasks"]}
    assert states == {"a": "review-needed", "b": "blocked"}
    assert r["status"] == "REVIEW_NEEDED"


def test_run_plan_persists_with_store_and_resumes_interrupted(tmp_path):
    s = PlanStore(tmp_path / "p.json", evidence_store=STORE)  # round 8: done-state claims need a store or signing
    p = mk(tmp_path, task("a"))
    s.save(p, expected_revision=None)
    crashed = go(p, "a", "running")  # simulated crash mid-run
    s.save(crashed, expected_revision=1)
    r = run_plan(s.load(), lambda t: {"evidence": good()}, store=s)
    assert r["status"] == "ALL_VERIFIED"
    assert s.load()["tasks"][0]["state"] == "verified"
    assert s.load()["revision"] == r["plan"]["revision"]


def test_executor_receives_copy_and_cannot_mutate_plan(tmp_path):
    def ex(t):
        t["state"] = "completed"
        t["owner"] = "evil"
        return {"evidence": good()}

    r = run_plan(mk(tmp_path), ex)
    assert r["plan"]["tasks"][0]["owner"] == "alice"
    assert r["plan"]["tasks"][0]["state"] == "verified"


def _mk(**over):
    task = {"id": "t1", "title": "x", "deps": [], "acceptance_criteria": ["a"], "allowed_paths": ["src"],
            "test_refs": ["tests/x.py::t"], "expected_evidence": ["tests"], "owner": "impl", "risk": "high",
            "reviewer": "rev"}
    task.update(over)
    return task


def test_hand_edited_done_state_without_evidence_or_review_is_invalid(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [_mk()])
    plan["tasks"][0]["state"] = "verified"
    errs = pl.validate_plan(plan)
    assert any("without passing evidence" in e for e in errs)
    plan["tasks"][0]["evidence"] = {"tests": {"passed": True, "ref": "r"}}
    assert any("independent review approval" in e for e in pl.validate_plan(plan))


def test_identity_comparison_is_case_and_whitespace_insensitive(tmp_path):
    with pytest.raises(PlanError):
        pl.new_plan("p", str(tmp_path), [_mk(owner="Bob", reviewer="bob ")])


def test_malformed_task_shapes_are_clear_errors_not_crashes(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [_mk()])
    plan["tasks"].append("not-a-task")
    assert pl.validate_plan(plan) == ["every task must be a mapping"]
    plan = pl.new_plan("p", str(tmp_path), [_mk()])
    plan["tasks"][0]["allowed_paths"] = "../../etc"
    assert any("allowed_paths must be a list" in e for e in pl.validate_plan(plan))
    plan["tasks"][0]["allowed_paths"] = ["src"]; plan["tasks"][0]["deps"] = "abc"
    assert any("deps must be a list" in e for e in pl.validate_plan(plan))


def test_stale_lock_is_expired_but_fresh_lock_is_respected(tmp_path):
    import os, time
    store = PlanStore(tmp_path / "plan.json")
    plan = pl.new_plan("p", str(tmp_path), [_mk(risk="low", reviewer=None)])
    lock = tmp_path / "plan.json.lock"
    lock.write_text("1 1", encoding="utf-8")
    with pytest.raises(PlanError):
        store.save(plan, expected_revision=None)
    old = time.time() - 10_000
    os.utime(lock, (old, old))
    store.save(plan, expected_revision=None)
    assert store.load()["id"] == "p"


# ---- P1-A1-03: same-cause failure escalation ----
def test_same_cause_failure_escalates_to_blocked_with_record(tmp_path):
    p = mk(tmp_path, task("a", max_retries=5))
    calls = []

    def boom(t):
        calls.append(1)
        raise RuntimeError("same root cause")

    r = run_plan(p, boom)
    t = r["plan"]["tasks"][0]
    assert t["state"] == "blocked" and len(calls) == 2  # never an infinite loop, far below the retry cap
    assert t["escalation"]["same_cause_failures"] == 2 and "same root cause" in t["escalation"]["cause"]
    assert r["status"] == "INCOMPLETE"


def test_different_causes_do_not_escalate_early(tmp_path):
    p = mk(tmp_path, task("a", max_retries=2))
    seq = iter(["one", "two", "three"])

    def boom(t):
        raise RuntimeError(next(seq))

    t = run_plan(p, boom)["plan"]["tasks"][0]
    assert t["state"] == "failed" and t["attempts"] == 3 and "escalation" not in t  # retry cap, not escalation


def test_failed_to_blocked_records_escalation_directly(tmp_path):
    p = go(go(mk(tmp_path), "t1", "running"), "t1", "failed", reason="x")
    t = go(p, "t1", "blocked")["tasks"][0]
    assert t["state"] == "blocked" and t["escalation"]["cause"] == "x"


# ---- P1-D1-05: pre-start budget / capability rejection ----
def test_plan_over_context_budget_is_rejected_before_start(tmp_path):
    p = mk(tmp_path)
    p["context_budget"] = {"status": "BLOCKED"}  # routing plan['context_loading']['budget']['status']
    assert any("context budget" in e for e in pl.validate_plan(p))
    r = run_plan(p, lambda t: {"evidence": good()})
    assert r["status"] == "INVALID" and r["plan"]["tasks"][0]["state"] == "planned"
    p["context_budget"] = {"status": "BLOCKED", "approved": True}
    assert pl.validate_plan(p) == []
    p["context_budget"] = {"status": "OK"}
    assert pl.validate_plan(p) == []


def test_plan_with_unavailable_capability_is_rejected(tmp_path):
    p = mk(tmp_path)
    p["unavailable_capabilities"] = ["tool:ghost"]
    assert any("unavailable capabilities" in e for e in pl.validate_plan(p))
    assert run_plan(p, lambda t: {"evidence": good()})["status"] == "INVALID"


# ---- P1-D1-09: investigate vs edit phase ----
def test_investigate_phase_cannot_carry_write_capability(tmp_path):
    with pytest.raises(PlanError, match="investigate phase"):
        mk(tmp_path, task("a", phase="investigate"))  # not read_only
    with pytest.raises(PlanError, match="investigate phase"):
        mk(tmp_path, task("a", phase="investigate", read_only=True, write_paths=["src/a.py"]))
    assert mk(tmp_path, task("a", phase="investigate", read_only=True, allowed_paths=[]))


def test_edit_phase_requires_declared_allowed_paths(tmp_path):
    with pytest.raises(PlanError, match="edit phase requires declared allowed_paths"):
        mk(tmp_path, task("a", phase="edit", allowed_paths=[]))
    with pytest.raises(PlanError, match="edit phase cannot be read_only"):
        mk(tmp_path, task("a", phase="edit", read_only=True))
    assert mk(tmp_path, task("a", phase="edit"))


@pytest.mark.parametrize("mr", [0, 1, 2, 3])
def test_same_cause_escalation_record_at_every_retry_budget(tmp_path, mr):
    """Round-10 P1-A1-03: with max_retries 0/1 the same-cause escalation record must still be produced."""
    def boom(t):
        raise RuntimeError("same root cause")
    r = run_plan(mk(tmp_path, task("a", max_retries=mr)), boom)
    t = r["plan"]["tasks"][0]
    assert t["state"] == "blocked" and t["escalation"]["cause"].endswith("same root cause")
    assert t["escalation"]["same_cause_failures"] == min(2, mr + 1)


def test_different_causes_at_budget_one_still_fail_not_escalate(tmp_path):
    seq = iter(["one", "two"])
    def boom(t):
        raise RuntimeError(next(seq))
    r = run_plan(mk(tmp_path, task("a", max_retries=1)), boom)
    assert r["plan"]["tasks"][0]["state"] == "failed" and r["status"] == "FAILED"


# ---- P1-D1-05: pre-start policy fields come from a real derivation, capability refs are checked against the registry
def test_derive_plan_policy_blocks_unregistered_capability(tmp_path):
    with pytest.raises(PlanError, match="not in the registry"):   # new_plan/validate_plan check refs against the registry
        mk(tmp_path, task("a", capabilities=["skill:no-such-skill-xyz"]))
    p = mk(tmp_path)
    p["tasks"][0]["capabilities"] = ["skill:no-such-skill-xyz"]
    assert any("not in the registry" in e for e in pl.validate_plan(p))
    d = pl.derive_plan_policy(p)
    assert d["unavailable_capabilities"] == ["skill:no-such-skill-xyz"]
    assert any("unavailable capabilities" in e for e in pl.validate_plan(d))
    assert run_plan(d, lambda t: {"evidence": good()})["status"] == "INVALID"


def test_registered_capability_passes_and_derives_empty(tmp_path):
    from shabi_platform.registry import load_bundle
    b = load_bundle()
    skill = sorted(b.skills)[0]
    p = mk(tmp_path, task("a", capabilities=[f"skill:{skill}"]))
    assert pl.validate_plan(p) == []
    assert pl.derive_plan_policy(p)["unavailable_capabilities"] == []


def test_derive_plan_policy_context_budget_blocked(tmp_path):
    p = mk(tmp_path)
    d = pl.derive_plan_policy(p, context_estimate_tokens=10_000, context_budget_tokens=1_000)
    assert d["context_budget"]["status"] == "BLOCKED"
    assert any("context budget" in e for e in pl.validate_plan(d))
    ok = pl.derive_plan_policy(p, context_estimate_tokens=100, context_budget_tokens=1_000)
    assert ok["context_budget"]["status"] == "OK" and pl.validate_plan(ok) == []
    warn = pl.derive_plan_policy(p, context_estimate_tokens=900, context_budget_tokens=1_000)
    assert warn["context_budget"]["status"] == "WARN"


# ---- P1-D1-07 / (g): a signature is not proof of an honest dict
def test_signed_store_refuses_handcrafted_done_state(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    p = mk(tmp_path)
    t = p["tasks"][0]
    t["state"], t["evidence"] = "verified", good()
    store = PlanStore(tmp_path / "plan.json", sign=True)
    with pytest.raises(PlanError, match="no transition history"):
        store.save(p, expected_revision=None)
