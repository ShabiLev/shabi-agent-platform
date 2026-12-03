"""W0 closure: verifiable approvals, path containment, lock ownership."""
import hashlib
import os
import sys

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.plan_lifecycle import PlanError, PlanStore

KEYS = {"bob": b"bob-test-key-0123456789", "carol": b"carol-test-key-012345678", "short": b"x"}
AUTH = pl.ApprovalAuthority.token_only_for_tests(lambda ident: KEYS.get(ident))
EV = {"tests": {"passed": True, "ref": "sha256:" + "b" * 64}}


class _StoreWith:
    def __init__(self, *refs):
        self.refs = set(refs)

    def exists(self, ref):
        return ref in self.refs


class _AnyStore:
    """Every well-formed content address resolves (round 7: done-state refs must resolve at the transition)."""
    def exists(self, ref):
        return isinstance(ref, str) and ref.startswith("sha256:")


ANY = _AnyStore()


def _task(**kw):
    t = {"id": "a", "owner": "alice", "risk": "high", "reviewer": "bob", "deps": [],
         "acceptance_criteria": ["ok"], "allowed_paths": ["src"], "test_refs": ["tests/x.py::t"],
         "expected_evidence": ["tests"]}
    t.update(kw)
    return t


def _review_ready(tmp_path, **kw):
    p = pl.new_plan("p1", str(tmp_path), [_task(**kw)])
    p = pl.transition_task(p, "a", "running", expected_revision=p["revision"])
    return pl.transition_task(p, "a", "review-needed", expected_revision=p["revision"], evidence=EV, evidence_store=ANY)


def _approve(p, token, authority=AUTH, evidence=None, reviewer="bob"):
    return pl.approve_task(p, "a", reviewer, expected_revision=p["revision"], evidence=evidence,
                           approval_token=token, authority=authority, evidence_store=ANY)


def test_no_authority_rejects_approval_as_unverified(tmp_path):
    p = _review_ready(tmp_path)
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(p, "hmac-sha256:" + "0" * 64, authority=None)


def test_valid_token_approves_and_is_recorded(tmp_path):
    p = _review_ready(tmp_path)
    tok = AUTH.sign("p1", p["tasks"][0], "bob", EV)
    p2 = _approve(p, tok)
    assert p2["tasks"][0]["state"] == "verified"
    entry = p2["tasks"][0]["history"][-1]
    assert entry["approval_token"] == tok and entry["evidence_hash"] == pl.evidence_hash(EV)
    # W0 re-review: a sha256: ref must resolve in an evidence store, else it is unverifiable.
    assert pl.verify_plan_approvals(p2, AUTH, evidence_store=_StoreWith(EV["tests"]["ref"])) == []
    assert pl.verify_plan_approvals(p2, None, evidence_store=_StoreWith(EV["tests"]["ref"])) == ["a: approval UNVERIFIED"]


@pytest.mark.parametrize("token", [None, "", "garbage", "hmac-sha256:", "hmac-sha256:" + "0" * 64, 123])
def test_bad_tokens_rejected(tmp_path, token):
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(_review_ready(tmp_path), token)


def test_token_bound_to_reviewer_plan_task_and_evidence(tmp_path):
    p = _review_ready(tmp_path)
    t = p["tasks"][0]
    # signed by carol for bob => fails (per-reviewer key)
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(p, AUTH.sign("p1", t, "carol", EV))
    # different plan id
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(p, AUTH.sign("other-plan", t, "bob", EV))
    # different evidence
    other = {"tests": {"passed": True, "ref": "sha256:" + "c" * 64}}
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(p, AUTH.sign("p1", t, "bob", other))
    # different task content (acceptance criteria changed after signing)
    tampered = dict(t, acceptance_criteria=["weaker"])
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(p, AUTH.sign("p1", tampered, "bob", EV))


def test_token_is_revision_independent_but_content_bound(tmp_path):
    p = _review_ready(tmp_path)
    tok = AUTH.sign("p1", p["tasks"][0], "bob", EV)
    # bump revision via an unrelated mutation: token still valid
    p = pl.recover_interrupted(p, expected_revision=p["revision"])
    assert p["revision"] > 3
    assert _approve(p, tok)["tasks"][0]["state"] == "verified"


def test_weak_or_missing_reviewer_key_is_unverified(tmp_path):
    p = _review_ready(tmp_path, reviewer="short")
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(p, "hmac-sha256:" + "0" * 64, reviewer="short")
    with pytest.raises(PlanError):
        AUTH.sign("p1", p["tasks"][0], "short", EV)
    boom = pl.ApprovalAuthority.token_only_for_tests(lambda ident: (_ for _ in ()).throw(RuntimeError("kms down")))
    with pytest.raises(PlanError, match="UNVERIFIED"):
        _approve(_review_ready(tmp_path), "hmac-sha256:" + "0" * 64, authority=boom)


def test_post_approval_tamper_detected_by_reverification(tmp_path):
    p = _review_ready(tmp_path)
    p2 = _approve(p, AUTH.sign("p1", p["tasks"][0], "bob", EV))
    p2["tasks"][0]["acceptance_criteria"] = ["swapped after approval"]
    assert pl.verify_plan_approvals(p2, AUTH) == ["a: approval UNVERIFIED"]


def test_hand_edited_history_without_token_is_invalid(tmp_path):
    p = _review_ready(tmp_path)
    p["tasks"][0]["state"] = "verified"
    p["tasks"][0]["history"].append({"from": "review-needed", "to": "verified", "actor": "bob"})
    assert any("independent review approval" in e for e in pl.validate_plan(p))


def test_caller_asserted_actor_alone_no_longer_approves(tmp_path):
    p = _review_ready(tmp_path)
    with pytest.raises(PlanError, match="UNVERIFIED"):
        pl.transition_task(p, "a", "verified", expected_revision=p["revision"], actor="bob", evidence_store=ANY)


# ---- evidence refs
def test_non_content_addressed_evidence_rejected_for_approval(tmp_path):
    p = pl.new_plan("p1", str(tmp_path), [_task()])
    p = pl.transition_task(p, "a", "running", expected_revision=p["revision"])
    weak = {"tests": {"passed": True, "ref": "run-1"}}
    # round 7: a free-form ref is refused already when the evidence enters review (any risk), not only at approval
    with pytest.raises(PlanError, match="content-addressed"):
        pl.transition_task(p, "a", "review-needed", expected_revision=p["revision"], evidence=weak, evidence_store=ANY)


def test_malformed_sha_ref_rejected():
    assert pl.verify_evidence_refs(".", {"t": {"passed": True, "ref": "sha256:abc"}})


def test_file_ref_must_exist_inside_root_and_hash_match(tmp_path):
    (tmp_path / "out.txt").write_bytes(b"result")
    good = hashlib.sha256(b"result").hexdigest()
    bound = ["out.txt", "nope.txt", "../out.txt"]  # round 8: a file ref must also be listed in the task's evidence binding
    ok = {"t": {"passed": True, "ref": "out.txt", "sha256": good}}
    assert pl.verify_evidence_refs(str(tmp_path), ok, bound_files=bound) == []
    assert any("not listed" in e for e in pl.verify_evidence_refs(str(tmp_path), ok))  # right hash, but not bound to the task
    assert any("not listed" in e for e in pl.verify_evidence_refs(str(tmp_path), ok, bound_files=["other.txt"]))
    bad = {"t": {"passed": True, "ref": "out.txt", "sha256": "0" * 64}}
    assert any("does not match" in e for e in pl.verify_evidence_refs(str(tmp_path), bad, bound_files=bound))
    missing = {"t": {"passed": True, "ref": "nope.txt", "sha256": good}}
    assert any("does not exist" in e for e in pl.verify_evidence_refs(str(tmp_path), missing, bound_files=bound))
    nohash = {"t": {"passed": True, "ref": "out.txt"}}
    assert any("not content-addressed" in e for e in pl.verify_evidence_refs(str(tmp_path), nohash, bound_files=bound))
    escape = {"t": {"passed": True, "ref": "../out.txt", "sha256": good}}
    assert pl.verify_evidence_refs(str(tmp_path), escape, bound_files=bound)
    assert pl.verify_evidence_refs(str(tmp_path), {})


# ---- path containment
@pytest.mark.parametrize("bad", ["CON", "nul.txt", "src/COM1", "src/aux.log", "LPT9.x", "con .txt", "a:stream", "src/NUL./x"])
def test_reserved_windows_names_rejected(tmp_path, bad):
    with pytest.raises(PlanError):
        pl.resolve_allowed(str(tmp_path), bad)
    with pytest.raises(PlanError):
        pl.new_plan("p", str(tmp_path), [_task(allowed_paths=[bad])])


def test_resolve_allowed_ok_and_lexical_escape(tmp_path):
    (tmp_path / "src").mkdir()
    assert pl.resolve_allowed(str(tmp_path), "src/a.py").is_relative_to(os.path.realpath(tmp_path))
    for bad in ("../x", "src/../../x", "/etc/passwd", "C:\\x"):
        with pytest.raises(PlanError):
            pl.resolve_allowed(str(tmp_path), bad)


def test_symlink_escape_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(PlanError, match="outside"):
        pl.resolve_allowed(str(root), "link/secret.txt")


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_junction_escape_rejected(tmp_path):
    import subprocess
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "j"), str(outside)], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("cannot create junction")
    with pytest.raises(PlanError, match="outside"):
        pl.resolve_allowed(str(root), "j/x.txt")


# ---- lock ownership
def test_release_does_not_unlink_a_successors_lock(tmp_path):
    store = PlanStore(tmp_path / "p.json")
    lock = tmp_path / "p.json.lock"
    fd, nonce = store._acquire(lock)
    os.close(fd)
    lock.write_text(f"{os.getpid()} someone-elses-nonce 1", encoding="ascii")  # successor took over
    store._release(lock, nonce)
    assert lock.exists()
    lock.write_text(f"99999999 {nonce} 1", encoding="ascii")  # right nonce, wrong pid
    store._release(lock, nonce)
    assert lock.exists()


def test_own_lock_released_and_records_pid_and_nonce(tmp_path):
    store = PlanStore(tmp_path / "p.json")
    lock = tmp_path / "p.json.lock"
    fd, nonce = store._acquire(lock)
    os.close(fd)
    pid, n, _ts = lock.read_text().split()
    assert pid == str(os.getpid()) and n == nonce
    store._release(lock, nonce)
    assert not lock.exists()


def test_stale_lock_not_unlinked_if_owner_changed_between_check_and_unlink(tmp_path, monkeypatch):
    import time
    store = PlanStore(tmp_path / "p.json")
    lock = tmp_path / "p.json.lock"
    lock.write_text("1 oldnonce 1", encoding="ascii")
    old = time.time() - 10_000
    os.utime(lock, (old, old))
    real_read = type(lock).read_bytes
    calls = {"n": 0}

    def flaky(self):
        calls["n"] += 1
        data = real_read(self)
        if calls["n"] == 1:  # first read (age check) sees stale owner; then a live writer takes over
            self.write_text("2 newnonce 2", encoding="ascii")
        return data

    monkeypatch.setattr(type(lock), "read_bytes", flaky)
    with pytest.raises(PlanError, match="locked"):
        store._acquire(lock)
    monkeypatch.undo()
    assert lock.read_text() == "2 newnonce 2"
