"""Round 7 verification fixes: evidence refs must resolve for ANY risk (D1-07), plan schema + allowed_resources (D1-04),
whole-repo footprint for tasks without allowed paths (A1-02), cross-task integrator review (D3-05), profile signals (D1-02)."""
import hashlib
import json
from pathlib import Path

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.plan_lifecycle import PlanError, PlanStore
from shabi_platform.engineering.worktrees import detect_conflicts, footprint, serialize_batches
from shabi_platform.engineering.parallel import select_wave
from shabi_platform.profiles import classify_profile
from shabi_platform import review_roles as rr


def task(tid, **kw):
    base = {"id": tid, "owner": "alice", "risk": "low", "deps": [], "acceptance_criteria": ["works"],
            "allowed_paths": ["src/a.py"], "allowed_resources": [], "test_refs": ["tests/test_a.py::test_x"],
            "expected_evidence": ["tests"]}
    base.update(kw)
    return base


class Store:
    """Minimal evidence store: exists(ref) is True only for refs it holds."""
    def __init__(self, *refs):
        self.refs = set(refs)

    def exists(self, ref):
        return ref in self.refs


def go(plan, tid, to, **kw):
    return pl.transition_task(plan, tid, to, expected_revision=plan["revision"], **kw)


REF = "sha256:" + "a" * 64


# ------------------------------------------------------------------ D1-07: evidence refs resolve for ANY risk

@pytest.mark.parametrize("ref", ["r", "run-1", "sha256:short", "sha256:" + "Z" * 64, "../outside.txt", "/etc/passwd"])
def test_low_risk_task_cannot_reach_verified_with_unresolvable_ref(tmp_path, ref):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    plan = go(plan, "t1", "running")
    with pytest.raises(PlanError, match="evidence refs do not resolve"):
        go(plan, "t1", "verified", evidence={"tests": {"passed": True, "ref": ref}}, evidence_store=Store(REF))


def test_low_risk_sha_ref_without_an_evidence_store_is_refused_at_the_transition(tmp_path):
    plan = go(pl.new_plan("p", str(tmp_path), [task("t1")]), "t1", "running")
    with pytest.raises(PlanError, match="unverifiable"):
        go(plan, "t1", "verified", evidence={"tests": {"passed": True, "ref": REF}})


def test_sha_ref_missing_from_the_store_is_refused_and_present_one_is_accepted(tmp_path):
    plan = go(pl.new_plan("p", str(tmp_path), [task("t1")]), "t1", "running")
    with pytest.raises(PlanError, match="does not resolve"):
        go(plan, "t1", "verified", evidence={"tests": {"passed": True, "ref": REF}}, evidence_store=Store())
    ok = go(plan, "t1", "verified", evidence={"tests": {"passed": True, "ref": REF}}, evidence_store=Store(REF))
    assert ok["tasks"][0]["state"] == "verified"


def test_hash_verified_file_ref_is_accepted_for_low_risk_and_a_tampered_one_is_not(tmp_path):
    f = tmp_path / "evidence.txt"
    f.write_text("proof", encoding="utf-8")
    digest = hashlib.sha256(b"proof").hexdigest()
    plan = go(pl.new_plan("p", str(tmp_path), [task("t1", evidence_files=["evidence.txt"])]), "t1", "running")
    ev = {"tests": {"passed": True, "ref": "evidence.txt", "sha256": digest}}
    assert go(plan, "t1", "verified", evidence=ev)["tasks"][0]["state"] == "verified"
    unbound = go(pl.new_plan("p", str(tmp_path), [task("t1")]), "t1", "running")  # matching hash, but the file is not in the binding
    with pytest.raises(PlanError, match="not listed in the task's evidence binding"):
        go(unbound, "t1", "verified", evidence=ev)
    f.write_text("tampered", encoding="utf-8")
    with pytest.raises(PlanError, match="hash does not match"):
        go(plan, "t1", "verified", evidence=ev)


def test_high_risk_approval_with_nonexistent_sha_ref_and_no_store_is_refused_at_the_transition(tmp_path):
    auth = pl.ApprovalAuthority.token_only_for_tests(lambda ident: {"bob": b"bob-test-key-0123456789"}.get(ident))
    plan = pl.new_plan("p", str(tmp_path), [task("t1", risk="high", reviewer="bob")])
    plan = go(plan, "t1", "running")
    ev = {"tests": {"passed": True, "ref": "sha256:" + "d" * 64}}
    with pytest.raises(PlanError, match="unverifiable|do not resolve"):
        go(plan, "t1", "review-needed", evidence=ev)  # refused already when entering review: not only on strict reload
    plan = go(plan, "t1", "review-needed", evidence=ev, evidence_store=Store("sha256:" + "d" * 64))
    t = plan["tasks"][0]
    token = auth.sign(plan["id"], t, "bob", t["evidence"])
    with pytest.raises(PlanError, match="unverifiable|do not resolve"):
        pl.approve_task(plan, "t1", "bob", expected_revision=plan["revision"], approval_token=token, authority=auth)
    done = pl.approve_task(plan, "t1", "bob", expected_revision=plan["revision"], approval_token=token, authority=auth,
                           evidence_store=Store("sha256:" + "d" * 64))
    assert done["tasks"][0]["state"] == "verified"


def test_done_state_with_free_form_ref_is_rejected_at_load_for_any_risk(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    plan["tasks"][0].update(state="verified", evidence={"tests": {"passed": True, "ref": "r"}})
    errs = pl.validate_plan(plan)
    assert any("unresolvable evidence" in e and "t1" in e for e in errs)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(PlanError, match="neither an evidence store nor signing"):  # round 8: default store refuses done-state claims
        PlanStore(path).load()
    with pytest.raises(PlanError, match="unresolvable evidence"):
        PlanStore(path, evidence_store=Store(REF)).load()


def test_done_state_sha_ref_must_resolve_in_the_store_at_load(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    plan["tasks"][0].update(state="verified", evidence={"tests": {"passed": True, "ref": REF}})
    assert pl.validate_plan(plan) == []  # structurally fine; cannot be judged without a store
    assert any("does not resolve" in e for e in pl.validate_plan(plan, evidence_store=Store()))
    assert pl.validate_plan(plan, evidence_store=Store(REF)) == []
    # a store-less load cannot judge a well-formed sha256 ref (the runner/CLI supply the store); it is never accepted as
    # resolved: the transition refuses it without a store (see test_low_risk_sha_ref_without_an_evidence_store...)


def test_plan_only_semantics_are_unchanged(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    res = pl.run_plan(plan, None)
    assert res["status"] == "PLAN_ONLY" and res["connection"] == "NOT_CONNECTED"
    assert res["plan"]["tasks"][0]["state"] == "planned"


# ------------------------------------------------------------------ D1-04: plan schema

REQUIRED = ["id", "deps", "acceptance_criteria", "allowed_paths", "allowed_resources", "test_refs", "expected_evidence",
            "owner", "risk"]


@pytest.mark.parametrize("field", REQUIRED[1:])
def test_missing_required_task_field_has_a_specific_error(tmp_path, field):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    del plan["tasks"][0][field]
    errs = pl.validate_plan(plan)
    assert any(f"t1: missing required field '{field}'" == e for e in errs), errs


def test_missing_task_id_has_a_specific_error(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    del plan["tasks"][0]["id"]
    assert any("missing required field 'id'" in e for e in pl.validate_plan(plan))


@pytest.mark.parametrize("risk", ["high", "critical"])
def test_reviewer_is_required_by_risk(tmp_path, risk):
    with pytest.raises(PlanError, match="independent reviewer required"):
        pl.new_plan("p", str(tmp_path), [task("t1", risk=risk)])
    plan = pl.new_plan("p", str(tmp_path), [task("t1", risk=risk, reviewer="bob")])
    plan["tasks"][0]["reviewer"] = None
    errs = pl.validate_plan(plan)
    assert any("t1: missing required field 'reviewer'" == e or "reviewer" in e for e in errs)


def test_schema_file_declares_the_spec_fields():
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "plan.schema.json").read_text(encoding="utf-8"))
    assert set(REQUIRED) <= set(schema["$defs"]["task"]["required"])


def test_allowed_resources_are_validated(tmp_path):
    ok = pl.new_plan("p", str(tmp_path), [task("t1", allowed_resources=["db:orders", {"kind": "port", "name": 8080},
                                                                        "artifact:dist/app.zip"])])
    assert pl.validate_plan(ok) == []
    for bad in (["cache:redis"], ["db:"], [{"kind": "db"}], [42], "db:orders", [{"kind": "port", "name": ""}]):
        with pytest.raises(PlanError):
            pl.new_plan("p", str(tmp_path), [task("t1", allowed_resources=bad)])


def test_allowed_resources_drive_parallel_overlap_detection():
    a = task("a", allowed_paths=["src/a"], allowed_resources=["db:Orders"])
    b = task("b", allowed_paths=["src/b"], allowed_resources=[{"kind": "db", "name": "orders"}])
    c = task("c", allowed_paths=["src/c"], allowed_resources=["port:8080"])
    d = task("d", allowed_paths=["src/d"], allowed_resources=["port:8081"])
    clash = detect_conflicts(footprint(a), footprint(b))
    assert clash and clash[0]["kind"] == "databases" and "orders" in clash[0]["value"]
    assert not detect_conflicts(footprint(a), footprint(c))
    assert not detect_conflicts(footprint(c), footprint(d))
    assert detect_conflicts(footprint(c), footprint(task("e", allowed_paths=["src/e"], allowed_resources=["port:8080"])))
    plan = {"tasks": [a, b, c, d]}
    wave, deferred = select_wave(plan, ["a", "b", "c", "d"], 4)
    assert wave == ["a", "c", "d"] and [x["task"] for x in deferred] == ["b"]
    assert serialize_batches([a, b], 2) == [["a"], ["b"]]


# ------------------------------------------------------------------ A1-02: whole-repo footprint

def test_empty_allowed_paths_means_the_whole_repo_and_is_serialized_against_every_task():
    blank = task("blank", allowed_paths=[])
    other = task("other", allowed_paths=["docs/x.md"])
    assert footprint(blank)["paths"] == [""]
    assert detect_conflicts(footprint(blank), footprint(other))
    plan = {"tasks": [blank, other, task("third", allowed_paths=["src/z"])]}
    wave, deferred = select_wave(plan, ["blank", "other", "third"], 4)
    assert wave == ["blank"] and {d["task"] for d in deferred} == {"other", "third"}
    assert serialize_batches([blank, other], 2) == [["blank"], ["other"]]


def test_resources_only_task_is_still_whole_repo():
    only_res = task("r", allowed_paths=[], allowed_resources=["db:orders"])
    other = task("o", allowed_paths=["docs"])
    assert footprint(only_res)["paths"] == [""]
    assert detect_conflicts(footprint(only_res), footprint(other))


def test_explicit_read_only_task_has_no_path_footprint_and_runs_in_parallel():
    ro = task("ro", allowed_paths=[], read_only=True)
    other = task("o", allowed_paths=["docs"])
    assert footprint(ro)["paths"] == []
    assert not detect_conflicts(footprint(ro), footprint(other))
    assert select_wave({"tasks": [ro, other]}, ["ro", "o"], 4)[0] == ["ro", "o"]


# ------------------------------------------------------------------ D3-05: cross-task derived + integrator review

def _chain(plan, integrator=True, reviewer="ivy"):
    base = {"task": {"id": "t1", "risk": "low", "cross_task": False}, "implementer": "alice", "head_sha": "h1", "diff_hash": "d1",
            "reviews": []}
    roles = ["specification_reviewer", "code_quality_reviewer", "independent_qa"] + (["integrator"] if integrator else [])
    who = {"specification_reviewer": "r1", "code_quality_reviewer": "r2", "independent_qa": "r3", "integrator": reviewer}
    for r in roles:
        base["reviews"].append({"role": r, "reviewer": who[r], "verdict": "approved", "head_sha": "h1", "diff_hash": "d1"})
    return base


def test_cross_task_is_derived_from_the_plan_and_cannot_be_declared_away(tmp_path):
    multi = pl.new_plan("p", str(tmp_path), [task("t1"), task("t2")])
    single = pl.new_plan("p", str(tmp_path), [task("t1")])
    assert rr.plan_cross_task(multi) and not rr.plan_cross_task(single)
    missing = rr.validate_review_chain(_chain(multi, integrator=False), plan=multi)
    assert missing["status"] == rr.INCOMPLETE and "integrator" in missing["required_roles"]
    assert any(r["code"] == "MISSING_ROLE" and r["role"] == "integrator" for r in missing["reasons"])
    assert rr.validate_review_chain(_chain(multi), plan=multi)["status"] == rr.APPROVED
    # single-task plan: no integrator needed
    assert rr.validate_review_chain(_chain(single, integrator=False), plan=single)["status"] == rr.APPROVED


def test_integrator_is_required_for_cross_task_even_under_the_fast_profile(tmp_path):
    multi = pl.new_plan("p", str(tmp_path), [task("t1"), task("t2")])
    res = rr.validate_review_chain(_chain(multi, integrator=False), plan=multi, profile="FAST")
    assert "integrator" in res["required_roles"] and res["status"] == rr.INCOMPLETE


def _verified_multi(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1"), task("t2")])
    ev = {"tests": {"passed": True, "ref": REF}}
    for tid in ("t1", "t2"):
        plan = go(plan, tid, "running")
        plan = go(plan, tid, "verified", evidence=ev, evidence_store=Store(REF))
    return plan


def test_cross_task_plan_cannot_complete_without_an_integrator_review_record(tmp_path):
    plan = _verified_multi(tmp_path)
    with pytest.raises(PlanError, match="integrator review"):
        go(plan, "t1", "completed")
    plan = pl.record_integration_review(plan, _chain(plan), expected_revision=plan["revision"])
    assert plan["integration_review"]["status"] == "APPROVED"
    with pytest.raises(PlanError, match="UNVERIFIED"):  # round 9: unsigned context never counts the review
        go(plan, "t1", "completed")
    assert go(plan, "t1", "completed", signed=True)["tasks"][0]["state"] == "completed"


def test_integration_review_must_be_independent_and_complete(tmp_path):
    plan = _verified_multi(tmp_path)
    with pytest.raises(PlanError, match="not recorded"):
        pl.record_integration_review(plan, _chain(plan, integrator=False), expected_revision=plan["revision"])
    with pytest.raises(PlanError, match="not recorded"):  # the integrator is the owner of a task
        pl.record_integration_review(plan, _chain(plan, reviewer="alice"), expected_revision=plan["revision"])
    with pytest.raises(PlanError):  # a hand-edited completed state without the record fails validation
        bad = pl.new_plan("p", str(tmp_path), [task("t1"), task("t2")])
        bad["tasks"][0].update(state="completed", evidence={"tests": {"passed": True, "ref": REF}})
        errs = pl.validate_plan(bad)
        assert any("integration review" in e for e in errs)
        raise PlanError("; ".join(errs))


def test_single_task_plan_completes_without_an_integrator_review(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    plan = go(plan, "t1", "running")
    plan = go(plan, "t1", "verified", evidence={"tests": {"passed": True, "ref": REF}}, evidence_store=Store(REF))
    assert go(plan, "t1", "completed")["tasks"][0]["state"] == "completed"


# ------------------------------------------------------------------ D1-02: profile risk signals

@pytest.mark.parametrize("text", [
    "change the admin password", "rotate the api key", "fix the auth token refresh", "store the secret in the config",
    "add a money transfer feature", "add a wire transfer form", "update bank account details", "payout batch job",
    "calculate the salary report", "generate invoice export", "store the passport number", "mask the ssn column",
    "add a credential check", "show the API key in the settings page", "fix typo in the password reset email",
    "refactor payout calculation",
])
def test_credentials_and_money_work_classifies_critical(text):
    res = classify_profile(text)
    assert res["profile"] == "CRITICAL", (text, res["reasons"])


@pytest.mark.parametrize("text", ["fix typo in comment", "fix typo in the readme", "update docstring wording"])
def test_fast_allowlist_logic_is_kept_for_trivial_work(text):
    assert classify_profile(text)["profile"] == "FAST"
