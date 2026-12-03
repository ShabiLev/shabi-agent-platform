"""v0.4.0 closure (P1-D1-07, W0-R3-S4, review_roles strict records): approvals/reviews need a platform-signed run record."""
import copy

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform import review_roles as rr
from shabi_platform.plan_lifecycle import PlanError
from tests.test_plan_approvals import ANY, EV, KEYS, _review_ready


@pytest.fixture(autouse=True)
def _keys(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))


STRICT = pl.ApprovalAuthority(lambda ident: KEYS.get(ident), require_run=True)


def _approve(p, *, run, authority=STRICT):
    tok = authority.sign("p1", p["tasks"][0], "bob", EV)
    return pl.approve_task(p, "a", "bob", expected_revision=p["revision"], approval_token=tok, authority=authority,
                           evidence_store=ANY, reviewer_run=run)


def test_strict_authority_rejects_token_without_run_record(tmp_path):
    p = _review_ready(tmp_path)
    with pytest.raises(PlanError, match="reviewer-run record"):
        _approve(p, run=None)


def test_strict_authority_rejects_unsigned_hand_written_run_record(tmp_path):
    p = _review_ready(tmp_path)
    forged = {"role": "plan-approval", "plan_id": "p1", "task_id": "a", "reviewer_id": "bob", "run_id": "r1",
              "head_sha": pl.task_content_hash(p["tasks"][0]), "diff_hash": pl.evidence_hash(EV), "sig": "0" * 64}
    with pytest.raises(PlanError, match="reviewer-run record"):
        _approve(p, run=forged)


def test_strict_authority_accepts_signed_bound_run_and_reverifies(tmp_path):
    p = _review_ready(tmp_path)
    run = pl.plan_approval_run_record("p1", p["tasks"][0], "bob", EV, "run-1")
    done = _approve(p, run=run)
    assert pl.verify_plan_approvals(done, STRICT, evidence_store=ANY) == []
    # tamper: a different run record on the history entry fails re-verification
    bad = copy.deepcopy(done)
    bad["tasks"][0]["history"][-1]["run"] = {**run, "run_id": "other"}
    assert pl.verify_plan_approvals(bad, STRICT, evidence_store=ANY)


def test_run_record_bound_to_task_content_and_reviewer(tmp_path):
    p = _review_ready(tmp_path)
    run = pl.plan_approval_run_record("p1", p["tasks"][0], "carol", EV, "run-1")  # signed for another reviewer
    with pytest.raises(PlanError):
        _approve(p, run=run)


# ---- review_roles strict mode: records must be signed by the platform key
H, D = "a" * 40, rr.diff_sha256("diff")


def _chain(run_edit=None):
    reviews = []
    for role, who in (("specification_reviewer", "r1"), ("code_quality_reviewer", "r2"), ("independent_qa", "r3")):
        rv = {"role": role, "reviewer": who, "verdict": "approved", "head_sha": H, "diff_hash": D, "feedback": [],
              "run": rr.reviewer_run_record(role, who, "approved", H, D, f"run-{role}")}
        reviews.append(rv)
    if run_edit:
        run_edit(reviews)
    return {"task": {"id": "T", "risk": "low"}, "implementer": "impl", "head_sha": H, "diff_hash": D, "reviews": reviews}


def _reasons(res):
    return {r["code"] for r in res["reasons"]}


def test_signed_run_records_pass_strict_mode():
    res = rr.validate_review_chain(_chain(), require_runs=True, profile="STANDARD")
    assert "NO_REVIEWER_RUN" not in _reasons(res), res


def test_unkeyed_hash_record_is_not_proof():
    def strip(reviews):  # the pre-closure record shape: only an unkeyed hash, no signature
        for rv in reviews:
            rv["run"].pop("sig")
    res = rr.validate_review_chain(_chain(strip), require_runs=True, profile="STANDARD")
    assert "NO_REVIEWER_RUN" in _reasons(res) and res["status"] != rr.APPROVED


def test_caller_supplied_reviewer_id_swap_invalidates_signature():
    def swap(reviews):
        reviews[0]["reviewer"] = "someone-else"
        reviews[0]["run"]["reviewer_id"] = "someone-else"
    res = rr.validate_review_chain(_chain(swap), require_runs=True, profile="STANDARD")
    assert "NO_REVIEWER_RUN" in _reasons(res)
