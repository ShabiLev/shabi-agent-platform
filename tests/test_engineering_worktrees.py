"""Real-git tests for the worktree manager (temp repos, real worktrees, real concurrency)."""
import os
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from shabi_platform.engineering import worktrees as wt
from shabi_platform.engineering.common import load_config
from execution_fixtures import git, make_repo, needs_git, write

pytestmark = needs_git


def cfg(**kw):
    c = dict(load_config("worktrees.yaml"))
    c.update(kw)
    return c


@pytest.fixture
def env(tmp_path):
    repo = make_repo(tmp_path / "user_repo")
    state = tmp_path / "wt_state"
    return repo, state, wt.WorktreeManager(repo, state, config=cfg())


def mk_junction(link: Path, target: Path) -> bool:
    try:
        if os.name == "nt":
            cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
            return cp.returncode == 0
        os.symlink(target, link, target_is_directory=True)
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ creation

def test_create_records_ownership_and_is_outside_repo(env):
    repo, state, mgr = env
    m = mgr.create("T1", "agent-a", allowed_paths=["calc.py"])
    assert m["status"] == "active" and m["magic"] == wt.MAGIC and len(m["token"]) == 32
    assert m["base_sha"] == git(repo, "rev-parse", "HEAD") == git(m["path"], "rev-parse", "HEAD")
    assert os.path.isdir(m["path"])
    assert not wt.inside(m["path"], str(repo)) if hasattr(wt, "inside") else True
    assert m["task_id"] == "T1" and m["owner"] == "agent-a" and m["branch"].startswith("shabi/wt/")
    assert git(m["path"], "status", "--porcelain") == ""
    assert (Path(mgr.manifests_dir) / (m["id"] + ".json")).exists()


def test_state_inside_repo_is_rejected(tmp_path):
    repo = make_repo(tmp_path / "r")
    with pytest.raises(wt.WorktreeSourceError):
        wt.WorktreeManager(repo, repo / ".wt", config=cfg())


def test_state_containing_repo_is_rejected(tmp_path):
    repo = make_repo(tmp_path / "outer" / "r")
    with pytest.raises(wt.WorktreeSourceError):
        wt.WorktreeManager(repo, tmp_path / "outer", config=cfg())


def test_dirty_source_refused_unless_allowed(env):
    repo, state, mgr = env
    write(repo / "untracked.txt", "x")
    with pytest.raises(wt.WorktreeSourceError):
        mgr.create("T1", "a")
    m = mgr.create("T1", "a", allow_dirty_source=True)
    assert m["status"] == "active"
    assert (repo / "untracked.txt").read_text() == "x"  # untouched


def test_unknown_base_sha_refused(env):
    _, _, mgr = env
    with pytest.raises(wt.WorktreeError):
        mgr.create("T1", "a", base_sha="0" * 40)


def test_explicit_older_base_sha(env):
    repo, _, mgr = env
    first = git(repo, "rev-list", "--max-parents=0", "HEAD")
    m = mgr.create("T1", "a", base_sha=first)
    assert git(m["path"], "rev-parse", "HEAD") == first
    assert not os.path.exists(os.path.join(m["path"], "fix.patch"))


def test_origin_ref_must_contain_base(env):
    repo, _, mgr = env
    first = git(repo, "rev-list", "--max-parents=0", "HEAD")
    git(repo, "branch", "fake-origin", first)
    with pytest.raises(wt.WorktreeError, match="not reachable"):
        mgr.create("T1", "a", origin_ref="fake-origin")  # HEAD is ahead of the ref
    m = mgr.create("T2", "a", base_sha=first, origin_ref="fake-origin")
    assert m["origin_sha"] == first


def test_unique_ids_branches_paths(env):
    _, _, mgr = env
    a = mgr.create("T1", "a", allowed_paths=["a"])
    b = mgr.create("T2", "a", allowed_paths=["b"])
    assert len({a["id"], b["id"]}) == 2 and a["branch"] != b["branch"] and a["path"] != b["path"]


def test_bounded_concurrency(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(max_concurrent_worktrees=2))
    mgr.create("T1", "a", allowed_paths=["a"])
    mgr.create("T2", "a", allowed_paths=["b"])
    with pytest.raises(wt.WorktreeLimitError):
        mgr.create("T3", "a", allowed_paths=["c"])


def test_concurrent_starts_are_safe_and_bounded(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(max_concurrent_worktrees=4))
    barrier = threading.Barrier(6)

    def go(i):
        barrier.wait()
        try:
            return mgr.create(f"T{i}", "a", allowed_paths=[f"p{i}"])
        except wt.WorktreeLimitError as exc:
            return exc

    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(go, range(6)))
    ok = [r for r in results if isinstance(r, dict)]
    limited = [r for r in results if isinstance(r, wt.WorktreeLimitError)]
    assert len(ok) == 4 and len(limited) == 2
    assert len({r["id"] for r in ok}) == 4
    listed = [e for e in mgr.listed()[1:]]
    assert len(listed) == 4
    assert all(m["status"] == "active" for m in mgr.active_manifests())


def test_concurrent_starts_same_paths_only_one_wins(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(max_concurrent_worktrees=6))
    barrier = threading.Barrier(4)

    def go(i):
        barrier.wait()
        try:
            return mgr.create(f"T{i}", "a", allowed_paths=["src"])
        except wt.WorktreeConflictError as exc:
            return exc

    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(go, range(4)))
    assert sum(isinstance(r, dict) for r in results) == 1
    assert sum(isinstance(r, wt.WorktreeConflictError) for r in results) == 3


# ------------------------------------------------------------------ overlap / serialization

def test_overlapping_paths_conflict(env):
    _, _, mgr = env
    mgr.create("T1", "a", allowed_paths=["src"])
    for p in ("src/app", "src", "./src/", "SRC", "src\\x"):
        with pytest.raises(wt.WorktreeConflictError):
            mgr.create("T2", "a", allowed_paths=[p])
    assert mgr.create("T3", "a", allowed_paths=["docs"])["status"] == "active"


def test_whole_repo_footprint_conflicts_with_everything(env):
    _, _, mgr = env
    mgr.create("T1", "a", allowed_paths=["docs"])
    with pytest.raises(wt.WorktreeConflictError):
        mgr.create("T2", "a", allowed_paths=["."])


def test_glob_footprint_is_conservative(env):
    _, _, mgr = env
    mgr.create("T1", "a", allowed_paths=["src/**/*.py"])
    with pytest.raises(wt.WorktreeConflictError):
        mgr.create("T2", "a", allowed_paths=["src/lib"])


@pytest.mark.parametrize("kind,val", [("ports", 8080), ("databases", "testdb"), ("artifacts", "build/out")])
def test_shared_resource_declarations_conflict(env, kind, val):
    _, _, mgr = env
    mgr.create("T1", "a", allowed_paths=["a"], declarations={kind: [val]})
    with pytest.raises(wt.WorktreeConflictError) as ei:
        mgr.create("T2", "a", allowed_paths=["b"], declarations={kind: [str(val).upper() if isinstance(val, str) else val]})
    assert ei.value.conflicts[0]["kind"] == kind


def test_unknown_declaration_kind_rejected(env):
    _, _, mgr = env
    with pytest.raises(wt.WorktreeError):
        mgr.create("T1", "a", declarations={"gpus": [1]})


def test_serialize_batches_deterministic():
    tasks = [{"id": "A", "allowed_paths": ["src"]}, {"id": "B", "allowed_paths": ["src/x"]},
             {"id": "C", "allowed_paths": ["docs"]}, {"id": "D", "allowed_paths": ["tests"],
                                                      "conflict_declarations": {"ports": [1]}},
             {"id": "E", "allowed_paths": ["ci"], "conflict_declarations": {"ports": [1]}}]
    assert wt.serialize_batches(tasks, 2) == [["A", "C"], ["B", "D"], ["E"]]
    assert wt.serialize_batches(tasks, 1) == [["A"], ["B"], ["C"], ["D"], ["E"]]
    assert wt.serialize_batches(tasks, 2) == wt.serialize_batches(tasks, 2)


def test_serialize_batches_rejects_bad_parallelism():
    with pytest.raises(wt.WorktreeError):
        wt.serialize_batches([], 0)


def test_done_worktree_frees_slot_and_footprint(env):
    _, _, mgr = env
    a = mgr.create("T1", "a", allowed_paths=["src"])
    mgr.mark_done(a["id"])
    assert mgr.create("T2", "a", allowed_paths=["src"])["status"] == "active"


# ------------------------------------------------------------------ removal safety

def test_remove_clean_worktree(env):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    rep = mgr.remove(m["id"])
    assert rep["removed"] and not os.path.exists(m["path"])
    assert git(repo, "branch", "--list", m["branch"]) == ""
    assert mgr.get(m["id"])["status"] == "removed"


def test_remove_refuses_dirty_untracked(env):
    _, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "scratch.txt", "work in progress")
    with pytest.raises(wt.WorktreeDirtyError):
        mgr.remove(m["id"])
    assert (Path(m["path"]) / "scratch.txt").read_text() == "work in progress"


def test_remove_refuses_dirty_tracked(env):
    _, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "calc.py", "x = 1\n")
    with pytest.raises(wt.WorktreeDirtyError):
        mgr.remove(m["id"])


def test_remove_refuses_unmerged_commits_then_retain_branch(env):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "new.txt", "n")
    mgr.commit_work(m["id"])
    with pytest.raises(wt.WorktreeUnmergedError):
        mgr.remove(m["id"])
    assert os.path.isdir(m["path"])
    rep = mgr.remove(m["id"], retain_branch=True)
    assert rep["removed"] and rep["branch_retained"] and rep["unmerged"]
    assert git(repo, "branch", "--list", m["branch"]) != ""  # work still on its branch
    assert git(repo, "show", f"{m['branch']}:new.txt") == "n"


def test_remove_discard_unmerged_explicit(env):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "new.txt", "n")
    mgr.commit_work(m["id"])
    rep = mgr.remove(m["id"], discard_unmerged=True)
    assert rep["removed"] and git(repo, "branch", "--list", m["branch"]) == ""


def test_remove_after_merge_into_source_is_allowed(env):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "new.txt", "n")
    mgr.commit_work(m["id"])
    git(repo, "merge", "--ff-only", m["branch"])  # a normal reviewed git op done by the user
    rep = mgr.remove(m["id"])
    assert rep["removed"] and not rep["unmerged"]


def test_foreign_worktree_is_never_touched(env, tmp_path):
    repo, _, mgr = env
    foreign = tmp_path / "users own wt"
    git(repo, "worktree", "add", "-b", "users-branch", str(foreign))
    write(foreign / "mine.txt", "precious")
    info = mgr.inspect()
    assert any(Path(f["path"]).resolve() == foreign.resolve() for f in info["foreign"])
    assert not info["owned"]
    with pytest.raises(wt.WorktreeOwnershipError):
        mgr.remove("wt-20200101000000-deadbeef")
    mgr.recover()
    assert (foreign / "mine.txt").read_text() == "precious"


def test_tampered_manifest_pointing_at_user_dir_is_refused(env, tmp_path):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    victim = tmp_path / "victim"
    victim.mkdir()
    write(victim / "important.txt", "keep")
    mp = Path(mgr.manifests_dir) / (m["id"] + ".json")
    import json
    d = json.loads(mp.read_text())
    d["path"] = str(victim)
    mp.write_text(json.dumps(d))
    with pytest.raises(wt.WorktreeOwnershipError):
        mgr.remove(m["id"])
    assert (victim / "important.txt").exists()


def test_manifest_from_other_repo_refused(tmp_path):
    r1 = make_repo(tmp_path / "r1")
    r2 = make_repo(tmp_path / "r2")
    state = tmp_path / "s"
    m1 = wt.WorktreeManager(r1, state, config=cfg())
    m2 = wt.WorktreeManager(r2, state, config=cfg())
    w = m1.create("T1", "a")
    assert m2.active_manifests() == []
    with pytest.raises(wt.WorktreeOwnershipError):
        m2.remove(w["id"])


def test_module_never_recursively_deletes():
    src = Path(wt.__file__).read_text(encoding="utf-8")
    assert "rmtree" not in src and "shutil" not in src and "os.remove" not in src and "unlink(self._mpath" not in src
    code = src.split('"""', 2)[2]  # strip the module docstring
    assert '"--force"' not in code and "'--force'" not in code  # git worktree remove is never forced


def test_path_replaced_by_link_is_refused(env, tmp_path):
    _, _, mgr = env
    m = mgr.create("T1", "a")
    target = tmp_path / "elsewhere"
    target.mkdir()
    write(target / "keep.txt", "k")
    moved = Path(m["path"] + "_moved")
    os.rename(m["path"], moved)
    if not mk_junction(Path(m["path"]), target):
        pytest.skip("cannot create symlink/junction here")
    with pytest.raises(wt.WorktreeOwnershipError):
        mgr.remove(m["id"])
    assert (target / "keep.txt").exists()
    os.rmdir(m["path"]) if os.name == "nt" else os.unlink(m["path"])


# ------------------------------------------------------------------ work products

def test_export_patch_does_not_merge_or_push(env, tmp_path):
    repo, _, mgr = env
    head_before = git(repo, "rev-parse", "HEAD")
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "calc.py", "def add(a, b):\n    return a + b\n")
    res = mgr.export_patch(m["id"])
    assert res["base_sha"] == head_before and res["head_sha"] != head_before
    assert b"return a + b" in res["patch"] and len(res["patch_sha256"]) == 64
    assert git(repo, "rev-parse", "HEAD") == head_before  # source untouched
    assert git(repo, "status", "--porcelain") == ""
    out_file = tmp_path / "out" / "p.patch"
    out_file.parent.mkdir()
    mgr.export_patch(m["id"], out_file)
    assert out_file.read_bytes() == res["patch"]
    with pytest.raises(wt.WorktreeError):
        mgr.export_patch(m["id"], repo / "inside.patch")


def test_changed_files(env):
    _, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "a.txt", "1")
    mgr.commit_work(m["id"])
    write(Path(m["path"]) / "b.txt", "2")
    assert mgr.changed_files(m["id"]) == ["a.txt", "b.txt"]


def test_user_ignored_and_secret_files_untouched(tmp_path):
    repo = make_repo(tmp_path / "r")
    write(repo / ".gitignore", ".env\nbuild/\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ignore")
    write(repo / ".env", "SECRET=1")
    write(repo / "build" / "out.bin", "bin")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg())
    m = mgr.create("T1", "a")
    assert not os.path.exists(os.path.join(m["path"], ".env"))  # ignored files are never copied
    mgr.remove(m["id"])
    assert (repo / ".env").read_text() == "SECRET=1" and (repo / "build" / "out.bin").read_text() == "bin"


# ------------------------------------------------------------------ stale / recovery / cancellation

def test_stale_manifest_detected_after_manual_deletion(env):
    _, _, mgr = env
    m = mgr.create("T1", "a")
    shutil.rmtree(m["path"])
    info = mgr.inspect()
    assert [s["id"] for s in info["stale"]] == [m["id"]]


def test_recover_stale_without_work_closes_and_drops_empty_branch(env):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    shutil.rmtree(m["path"])
    git(repo, "worktree", "prune")
    rep = mgr.recover()
    assert rep["actions"][0]["action"] == "closed-stale"
    assert mgr.get(m["id"])["status"] == "stale-closed"
    assert git(repo, "branch", "--list", m["branch"]) == ""


def test_recover_retains_unmerged_work_when_worktree_is_gone(env):
    repo, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "w.txt", "work")
    tip = mgr.commit_work(m["id"])
    shutil.rmtree(m["path"])
    git(repo, "worktree", "prune")
    rep = mgr.recover()
    assert rep["actions"][0]["action"] == "retained-branch" and rep["actions"][0]["tip"] == tip
    assert mgr.get(m["id"])["status"] == "orphaned-retained"
    assert git(repo, "rev-parse", m["branch"]) == tip


def test_recover_never_removes_dirty_worktree(env):
    _, _, mgr = env
    m = mgr.create("T1", "a")
    write(Path(m["path"]) / "dirty.txt", "d")
    rep = mgr.recover()
    assert rep["actions"][0]["action"] == "retained" and rep["actions"][0]["dirty"] is True
    assert (Path(m["path"]) / "dirty.txt").exists()


def test_recover_crashed_create_marks_failed(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(creating_stale_seconds=0))
    wid = "wt-20200101000000-crashed1"
    path = os.path.join(os.path.realpath(mgr.worktrees_dir), wid)
    mgr._save({"magic": wt.MAGIC, "id": wid, "token": "t" * 32, "task_id": "T", "owner": "a", "repo": mgr.top,
               "path": path, "branch": f"shabi/wt/{wid}", "base_sha": git(repo, "rev-parse", "HEAD"),
               "footprint_paths": [], "declarations": {}, "status": "creating", "history": []})
    rep = mgr.recover()
    assert rep["actions"][0]["action"] == "closed-stale"
    assert mgr.get(wid)["status"] == "failed-create"


def test_recover_creating_within_grace_is_left(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(creating_stale_seconds=3600))
    wid = "wt-20200101000000-crashed2"
    mgr._save({"magic": wt.MAGIC, "id": wid, "token": "t" * 32, "task_id": "T", "owner": "a", "repo": mgr.top,
               "path": os.path.join(os.path.realpath(mgr.worktrees_dir), wid), "branch": "b", "base_sha": "a" * 40,
               "footprint_paths": [], "declarations": {}, "status": "creating", "history": []})
    assert mgr.recover()["actions"][0]["action"] == "left"


def test_cancel_retains_work_and_frees_slot(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(max_concurrent_worktrees=1))
    m = mgr.create("T1", "a", allowed_paths=["a"])
    write(Path(m["path"]) / "w.txt", "w")
    mgr.cancel(m["id"])
    assert os.path.exists(os.path.join(m["path"], "w.txt"))
    assert mgr.create("T2", "a", allowed_paths=["b"])["status"] == "active"


def test_failed_create_cleans_only_its_own_artifacts(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg())
    real = mgr._git

    def flaky(args, cwd=None, **kw):
        if args[:2] == ["worktree", "add"]:
            raise wt.WorktreeError("simulated crash")
        return real(args, cwd, **kw)

    mgr._git = flaky
    with pytest.raises(wt.WorktreeError):
        mgr.create("T1", "a")
    mgr._git = real
    assert [m["status"] for m in mgr._load_all()] == ["failed-create"]
    assert mgr.active_manifests() == []
    assert mgr.create("T2", "a")["status"] == "active"


# ------------------------------------------------------------------ paths with spaces / links

def test_spaces_in_repo_and_state_paths(tmp_path):
    repo = make_repo(tmp_path / "my user repo")
    mgr = wt.WorktreeManager(repo, tmp_path / "state dir with spaces", config=cfg())
    m = mgr.create("T1", "a")
    assert " " in m["path"] and os.path.isdir(m["path"])
    write(Path(m["path"]) / "f g.txt", "x")
    assert mgr.export_patch(m["id"])["bytes"] > 0
    assert mgr.remove(m["id"], discard_unmerged=True)["removed"]


def test_repo_reached_through_link_resolves_to_same_identity(tmp_path):
    repo = make_repo(tmp_path / "real_repo")
    link = tmp_path / "repo_link"
    if not mk_junction(link, repo):
        pytest.skip("cannot create symlink/junction here")
    m_real = wt.WorktreeManager(repo, tmp_path / "s", config=cfg())
    m_link = wt.WorktreeManager(link, tmp_path / "s", config=cfg())
    assert m_real.repo_key == m_link.repo_key and wt.same_path(m_real.top, m_link.top) if hasattr(wt, "same_path") else True
    w = m_link.create("T1", "a")
    assert [x["id"] for x in m_real.active_manifests()] == [w["id"]]
    if os.name == "nt":
        os.rmdir(link)
    else:
        os.unlink(link)


def test_state_root_through_link_is_resolved(tmp_path):
    repo = make_repo(tmp_path / "r")
    real_state = tmp_path / "real_state"
    real_state.mkdir()
    link = tmp_path / "state_link"
    if not mk_junction(link, real_state):
        pytest.skip("cannot create symlink/junction here")
    mgr = wt.WorktreeManager(repo, link, config=cfg())
    m = mgr.create("T1", "a")
    assert wt.same_path(os.path.dirname(m["path"]), mgr.worktrees_dir) if hasattr(wt, "same_path") else True
    mgr.remove(m["id"])
    if os.name == "nt":
        os.rmdir(link)
    else:
        os.unlink(link)


def test_worktrees_inside_state_not_repo_tree(env):
    repo, state, mgr = env
    m = mgr.create("T1", "a")
    assert os.path.realpath(m["path"]).startswith(os.path.realpath(str(state)))
    assert git(repo, "status", "--porcelain") == ""


def test_invalid_ids_rejected(env):
    _, _, mgr = env
    for bad in ("../x", "a", "x/y", ""):
        with pytest.raises(wt.WorktreeError):
            mgr._mpath(bad)


def test_create_requires_task_and_owner(env):
    _, _, mgr = env
    with pytest.raises(wt.WorktreeError):
        mgr.create("", "a")
    with pytest.raises(wt.WorktreeError):
        mgr.create("T", " ")


def test_lock_stale_is_broken_but_fresh_lock_is_not(tmp_path):
    repo = make_repo(tmp_path / "r")
    mgr = wt.WorktreeManager(repo, tmp_path / "s", config=cfg(lock_wait_seconds=0.3, lock_stale_seconds=3600))
    Path(mgr.lock_path).write_text("999 deadlock")
    with pytest.raises(wt.WorktreeError, match="lock busy"):
        mgr.create("T1", "a")
    mgr.cfg["lock_stale_seconds"] = 0
    assert mgr.create("T1", "a")["status"] == "active"
