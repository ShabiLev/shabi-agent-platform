import copy

import pytest

from shabi_platform.review_roles import (
    APPROVED, CHANGES_REQUESTED, ESCALATE, INCOMPLETE, INVALIDATED,
    ReviewConfigError, load_config, load_profiles, required_roles, validate_review_chain,
)

HEAD, DIFF = "h" * 12, "d" * 12
SPEC, QUAL, QA, INTEG = "specification_reviewer", "code_quality_reviewer", "independent_qa", "integrator"
WHO = {SPEC: "rev-spec", QUAL: "rev-quality", QA: "rev-qa", INTEG: "rev-integrator"}


def rv(role, verdict="approved", reviewer=None, head=HEAD, diff=DIFF, feedback=None):
    return dict(role=role, reviewer=reviewer or WHO[role], verdict=verdict, head_sha=head, diff_hash=diff,
                feedback=feedback or [])


def chain(reviews=None, risk="high", cross=False, implementer="impl", **kw):
    c = dict(task={"id": "T1", "risk": risk, "cross_task": cross}, implementer=implementer,
             head_sha=HEAD, diff_hash=DIFF,
             reviews=reviews if reviews is not None else [rv(SPEC), rv(QUAL), rv(QA)])
    c.update(kw)
    return c


def reasons(res):
    return {r["code"] for r in res["reasons"]}


def fb(id_="F1", status="RESOLVED", rationale="fixed in follow-up", evidence="commit abc123"):
    return dict(id=id_, status=status, rationale=rationale, evidence=evidence)


# ---------------------------------------------------------------- positives

def test_full_chain_approved():
    res = validate_review_chain(chain())
    assert res["status"] == APPROVED and res["required_roles"] == [SPEC, QUAL, QA]


def test_cross_task_requires_integrator():
    res = validate_review_chain(chain(cross=True))
    assert res["status"] == INCOMPLETE and "MISSING_ROLE" in reasons(res)


def test_cross_task_with_integrator_approved():
    res = validate_review_chain(chain([rv(SPEC), rv(QUAL), rv(QA), rv(INTEG)], cross=True))
    assert res["status"] == APPROVED


def test_triaged_feedback_approved():
    reviews = [rv(SPEC, "changes_requested", feedback=[fb("F1"), fb("F2", "REJECTED", "out of scope", "spec line 4")]),
              rv(SPEC), rv(QUAL), rv(QA)]
    assert validate_review_chain(chain(reviews))["status"] == APPROVED


def test_config_files_load():
    cfg = load_config()
    assert cfg["max_review_rounds"] == 3
    assert "execution" not in cfg


def test_profile_gates_drive_roles():
    cfg, profs = load_config(), load_profiles()
    _, fast = required_roles(cfg, profs, "FAST")
    _, std = required_roles(cfg, profs, "STANDARD")
    _, crit = required_roles(cfg, profs, "CRITICAL")
    assert fast == []
    assert std == [SPEC, QUAL, QA]
    assert "security_reviewer" in crit


def test_fast_profile_needs_no_reviews():
    assert validate_review_chain(chain([]), profile="FAST")["status"] == APPROVED


def test_critical_requires_security_reviewer():
    res = validate_review_chain(chain(), profile="CRITICAL")
    assert res["status"] == INCOMPLETE
    ok = chain([rv(SPEC), rv(QUAL), rv(QA), dict(rv(QA), role="security_reviewer", reviewer="sec")])
    assert validate_review_chain(ok, profile="CRITICAL")["status"] == APPROVED


def test_unknown_profile_fails_safe_to_standard():
    res = validate_review_chain(chain([]), profile="NOPE")
    assert res["status"] == INCOMPLETE and res["profile"] == "STANDARD"


def test_inputs_not_mutated_and_deterministic():
    c = chain()
    snap = copy.deepcopy(c)
    a = validate_review_chain(c)
    assert c == snap and a == validate_review_chain(copy.deepcopy(c))


# ---------------------------------------------------------------- incomplete / changes

def test_missing_role_incomplete():
    res = validate_review_chain(chain([rv(SPEC), rv(QUAL)]))
    assert res["status"] == INCOMPLETE and any(r.get("role") == QA for r in res["reasons"])


def test_no_reviews_incomplete():
    assert validate_review_chain(chain([]))["status"] == INCOMPLETE


def test_changes_requested_latest():
    res = validate_review_chain(chain([rv(SPEC, "changes_requested", feedback=[fb()]), rv(QUAL), rv(QA)]))
    assert res["status"] == CHANGES_REQUESTED


def test_later_approval_supersedes_changes_requested():
    reviews = [rv(SPEC, "changes_requested", feedback=[fb()]), rv(SPEC), rv(QUAL), rv(QA)]
    assert validate_review_chain(chain(reviews))["status"] == APPROVED


def test_out_of_order_chain_invalidated():
    res = validate_review_chain(chain([rv(QA), rv(SPEC), rv(QUAL)]))
    assert res["status"] == INVALIDATED and "OUT_OF_ORDER" in reasons(res)


# ---------------------------------------------------------------- self approval / identity

def test_self_approval_invalidated():
    res = validate_review_chain(chain([rv(SPEC, reviewer="impl"), rv(QUAL), rv(QA)]))
    assert res["status"] == INVALIDATED and "SELF_APPROVAL" in reasons(res)


def test_self_approval_case_insensitive():
    res = validate_review_chain(chain([rv(SPEC, reviewer=" IMPL "), rv(QUAL), rv(QA)]))
    assert "SELF_APPROVAL" in reasons(res)


def test_co_author_cannot_review():
    res = validate_review_chain(chain(authors=["pair-bot"], reviews=[rv(SPEC), rv(QUAL, reviewer="pair-bot"), rv(QA)]))
    assert res["status"] == INVALIDATED


def test_missing_implementer_invalidated():
    assert validate_review_chain(chain(implementer=""))["status"] == INVALIDATED


def test_shared_identity_without_policy_invalidated():
    res = validate_review_chain(chain([rv(SPEC, reviewer="same"), rv(QUAL, reviewer="same"), rv(QA)]))
    assert res["status"] == INVALIDATED and "ROLE_CONSOLIDATION_NOT_PERMITTED" in reasons(res)


def test_missing_reviewer_identity_invalidated():
    assert validate_review_chain(chain([dict(rv(SPEC), reviewer=""), rv(QUAL), rv(QA)]))["status"] == INVALIDATED


# ---------------------------------------------------------------- consolidation

POLICY = {"consolidation": {"low": [[SPEC, QUAL]], "medium": [[SPEC, QUAL]], "high": [[SPEC, QUAL]]}}


def merged(reviewer="both"):
    return [rv(SPEC, reviewer=reviewer), rv(QUAL, reviewer=reviewer), rv(QA)]


def test_consolidation_allowed_low_risk_with_policy():
    assert validate_review_chain(chain(merged(), risk="low"), policy=POLICY)["status"] == APPROVED


def test_consolidation_allowed_medium_risk_with_policy():
    assert validate_review_chain(chain(merged(), risk="medium"), policy=POLICY)["status"] == APPROVED


def test_consolidation_denied_high_risk_even_if_policy_lists_it():
    res = validate_review_chain(chain(merged(), risk="high"), policy=POLICY)
    assert res["status"] == INVALIDATED


def test_consolidation_denied_unknown_risk():
    res = validate_review_chain(chain(merged(), risk="mystery"), policy=POLICY)
    assert res["status"] == INVALIDATED


def test_consolidation_denied_without_policy_low_risk():
    assert validate_review_chain(chain(merged(), risk="low"))["status"] == INVALIDATED


def test_consolidation_policy_for_other_risk_does_not_apply():
    pol = {"consolidation": {"medium": [[SPEC, QUAL]]}}
    assert validate_review_chain(chain(merged(), risk="low"), policy=pol)["status"] == INVALIDATED


def test_consolidation_qa_never_allowed():
    pol = {"consolidation": {"low": [[QUAL, QA]]}}
    reviews = [rv(SPEC), rv(QUAL, reviewer="x"), rv(QA, reviewer="x")]
    assert validate_review_chain(chain(reviews, risk="low"), policy=pol)["status"] == INVALIDATED


def test_consolidated_reviewer_still_cannot_be_implementer():
    res = validate_review_chain(chain(merged(reviewer="impl"), risk="low"), policy=POLICY)
    assert res["status"] == INVALIDATED and "SELF_APPROVAL" in reasons(res)


def test_consolidation_group_does_not_cover_third_role():
    reviews = [rv(SPEC, reviewer="x"), rv(QUAL, reviewer="x"), rv(QA, reviewer="x")]
    assert validate_review_chain(chain(reviews, risk="low"), policy=POLICY)["status"] == INVALIDATED


# ---------------------------------------------------------------- staleness

def test_stale_head_sha_invalidates():
    res = validate_review_chain(chain([rv(SPEC), rv(QUAL, head="old" * 4), rv(QA)]))
    assert res["status"] == INVALIDATED and "STALE_REVIEW" in reasons(res)


def test_stale_diff_hash_invalidates():
    res = validate_review_chain(chain([rv(SPEC, diff="other"), rv(QUAL), rv(QA)]))
    assert res["status"] == INVALIDATED


def test_new_head_after_all_approvals_invalidates_all():
    res = validate_review_chain(chain(head_sha="n" * 12))
    assert res["status"] == INVALIDATED
    assert {r["role"] for r in res["reasons"] if r["code"] == "STALE_REVIEW"} == {SPEC, QUAL, QA}


def test_review_missing_head_is_stale():
    r = rv(SPEC)
    del r["head_sha"]
    assert validate_review_chain(chain([r, rv(QUAL), rv(QA)]))["status"] == INVALIDATED


def test_rereview_on_new_head_restores_approval():
    new = "n" * 12
    reviews = [rv(SPEC), rv(QUAL), rv(QA), rv(SPEC, head=new), rv(QUAL, head=new), rv(QA, head=new)]
    assert validate_review_chain(chain(reviews, head_sha=new))["status"] == APPROVED


def test_missing_current_head_invalidated():
    assert validate_review_chain(chain(head_sha=""))["status"] == INVALIDATED


# ---------------------------------------------------------------- loop bound

def cr(role, n):
    return [rv(role, "changes_requested", feedback=[fb(f"{role}{i}")]) for i in range(n)]


def test_three_rejections_escalates():
    res = validate_review_chain(chain(cr(SPEC, 3)))
    assert res["status"] == ESCALATE and "REVIEW_LOOP_EXCEEDED" in reasons(res)


def test_two_rejections_not_escalated():
    assert validate_review_chain(chain(cr(SPEC, 2)))["status"] == CHANGES_REQUESTED


def test_loop_bound_configurable_via_policy():
    assert validate_review_chain(chain(cr(SPEC, 2)), policy={"max_review_rounds": 2})["status"] == ESCALATE


def test_loop_bound_configurable_via_argument():
    assert validate_review_chain(chain(cr(SPEC, 1)), max_rounds=1)["status"] == ESCALATE


def test_approval_after_rejections_below_bound_is_fine():
    assert validate_review_chain(chain(cr(SPEC, 2) + [rv(SPEC), rv(QUAL), rv(QA)]))["status"] == APPROVED


def test_escalate_outranks_invalidated():
    reviews = cr(SPEC, 3) + [rv(QUAL, reviewer="impl")]
    assert validate_review_chain(chain(reviews))["status"] == ESCALATE


@pytest.mark.parametrize("bad", [0, -1, True, "3"])
def test_invalid_round_limit_fails_loudly(bad):
    with pytest.raises(ReviewConfigError):
        validate_review_chain(chain(), max_rounds=bad)


# ---------------------------------------------------------------- feedback triage

def test_open_feedback_blocks_approval():
    res = validate_review_chain(chain([rv(SPEC, feedback=[fb(status="OPEN")]), rv(QUAL), rv(QA)]))
    assert res["status"] == CHANGES_REQUESTED and "UNRESOLVED_FEEDBACK" in reasons(res)


def test_resolved_without_evidence_blocks():
    res = validate_review_chain(chain([rv(SPEC, feedback=[fb(evidence="")]), rv(QUAL), rv(QA)]))
    assert res["status"] == CHANGES_REQUESTED


def test_rejected_without_rationale_blocks():
    res = validate_review_chain(chain([rv(SPEC, feedback=[fb(status="REJECTED", rationale=" ")]), rv(QUAL), rv(QA)]))
    assert res["status"] == CHANGES_REQUESTED


def test_feedback_default_status_is_open():
    item = dict(id="F9", rationale="x", evidence="y")
    assert validate_review_chain(chain([rv(SPEC, feedback=[item]), rv(QUAL), rv(QA)]))["status"] == CHANGES_REQUESTED


def test_feedback_unknown_status_blocks():
    assert validate_review_chain(chain([rv(SPEC, feedback=[fb(status="IGNORED")]), rv(QUAL), rv(QA)]))["status"] == CHANGES_REQUESTED


def test_feedback_without_id_blocks():
    item = fb()
    del item["id"]
    assert validate_review_chain(chain([rv(SPEC, feedback=[item]), rv(QUAL), rv(QA)]))["status"] == CHANGES_REQUESTED


def test_unresolved_feedback_on_earlier_round_still_blocks():
    reviews = [rv(SPEC, "changes_requested", feedback=[fb(status="OPEN")]), rv(SPEC), rv(QUAL), rv(QA)]
    assert validate_review_chain(chain(reviews))["status"] == CHANGES_REQUESTED


# ---------------------------------------------------------------- malformed

def test_non_mapping_chain_incomplete():
    assert validate_review_chain("approved")["status"] == INCOMPLETE


def test_unknown_role_invalidated():
    assert validate_review_chain(chain([rv(SPEC), rv(QUAL), rv(QA), dict(rv(QA), role="rubber_stamp")]))["status"] == INVALIDATED


def test_bad_verdict_invalidated():
    assert validate_review_chain(chain([rv(SPEC, verdict="lgtm"), rv(QUAL), rv(QA)]))["status"] == INVALIDATED


def test_non_dict_review_invalidated():
    assert validate_review_chain(chain(["approved", rv(SPEC), rv(QUAL), rv(QA)]))["status"] == INVALIDATED


def test_malformed_config_fails_loudly():
    with pytest.raises(ReviewConfigError):
        validate_review_chain(chain(), config={"roles": []})


# ---------------------------------------------------------------- strict mode: reviewer-run records (P1-A1-05 / P1-D3-04)
import hashlib as _hl

from shabi_platform import review_roles as _rr

SDIFF = _rr.diff_sha256("diff --git a/x b/x\n+changed\n")


def _run_rv(role, verdict="approved", reviewer=None, head=HEAD, diff=SDIFF, run_id=None):
    reviewer = reviewer or WHO[role]
    r = rv(role, verdict, reviewer, head, diff)
    r["run"] = _rr.reviewer_run_record(role, reviewer, verdict, head, diff, run_id or f"run-{role}")
    return r


def _strict_chain(reviews=None, diff=SDIFF):
    return chain(reviews if reviews is not None else [_run_rv(SPEC), _run_rv(QUAL), _run_rv(QA)], diff_hash=diff)


def test_strict_chain_with_run_records_is_approved():
    assert validate_review_chain(_strict_chain(), require_runs=True)["status"] == APPROVED


def test_strict_rejects_reviews_without_run_record():
    res = validate_review_chain(chain(diff_hash=SDIFF, reviews=[rv(SPEC, diff=SDIFF), rv(QUAL, diff=SDIFF), rv(QA, diff=SDIFF)]), require_runs=True)
    assert res["status"] == INVALIDATED and "NO_REVIEWER_RUN" in reasons(res)
    # the default (no reviewer-run producer) path is unchanged
    assert validate_review_chain(chain())["status"] == APPROVED


def test_strict_rejects_forged_or_mismatched_run_record():
    bad = _run_rv(SPEC)
    bad["run"]["verdict_hash"] = "0" * 64
    res = validate_review_chain(_strict_chain([bad, _run_rv(QUAL), _run_rv(QA)]), require_runs=True)
    assert res["status"] == INVALIDATED and "NO_REVIEWER_RUN" in reasons(res)
    other = _run_rv(SPEC)
    other["run"]["reviewer_id"] = "someone-else"
    assert "NO_REVIEWER_RUN" in reasons(validate_review_chain(_strict_chain([other, _run_rv(QUAL), _run_rv(QA)]), require_runs=True))


def test_strict_rejects_reused_run_id():
    res = validate_review_chain(_strict_chain([_run_rv(SPEC, run_id="r1"), _run_rv(QUAL, run_id="r1"), _run_rv(QA)]), require_runs=True)
    assert "NO_REVIEWER_RUN" in reasons(res) and res["status"] == INVALIDATED


def test_strict_requires_sha256_diff_binding_and_post_approval_change_invalidates():
    assert "BAD_DIFF_HASH" in reasons(validate_review_chain(_strict_chain(diff="d" * 12), require_runs=True))
    changed = _rr.diff_sha256("diff --git a/x b/x\n+changed AFTER approval\n")
    res = validate_review_chain(_strict_chain(diff=changed), require_runs=True)  # proofs were bound to the old diff
    assert res["status"] == INVALIDATED and "STALE_REVIEW" in reasons(res)
