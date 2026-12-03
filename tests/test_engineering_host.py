"""Host capability discovery: safe probes only, honest NOT_VERIFIED."""
import os
import sys
from pathlib import Path

import pytest

from shabi_platform.engineering import host as hs
from shabi_platform.execution import procs
from execution_fixtures import make_repo, needs_git


def fake_which(mapping):
    return lambda name: mapping.get(name)


def test_facts_have_verified_os_python_and_no_secrets_flag():
    f = hs.discover_host(probe=False)
    assert f["os"]["status"] == hs.VERIFIED and f["python"]["status"] == hs.VERIFIED
    assert f["secrets_read"] is False and f["probing"] is False
    assert f["git"]["status"] == hs.NOT_VERIFIED and f["worktrees"]["status"] == hs.NOT_VERIFIED
    assert all(h["status"] == hs.NOT_VERIFIED for h in f["harnesses"].values())


def test_unprobed_means_not_verified_never_assumed_present():
    f = hs.discover_host(probe=False)
    assert set(f["harnesses"]) == {"claude", "codex"}
    assert "git" in f["summary"]["not_verified"] and "git" not in f["summary"]["verified"]


@needs_git
def test_real_git_is_probed_and_worktree_support_derived(tmp_path):
    repo = make_repo(tmp_path / "r")
    f = hs.discover_host(repo=repo, binaries=[])
    assert f["git"]["status"] == hs.VERIFIED and f["git"]["version"].startswith("git version")
    assert os.path.isabs(f["git"]["path"])
    assert f["worktrees"]["status"] == hs.VERIFIED and f["worktrees"]["supported_by_version"] is True
    assert f["worktrees"]["live_check"]["status"] == hs.VERIFIED
    assert "git" in f["summary"]["verified"]


@needs_git
def test_worktree_live_check_not_verified_without_repo():
    f = hs.discover_host(binaries=[])
    assert f["worktrees"]["live_check"]["status"] == hs.NOT_VERIFIED


def test_missing_binary_is_not_found():
    f = hs.discover_host(which=fake_which({}), binaries=["claude"])
    assert f["harnesses"]["claude"]["status"] == hs.NOT_FOUND and f["git"]["status"] == hs.NOT_FOUND
    assert f["worktrees"]["status"] == hs.NOT_VERIFIED
    assert "harnesses.claude" in f["summary"]["not_found"]


def test_present_binary_probed_with_real_execution():
    f = hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"])
    h = f["harnesses"]["claude"]
    assert h["status"] == hs.VERIFIED and h["version"].startswith("Python 3") and h["path"] == os.path.realpath(sys.executable)


def test_hooks_and_delegation_are_never_marked_verified():
    f = hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"])
    h = f["harnesses"]["claude"]
    assert h["native_hooks"]["status"] == hs.NOT_VERIFIED and h["native_hooks"]["verified_live"] == hs.NOT_VERIFIED
    assert h["native_hooks"]["declared"] == "PARTIAL"
    assert h["native_delegation"]["status"] == hs.NOT_VERIFIED
    assert h["adapter"]["declared_hooks"] == "PARTIAL"


def test_unknown_adapter_binary_has_no_declared_features():
    f = hs.discover_host(which=fake_which({"tool": sys.executable}), binaries=["tool"])
    assert f["harnesses"]["tool"]["adapter"] is None and f["harnesses"]["tool"]["native_hooks"]["declared"] is None


def test_shims_are_never_executed(tmp_path):
    shim = tmp_path / "claude.cmd"
    shim.write_text("@echo pwned > pwned.txt\r\n")
    f = hs.discover_host(which=fake_which({"claude": str(shim)}), binaries=["claude"])
    h = f["harnesses"]["claude"]
    assert h["status"] == hs.NOT_VERIFIED and "shim" in h["reason"] and h["version"] is None
    assert not (tmp_path / "pwned.txt").exists() and not Path("pwned.txt").exists()


def test_probe_uses_neutral_cwd_scrubbed_env_and_timeout(monkeypatch, tmp_path):
    seen = {}

    def fake_run(argv, *, cwd, env, timeout, max_output_bytes, cancel_token=None):
        seen.update(argv=argv, cwd=cwd, env=env, timeout=timeout)
        return procs.ProcResult(argv, 0, b"claude 1.2.3\n", b"")

    monkeypatch.setattr(hs.procs, "run_bounded", fake_run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-not-leak")
    monkeypatch.setenv("GITHUB_TOKEN", "should-not-leak")
    f = hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"], config={"probe_timeout_seconds": 3})
    assert f["harnesses"]["claude"]["version"] == "claude 1.2.3"
    assert seen["argv"][1:] == ["--version"] and seen["timeout"] == 3.0
    assert os.path.basename(seen["cwd"]).startswith("shabi-host-probe-") and not os.path.exists(seen["cwd"])
    assert "ANTHROPIC_API_KEY" not in seen["env"] and "GITHUB_TOKEN" not in seen["env"]
    assert seen["env"]["HOME"] == seen["cwd"] == seen["env"]["USERPROFILE"]


def test_probe_timeout_is_reported(monkeypatch):
    monkeypatch.setattr(hs.procs, "run_bounded", lambda argv, **k: procs.ProcResult(argv, None, b"", b"", timed_out=True))
    f = hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"])
    h = f["harnesses"]["claude"]
    assert h["status"] == hs.NOT_VERIFIED and "timed out" in h["reason"]


def test_garbage_version_output_is_not_verified(monkeypatch):
    monkeypatch.setattr(hs.procs, "run_bounded", lambda argv, **k: procs.ProcResult(argv, 0, b"hello world\n", b""))
    f = hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"])
    assert f["harnesses"]["claude"]["status"] == hs.NOT_VERIFIED


def test_nonzero_exit_is_not_verified(monkeypatch):
    monkeypatch.setattr(hs.procs, "run_bounded", lambda argv, **k: procs.ProcResult(argv, 2, b"1.2.3", b""))
    assert hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"])["harnesses"]["claude"]["status"] == hs.NOT_VERIFIED


def test_launch_error_is_reported(monkeypatch):
    monkeypatch.setattr(hs.procs, "run_bounded", lambda argv, **k: procs.ProcResult(argv, None, b"", b"", error="OSError: boom"))
    assert "could not execute" in hs.discover_host(which=fake_which({"claude": sys.executable}),
                                                    binaries=["claude"])["harnesses"]["claude"]["reason"]


@pytest.mark.parametrize("bad", [["-c", "print(1)"], ["--help"], ["install"], ["--version", "--x"]])
def test_only_safe_version_arguments_are_allowed(bad):
    with pytest.raises(ValueError):
        hs.probe_version("claude", "/tmp", which=fake_which({"claude": sys.executable}), timeout=1, max_chars=10, version_argv=bad)


def test_version_text_is_truncated_and_redacted(monkeypatch):
    noisy = b"tool 9.9.9 token=" + b"sk-" + b"A" * 40 + b" " + b"x" * 500
    monkeypatch.setattr(hs.procs, "run_bounded", lambda argv, **k: procs.ProcResult(argv, 0, noisy, b""))
    v = hs.discover_host(which=fake_which({"claude": sys.executable}), binaries=["claude"],
                         config={"max_version_chars": 40})["harnesses"]["claude"]["version"]
    assert len(v) <= 60 and "sk-" + "A" * 20 not in v


def test_relative_or_cwd_resolution_is_refused_not_probed(monkeypatch, tmp_path):
    """Round 6b: a resolver answer that is relative (or lives in the current directory) is never executed."""
    # chdir next to the interpreter so a relative path exists on the same drive/mount (CI may run the checkout on D: and
    # Python on C:, where os.path.relpath raises ValueError).
    monkeypatch.chdir(os.path.dirname(os.path.realpath(sys.executable)))
    rel = os.path.relpath(os.path.realpath(sys.executable))
    assert not os.path.isabs(rel)
    f = hs.discover_host(which=fake_which({"claude": rel}), binaries=["claude"])
    assert f["harnesses"]["claude"]["status"] == "NOT_FOUND" and "path" not in f["harnesses"]["claude"]
    f2 = hs.discover_host(which=fake_which({"claude": os.path.realpath(sys.executable)}), binaries=["claude"])  # same dir as cwd here
    assert f2["harnesses"]["claude"]["status"] == "NOT_FOUND"
