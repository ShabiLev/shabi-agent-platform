"""Round 8 (P1-D5-05): locked, re-verified, realpath-preserving, signed-manifest settings install/uninstall."""
import json
import os
import threading
from pathlib import Path

import pytest

from shabi_platform.engineering import hook_install as hi
from shabi_platform.execution import keys
from execution_fixtures import git, make_repo, needs_git

pytestmark = needs_git

SETTINGS = {"permissions": {"allow": ["Bash(ls:*)"]}, "env": {"FOO": "bar"}}


@pytest.fixture
def project(tmp_path):
    repo = make_repo(tmp_path / "proj")
    return repo


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


def put(project, data=SETTINGS):
    p = Path(project) / ".claude" / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return p


def mpath(project):
    return Path(project) / ".claude" / hi.MANIFEST_NAME


def test_manifest_is_signed_and_an_edited_or_unsigned_one_is_refused(project, tmp_path):
    put(project)
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    m = json.loads(mpath(project).read_text(encoding="utf-8"))
    assert keys.verify_record("hooks", m) and "sig" in m
    edited = dict(m, marker="other")  # edited, signature kept
    mpath(project).write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(hi.HookInstallError, match="unsigned or was edited"):
        hi.plan_uninstall(project)
    with pytest.raises(hi.HookInstallError, match="unsigned or was edited"):
        hi.apply_uninstall(project, apply=True)
    unsigned = {k: v for k, v in m.items() if k != "sig"}
    mpath(project).write_text(json.dumps(unsigned), encoding="utf-8")
    with pytest.raises(hi.HookInstallError, match="unsigned or was edited"):
        hi.rollback(project)
    with pytest.raises(hi.HookInstallError, match="unsigned or was edited"):
        hi.apply_install(project, ["pre_tool", "stop"], apply=True, state_dir=str(tmp_path / "state"))
    mpath(project).write_text("{not json", encoding="utf-8")
    with pytest.raises(hi.HookInstallError, match="unreadable"):
        hi.plan_uninstall(project)


def test_a_symlinked_settings_file_is_written_through_and_the_link_survives(project, tmp_path):
    inside = Path(project) / "dotfiles" / "settings.real.json"
    inside.parent.mkdir()
    inside.write_text(json.dumps(SETTINGS, indent=2) + "\n", encoding="utf-8")
    link = Path(project) / ".claude" / "settings.json"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(inside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this host")
    original = inside.read_bytes()
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    assert link.is_symlink(), "the dotfile link must not be replaced by a regular file"
    assert inside.read_bytes() != original and "shabi" in inside.read_text(encoding="utf-8").lower()
    hi.apply_uninstall(project, apply=True)
    assert link.is_symlink() and inside.read_bytes() == original


def test_a_symlink_target_outside_the_project_is_refused(project, tmp_path):
    outside = tmp_path / "elsewhere" / "settings.json"
    outside.parent.mkdir()
    outside.write_text(json.dumps(SETTINGS), encoding="utf-8")
    link = Path(project) / ".claude" / "settings.json"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this host")
    before = outside.read_bytes()
    with pytest.raises(hi.HookInstallError, match="outside the project root"):
        hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    assert outside.read_bytes() == before


def test_the_hash_is_reverified_immediately_before_the_write(project, tmp_path, monkeypatch):
    p = put(project)
    real = hi._atomic_write_bytes
    state = {"armed": True}

    def sneaky(path, data):  # unreachable if the pre-write check works: it must fire BEFORE this function
        raise AssertionError("write attempted although the settings changed under us")

    orig_backup = hi._backup

    def backup_then_user_edits(path):
        out = orig_backup(path)
        if state["armed"]:
            state["armed"] = False
            Path(path).write_text(json.dumps({"edited": "concurrently"}), encoding="utf-8")  # a concurrent edit after planning
        return out

    monkeypatch.setattr(hi, "_backup", backup_then_user_edits)
    monkeypatch.setattr(hi, "_atomic_write_bytes", sneaky)
    with pytest.raises(hi.HookInstallError, match="changed while"):
        hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    assert json.loads(p.read_text(encoding="utf-8")) == {"edited": "concurrently"}
    monkeypatch.setattr(hi, "_atomic_write_bytes", real)


def test_uninstall_reverifies_before_restore(project, tmp_path, monkeypatch):
    p = put(project)
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    orig_backup = hi._backup

    def backup_then_user_edits(path):
        out = orig_backup(path)
        Path(path).write_text(json.dumps({"edited": "during uninstall"}), encoding="utf-8")
        return out

    monkeypatch.setattr(hi, "_backup", backup_then_user_edits)
    with pytest.raises(hi.HookInstallError, match="changed while"):
        hi.apply_uninstall(project, apply=True)
    assert json.loads(p.read_text(encoding="utf-8")) == {"edited": "during uninstall"}


def test_concurrent_installs_are_serialised_by_the_project_lock(project, tmp_path):
    put(project)
    errors, results = [], []

    def worker():
        try:
            results.append(hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state")))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not errors, errors
    assert sum(1 for r in results if r["applied"]) == 1  # the others saw "already installed"
    data = json.loads((Path(project) / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert len(data["hooks"]["PreToolUse"]) == 1
    assert not (Path(project) / ".claude" / ".shabi-hooks.lock").exists()


def test_the_lock_is_released_even_when_the_operation_fails(project, tmp_path):
    put(project)
    with pytest.raises(hi.HookInstallError):
        hi.apply_install(project, ["no_such_event"], apply=True, state_dir=str(tmp_path / "state"))
    assert not (Path(project) / ".claude" / ".shabi-hooks.lock").exists()
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
