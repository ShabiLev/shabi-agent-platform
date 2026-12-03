"""Round 6b regression tests: pinned executable resolution (native_verify / engineering.host) and hardened git (baseline)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from shabi_platform import native_verify as nv
from shabi_platform.engineering import host
from shabi_platform.observability import baseline as bl

IS_WIN = os.name == "nt"


def _plant(dirpath: Path, name: str) -> Path:
    """A fake harness executable planted in a directory (what an attacker puts in a checked-out repo)."""
    dirpath.mkdir(parents=True, exist_ok=True)
    p = dirpath / (name + (".exe" if IS_WIN else ""))
    p.write_bytes(b"MZ" if IS_WIN else b"#!/bin/sh\nexit 0\n")
    if not IS_WIN:
        p.chmod(0o755)
    return p


def test_cwd_planted_binary_is_never_resolved(tmp_path, monkeypatch):
    planted = _plant(tmp_path / "repo", "evilharness")
    monkeypatch.chdir(planted.parent)
    # PATH has a relative and an empty entry, both of which would reach the cwd with a naive lookup
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", os.path.dirname(os.path.realpath(sys.executable))]))
    assert nv.resolve_executable({"binary": "evilharness"})["status"] == "NOT_FOUND"
    assert host.probe_version("evilharness", str(tmp_path), timeout=5, max_chars=80)["status"] == host.NOT_FOUND


def test_absolute_path_dir_matching_cwd_is_skipped(tmp_path, monkeypatch):
    planted = _plant(tmp_path / "bin", "evilharness2")
    monkeypatch.chdir(planted.parent)
    monkeypatch.setenv("PATH", str(planted.parent))  # absolute, but it IS the cwd
    assert nv.resolve_executable({"binary": "evilharness2"})["status"] == "NOT_FOUND"


def test_binary_in_proper_absolute_path_dir_is_found(tmp_path, monkeypatch):
    planted = _plant(tmp_path / "tools", "goodharness")
    other = tmp_path / "work"
    other.mkdir()
    monkeypatch.chdir(other)
    monkeypatch.setenv("PATH", str(planted.parent))
    r = nv.resolve_executable({"binary": "goodharness"})
    assert r["status"] == "FOUND" and os.path.isabs(r["path"])


@pytest.mark.skipif(not IS_WIN, reason="PATHEXT semantics are Windows-only")
def test_pathext_is_honoured_for_cmd_shims(tmp_path, monkeypatch):
    d = tmp_path / "npmbin"
    d.mkdir()
    (d / "claudex").write_text("posix shim", encoding="utf-8")  # extensionless npm shim: not launchable
    (d / "claudex.cmd").write_text("@echo off", encoding="utf-8")
    other = tmp_path / "w"
    other.mkdir()
    monkeypatch.chdir(other)
    monkeypatch.setenv("PATH", str(d))
    monkeypatch.setenv("PATHEXT", ".EXE;.CMD")
    r = nv.resolve_executable({"binary": "claudex"})
    assert r["status"] == "SHIM_ONLY"  # the .cmd was chosen over the extensionless file, and shims are never executed


def test_path_like_binary_names_are_refused(tmp_path):
    for name in ("./x", "../x", "a/b", ".", ".."):
        assert nv.resolve_executable({"binary": name}, which=lambda n: str(tmp_path / "x"))["status"] == "NOT_FOUND"
    assert host.probe_version("../evil", str(tmp_path), which=lambda n: str(tmp_path / "x"), timeout=5, max_chars=80)["status"] == host.NOT_FOUND


def test_injected_resolver_answer_is_rechecked(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert nv.trusted_found("relative/x.exe") is None
    assert nv.trusted_found(str(tmp_path / "x.exe")) is None  # lives in the cwd
    assert nv.trusted_found(os.path.realpath(sys.executable)) == os.path.realpath(sys.executable)


def test_default_resolution_uses_gitsafe_pinned_exe(monkeypatch):
    calls = []
    import shabi_platform.execution.gitsafe as gs
    monkeypatch.setattr(gs, "pinned_exe", lambda name, *a, **k: calls.append(name) or None)
    assert nv.resolve_executable({"binary": "claude"})["status"] == "NOT_FOUND"
    assert host.probe_version("codex", "/tmp", timeout=5, max_chars=80)["status"] == host.NOT_FOUND
    assert calls == ["claude", "codex"]


# --------------------------------------------------------------- baseline git hardening
def _init_repo(path: Path) -> None:
    from shabi_platform.execution import gitsafe
    argv = gitsafe.hardened_argv(["init", "-q", str(path)])
    subprocess.run(argv, env=gitsafe.git_env([argv[0]]), check=True, capture_output=True)


def test_baseline_git_uses_hardened_invocation(tmp_path, monkeypatch):
    seen = {}
    real_run = subprocess.run

    def spy(argv, *a, **k):
        seen["argv"], seen["env"], seen["shell"] = argv, k.get("env"), k.get("shell")
        return real_run(argv, *a, **k)

    monkeypatch.setattr(bl.subprocess, "run", spy)
    repo = tmp_path / "r"
    _init_repo(repo)
    bl._git(repo, "status", "--porcelain")
    argv = seen["argv"]
    assert os.path.isabs(argv[0]) and "core.hooksPath=" + os.devnull in argv and "core.fsmonitor=false" in argv and "--no-optional-locks" in argv
    assert seen["shell"] is False and seen["env"]["GIT_CONFIG_NOSYSTEM"] == "1" and seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert "GIT_DIR" not in seen["env"]


def test_baseline_git_refuses_repo_with_hostile_config(tmp_path):
    repo = tmp_path / "evil"
    _init_repo(repo)
    marker = tmp_path / "pwned.txt"
    # the classic: core.fsmonitor / core.sshCommand style config that makes plain `git status` execute a program
    with open(repo / ".git" / "config", "a", encoding="utf-8") as fh:
        fh.write("\n[core]\n\tfsmonitor = " + ("cmd /c echo x> " if IS_WIN else "touch ") + str(marker).replace("\\", "/") + "\n")
    assert bl._git(repo, "status", "--porcelain") is None
    assert bl._git(repo, "rev-parse", "HEAD") is None
    assert not marker.exists()


def test_baseline_git_runs_on_a_clean_repo(tmp_path):
    repo = tmp_path / "ok"
    _init_repo(repo)
    assert bl._git(repo, "status", "--porcelain") == ""


def test_baseline_git_ignores_a_planted_git_in_the_repo(tmp_path, monkeypatch):
    repo = tmp_path / "plant"
    _init_repo(repo)
    planted = _plant(repo, "git")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(repo), os.environ.get("PATH", "")]))
    assert bl._git(repo, "status", "--porcelain") == "?? " + planted.name  # the real git ran (it lists the plant as untracked); the plant did not
    assert planted.exists()
