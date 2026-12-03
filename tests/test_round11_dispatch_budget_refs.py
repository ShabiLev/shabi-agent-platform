"""Round 11: delegated briefs carry evidence refs (P1-I-02) and an inherited budget with a runtime deny+record hook (P1-I-03);
production approvals require the signed reviewer-run record by default (P1-D1-07 / W0-R3-S4)."""
import json

import pytest

from shabi_platform import cli
from shabi_platform import plan_lifecycle as pl
from shabi_platform.engineering import dispatch as dp
from shabi_platform.engineering.runtime_budget import BudgetError, RuntimeBudget
from shabi_platform.evidence_refs import EvidenceRefStore


def plan():
    return pl.new_plan("p", ".", [{"id": "T1", "owner": "alice", "risk": "low", "acceptance_criteria": ["x"],
                                   "allowed_paths": ["src/a.py"], "expected_evidence": ["tests"], "test_refs": []}])


def rehash(b):
    b["brief_hash"] = dp.brief_hash(b)
    return b


# ------------------------------------------------ P1-I-02 evidence refs in briefs

def test_brief_carries_pinned_evidence_refs_not_raw_logs(tmp_path):
    store = EvidenceRefStore(tmp_path / "ev")
    rec = store.put("2 failed, 410 passed\n", kind="test-output")
    b = dp.build_brief(plan(), "T1", evidence_refs=["sha256:" + rec["sha256"]], evidence_store=store)
    assert b["evidence_refs"] == [{"ref": "sha256:" + rec["sha256"], "sha256": rec["sha256"]}]
    assert dp.validate_brief(b, evidence_store=store) == []
    assert "2 failed" not in json.dumps(b)  # the log itself is not in the brief


def test_versioned_name_ref_is_resolved_and_pinned_to_its_hash(tmp_path):
    store = EvidenceRefStore(tmp_path / "ev")
    rec = store.put("v1 body\n", kind="log", name="run-log")
    b = dp.build_brief(plan(), "T1", evidence_refs=["run-log@1"], evidence_store=store)
    assert b["evidence_refs"][0] == {"ref": "run-log@1", "sha256": rec["sha256"]}


def test_unresolvable_or_unstored_ref_is_refused_at_build(tmp_path):
    store = EvidenceRefStore(tmp_path / "ev")
    with pytest.raises(dp.DispatchError, match="does not resolve"):
        dp.build_brief(plan(), "T1", evidence_refs=["sha256:" + "0" * 64], evidence_store=store)
    with pytest.raises(dp.DispatchError, match="need an evidence_store"):
        dp.build_brief(plan(), "T1", evidence_refs=["sha256:" + "0" * 64])


def test_validate_brief_re_resolves_and_detects_a_swapped_or_removed_blob(tmp_path):
    store = EvidenceRefStore(tmp_path / "ev")
    rec = store.put("a\n", kind="log")
    b = dp.build_brief(plan(), "T1", evidence_refs=["sha256:" + rec["sha256"]], evidence_store=store)
    b["evidence_refs"][0]["sha256"] = "1" * 64  # pin points at a different blob
    errs = dp.validate_brief(rehash(b), evidence_store=store)
    assert any("does not resolve to the pinned sha256" in e for e in errs)
    b2 = rehash({**dp.build_brief(plan(), "T1"), "evidence_refs": [{"ref": "bad", "sha256": "xyz"}]})
    assert any("evidence_refs entries must be" in e for e in dp.validate_brief(b2))


def test_raw_log_pasted_into_source_refs_is_refused():
    b = dp.build_brief(plan(), "T1", source_refs=["FAILED tests/x.py::t\nTraceback (most recent call last)\n..."])
    assert any("evidence_refs" in e for e in dp.validate_brief(b))
    assert dp.validate_brief(dp.build_brief(plan(), "T1", source_refs=["docs/spec.md#4"])) == []


# ------------------------------------------------ P1-I-03 inheritance + runtime deny/record

def test_brief_inherits_and_is_capped_by_the_parent_budget():
    parent = RuntimeBudget({"max_actions": 7, "timeout_seconds": 100, "max_tokens_per_task": 5000})
    b = dp.build_brief(plan(), "T1", parent_budget=parent, budget={"max_actions": 500})
    assert b["budget"]["max_actions"] == 7 and b["budget"]["timeout_seconds"] <= 100
    assert b["budget"]["max_tokens_per_task"] == 5000 and b["budget"]["parent_limits"]["max_actions"] == 7
    assert dp.validate_brief(b) == []


def test_brief_exceeding_its_parent_limits_is_refused():
    b = dp.build_brief(plan(), "T1", parent_budget={"max_actions": 3})
    b["budget"]["max_actions"] = 99
    assert any("exceeds the parent budget" in e for e in dp.validate_brief(rehash(b)))


def test_runtime_budget_denies_over_budget_call_and_records_every_decision():
    seen = []
    rb = RuntimeBudget({"max_actions": 3}, record=seen.append)
    assert rb.charge("max_actions", 2, subject="tool:a")["decision"] == "ALLOW"
    denied = rb.charge("max_actions", 2, subject="tool:b")
    assert denied["decision"] == "DENY" and "exceeds" in denied["reason"]
    assert rb.remaining("max_actions") == 1  # a denied charge consumes nothing
    assert [d["decision"] for d in seen] == ["ALLOW", "DENY"] and seen[1]["subject"] == "tool:b"
    assert rb.charge("max_actions", 1)["decision"] == "ALLOW"
    assert rb.hook()({"key": "max_actions", "amount": 1, "subject": "tool:c"})["decision"] == "DENY"
    assert rb.snapshot()["denied"] == 2


def test_undeclared_or_malformed_charges_are_denied_and_bad_limits_rejected():
    rb = RuntimeBudget({"max_actions": 3})
    assert rb.charge("timeout_seconds", 1)["decision"] == "DENY"
    assert rb.charge("max_actions", -1)["decision"] == "DENY" and rb.charge("max_actions", True)["decision"] == "DENY"
    with pytest.raises(BudgetError):
        RuntimeBudget({"max_actions": "lots"})


def test_child_budget_is_carved_from_the_parent_remainder():
    parent = RuntimeBudget({"max_actions": 10, "timeout_seconds": 60})
    child = parent.child({"max_actions": 8}, name="worker-1")
    assert child.limits["max_actions"] == 8 and parent.remaining("max_actions") == 2
    second = parent.child({"max_actions": 8}, name="worker-2")  # only 2 left: capped, never more than the parent had
    assert second.limits["max_actions"] == 2 and parent.remaining("max_actions") == 0


class _Prov:
    name = "fake"

    class _St:
        status = "CONNECTED"
        reason = "ok"

    def status(self):
        return self._St()

    def capabilities(self):
        class C:
            delegation = False
        return C()


def test_dispatcher_denies_and_records_when_briefs_exceed_the_runtime_budget():
    rb = RuntimeBudget({"max_actions": 40})
    d = dp.Dispatcher(_Prov(), runtime_budget=rb)
    b1, b2 = dp.build_brief(plan(), "T1", budget={"max_actions": 30}), dp.build_brief(plan(), "T1", budget={"max_actions": 30})
    ran = []
    res = d.dispatch([b1, b2], lambda b: ran.append(b["task_id"]))
    assert res["status"] == "BUDGET_DENIED" and res["ran"] is False and ran == []
    assert [x["decision"] for x in res["decisions"]] == ["ALLOW", "DENY"]
    ok = dp.Dispatcher(_Prov(), runtime_budget=RuntimeBudget({"max_actions": 100})).dispatch([b1, b2], lambda b: ran.append("x"))
    assert ok["status"] == "COMPLETED" and ran == ["x", "x"]


# ------------------------------------------------ P1-D1-07 / W0-R3-S4: reviewer-run binding is the default

KEYS = {"alice": b"alice-test-key-0123456789", "bob": b"bob-test-key-0123456789ab"}
EV_REF = "sha256:" + "a" * 64


class _Store:
    def exists(self, ref):
        return ref == EV_REF


def _review_plan(tmp_path):
    t = {"id": "t1", "owner": "alice", "reviewer": "bob", "risk": "high", "deps": [], "acceptance_criteria": ["x"],
         "allowed_paths": ["a.py"], "allowed_resources": [], "test_refs": [], "expected_evidence": ["tests"]}
    p = pl.new_plan("p", str(tmp_path), [t])
    p = pl.transition_task(p, "t1", "running", expected_revision=1, actor="alice")
    return pl.transition_task(p, "t1", "review-needed", expected_revision=p["revision"], actor="alice",
                              evidence={"tests": {"passed": True, "ref": EV_REF}}, evidence_store=_Store())


def test_default_authority_requires_the_run_record_and_token_only_is_an_explicit_opt_out(tmp_path):
    default = pl.ApprovalAuthority(lambda i: KEYS.get(i))
    assert default.require_run is True and pl.ApprovalAuthority.token_only_for_tests(lambda i: KEYS.get(i)).require_run is False
    p = _review_plan(tmp_path)
    task = p["tasks"][0]
    token = default.sign("p", task, "bob", task["evidence"])
    with pytest.raises(pl.PlanError, match="reviewer-run record"):
        pl.approve_task(p, "t1", "bob", expected_revision=p["revision"], approval_token=token, authority=default,
                        evidence_store=_Store())
    run = pl.plan_approval_run_record("p", task, "bob", task["evidence"], "run-1")
    done = pl.approve_task(p, "t1", "bob", expected_revision=p["revision"], approval_token=token, authority=default,
                           evidence_store=_Store(), reviewer_run=run)
    assert done["tasks"][0]["state"] == "verified"
    opted_out = pl.ApprovalAuthority.token_only_for_tests(lambda i: KEYS.get(i))
    assert pl.approve_task(p, "t1", "bob", expected_revision=p["revision"], approval_token=token, authority=opted_out,
                           evidence_store=_Store())["tasks"][0]["state"] == "verified"


def test_verify_approval_rejects_a_run_bound_to_other_content(tmp_path):
    default = pl.ApprovalAuthority(lambda i: KEYS.get(i))
    p = _review_plan(tmp_path)
    task = p["tasks"][0]
    token = default.sign("p", task, "bob", task["evidence"])
    good = pl.plan_approval_run_record("p", task, "bob", task["evidence"], "run-1")
    assert default.verify_approval(token, "p", task, "bob", task["evidence"], good)
    assert not default.verify_approval(token, "p", task, "bob", task["evidence"], None)
    other = pl.plan_approval_run_record("other-plan", task, "bob", task["evidence"], "run-1")
    assert not default.verify_approval(token, "p", task, "bob", task["evidence"], other)
    forged = {**good, "sig": "0" * 64}
    assert not default.verify_approval(token, "p", task, "bob", task["evidence"], forged)


def test_factory_radar_skillhub_paths_use_verify_approval():
    """Every production approval path routes through ``verify_approval`` (token AND run), not the token-only ``verify``."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "shabi_platform"
    for rel in ("agent_factory.py", "skillhub_store.py", "radar/approval.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "authority.verify_approval(" in text and "authority.verify(" not in text, rel


def test_cli_approval_run_mints_a_record_that_verifies(tmp_path, capsys):
    default = pl.ApprovalAuthority(lambda i: KEYS.get(i))
    p = _review_plan(tmp_path)
    task = p["tasks"][0]
    payload = tmp_path / "payload.json"
    payload.write_text(json.dumps({"plan_id": "p", "task": task, "evidence": task["evidence"]}), encoding="utf-8")
    args = cli.build_parser().parse_args(["approval-run", str(payload), "--reviewer", "bob", "--run-id", "r1"])
    assert args.func(args) == 0
    run = json.loads(capsys.readouterr().out)
    assert default.verify_run(run, "p", task, "bob", task["evidence"])
    bad = cli.build_parser().parse_args(["approval-run", str(tmp_path / "missing.json"), "--reviewer", "bob", "--run-id", "r1"])
    assert bad.func(bad) == 1
