"""Regression: a transiently failing delete (Windows sharing violation while a waiter has the lock
file open) must not leak the lock. The old code swallowed the failure and left the lock behind
until it was declared stale, making every other writer time out."""
from __future__ import annotations

import os
from pathlib import Path

from shabi_platform import plan_lifecycle as pl
from shabi_platform.engineering import worktrees as wt


def _flaky_unlink(real, target: str, failures: int):
    state = {"left": failures}

    def unlink(path, *a, **k):
        if os.fspath(path) == target and state["left"] > 0:
            state["left"] -= 1
            raise PermissionError(13, "sharing violation (simulated)")
        return real(path, *a, **k)

    return unlink, state


def test_plan_lock_release_retries_a_transient_delete_failure(tmp_path, monkeypatch):
    store = pl.PlanStore(tmp_path / "plan.json")
    lock = tmp_path / "plan.json.lock"
    fd, nonce = store._acquire(lock)
    os.close(fd)
    unlink, state = _flaky_unlink(os.unlink, os.fspath(lock), 3)
    monkeypatch.setattr(os, "unlink", unlink)
    store._release(lock, nonce)
    assert state["left"] == 0 and not lock.exists()


def test_plan_lock_release_never_deletes_a_successors_lock(tmp_path):
    store = pl.PlanStore(tmp_path / "plan.json")
    lock = tmp_path / "plan.json.lock"
    lock.write_text("1 someoneelse 0", encoding="ascii")
    store._release(lock, "not-the-nonce")
    assert lock.exists()


def test_worktree_lock_release_retries_a_transient_delete_failure(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    mgr = wt.WorktreeManager.__new__(wt.WorktreeManager)
    mgr.lock_path = str(tmp_path / "manifests.lock")
    Path(mgr.lock_path).write_text("1 abc123", encoding="ascii")
    unlink, state = _flaky_unlink(os.unlink, mgr.lock_path, 3)
    monkeypatch.setattr(os, "unlink", unlink)
    mgr._release_lock("abc123")
    assert state["left"] == 0 and not Path(mgr.lock_path).exists()


def test_worktree_lock_release_keeps_a_lock_owned_by_someone_else(tmp_path):
    mgr = wt.WorktreeManager.__new__(wt.WorktreeManager)
    mgr.lock_path = str(tmp_path / "manifests.lock")
    Path(mgr.lock_path).write_text("1 theirs", encoding="ascii")
    mgr._release_lock("mine")
    assert Path(mgr.lock_path).exists()


def test_worktree_waiters_do_not_open_a_fresh_lock_file(tmp_path, monkeypatch):
    """A fresh lock is polled with stat() only; opening it every poll is what blocked the holder's delete."""
    mgr = wt.WorktreeManager.__new__(wt.WorktreeManager)
    mgr.lock_path = str(tmp_path / "manifests.lock")
    mgr.cfg = {"lock_wait_seconds": 0.2, "lock_stale_seconds": 3600}
    Path(mgr.lock_path).write_text("1 holder", encoding="ascii")
    opened = []
    real_read_bytes = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self, *a, **k: (opened.append(str(self)), real_read_bytes(self, *a, **k))[1])
    try:
        with mgr._lock():
            pass
    except wt.WorktreeError:
        pass
    assert not [p for p in opened if p == mgr.lock_path]


def test_replace_retry_survives_a_transient_sharing_violation(tmp_path, monkeypatch):
    """A destination briefly held open by a reader (Windows) must not fail an atomic state save."""
    import os as _os
    from shabi_platform import fsutil
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("new", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")
    real, calls = _os.replace, {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise PermissionError(13, "sharing violation (simulated)")
        return real(a, b)

    monkeypatch.setattr(fsutil.os, "replace", flaky)
    monkeypatch.setattr(fsutil.os, "name", "nt")
    fsutil.replace_retry(src, dst)
    assert dst.read_text(encoding="utf-8") == "new" and calls["n"] == 4


def test_replace_retry_still_raises_a_persistent_permission_error(tmp_path, monkeypatch):
    import os as _os
    import pytest
    from shabi_platform import fsutil
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("x", encoding="utf-8")

    def always(a, b):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(fsutil.os, "replace", always)
    monkeypatch.setattr(fsutil.os, "name", "nt")
    with pytest.raises(PermissionError):
        fsutil.replace_retry(src, dst, total_seconds=0.2)
