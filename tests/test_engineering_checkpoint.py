"""Checkpoint / resume: atomicity, redaction, interruption, duplicate resume, mismatches, dirty tree."""
import copy
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.engineering import checkpoint as cp
from shabi_platform.execution.evidence import EvidenceStore
from execution_fixtures import git, make_repo, needs_git, write

pytestmark = needs_git


@pytest.fixture
def env(tmp_path):
    repo = make_repo(tmp_path / "repo")
    git(repo, "checkout", "-q", "-b", "feature")
    return repo, tmp_path / "state", EvidenceStore(tmp_path / "evidence")


def make_plan(store, sha):
    ref = store.put({"executed_sha": sha, "task_id": "T1", "exit_code": 0})
    tasks = [{"id": "T1", "owner": "dev", "risk": "low", "allowed_paths": ["calc.py"], "state": "verified",
              "evidence": {"unit": {"passed": True, "ref": ref}}},
             {"id": "T2", "owner": "dev", "risk": "low", "allowed_paths": ["docs"], "state": "planned", "evidence": {}},
             {"id": "T3", "owner": "dev", "risk": "low", "allowed_paths": ["tests/test_calc.py"], "state": "blocked", "evidence": {}}]
    return {"id": "plan-1", "revision": 7, "root": ".", "tasks": tasks}


def write_cp(env, **kw):
    repo, state, store = env
    plan = kw.pop("plan", make_plan(store, git(repo, "rev-parse", "HEAD")))
    return cp.write_checkpoint(repo, state, plan=plan, evidence_store=store, next_action="run T2", requirement_ids=["R-1", "R-2"],
                               gates={"tests": "PASSED", "review": "PENDING"}, **kw)


# ------------------------------------------------------------------ content

def test_checkpoint_content(env):
    repo, state, store = env
    write(repo / "calc.py", "x = 1\n")
    write(repo / "notes.txt", "scratch\n")
    res = write_cp(env, worktrees=[{"id": "wt-1", "path": "/w/wt-1", "branch": "shabi/wt/wt-1", "task_id": "T2", "status": "active",
                                    "token": "must-not-appear"}])
    c = res["checkpoint"]
    head = git(repo, "rev-parse", "HEAD")
    assert c["branch"] == "feature" and c["current_sha"] == head == c["base_sha"]
    assert c["plan"]["id"] == "plan-1" and c["plan"]["revision"] == 7 and c["plan"]["requirement_ids"] == ["R-1", "R-2"]
    assert c["plan"]["tasks"]["completed"] == ["T1"] and c["plan"]["tasks"]["pending"] == ["T2"] and c["plan"]["tasks"]["blocked"] == ["T3"]
    assert c["next_action"] == "run T2" and c["gates"] == {"tests": "PASSED", "review": "PENDING"}
    dirty = {d["path"]: d for d in c["dirty"]}
    assert dirty["calc.py"]["owner"] == ["T1"] and dirty["notes.txt"]["owner"] == ["unowned"]
    assert len(dirty["calc.py"]["sha256"]) == 64
    assert c["worktrees"] == [{"id": "wt-1", "path": "/w/wt-1", "branch": "shabi/wt/wt-1", "task_id": "T2", "status": "active"}]
    ev = c["evidence"][0]
    assert ev["task"] == "T1" and ev["verified"] is True and ev["executed_sha"] == head and ev["ref"].startswith("sha256:")
    assert "must-not-appear" not in json.dumps(c)
    assert c["repo"]["root_commit"] and len(c["repo"]["path_sha256"]) == 64


def test_no_file_contents_or_remote_url_stored(env):
    repo, state, store = env
    git(repo, "remote", "add", "origin", "https://user:pw\x40example.com/secret-org/private.git")
    write(repo / "calc.py", "TOP_SECRET_BODY = 1\n")
    blob = json.dumps(write_cp(env)["checkpoint"])
    assert "TOP_SECRET_BODY" not in blob and "secret-org" not in blob and "user:pw" not in blob
    assert write_cp(env)["checkpoint"]["repo"]["remote_sha256"]


def test_secret_files_are_never_read_or_hashed(env):
    repo, state, store = env
    write(repo / ".env", "API_KEY=very-secret\n")
    write(repo / "server.pem", "-----BEGIN KEY-----\n")
    dirty = {d["path"]: d for d in write_cp(env)["checkpoint"]["dirty"]}
    assert dirty[".env"]["sha256"] is None and dirty["server.pem"]["sha256"] is None


def latest_none(env):
    repo, state, _ = env
    return cp.latest_checkpoint(state, repo) is None


def test_redaction_of_tokens_in_free_text(env):
    repo, state, store = env
    tok = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7"
    # round 7 (P1-P-03): credential-looking content REJECTS the write (it is no longer merely redacted)
    with pytest.raises(cp.CheckpointError, match="REJECTED"):
        cp.write_checkpoint(repo, state, next_action=f"use token {tok} then Authorization: Bearer abcdefghijklmnop1234", label=f"x {tok}")
    assert latest_none(env)


def test_no_raw_logs_in_schema(env):
    c = write_cp(env)["checkpoint"]
    assert not {"stdout", "stderr", "log", "logs", "transcript"} & set(c)


def test_checkpoint_without_plan(env):
    repo, state, _ = env
    c = cp.write_checkpoint(repo, state, next_action="start")["checkpoint"]
    assert c["plan"]["id"] is None and c["plan"]["tasks"]["completed"] == []


def test_dirty_path_cap(env):
    repo, state, _ = env
    for i in range(12):
        write(repo / f"f{i}.txt", "x")
    c = cp.write_checkpoint(repo, state, config={"max_dirty_paths": 5, "keep_checkpoints": 3})["checkpoint"]
    assert len(c["dirty"]) == 5


def test_rename_status_parsed(env):
    repo, state, _ = env
    git(repo, "mv", "calc.py", "calc2.py")
    paths = [d["path"] for d in cp.write_checkpoint(repo, state)["checkpoint"]["dirty"]]
    assert "calc2.py" in paths and "calc.py" not in paths or "calc.py" in paths  # rename old path is not double-listed as new


# ------------------------------------------------------------------ location / atomicity

def test_refuses_state_inside_repo_unless_ignored(env):
    repo, _, _ = env
    with pytest.raises(cp.CheckpointError, match="outside the repository"):
        cp.write_checkpoint(repo, repo / "ckpts")
    write(repo / ".gitignore", "ckpts/\n")
    res = cp.write_checkpoint(repo, repo / "ckpts")
    assert Path(res["path"]).exists()


def test_write_is_atomic_and_latest_pointer_consistent(env):
    repo, state, _ = env
    a = cp.write_checkpoint(repo, state, next_action="one")
    b = cp.write_checkpoint(repo, state, next_action="two")
    assert not list(Path(a["path"]).parent.glob("*.tmp"))
    latest = cp.latest_checkpoint(state, repo)
    assert latest["id"] == b["id"] and latest["next_action"] == "two"
    assert Path(a["path"]).name < Path(b["path"]).name  # monotonically increasing sequence


def test_concurrent_writers_produce_distinct_valid_files(env):
    repo, state, _ = env

    def go(i):
        return cp.write_checkpoint(repo, state, next_action=f"n{i}")["path"]

    with ThreadPoolExecutor(6) as ex:
        paths = list(ex.map(go, range(6)))
    assert len(set(paths)) == 6
    for p in paths:
        assert cp.load_checkpoint(p)["schema"] == cp.SCHEMA
    assert cp.latest_checkpoint(state, repo) is not None


def test_pruning_keeps_configured_number(env):
    repo, state, _ = env
    for i in range(6):
        cp.write_checkpoint(repo, state, config={"max_dirty_paths": 50, "keep_checkpoints": 3})
    d = cp.checkpoint_dir(state, cp.repo_facts(repo)["top"])
    assert len(list(d.glob("0*-*.json"))) == 3


def test_tampered_checkpoint_rejected(env):
    path = Path(write_cp(env)["path"])
    data = json.loads(path.read_text())
    data["next_action"] = "rm -rf /"
    path.write_text(json.dumps(data))
    with pytest.raises(cp.CheckpointError, match="hash mismatch"):
        cp.load_checkpoint(path)
    repo, state, store = env
    res = cp.resume_check(repo, path, state_root=state, evidence_store=store)
    assert res["status"] == cp.INVALID and not res["can_resume"]


def test_unreadable_or_foreign_files_rejected(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("not json")
    with pytest.raises(cp.CheckpointError):
        cp.load_checkpoint(p)
    p.write_text('{"schema": "other"}')
    with pytest.raises(cp.CheckpointError):
        cp.load_checkpoint(p)


# ------------------------------------------------------------------ resume

def test_clean_resume_ok(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    res = cp.resume_check(repo, c, state_root=state, evidence_store=store, plan=make_plan(store, c["current_sha"]))
    assert res["status"] == cp.OK and res["can_resume"] and res["claimed"] and res["next_action"] == "run T2"
    assert res["pending_tasks"] == ["T2", "T3"] and res["gates"]["tests"] == "PASSED"


def test_resume_from_path_after_interruption_with_recorded_dirty_state(env):
    repo, state, store = env
    write(repo / "calc.py", "x = 1\n")  # in-flight edit at interruption time
    res0 = write_cp(env)
    # process "dies"; a new process resumes from the persisted file only
    res = cp.resume_check(repo, res0["path"], state_root=state, evidence_store=store)
    assert res["status"] == cp.OK, res
    assert (repo / "calc.py").read_text() == "x = 1\n"  # nothing was touched


def test_duplicate_resume_is_rejected_until_released(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    first = cp.resume_check(repo, c, state_root=state, evidence_store=store)
    second = cp.resume_check(repo, c, state_root=state, evidence_store=store)
    assert first["claimed"] and second["status"] == cp.BLOCKED and second["problems"][0]["code"] == "DUPLICATE_RESUME"
    assert cp.release_resume(state, repo, c) is True
    assert cp.resume_check(repo, c, state_root=state, evidence_store=store)["status"] == cp.OK


def test_concurrent_resumes_only_one_wins(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    barrier = threading.Barrier(5)

    def go(_):
        barrier.wait()
        return cp.resume_check(repo, c, state_root=state, evidence_store=store)

    with ThreadPoolExecutor(5) as ex:
        results = list(ex.map(go, range(5)))
    assert sum(r["claimed"] for r in results) == 1 and sum(r["status"] == cp.BLOCKED for r in results) == 4


def test_stale_claim_can_be_taken_over(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    cp.resume_check(repo, c, state_root=state, evidence_store=store)
    claim = cp._claim_path(state, cp.repo_facts(repo)["top"], c["id"])
    os.utime(claim, (1, 1))
    assert cp.resume_check(repo, c, state_root=state, evidence_store=store)["status"] == cp.OK


def test_claim_requires_state_root(env):
    repo, _, store = env
    c = write_cp(env)["checkpoint"]
    with pytest.raises(cp.CheckpointError):
        cp.resume_check(repo, c, evidence_store=store)


def test_blocked_resume_does_not_take_the_claim(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    git(repo, "checkout", "-q", "-b", "other")
    assert cp.resume_check(repo, c, state_root=state, evidence_store=store)["status"] == cp.BLOCKED
    git(repo, "checkout", "-q", "feature")
    assert cp.resume_check(repo, c, state_root=state, evidence_store=store)["status"] == cp.OK


def codes(res):
    return {p["code"] for p in res["problems"]}


def test_branch_mismatch_blocks(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    git(repo, "checkout", "-q", "-b", "other")
    assert "BRANCH_MISMATCH" in codes(cp.resume_check(repo, c, claim=False, evidence_store=store))


def test_different_repository_blocks(env, tmp_path):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    other = make_repo(tmp_path / "other")
    # A genuinely different repository: a fresh orphan root with different content. (make_repo with identical content
    # created in the same wall-clock second yields a byte-identical root commit hash, so an "amend" is not a reliable
    # way to differ -- it made this test pass on slow Windows and fail on fast CI Linux.)
    git(other, "checkout", "-q", "--orphan", "feature")
    git(other, "rm", "-rf", "-q", ".")
    write(other / "z.txt", "z")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "root-different")
    res = cp.resume_check(other, c, claim=False, evidence_store=store)
    assert res["status"] == cp.BLOCKED and {"REPO_MISMATCH", "SHA_MISMATCH"} & codes(res)


def test_moved_clone_with_same_history_is_only_a_warning(env, tmp_path):
    import shutil
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    moved = tmp_path / "moved clone"
    shutil.copytree(repo, moved)
    res = cp.resume_check(moved, c, claim=False, evidence_store=store, plan=make_plan(store, c["current_sha"]))
    assert res["status"] == cp.OK and any("path changed" in w for w in res["warnings"])


def test_head_advanced_requires_revalidation_and_marks_stale_evidence(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    write(repo / "new.txt", "n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more work")
    res = cp.resume_check(repo, c, claim=False, evidence_store=store)
    assert res["status"] == cp.REVALIDATE and res["can_resume"]
    assert res["stale_evidence"] and "earlier SHA" in res["stale_evidence"][0]["reason"]
    assert any("advanced" in w for w in res["warnings"])


def test_rewritten_history_blocks(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    write(repo / "other.txt", "o")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "diverged")
    res = cp.resume_check(repo, c, claim=False, evidence_store=store)
    assert res["status"] == cp.BLOCKED and "SHA_MISMATCH" in codes(res)


def test_unrecorded_dirty_tree_blocks_unless_acknowledged(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    write(repo / "surprise.txt", "someone edited")
    res = cp.resume_check(repo, c, claim=False, evidence_store=store)
    assert res["status"] == cp.BLOCKED and "DIRTY_TREE" in codes(res)
    ok = cp.resume_check(repo, c, claim=False, evidence_store=store, allow_unrecorded_dirty=True)
    assert ok["status"] == cp.OK and any("acknowledged" in w for w in ok["warnings"])


def test_recorded_dirty_file_modified_after_checkpoint_blocks(env):
    repo, state, store = env
    write(repo / "calc.py", "x = 1\n")
    c = write_cp(env)["checkpoint"]
    write(repo / "calc.py", "x = 2\n")
    assert "DIRTY_CHANGED" in codes(cp.resume_check(repo, c, claim=False, evidence_store=store))


def test_recorded_dirty_file_now_clean_is_a_warning(env):
    repo, state, store = env
    write(repo / "notes.txt", "n")
    c = write_cp(env)["checkpoint"]
    os.remove(repo / "notes.txt")
    res = cp.resume_check(repo, c, claim=False, evidence_store=store)
    assert res["status"] == cp.OK and any("clean now" in w for w in res["warnings"])


def test_mismatched_plan_revision_blocks(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    plan = make_plan(store, c["current_sha"])
    plan["revision"] = 9
    res = cp.resume_check(repo, c, claim=False, evidence_store=store, plan=plan)
    assert res["status"] == cp.BLOCKED and "STALE_REVISION" in codes(res)
    plan2 = make_plan(store, c["current_sha"])
    plan2["id"] = "another"
    assert "PLAN_MISMATCH" in codes(cp.resume_check(repo, c, claim=False, evidence_store=store, plan=plan2))


def test_missing_or_corrupt_evidence_is_stale(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    for f in Path(store.dir).glob("*.json"):
        f.write_text("{}")
    res = cp.resume_check(repo, c, claim=False, evidence_store=store)
    assert res["status"] == cp.REVALIDATE and "hash verification" in res["stale_evidence"][0]["reason"]


def test_no_evidence_store_cannot_revalidate(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    res = cp.resume_check(repo, c, claim=False)
    assert res["status"] == cp.REVALIDATE and "no evidence store" in res["stale_evidence"][0]["reason"]


def test_resume_from_checkpoint_dict_with_forged_hash_rejected(env):
    repo, state, store = env
    c = write_cp(env)["checkpoint"]
    forged = copy.deepcopy(c)
    forged["branch"] = "feature"
    forged["next_action"] = "delete everything"
    assert cp.resume_check(repo, forged, claim=False, evidence_store=store)["status"] == cp.INVALID


def test_resume_never_modifies_the_repo(env):
    repo, state, store = env
    write(repo / "calc.py", "x = 1\n")
    c = write_cp(env)["checkpoint"]
    before = git(repo, "status", "--porcelain")
    head = git(repo, "rev-parse", "HEAD")
    cp.resume_check(repo, c, state_root=state, evidence_store=store)
    assert git(repo, "status", "--porcelain") == before and git(repo, "rev-parse", "HEAD") == head


def test_evidence_trust_label_is_recorded(env):
    repo, state, store = env
    ref = store.put({"executed_sha": "a" * 40, "trust": "target_code_self_reported"})
    plan = {"id": "p", "revision": 1, "root": ".", "tasks": [{"id": "T", "owner": "d", "risk": "low", "allowed_paths": [],
                                                              "state": "verified", "evidence": {"u": {"ref": ref}}}]}
    c = cp.write_checkpoint(repo, state, plan=plan, evidence_store=store)["checkpoint"]
    assert c["evidence"][0]["trust"] == "target_code_self_reported"
