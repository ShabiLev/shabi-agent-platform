"""Subagent dispatch: scoped briefs, honest delegation labelling, reviewer identity separation."""
import copy

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform import review_roles as rr
from shabi_platform.engineering import dispatch as dp
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import (CONNECTED, NOT_CONNECTED, Capabilities, StatusReport,
                                               load_execution_config)

HEAD = "a" * 40
DIFF = "d" * 64


def make_plan(**task_kw):
    t = {"id": "T1", "owner": "impl-1", "risk": "low", "goal": "add feature", "acceptance_criteria": ["works", "tested"],
         "expected_evidence": ["unit"], "allowed_paths": ["src/feature.py", "tests/test_feature.py"],
         "test_refs": ["tests/test_feature.py::test_it"],
         "commands": [{"name": "unit", "argv": ["{python}", "-m", "pytest"], "expect": "zero", "evidence": "unit"}]}
    t.update(task_kw)
    return pl.new_plan("plan-1", ".", [t])


class FakeProvider:
    kind = "fake"

    def __init__(self, status=CONNECTED, delegation=False, native_entry=False, ai=True):
        self.name = "fake"
        self._status, self._deleg, self._ai = status, delegation, ai
        self.native_calls = []
        if native_entry:
            self.dispatch_briefs = self._dispatch

    def _dispatch(self, briefs):
        self.native_calls.append(briefs)
        return [{"task_id": b["task_id"], "native": True} for b in briefs]

    def status(self):
        return StatusReport(self._status, "fake")

    def capabilities(self):
        return Capabilities(delegation=self._deleg, is_ai_agent=self._ai)

    def execute(self, brief, sandbox, boundary):  # pragma: no cover - not used here
        raise AssertionError


# ------------------------------------------------------------------ briefs

def test_build_brief_has_all_scoped_fields():
    b = dp.build_brief(make_plan(), "T1", source_refs=["docs/spec.md#4"])
    for f in ("task_id", "acceptance_criteria", "source_refs", "permitted_paths", "required_evidence",
              "forbidden_actions", "budget", "brief_hash", "implementer", "risk"):
        assert f in b
    assert b["permitted_paths"] == ["src/feature.py", "tests/test_feature.py"]
    assert b["source_refs"] == ["docs/spec.md#4", "tests/test_feature.py::test_it"]
    assert b["required_evidence"] == ["unit"]
    assert b["budget"]["timeout_seconds"] > 0 and b["budget"]["max_actions"] > 0
    assert dp.validate_brief(b) == []


def test_brief_never_embeds_argv_or_secrets_of_commands():
    b = dp.build_brief(make_plan(), "T1")
    assert b["declared_commands"] == [{"name": "unit", "evidence": "unit", "expect": "zero"}]
    assert "argv" not in str(b["declared_commands"])


def test_brief_includes_mandatory_forbidden_actions_and_extras():
    b = dp.build_brief(make_plan(), "T1", extra_forbidden=["touch the database"])
    assert "push to any remote" in b["forbidden_actions"] and "touch the database" in b["forbidden_actions"]
    assert "approve or review your own implementation" in b["forbidden_actions"]


def test_brief_budget_override_is_validated():
    b = dp.build_brief(make_plan(), "T1", budget={"timeout_seconds": 10 ** 9})
    assert any("timeout_seconds" in e for e in dp.validate_brief(b))


def test_validate_rejects_tampered_brief():
    b = dp.build_brief(make_plan(), "T1")
    b["permitted_paths"] = ["src/feature.py", "src/other.py"]
    assert any("brief_hash" in e for e in dp.validate_brief(b))


def _rehash(b):
    b["brief_hash"] = dp.brief_hash(b)
    return b


@pytest.mark.parametrize("mutate,needle", [
    (lambda b: b.update(permitted_paths=[]), "permitted_paths"),
    (lambda b: b.update(permitted_paths=["."]), "whole repository"),
    (lambda b: b.update(permitted_paths=["../etc"]), "escapes"),
    (lambda b: b.update(permitted_paths=["/abs"]), "relative"),
    (lambda b: b.update(permitted_paths=["C:/x"]), "relative"),
    (lambda b: b.update(acceptance_criteria=[]), "acceptance_criteria"),
    (lambda b: b.update(acceptance_criteria=["ok", " "]), "acceptance_criteria"),
    (lambda b: b.update(required_evidence=[]), "required_evidence"),
    (lambda b: b.update(forbidden_actions=["only one"]), "mandatory"),
    (lambda b: b.update(budget={"timeout_seconds": 0, "max_actions": 5}), "timeout_seconds"),
    (lambda b: b.update(budget={"timeout_seconds": 10, "max_actions": 10 ** 6}), "max_actions"),
    (lambda b: b.update(implementer=""), "implementer"),
    (lambda b: b.update(schema="other"), "schema"),
])
def test_validate_rejects_unbounded_or_malformed(mutate, needle):
    b = dp.build_brief(make_plan(), "T1")
    mutate(b)
    errs = dp.validate_brief(_rehash(b))
    assert any(needle in e for e in errs), errs


def test_validate_rejects_non_mapping():
    assert dp.validate_brief("x") == ["brief must be a mapping"]


def test_to_task_brief_roundtrip_for_provider():
    plan = make_plan()
    tb = dp.to_task_brief(dp.build_brief(plan, "T1"), plan)
    assert tb.task_id == "T1" and tb.allowed_paths == ["src/feature.py", "tests/test_feature.py"] and tb.commands


def test_to_task_brief_refuses_invalid():
    plan = make_plan()
    b = dp.build_brief(plan, "T1")
    b["goal"] = "tampered"
    with pytest.raises(dp.DispatchError):
        dp.to_task_brief(b, plan)


# ------------------------------------------------------------------ dispatch / delegation honesty

def test_not_connected_runs_nothing():
    plan = make_plan()
    ran = []
    res = dp.Dispatcher(FakeProvider(status=NOT_CONNECTED)).dispatch([dp.build_brief(plan, "T1")], ran.append)
    assert res["status"] == dp.NOT_CONNECTED and res["ran"] is False and ran == []


def test_no_delegation_support_is_labelled_sequential_fallback():
    plan = make_plan()
    ran = []
    d = dp.Dispatcher(FakeProvider(delegation=False))
    res = d.dispatch([dp.build_brief(plan, "T1")], lambda b: ran.append(b["task_id"]) or "ok")
    assert res["label"] == dp.SEQUENTIAL_FALLBACK == res["mode"] and ran == ["T1"]


def test_declared_delegation_without_entry_point_is_not_claimed_native():
    d = dp.Dispatcher(FakeProvider(delegation=True, native_entry=False))
    assert d.mode()["mode"] == dp.SEQUENTIAL_FALLBACK and "no dispatch_briefs" in d.mode()["reason"]


def test_native_delegation_used_only_when_truly_supported():
    plan = make_plan()
    prov = FakeProvider(delegation=True, native_entry=True)
    res = dp.Dispatcher(prov).dispatch([dp.build_brief(plan, "T1")])
    assert res["label"] == dp.NATIVE_DELEGATION and prov.native_calls and res["results"][0]["native"] is True


def test_entry_point_without_capability_is_not_native():
    prov = FakeProvider(delegation=False, native_entry=True)
    assert dp.Dispatcher(prov).mode()["mode"] == dp.SEQUENTIAL_FALLBACK


def test_sequential_runs_in_order_and_needs_executor():
    plan = pl.new_plan("p", ".", [
        {"id": "A", "owner": "x", "risk": "low", "goal": "g", "acceptance_criteria": ["c"], "expected_evidence": ["e"], "allowed_paths": ["a"]},
        {"id": "B", "owner": "x", "risk": "low", "goal": "g", "acceptance_criteria": ["c"], "expected_evidence": ["e"], "allowed_paths": ["b"]}])
    order = []
    d = dp.Dispatcher(FakeProvider())
    res = d.dispatch([dp.build_brief(plan, "A"), dp.build_brief(plan, "B")], lambda b: order.append(b["task_id"]))
    assert order == ["A", "B"] and [r["task_id"] for r in res["results"]] == ["A", "B"]
    with pytest.raises(dp.DispatchError):
        d.dispatch([dp.build_brief(plan, "A")])


def test_invalid_brief_blocks_the_whole_dispatch():
    plan = make_plan()
    bad = dp.build_brief(plan, "T1")
    bad["permitted_paths"] = []
    ran = []
    res = dp.Dispatcher(FakeProvider()).dispatch([dp.build_brief(plan, "T1"), _rehash(bad)], ran.append)
    assert res["status"] == "INVALID" and ran == [] and res["ran"] is False


def test_real_deterministic_provider_is_sequential_fallback():
    spec = load_execution_config()["providers"]["local_command"]
    d = dp.Dispatcher(LocalCommandProvider("local_command", dict(spec)))
    assert d.mode()["mode"] == dp.SEQUENTIAL_FALLBACK


def test_disabled_real_provider_is_not_connected():
    spec = dict(load_execution_config()["providers"]["local_command"], enabled=False)
    assert dp.Dispatcher(LocalCommandProvider("local_command", spec)).mode()["mode"] == dp.NOT_CONNECTED


# ------------------------------------------------------------------ reviewer identity separation

def ids(*names, kind="ai-agent"):
    return [{"id": n, "kind": kind} for n in names]


def plan_rev(identities, **kw):
    task = {"id": "T1", "risk": "high", "cross_task": True}
    return dp.plan_reviews(task, implementer="impl-1", identities=identities, head_sha=HEAD, diff_hash=DIFF,
                           profile="STANDARD", **kw)


def test_full_chain_assigned_to_distinct_identities_with_exact_sha():
    res = plan_rev(ids("r1", "r2", "r3", "r4"))
    assert res["status"] == dp.READY and not res["approval_blocked"]
    roles = [a["role"] for a in res["assignments"]]
    assert roles == ["specification_reviewer", "code_quality_reviewer", "independent_qa", "integrator"]
    assert len({a["reviewer"] for a in res["assignments"]}) == 4
    for a in res["assignments"]:
        assert a["request"]["head_sha"] == HEAD and a["request"]["diff_hash"] == DIFF
        assert a["request"]["implementer"] == "impl-1" and a["reviewer"] != "impl-1"
        assert a["request"]["request_hash"] and a["request"]["focus"]


def test_implementer_is_never_assigned_a_review():
    res = plan_rev(ids("impl-1", "IMPL-1 ", "r1", "r2", "r3", "r4"))
    assert all(a["reviewer"] not in ("impl-1", "IMPL-1 ") for a in res["assignments"])
    assert "impl-1" in res["excluded_identities"] or "IMPL-1 " in res["excluded_identities"]


def test_authors_are_excluded_too():
    res = plan_rev(ids("author-2", "r1", "r2", "r3", "r4"), authors=["author-2"])
    assert "author-2" not in [a["reviewer"] for a in res["assignments"]]


def test_only_implementer_available_is_independence_unavailable():
    res = plan_rev(ids("impl-1"))
    assert res["status"] == dp.INDEPENDENCE_UNAVAILABLE and res["approval_blocked"] is True
    assert res["assignments"] == [] and len(res["unassignable_roles"]) == 4
    assert "impersonated" in res["reason"]


def test_no_identities_at_all_is_independence_unavailable():
    assert plan_rev([])["status"] == dp.INDEPENDENCE_UNAVAILABLE


def test_deterministic_runner_cannot_be_a_reviewer():
    res = plan_rev(ids("local_command", kind="deterministic"))
    assert res["status"] == dp.INDEPENDENCE_UNAVAILABLE and res["eligible_identities"] == []


def test_bare_string_identities_are_not_trusted():
    assert plan_rev(["r1", "r2", "r3", "r4"])["status"] == dp.INDEPENDENCE_UNAVAILABLE


def test_partial_independence_reports_missing_roles_only():
    res = plan_rev(ids("r1", "r2"))
    assert res["status"] == dp.INDEPENDENCE_UNAVAILABLE
    assert [a["role"] for a in res["assignments"]] == ["specification_reviewer", "code_quality_reviewer"]
    assert res["unassignable_roles"] == ["independent_qa", "integrator"]


def test_consolidation_only_where_policy_permits_and_never_for_qa():
    task = {"id": "T1", "risk": "low"}
    pol = {"consolidation": {"low": [["specification_reviewer", "code_quality_reviewer"]]}}
    res = dp.plan_reviews(task, implementer="impl", identities=ids("r1", "r2"), head_sha=HEAD, diff_hash=DIFF,
                          profile="STANDARD", policy=pol)
    by = {a["role"]: a["reviewer"] for a in res["assignments"]}
    assert by["specification_reviewer"] == by["code_quality_reviewer"] == "r1"
    assert by["independent_qa"] == "r2"
    # without policy, one reviewer cannot hold two roles
    none = dp.plan_reviews(task, implementer="impl", identities=ids("r1", "r2"), head_sha=HEAD, diff_hash=DIFF, profile="STANDARD")
    assert none["status"] == dp.INDEPENDENCE_UNAVAILABLE


def test_fast_profile_requires_no_reviewers():
    res = dp.plan_reviews({"id": "T", "risk": "low"}, implementer="i", identities=[], head_sha=HEAD, diff_hash=DIFF, profile="FAST")
    assert res["status"] == dp.READY and res["assignments"] == []


def test_critical_adds_security_reviewer():
    res = dp.plan_reviews({"id": "T", "risk": "high", "cross_task": True}, implementer="i",
                          identities=ids("a", "b", "c", "d", "e"), head_sha=HEAD, diff_hash=DIFF, profile="CRITICAL")
    assert res["assignments"][-1]["role"] == "security_reviewer" and res["status"] == dp.READY


@pytest.mark.parametrize("kw,needle", [
    ({"reviewer": {"id": "impl-1", "kind": "ai-agent"}}, "implementer"),
    ({"reviewer": {"id": " IMPL-1", "kind": "ai-agent"}}, "implementer"),
    ({"reviewer": {"id": "r1", "kind": "deterministic"}}, "cannot review"),
    ({"reviewer": {"id": "", "kind": "ai-agent"}}, "identity"),
    ({"reviewer": {"id": "r1", "kind": "ai-agent"}, "head_sha": ""}, "head SHA"),
    ({"reviewer": {"id": "r1", "kind": "ai-agent"}, "diff_hash": " "}, "diff hash"),
    ({"reviewer": {"id": "r1", "kind": "ai-agent"}, "role": "nope"}, "unknown"),
])
def test_review_request_refusals(kw, needle):
    args = {"role": "specification_reviewer", "reviewer": {"id": "r1", "kind": "ai-agent"}, "task_id": "T1",
            "implementer": "impl-1", "head_sha": HEAD, "diff_hash": DIFF}
    args.update(kw)
    with pytest.raises(dp.ReviewIndependenceError, match=needle):
        dp.build_review_request(args.pop("role"), args.pop("reviewer"), **args)


def test_review_request_requires_known_implementer():
    with pytest.raises(dp.ReviewIndependenceError):
        dp.build_review_request("specification_reviewer", {"id": "r", "kind": "human"}, task_id="T", implementer="",
                                head_sha=HEAD, diff_hash=DIFF)


def test_compute_diff_hash_is_stable_and_content_bound():
    assert dp.compute_diff_hash(b"abc") == dp.compute_diff_hash("abc") and dp.compute_diff_hash("abc") != dp.compute_diff_hash("abd")


# ------------------------------------------------------------------ chain evaluation / invalidation

def full_chain(head=HEAD, diff=DIFF):
    chain = {"task": {"id": "T1", "risk": "high", "cross_task": True}, "implementer": "impl-1", "head_sha": head,
             "diff_hash": diff, "reviews": []}
    for role, who in (("specification_reviewer", "r1"), ("code_quality_reviewer", "r2"), ("independent_qa", "r3"),
                      ("integrator", "r4")):
        chain = dp.record_review(chain, role, who, "approved", head_sha=head, diff_hash=diff)
    return chain


def test_complete_chain_approves():
    res = dp.evaluate_chain(full_chain(), profile="STANDARD")
    assert res["status"] == rr.APPROVED and res["can_approve"] is True


def test_missing_role_is_incomplete_and_blocks():
    chain = full_chain()
    chain["reviews"].pop()
    res = dp.evaluate_chain(chain, profile="STANDARD")
    assert res["status"] == rr.INCOMPLETE and res["can_approve"] is False


def test_record_review_refuses_self_review():
    chain = full_chain()
    with pytest.raises(dp.ReviewIndependenceError):
        dp.record_review(chain, "independent_qa", "impl-1", "approved", head_sha=HEAD, diff_hash=DIFF)


def test_record_review_refuses_wrong_head():
    with pytest.raises(dp.ReviewIndependenceError):
        dp.record_review(full_chain(), "independent_qa", "r9", "approved", head_sha="b" * 40, diff_hash=DIFF)


def test_new_head_invalidates_all_prior_proofs():
    chain = full_chain()
    out = dp.invalidate_prior_proofs(chain, "b" * 40, "e" * 64, profile="STANDARD")
    assert out["result"]["status"] == rr.INVALIDATED and out["result"]["can_approve"] is False
    assert out["invalidated_roles"] == ["code_quality_reviewer", "independent_qa", "integrator", "specification_reviewer"]
    assert {r["code"] for r in out["result"]["reasons"]} == {"STALE_REVIEW"}
    assert chain["head_sha"] == HEAD  # input untouched


def test_same_head_keeps_proofs_valid():
    out = dp.invalidate_prior_proofs(full_chain(), HEAD, DIFF, profile="STANDARD")
    assert out["invalidated_roles"] == [] and out["result"]["status"] == rr.APPROVED


def test_rereview_on_new_head_restores_approval():
    chain = full_chain()
    moved = dp.invalidate_prior_proofs(chain, "b" * 40, "e" * 64, profile="STANDARD")["chain"]
    for role, who in (("specification_reviewer", "r1"), ("code_quality_reviewer", "r2"), ("independent_qa", "r3"),
                      ("integrator", "r4")):
        moved = dp.record_review(moved, role, who, "approved", head_sha="b" * 40, diff_hash="e" * 64)
    assert dp.evaluate_chain(moved, profile="STANDARD")["status"] == rr.APPROVED


def test_review_loop_escalates_after_bound():
    chain = {"task": {"id": "T1", "risk": "high"}, "implementer": "impl-1", "head_sha": HEAD, "diff_hash": DIFF, "reviews": []}
    for _ in range(3):
        chain = dp.record_review(chain, "specification_reviewer", "r1", "changes_requested", head_sha=HEAD, diff_hash=DIFF,
                                 feedback=[{"id": "f", "status": "RESOLVED", "rationale": "r", "evidence": "e"}])
    assert dp.evaluate_chain(chain, profile="STANDARD")["status"] == rr.ESCALATE


def test_single_identity_cannot_hold_all_roles_in_a_recorded_chain():
    chain = {"task": {"id": "T1", "risk": "high", "cross_task": True}, "implementer": "impl-1", "head_sha": HEAD,
             "diff_hash": DIFF, "reviews": []}
    for role in ("specification_reviewer", "code_quality_reviewer", "independent_qa", "integrator"):
        chain = dp.record_review(chain, role, "same-reviewer", "approved", head_sha=HEAD, diff_hash=DIFF)
    res = dp.evaluate_chain(chain, profile="STANDARD")
    assert res["status"] == rr.INVALIDATED and any(r["code"] == "ROLE_CONSOLIDATION_NOT_PERMITTED" for r in res["reasons"])


# ---- P1-A1-05 / P1-D3-03: dispatch consumes reviewer-run records
def test_strict_evaluation_requires_reviewer_run_records():
    sdiff = rr.diff_sha256("patch")
    chain = {"task": {"id": "T1", "risk": "high", "cross_task": True}, "implementer": "impl-1", "head_sha": HEAD,
             "diff_hash": sdiff, "reviews": []}
    roles = (("specification_reviewer", "r1"), ("code_quality_reviewer", "r2"), ("independent_qa", "r3"), ("integrator", "r4"))
    plain = chain
    for role, who in roles:
        plain = dp.record_review(plain, role, who, "approved", head_sha=HEAD, diff_hash=sdiff)
    res = dp.evaluate_chain(plain, profile="STANDARD", require_runs=True)
    assert res["can_approve"] is False and any(r["code"] == "NO_REVIEWER_RUN" for r in res["reasons"])
    recorded = chain
    for role, who in roles:
        recorded = dp.record_review(recorded, role, who, "approved", head_sha=HEAD, diff_hash=sdiff, run_id=f"run-{who}")
    assert dp.evaluate_chain(recorded, profile="STANDARD", require_runs=True)["can_approve"] is True
