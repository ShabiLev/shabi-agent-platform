"""Round 8 (P1-D1-07): done-state claims need a trust basis; strict schema; integration review is derived + re-verified at load;
file evidence refs are bound to the task."""
import copy
import hashlib
import json

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.plan_lifecycle import PlanError, PlanStore

REF = "sha256:" + "a" * 64


class Store:
    def __init__(self, *refs):
        self.refs = set(refs)

    def exists(self, ref):
        return ref in self.refs


def task(tid, **kw):
    base = {"id": tid, "owner": "alice", "risk": "low", "deps": [], "acceptance_criteria": ["works"],
            "allowed_paths": ["src/a.py"], "allowed_resources": [], "test_refs": ["tests/test_a.py::test_x"],
            "expected_evidence": ["tests"]}
    base.update(kw)
    return base


def go(plan, tid, to, **kw):
    return pl.transition_task(plan, tid, to, expected_revision=plan["revision"], **kw)


def verified_plan(tmp_path, *tasks):
    plan = pl.new_plan("p", str(tmp_path), list(tasks) or [task("t1")])
    for t in plan["tasks"]:
        plan = go(plan, t["id"], "running")
        plan = go(plan, t["id"], "verified", evidence={"tests": {"passed": True, "ref": REF}}, evidence_store=Store(REF))
    return plan


# ------------------------------------------------------------------ trust basis for done-state claims

def test_plan_with_a_done_task_cannot_be_saved_or_loaded_by_a_default_store(tmp_path):
    plan = verified_plan(tmp_path)
    path = tmp_path / "plan.json"
    with pytest.raises(PlanError, match="neither an evidence store nor signing"):
        PlanStore(path).save(plan, expected_revision=None)
    PlanStore(path, evidence_store=Store(REF)).save(plan, expected_revision=None)
    with pytest.raises(PlanError, match="neither an evidence store nor signing"):
        PlanStore(path).load()
    assert PlanStore(path, evidence_store=Store(REF)).load()["tasks"][0]["state"] == "verified"


def test_a_handwritten_plan_claiming_verified_is_refused_by_the_default_store(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    plan["tasks"][0].update(state="verified", evidence={"tests": {"passed": True, "ref": REF}})
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(PlanError, match="neither an evidence store nor signing"):
        PlanStore(path).load()


def test_review_needed_with_evidence_also_needs_a_trust_basis(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1", risk="high", reviewer="bob")])
    plan = go(plan, "t1", "running")
    plan = go(plan, "t1", "review-needed", evidence={"tests": {"passed": True, "ref": REF}}, evidence_store=Store(REF))
    with pytest.raises(PlanError, match="neither an evidence store nor signing"):
        PlanStore(tmp_path / "p.json").save(plan, expected_revision=None)


def test_plans_without_done_claims_still_use_the_default_store(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    s = PlanStore(tmp_path / "p.json")
    s.save(plan, expected_revision=None)
    assert s.load()["tasks"][0]["state"] == "planned"


def test_a_signed_store_is_a_valid_trust_basis_and_an_edit_is_refused(tmp_path):
    plan = verified_plan(tmp_path)
    s = PlanStore(tmp_path / "p.json", sign=True)
    s.save(plan, expected_revision=None)
    assert s.load()["tasks"][0]["state"] == "verified"
    data = json.loads((tmp_path / "p.json").read_text())
    data["tasks"][0]["owner"] = "mallory"
    (tmp_path / "p.json").write_text(json.dumps(data))
    with pytest.raises(PlanError, match="signature"):
        s.load()


# ------------------------------------------------------------------ schema: additionalProperties false

def test_unknown_task_and_plan_keys_are_rejected(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1")])
    bad = copy.deepcopy(plan)
    bad["tasks"][0]["sneaky"] = 1
    assert any("sneaky" in e for e in pl.validate_plan(bad))
    bad = copy.deepcopy(plan)
    bad["hidden_authority"] = "root"
    assert any("hidden_authority" in e for e in pl.validate_plan(bad))
    assert pl.validate_plan(plan) == []


def test_every_key_the_runner_adds_is_allowed(tmp_path):
    plan = verified_plan(tmp_path)
    assert pl.validate_plan(plan, evidence_store=Store(REF)) == []
    t = plan["tasks"][0]
    assert {"state", "attempts", "evidence", "history"} <= set(t)


# ------------------------------------------------------------------ integration review

def chain(integrator="ivy", extra=None, head="h1"):
    c = {"head_sha": head, "diff_hash": "d1", "reviews": [
        {"role": r, "reviewer": who, "verdict": "approved", "head_sha": head, "diff_hash": "d1"}
        for r, who in (("specification_reviewer", "r1"), ("code_quality_reviewer", "r2"), ("independent_qa", "r3"),
                       ("integrator", integrator))]}
    c.update(extra or {})
    return c


def multi(tmp_path):
    return verified_plan(tmp_path, task("t1"), task("t2"))


def test_record_computes_the_chain_from_the_plan_and_ignores_caller_supplied_identity(tmp_path):
    plan = multi(tmp_path)
    forged = chain(extra={"implementer": "nobody", "authors": [], "task": {"id": "x", "risk": "low", "cross_task": False},
                          "plan": {"tasks": [1]}})
    rec = pl.record_integration_review(plan, forged, expected_revision=plan["revision"])["integration_review"]
    assert rec["chain"]["implementer"] == "alice" and rec["chain"]["authors"] == ["alice", "alice"]
    assert rec["chain"]["task"]["cross_task"] is True and "plan" not in rec["chain"]
    assert rec["chain_hash"] == pl._canon_hash(rec["chain"])


def test_integrator_who_owns_a_task_is_refused_even_if_the_caller_declares_other_authors(tmp_path):
    plan = multi(tmp_path)
    with pytest.raises(PlanError, match="not recorded"):
        pl.record_integration_review(plan, chain(integrator="alice", extra={"implementer": "zed", "authors": ["zed"]}),
                                     expected_revision=plan["revision"])


@pytest.fixture
def reviewed(tmp_path):
    plan = multi(tmp_path)
    # round 9: an integration review only counts in a plan loaded through a signed PlanStore (SignedPlan)
    return pl.SignedPlan(pl.record_integration_review(plan, chain(), expected_revision=plan["revision"]))


def test_valid_record_validates_and_completion_works(reviewed):
    assert pl.validate_plan(reviewed, evidence_store=Store(REF)) == []
    done = go(reviewed, "t1", "completed")
    assert done["tasks"][0]["state"] == "completed"


@pytest.mark.parametrize("mutate,needle", [
    (lambda p: p["integration_review"]["chain"]["reviews"].__setitem__(3, dict(p["integration_review"]["chain"]["reviews"][3], reviewer="mallory")),
     "chain hash"),
    (lambda p: p["integration_review"].update(chain_hash="0" * 64), "chain hash"),
    (lambda p: p["integration_review"].pop("chain"), "no review chain"),
    (lambda p: p["integration_review"].update(reviewer="eve"), "recorded reviewer"),
])
def test_edited_record_fails_validation_at_load(reviewed, mutate, needle):
    bad = copy.deepcopy(reviewed)
    mutate(bad)
    errs = pl.validate_plan(bad, evidence_store=Store(REF))
    assert any("integration_review" in e and needle in e for e in errs), errs


def test_rehashed_forged_chain_with_a_task_owner_as_integrator_fails(reviewed):
    bad = copy.deepcopy(reviewed)
    rec = bad["integration_review"]
    rec["chain"]["reviews"][3]["reviewer"] = "alice"
    rec["reviewer"] = "alice"
    rec["chain_hash"] = pl._canon_hash(rec["chain"])  # attacker recomputes the hash
    errs = pl.validate_plan(bad, evidence_store=Store(REF))
    assert any("integration_review" in e for e in errs)


def test_a_task_edited_after_the_review_invalidates_it(reviewed):
    bad = copy.deepcopy(reviewed)
    bad["tasks"][0]["acceptance_criteria"] = ["something else entirely"]
    errs = pl.validate_plan(bad, evidence_store=Store(REF))
    assert any("integration_review" in e and "plan" in e for e in errs)


def test_handwritten_record_without_a_chain_cannot_complete(tmp_path):
    plan = multi(tmp_path)
    plan["integration_review"] = {"role": "integrator", "status": "APPROVED", "reviewer": "ivy"}
    with pytest.raises(PlanError, match="does not verify|no review chain"):
        go(plan, "t1", "completed")


def test_store_load_rejects_a_forged_record(tmp_path, reviewed):
    from shabi_platform.execution import keys as _keys
    s = PlanStore(tmp_path / "p.json", evidence_store=Store(REF), sign=True)
    s.save(reviewed, expected_revision=None)
    data = json.loads((tmp_path / "p.json").read_text())
    data.pop("_sig")
    data["integration_review"]["chain"]["head_sha"] = "forged"
    data["_sig"] = _keys.sign("plan", {k: v for k, v in data.items()})  # a validly re-signed but forged record is still re-verified
    (tmp_path / "p.json").write_text(json.dumps(data))
    with pytest.raises(PlanError, match="integration_review"):
        s.load()


# ------------------------------------------------------------------ file refs bound to the evidence record

def test_file_ref_needs_matching_hash_and_a_listed_path(tmp_path):
    (tmp_path / "evidence.txt").write_text("proof", encoding="utf-8")
    (tmp_path / "other.txt").write_text("proof", encoding="utf-8")  # same bytes, same hash, different file
    digest = hashlib.sha256(b"proof").hexdigest()
    plan = go(pl.new_plan("p", str(tmp_path), [task("t1", evidence_files=["evidence.txt"])]), "t1", "running")
    ok = {"tests": {"passed": True, "ref": "evidence.txt", "sha256": digest}}
    assert go(plan, "t1", "verified", evidence=ok)["tasks"][0]["state"] == "verified"
    other = {"tests": {"passed": True, "ref": "other.txt", "sha256": digest}}
    with pytest.raises(PlanError, match="not listed in the task's evidence binding"):
        go(plan, "t1", "verified", evidence=other)
    (tmp_path / "evidence.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(PlanError, match="hash does not match"):
        go(plan, "t1", "verified", evidence=ok)
