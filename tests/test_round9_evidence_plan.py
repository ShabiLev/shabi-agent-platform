"""Round 9: (4) completion-gate evidence needs a producer attestation; (5) an integration review only counts in a signed context;
evidence_files hashes must appear in the evidence store's record."""
import hashlib
import json

import pytest

from shabi_platform import evidence_refs as er
from shabi_platform import plan_lifecycle as pl
from shabi_platform.engineering import hook_dispatcher as hd
from shabi_platform.plan_lifecycle import PlanError

REC = {"plan_id": "P1", "task_id": "T1", "evidence_name": "tests"}


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


# ------------------------------------------------------------------ item 4

def _resolves(store, ref, plan="P1", task="T1"):
    return hd.resolve_evidence_refs([ref], hd.store_evidence_resolver(store), plan_id=plan, task_id=task)


def test_unattested_blob_claiming_a_plan_and_task_is_not_evidence(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    forged = store.put(json.dumps(REC), kind="log")  # any process can do this
    assert _resolves(store, forged["ref"]) is False


def test_operator_attested_record_resolves(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    rec = store.put(json.dumps(REC), kind="log", attest={**REC, "producer": "operator"})
    assert _resolves(store, rec["ref"]) is True
    assert store.verified_attestations(rec["ref"])[0]["producer"] == "operator"


def test_execution_runner_producer_is_accepted(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    rec = store.put(json.dumps(REC), kind="log", attest={**REC, "producer": "execution-runner"})
    assert _resolves(store, rec["ref"]) is True


def test_attestation_for_a_different_task_does_not_vouch(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    rec = store.put(json.dumps(REC), kind="log", attest={**REC, "task_id": "T2", "producer": "operator"})
    assert _resolves(store, rec["ref"]) is False


def test_tampered_or_unsigned_attestation_record_is_rejected(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    rec = store.put(json.dumps(REC), kind="log")
    meta = store.meta / f"{rec['sha256']}.json"
    m = json.loads(meta.read_text())
    m["attestations"] = [{**REC, "producer": "operator", "hmac": "0" * 64}]  # planted without the key
    meta.write_text(json.dumps(m))
    assert _resolves(store, rec["ref"]) is False
    m["attestations"] = [{**REC, "producer": "operator"}]  # no hmac at all
    meta.write_text(json.dumps(m))
    assert _resolves(store, rec["ref"]) is False


def test_attestation_is_bound_to_the_blob_hash(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    good = store.put(json.dumps(REC), kind="log", attest={**REC, "producer": "operator"})
    other = store.put(json.dumps({**REC, "note": "different blob"}), kind="log")
    gm = json.loads((store.meta / f"{good['sha256']}.json").read_text())
    om = store.meta / f"{other['sha256']}.json"
    m = json.loads(om.read_text())
    m["attestations"] = gm["attestations"]  # copy a valid attestation onto another blob
    om.write_text(json.dumps(m))
    assert _resolves(store, other["ref"]) is False


@pytest.mark.parametrize("bad", [{"plan_id": "P", "task_id": "T", "evidence_name": "n", "producer": "agent"},
                                 {"plan_id": "P", "task_id": "", "evidence_name": "n", "producer": "operator"},
                                 {"plan_id": "P", "task_id": "T", "producer": "operator"}])
def test_put_rejects_a_malformed_attestation(tmp_path, bad):
    with pytest.raises(er.EvidenceRefError):
        er.EvidenceRefStore(tmp_path / "ev").put("x", attest=bad)


def test_disallowed_producer_in_the_resolver_is_rejected(tmp_path):
    store = er.EvidenceRefStore(tmp_path / "ev")
    rec = store.put(json.dumps(REC), kind="log", attest={**REC, "producer": "operator"})
    r = hd.store_evidence_resolver(store, allowed_producers=("execution-runner",))
    assert hd.resolve_evidence_refs([rec["ref"]], r, plan_id="P1", task_id="T1") is False


# ------------------------------------------------------------------ item 5

REF = "sha256:" + "a" * 64


class Store:
    def __init__(self, *refs):
        self.refs = set(refs)

    def exists(self, ref):
        return ref in self.refs


def task(tid, **kw):
    base = {"id": tid, "owner": f"owner-{tid}", "risk": "low", "deps": [], "acceptance_criteria": ["works"],
            "allowed_paths": ["src/a.py"], "allowed_resources": [], "test_refs": ["tests/test_a.py::test_x"],
            "expected_evidence": ["tests"]}
    base.update(kw)
    return base


def go(plan, tid, to, **kw):
    return pl.transition_task(plan, tid, to, expected_revision=plan["revision"], **kw)


def _verified_multi(tmp_path):
    plan = pl.new_plan("p", str(tmp_path), [task("t1"), task("t2")])
    for t in ("t1", "t2"):
        plan = go(plan, t, "running")
        plan = go(plan, t, "verified", evidence={"tests": {"passed": True, "ref": REF}}, evidence_store=Store(REF))
    return plan


def _ghost_chain():
    """The reviewer's forged review: invented reviewers ghost-N, nothing but public data."""
    return {"head_sha": "h1", "diff_hash": "d1", "reviews": [
        {"role": r, "reviewer": f"ghost-{i}", "verdict": "approved", "head_sha": "h1", "diff_hash": "d1"}
        for i, r in enumerate(("specification_reviewer", "code_quality_reviewer", "independent_qa", "integrator"), 1)]}


def test_forged_ghost_review_does_not_let_an_unsigned_plan_complete(tmp_path):
    base = _verified_multi(tmp_path)
    plan = pl.record_integration_review(base, _ghost_chain(), expected_revision=base["revision"])
    assert plan["integration_review"]["status"] == "APPROVED"
    problems = pl.integration_review_verify(plan)
    assert problems and problems[0].startswith("UNVERIFIED")
    with pytest.raises(PlanError, match="UNVERIFIED"):
        go(plan, "t1", "completed")
    hand_done = json.loads(json.dumps(plan))
    hand_done["tasks"][0]["state"] = "completed"
    errs = pl.validate_plan(hand_done, evidence_store=Store(REF))
    assert any("UNVERIFIED" in e for e in errs), errs


def test_unsigned_plan_store_never_completes_on_a_review(tmp_path):
    base = _verified_multi(tmp_path)
    plan = pl.record_integration_review(base, _ghost_chain(), expected_revision=base["revision"])
    store = pl.PlanStore(tmp_path / "p.json", evidence_store=Store(REF))
    store.save(plan, expected_revision=None)
    loaded = store.load()
    assert not isinstance(loaded, pl.SignedPlan)
    with pytest.raises(PlanError, match="UNVERIFIED"):
        go(loaded, "t1", "completed")


def test_signed_store_load_yields_a_signed_plan_and_the_review_counts(tmp_path):
    base = _verified_multi(tmp_path)
    plan = pl.record_integration_review(base, _ghost_chain(), expected_revision=base["revision"])
    store = pl.PlanStore(tmp_path / "p.json", evidence_store=Store(REF), sign=True)
    store.save(plan, expected_revision=None)
    loaded = store.load()
    assert isinstance(loaded, pl.SignedPlan)
    assert pl.integration_review_verify(loaded) == []
    assert go(loaded, "t1", "completed")["tasks"][0]["state"] == "completed"


def test_edited_signed_plan_file_is_refused_at_load(tmp_path):
    base = _verified_multi(tmp_path)
    plan = pl.record_integration_review(base, _ghost_chain(), expected_revision=base["revision"])
    store = pl.PlanStore(tmp_path / "p.json", evidence_store=Store(REF), sign=True)
    store.save(plan, expected_revision=None)
    data = json.loads((tmp_path / "p.json").read_text())
    data["integration_review"]["reviewer"] = "eve"
    (tmp_path / "p.json").write_text(json.dumps(data))
    with pytest.raises(PlanError, match="signature"):
        store.load()


def test_evidence_files_hash_must_be_in_the_evidence_store_when_one_is_present(tmp_path):
    (tmp_path / "evidence.txt").write_text("proof", encoding="utf-8")
    digest = hashlib.sha256(b"proof").hexdigest()
    ev = {"tests": {"passed": True, "ref": "evidence.txt", "sha256": digest}}
    t = task("t1", evidence_files=["evidence.txt"])
    plan = go(pl.new_plan("p", str(tmp_path), [t]), "t1", "running")
    # no store: legacy self-attested behaviour (documented limit)
    assert go(plan, "t1", "verified", evidence=ev)["tasks"][0]["state"] == "verified"
    # a store that does not record this hash refuses the self-attested file
    with pytest.raises(PlanError, match="self-attested"):
        go(plan, "t1", "verified", evidence=ev, evidence_store=Store(REF))
    # a store that records the hash accepts it
    assert go(plan, "t1", "verified", evidence=ev, evidence_store=Store("sha256:" + digest))["tasks"][0]["state"] == "verified"
