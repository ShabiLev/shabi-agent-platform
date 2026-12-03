"""Round-4 independent review: each test reproduces a probe (items 1-9; packaging is in test_packaging_hygiene)."""
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution import boundary as bnd, isolation, keys, procs, trust
from shabi_platform.execution import gitsafe
from shabi_platform.execution.gitsafe import (HostileRepoError, child_path, entry_problem, pinned_exe, refuse_hostile,
                                              scan_attributes, scan_git_config, scan_repo)
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import NOT_VERIFIED, load_execution_config
from shabi_platform.execution.runner import EXECUTED_VERIFIED, FAILED, execute_plan
from shabi_platform.execution.sandbox import Sandbox, SandboxError, inspect_repo
from execution_fixtures import TEST_ID, git, make_repo, needs_git, red_green_plan, write

NL, TAB = chr(10), chr(9)


def cfg_append(repo, text):
    with open(Path(repo) / ".git" / "config", "a", encoding="utf-8", newline="") as fh:
        fh.write(NL + text.replace("\\n", NL).replace("\\t", TAB) + NL)


def _provider():
    return LocalCommandProvider("local_command", load_execution_config()["providers"]["local_command"])


def run(repo, state, plan, **kw):
    kw.setdefault("accept_untrusted_code", True)  # most tests here probe untrusted/hostile repos; default-deny: test_execution_trust_model.py
    store = pl.PlanStore(Path(state) / "runs" / "e2e-plan" / "plan.json", sign=True)
    return execute_plan(plan, _provider(), store, repo=repo, state_dir=state, **kw), store


# ============================================================ 1: git parses the config, ALLOWLIST by default
EVASIONS = [
    "[core] fsmonitor = x",                                   # one-line section (evaded the hand parser)
    "[filter.x]\n\tclean = evil",                              # dotted legacy subsection
    '[filter "x"]\n\tsmudge = evil',
    "[diff.y]\n\ttextconv = evil",
    "[pager]\n\tlog = evil",
    "[include.path]\n\tfoo = bar",
    "[include]\n\tpath = ../evil",
    '[includeIf "gitdir:/"]\n\tpath = evil',
    "[core]\n\tpager = evil",
    "[core]\n\tsshCommand = evil",
    "[core]\n\teditor = evil",
    "[core]\n\thooksPath = /evil",
    "[core]\n\tgitProxy = evil",
    "[core]\n\tfsmonitor = false",                            # deny by default: not on the allowlist
    "[core]\n\tautocrlf = weird",
    "[alias]\n\tx = !evil",
    "[credential]\n\thelper = evil",
    '[url "evil://"]\n\tinsteadOf = https://',
    "[gpg]\n\tprogram = evil",
    "[commit]\n\tgpgsign = true",
    "[extensions]\n\tpartialclone = x",
    '[remote "origin"]\n\turl = ext::sh -c evil',
    '[remote "origin"]\n\turl = ftp://evil/x',
    '[remote "origin"]\n\tproxy = evil',
    "[lfs]\n\trepositoryformatversion = 0",
    "[submodule \"s\"]\n\turl = https://x/y",
]


@needs_git
@pytest.mark.parametrize("body", EVASIONS)
def test_r4_1_every_evasion_and_every_unlisted_key_is_refused(tmp_path, body):
    repo = make_repo(tmp_path / "r", trusted=False)
    cfg_append(repo, body)
    assert scan_git_config(repo), body
    with pytest.raises(SandboxError):
        inspect_repo(repo)
    with pytest.raises(trust.TrustError):
        trust.repo_identity(repo)


@needs_git
def test_r4_1_garbage_config_that_git_cannot_parse_is_refused(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    cfg_append(repo, "[core")
    assert any("could not parse" in p for p in scan_git_config(repo))


@pytest.mark.parametrize("key, value, ok", [
    ("core.repositoryformatversion", "0", True), ("core.filemode", "false", True), ("core.bare", "false", True),
    ("core.logallrefupdates", "true", True), ("core.symlinks", "false", True), ("core.ignorecase", "true", True),
    ("core.precomposeunicode", "true", True), ("core.autocrlf", "input", True), ("core.autocrlf", "weird", False),
    ("core.fsmonitor", "false", False), ("core.hookspath", "/x", False), ("core.worktree", "/x", False),
    ("remote.origin.url", "https://example.invalid/r.git", True), ("remote.origin.url", "ssh://git@h/r.git", True),
    ("remote.origin.url", "git://h/r.git", True), ("remote.origin.url", "file:///srv/r", True),
    ("remote.origin.url", "git\x40host.example:org/r.git", True), ("remote.origin.url", "/srv/local/r", True),
    ("remote.origin.url", "ext::sh -c evil", False), ("remote.origin.url", "fd::3", False),
    ("remote.origin.url", "ftp://h/r", False), ("remote.origin.url", "-oProxyCommand=evil", False),
    ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*", True), ("remote.origin.fetch", "+refs/heads/*:x y", False),
    ("branch.main.remote", "origin", True), ("branch.main.merge", "refs/heads/main", True), ("branch.main.evil", "x", False),
    ("user.name", "A B", True), ("user.email", "a\x40b.invalid", True), ("user.signingkey", "k", False),
    ("init.defaultbranch", "main", True), ("gc.auto", "0", True), ("pack.threads", "2", True), ("fetch.prune", "true", True),
    ("pull.rebase", "false", True), ("push.default", "simple", True), ("advice.detachedhead", "false", True),
    ("color.ui", "auto", True), ("commit.gpgsign", "false", True), ("commit.gpgsign", "true", False),
    ("tag.gpgsign", "false", True), ("extensions.worktreeconfig", "true", True), ("extensions.objectformat", "sha1", True),
    ("extensions.noop", "x", False), ("filter.x.clean", "evil", False), ("diff.x.textconv", "evil", False),
    ("include.path", "x", False), ("includeif.gitdir:/.path", "x", False), ("alias.x", "!evil", False),
    ("credential.helper", "evil", False), ("url.x.insteadof", "y", False), ("gpg.program", "evil", False),
    ("http.proxy", "evil", False), ("lfs.url", "x", False),
])
def test_r4_1_allowlist_table(key, value, ok):
    assert (entry_problem(key, value) is None) is ok, (key, value)


@needs_git
def test_r4_1_reviewer_probe_filter_driver_via_gitattributes_never_runs(tmp_path):
    """Tracked .gitattributes `f filter=x` + `[filter.x] clean = ...` must never execute (pwned.txt not created) in
    inspect_repo / trust.repo_identity / Sandbox.create / execute_plan."""
    repo = make_repo(tmp_path / "repo", trusted=False)
    pwned = tmp_path / "pwned.txt"
    script = tmp_path / "flt.py"
    script.write_text("import sys\nopen(%r, 'w').write('PWNED')\nsys.stdout.write(sys.stdin.read())\n" % str(pwned), encoding="utf-8")
    cmd = '"%s" "%s"' % (Path(sys.executable).as_posix(), script.as_posix())
    write(repo / "f", "one\n")
    write(repo / ".gitattributes", "f filter=x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "attrs")
    cfg_append(repo, '[filter.x]\n\tclean = ' + cmd + '\n\tsmudge = ' + cmd)
    write(repo / "f", "two\n")
    subprocess.run(["git", "status"], cwd=repo, capture_output=True)  # un-hardened baseline: the reviewer's probe
    if not pwned.exists():
        pytest.skip("this git did not run the clean filter for plain `git status`; probe inconclusive")
    pwned.unlink()
    with pytest.raises(SandboxError):
        inspect_repo(repo)
    with pytest.raises(trust.TrustError):
        trust.repo_identity(repo)
    with pytest.raises(SandboxError):
        Sandbox.create(repo, tmp_path / "boxes", "run-r4-1")
    assert trust.is_trusted(repo)[0] is False
    res, _ = run(repo, tmp_path / "state", red_green_plan(repo))
    assert res["status"] == FAILED
    assert not pwned.exists(), "a filter driver ran against the hostile source repo"


@needs_git
@pytest.mark.parametrize("where, content", [
    ("tracked", "* filter=lfs\n"), ("tracked", "*.png diff=exif\n"), ("tracked", "*.txt merge=union\n"),
    ("info", "*.c diff=cpp\n"), ("worktree_sub", "x filter=y\n"),
])
def test_r4_1_attribute_drivers_are_refused_even_without_config(tmp_path, where, content):
    repo = make_repo(tmp_path / "r", trusted=False)
    if where == "tracked":
        write(repo / ".gitattributes", content)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "attrs")
    elif where == "info":
        write(repo / ".git" / "info" / "attributes", content)
    else:
        write(repo / "sub" / ".gitattributes", content)
    assert scan_repo(repo), (where, content)  # (git-lfs may add its own [lfs] config: refused as well)
    with pytest.raises(SandboxError):
        inspect_repo(repo)


@needs_git
def test_r4_1_benign_attributes_are_accepted(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    write(repo / ".gitattributes", "* text=auto\n*.bin -diff\n*.sh text eol=lf\n# filter=nothing in a comment\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "attrs")
    assert scan_repo(repo) == []
    assert inspect_repo(repo)["head"]


# ============================================================ 2: trust covers the code that will run
@needs_git
def test_r4_2_trust_requires_a_clean_tree_including_untracked_and_ignored(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    write(repo / ".gitignore", "pytest.ini\nsitecustomize.py\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ignore")
    write(repo / "calc.py", "x = 1\n")
    with pytest.raises(trust.TrustError, match="not clean"):
        trust.add(repo)  # modified tracked file
    git(repo, "checkout", "--", "calc.py")
    write(repo / "conftest.py", "# untracked\n")
    with pytest.raises(trust.TrustError, match="not clean"):
        trust.add(repo)
    (repo / "conftest.py").unlink()
    write(repo / "pytest.ini", "[pytest]\naddopts = -p evil\n")  # IGNORED by .gitignore but still code
    with pytest.raises(trust.TrustError, match="IGNORED"):
        trust.add(repo)
    (repo / "pytest.ini").unlink()
    assert trust.add(repo)["tree"]


@needs_git
def test_r4_2_modified_and_untracked_conftest_refuse_the_run_by_default(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    write(repo / "conftest.py", "pass\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "conftest")
    trust.add(repo)
    marker = tmp_path / "CONFTEST_RAN"
    evil = "open(%r, 'w').write('x')\n" % str(marker)
    write(repo / "conftest.py", evil)                       # modified tracked conftest
    res, _ = run(repo, tmp_path / "s1", red_green_plan(repo))
    assert res["status"] == FAILED and "uncommitted" in " ".join(res["errors"]) and not marker.exists()
    git(repo, "checkout", "--", "conftest.py")
    write(repo / "tests" / "conftest.py", evil)             # untracked conftest
    res, _ = run(repo, tmp_path / "s2", red_green_plan(repo))
    assert res["status"] == FAILED and not marker.exists()


@needs_git
def test_r4_2_snapshot_semantics_ignore_modified_untracked_and_ignored_files(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    write(repo / ".gitignore", "pytest.ini\n")
    write(repo / "conftest.py", "pass\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "setup")
    trust.add(repo)
    marker = tmp_path / "CONFTEST_RAN"
    write(repo / "conftest.py", "open(%r, 'w').write('x')\n" % str(marker))        # modified
    write(repo / "tests" / "conftest.py", "open(%r, 'w').write('y')\n" % str(marker))  # untracked
    write(repo / "pytest.ini", "[pytest]\naddopts = --definitely-not-a-pytest-flag\n")  # ignored: would crash pytest
    res, _ = run(repo, tmp_path / "state", red_green_plan(repo), allow_dirty_source=True)
    # the run used the committed snapshot: none of the three files existed in the sandbox
    assert res["status"] == EXECUTED_VERIFIED, res
    assert not marker.exists()


@needs_git
def test_r4_2_ignored_pytest_ini_does_not_enter_the_run_even_with_default_options(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    write(repo / ".gitignore", "pytest.ini\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ignore")
    trust.add(repo)
    write(repo / "pytest.ini", "[pytest]\naddopts = --definitely-not-a-pytest-flag\n")
    res, _ = run(repo, tmp_path / "state", red_green_plan(repo))  # default: ignored files are not even seen as dirty
    assert res["status"] == EXECUTED_VERIFIED, res


@needs_git
def test_r4_2_sandbox_tree_must_equal_the_trusted_tree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r", trusted=True)
    box = Sandbox.create(repo, tmp_path / "boxes", "run-r4-2")
    try:
        assert box.tree_hash() == trust.check(repo)["tree"]
    finally:
        box.cleanup()
    monkeypatch.setattr(Sandbox, "tree_hash", lambda self: "0" * 40)  # the tree changed between check and clone
    res, store = run(repo, tmp_path / "state", red_green_plan(repo))
    assert res["status"] == FAILED and "operator-trusted tree" in " ".join(res["errors"])
    assert not any((tmp_path / "state" / "sandboxes").iterdir())  # the mismatching sandbox was cleaned up


# ============================================================ 3: repo identity is not the remote URL alone
@needs_git
def test_r4_3_spoofed_remote_url_clone_is_not_trusted_but_worktrees_are(tmp_path):
    repo = make_repo(tmp_path / "orig", trusted=False)
    git(repo, "remote", "add", "origin", "https://example.invalid/org/project.git")
    trust.add(repo)
    assert trust.is_trusted(repo)[0] is True
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--local", str(repo), str(clone)], check=True, capture_output=True)
    git(clone, "remote", "set-url", "origin", "https://example.invalid/org/project.git")  # spoofed to match
    assert trust.is_trusted(clone) == (False, "no operator trust record for this repository")
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt))
    assert trust.is_trusted(wt)[0] is True  # linked worktrees share the common dir
    git(repo, "remote", "set-url", "origin", "https://example.invalid/other.git")  # changing the URL changes identity
    assert trust.is_trusted(repo)[0] is False


# ============================================================ 5: container adapter copy-out / mounts / image
def _engine(**over):
    spec = {"kind": "container", "enabled": True, "binary": sys.executable, "version_argv": ["-c", "print('Docker 99')"],
            "info_argv": ["-c", "pass"], "image": "img@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "image_inspect_argv": ["-c", "pass"]}
    spec.update(over)
    return isolation.ContainerBackend("fake", spec)


def test_r4_5_read_regular_rejects_symlinks_and_non_files(tmp_path):
    f = tmp_path / "real.xml"
    f.write_bytes(b"<testsuite/>")
    assert isolation._read_regular(str(f), 100) == b"<testsuite/>"
    assert isolation._read_regular(str(tmp_path), 100) is None  # a directory
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET")
    link = tmp_path / "lnk"
    try:
        os.symlink(str(secret), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    assert isolation._read_regular(str(link), 100) is None


def test_r4_5_fake_engine_returning_a_symlink_artifact_is_not_copied_out(monkeypatch, tmp_path):
    secret = tmp_path / "host_secret.txt"
    secret.write_text("TOP SECRET")

    def fake_run_bounded(argv, **kw):
        if len(argv) > 1 and argv[1] == "cp":
            try:
                os.symlink(str(secret), argv[3])  # the "container" planted a symlink to a host file
            except (OSError, NotImplementedError):
                pytest.skip("symlinks not permitted here")
        return procs.ProcResult(list(argv), 0, b"", b"")

    b = _engine()
    monkeypatch.setattr("shabi_platform.execution.isolation.procs.run_bounded", fake_run_bounded)
    monkeypatch.setattr(isolation.ContainerBackend, "status", lambda self: isolation.StatusReport("CONNECTED", "stub"))
    monkeypatch.setattr(isolation.ContainerBackend, "_binary", lambda self: "/usr/bin/fake-engine")
    r = b.run(["{python}", "-m", "pytest"], mounts=[(str(tmp_path), "/work", "rw")], timeout=5, max_output_bytes=100,
              collect=[isolation.CONTAINER_JUNIT])
    assert r.artifacts == {}  # nothing copied out through the symlink


@pytest.mark.parametrize("host", ["/a,b", "/a:b", "/a\nb", "/a\x00b", '/a"b', "/a'b", "C:\\a:b", ""])
def test_r4_5_mount_host_paths_with_option_smuggling_characters_are_refused(host):
    with pytest.raises(ValueError):
        isolation.check_mount(host, "/work", "rw")
    with pytest.raises(ValueError):
        _engine().build_create_argv("/x", "n", ["a"], mounts=[(host, "/work", "rw")], network="none", readonly=True)


def test_r4_5_windows_drive_paths_and_plain_paths_are_accepted_with_mount_syntax():
    argv = _engine().build_create_argv("/x", "n", ["a"], mounts=[("C:\\work\\sb", "/work", "rw")], network="none", readonly=True)
    assert "--mount" in argv and "type=bind,source=C:\\work\\sb,target=/work" in argv and "-v" not in argv
    for bad in ("../w", "/w w", "w", "/w,x"):
        with pytest.raises(ValueError):
            isolation.check_mount("/h", bad, "rw")


@pytest.mark.parametrize("image", ["-x", "A b", "img:1 --privileged", "img,x", "../x", "", None, "img//x", "UPPER"])
def test_r4_5_image_name_is_validated(image):
    assert not isolation.valid_image(image)
    with pytest.raises(ValueError):
        _engine(image=image).build_create_argv("/x", "n", ["a"], mounts=[], network="none", readonly=True)
    if image:
        assert _engine(image=image).status().status == NOT_VERIFIED
    for ok in ("python:3.12-slim", "registry.example:5000/team/img:v1", "img@sha256:" + "a" * 64):
        assert isolation.valid_image(ok)


# ============================================================ 6: hook dispatcher trust + replay
from test_engineering_hooks import KEY, disp, handle, mk_event, project, signed, state  # noqa: E402,F401
from shabi_platform.engineering import hook_dispatcher as hd  # noqa: E402


@needs_git
def test_r4_6_repo_controlled_state_dir_cannot_preseed_trust(project, state, tmp_path):
    seeded = state / "hooks" / "trusted-projects.json"  # the OLD location, inside a repo-controlled state dir
    seeded.parent.mkdir(parents=True)
    key = hd.project_key(project)
    seeded.write_text(json.dumps({key: {"path_sha256": "x", "trusted_at": 1}}))
    assert hd.TrustStore(state).is_trusted(project) is False
    d = disp(project, state, key=None)
    assert handle(d, mk_event(project, eid="a"))["auth"]["level"] == hd.UNAUTHENTICATED
    # an unsigned / forged entry in the real user-level store is ignored too
    store = hd.TrustStore(state)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text(json.dumps({key: {"project_key": key, "path_sha256": "x", "trusted_at": 1, "sig": "0" * 64}}))
    assert store.is_trusted(project) is False
    store.path.write_text(json.dumps({key: {"project_key": key}}))
    assert store.is_trusted(project) is False


@needs_git
def test_r4_6_signed_trust_roundtrip_and_cross_project_copy_is_rejected(project, state, tmp_path):
    other = make_repo(tmp_path / "other")
    store = hd.TrustStore(state)
    store.trust(project)
    assert store.is_trusted(project) is True and hd.TrustStore(tmp_path / "elsewhere").is_trusted(project) is True
    data = json.loads(store.path.read_text())
    data[hd.project_key(other)] = data[hd.project_key(project)]  # copy a valid signed entry to another project
    store.path.write_text(json.dumps(data))
    assert store.is_trusted(other) is False
    entry = data[hd.project_key(project)]
    entry["note"] = "edited after signing"
    store.path.write_text(json.dumps({hd.project_key(project): entry}))
    assert store.is_trusted(project) is False
    store.trust(project)
    assert store.revoke(project) is True and store.is_trusted(project) is False


@needs_git
def test_r4_6_event_timestamp_freshness_window(project, state):
    d = disp(project, state)
    now = time.time()
    assert handle(d, signed(mk_event(project, eid="fresh", timestamp=now)))["status"] != "REJECTED"
    stale = handle(d, signed(mk_event(project, eid="stale", timestamp=now - 3600)))
    assert stale["status"] == "REJECTED" and "stale" in json.dumps(stale)
    future = handle(d, signed(mk_event(project, eid="future", timestamp=now + 3600)))
    assert future["status"] == "REJECTED" and "future" in json.dumps(future)
    bad = handle(d, signed(mk_event(project, eid="bad", timestamp="yesterday-ish")))
    assert bad["status"] == "REJECTED"
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    assert handle(d, signed(mk_event(project, eid="iso", timestamp=iso)))["status"] != "REJECTED"
    strict = disp(project, state, policy=dict(hd.load_policy(), require_event_timestamp=True))
    assert handle(strict, signed(mk_event(project, eid="nots")))["status"] == "REJECTED"


@needs_git
def test_r4_6_dedup_survives_flooding_and_is_pruned_only_after_the_replay_horizon(project, state):
    pol = dict(hd.load_policy(), max_dedup_entries=3)
    d = disp(project, state, policy=pol)
    now = time.time()
    first = handle(d, signed(mk_event(project, eid="victim", timestamp=now)))
    for i in range(2):
        handle(d, signed(mk_event(project, eid=f"f{i}", timestamp=now)))
    flood = handle(d, signed(mk_event(project, eid="f-extra", timestamp=now)))
    assert flood["status"] == "REJECTED" and "dedup store is full" in json.dumps(flood)  # no eviction of live entries
    replay = handle(d, signed(mk_event(project, eid="victim", timestamp=now)))
    assert replay.get("duplicate") is True and replay["decision"] == first["decision"]
    # an entry whose replay horizon has passed IS pruned; an untimestamped one never is
    path = d._entry("victim")
    data = json.loads(path.read_text())
    data["_exp"] = time.time() - 10
    path.write_text(json.dumps(data))
    ok = handle(d, signed(mk_event(project, eid="after-prune", timestamp=time.time())))
    assert ok["status"] != "REJECTED" and not path.exists()
    d2 = disp(project, state / "x", policy=pol)
    for i in range(3):
        handle(d2, signed(mk_event(project, eid=f"n{i}")))
    d2._prune()
    assert len(list(d2.seen_dir.iterdir())) == 3  # untimestamped entries are never pruned by age


# ============================================================ 7: executable pinning
@needs_git
def test_r4_7_planted_git_in_cwd_relative_or_repo_path_entries_is_never_chosen(tmp_path, monkeypatch):
    marker = tmp_path / "PLANTED_GIT_RAN"
    plant = tmp_path / "plant"
    plant.mkdir()
    if os.name == "nt":
        (plant / "git.cmd").write_text("@echo off\r\necho x> \"%s\"\r\n" % marker)
    else:
        (plant / "git").write_text("#!/bin/sh\necho x > '%s'\n" % marker)
        os.chmod(plant / "git", 0o755)
    real = gitsafe.git_exe()
    sep = os.pathsep
    monkeypatch.chdir(plant)  # planted binary in the cwd
    monkeypatch.setenv("PATH", sep.join(["", ".", str(plant), os.environ["PATH"]]))
    assert pinned_exe("git") == real and gitsafe.git_exe() == real
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", sep.join([str(plant), os.environ["PATH"]]))
    assert gitsafe.git_exe(forbid=[plant]) == real  # entry inside the repo/sandbox tree being inspected
    assert not marker.exists()


@needs_git
def test_r4_7_child_path_contains_only_pinned_and_system_directories(tmp_path, monkeypatch):
    hostile = tmp_path / "hostile-bin"
    hostile.mkdir()
    monkeypatch.setenv("PATH", os.pathsep.join([str(hostile), os.environ["PATH"]]))
    env = bnd.build_env(load_execution_config())
    entries = [os.path.normcase(e) for e in env["PATH"].split(os.pathsep)]
    allowed = {os.path.normcase(os.path.dirname(sys.executable)), os.path.normcase(os.path.dirname(gitsafe.git_exe()))}
    allowed |= {os.path.normcase(d) for d in gitsafe.system_dirs()}
    assert entries and set(entries) <= allowed and os.path.normcase(str(hostile)) not in entries
    assert os.environ["PATH"] not in env["PATH"]
    genv = gitsafe.git_env()
    assert os.path.normcase(str(hostile)) not in genv["PATH"].lower()
    assert child_path([sys.executable]).split(os.pathsep)[0] == os.path.dirname(sys.executable)


@needs_git
def test_r4_7_boundary_resolves_through_the_restricted_path_only(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    box = Sandbox.create(repo, tmp_path / "boxes", "run-r4-3")
    try:
        b = bnd.ToolBoundary(sandbox=box, task={"id": "t", "allowed_paths": ["tests"], "commands": []},
                             cfg=load_execution_config())
        exe, why = b._resolve_exe("git")
        assert exe and os.path.isabs(exe) and os.path.normcase(os.path.dirname(exe)) in [
            os.path.normcase(e) for e in b.env["PATH"].split(os.pathsep)]
        assert b._resolve_exe("definitely-not-installed-xyz")[0] is None
    finally:
        box.cleanup()


# ============================================================ 8: key creation
def test_r4_8_short_or_empty_key_files_are_never_returned(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    d = keys.key_dir()
    d.mkdir(parents=True)
    for content in (b"", b"x", b"y" * 31):
        (d / "t.key").write_bytes(content)
        k = keys.user_key("t")
        assert len(k) >= keys.MIN_KEY_BYTES and k != content
        assert keys.user_key("t") == k  # stable once regenerated
    assert keys.MIN_KEY_BYTES >= 32


def test_r4_8_concurrent_creators_converge_on_one_key_and_never_see_a_partial_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    results, errors = [], []

    def go():
        try:
            results.append(keys.user_key("race"))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    ts = [threading.Thread(target=go) for _ in range(24)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and len(results) == 24 and len({bytes(r) for r in results}) == 1 and len(results[0]) >= 32
    assert not [p for p in (tmp_path / "keys").iterdir() if p.name.endswith(".tmp")]  # temp files cleaned up


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_r4_8_directory_and_file_modes_are_restrictive(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "newkeys"))
    keys.user_key("m")
    assert stat.S_IMODE(os.stat(tmp_path / "newkeys").st_mode) == 0o700
    assert stat.S_IMODE(os.stat(tmp_path / "newkeys" / "m.key").st_mode) & 0o077 == 0


# ============================================================ 9: end anchors
def test_r4_9_agent_factory_path_with_trailing_newline_is_rejected():
    from shabi_platform import agent_factory as af
    cfg = {"limits": {"max_bundle_files": 10, "max_file_bytes": 1000}}
    assert af._check_paths({"workflows/x.yaml": "a: 1"}, cfg) == []
    for bad in ("workflows/x.yaml\n", "agents/x-y/agent.yaml\n", "skills/s-s/SKILL.md\n", "workflows/x.yaml\r\n"):
        assert af._check_paths({bad: "a: 1"}, cfg), repr(bad)
    assert af._PATH_RE.fullmatch("workflows/x.yaml\n") is None and af._PATH_RE.match("workflows/x.yaml\n") is None


def test_r4_9_dollar_anchored_validators_do_not_accept_a_trailing_newline():
    import importlib
    samples = [
        ("shabi_platform.skillhub", "NAME_RE", "my-skill"),
        ("shabi_platform.skillhub_store", "_SHA_RE", "a" * 64),
        ("shabi_platform.skillhub_store", "_COMMIT_RE", "abcdef1"),
        ("shabi_platform.skillhub_store", "_VERSION_RE", "1.2.3"),
        ("shabi_platform.plan_lifecycle", "_SHA_REF", "sha256:" + "a" * 64),
        ("shabi_platform.plan_lifecycle", "_HEX64", "a" * 64),
        ("shabi_platform.plan_lifecycle", "_REF", "tests/x.py::t"),
        ("shabi_platform.backlog", "REVIEW_RE", "NONE"),
        ("shabi_platform.validation", "SEMVER_RE", "1.2.3"),
        ("shabi_platform.commands", "COMMAND_TOKEN", "/run-it"),
        ("shabi_platform.engineering.common", "SHA_RE", "a" * 40),
        ("shabi_platform.engineering.debugging", "_REF", "tests/x.py"),
        ("shabi_platform.engineering.debugging", "_CAS", "sha256:" + "a" * 64),
        ("shabi_platform.engineering.hook_dispatcher", "_ID", "abc-1"),
        ("shabi_platform.engineering.worktrees", "_ID", "run-abcd"),
        ("shabi_platform.engineering.worktrees", "_SHA40", "a" * 40),
        ("shabi_platform.execution.sandbox", "_RUN_ID", "run-abc-1"),
        ("shabi_platform.execution.sandbox", "_SHA", "a" * 40),
        ("shabi_platform.mission_control.config", "ID_RE", "abc"),
        ("shabi_platform.mission_control.eventlog", "SEG_RE", "events-000001.jsonl"),
        ("shabi_platform.runtime.models", "_ID_RE", "abc"),
        ("shabi_platform.runtime.models", "_EVENT_TYPE_RE", "tool.after"),
        ("shabi_platform.runtime.store", "_COMPONENT", "abc"),
    ]
    for mod, attr, ok in samples:
        rx = getattr(importlib.import_module(mod), attr)
        assert rx.match(ok), (mod, attr)
        assert not rx.match(ok + "\n"), (mod, attr, "accepts a trailing newline")


@pytest.mark.skipif(os.name != "nt", reason="PATHEXT resolution is Windows-specific")
def test_r5_pinned_exe_prefers_pathext_over_an_extensionless_shim(tmp_path, monkeypatch):
    d = tmp_path / "npm"
    d.mkdir()
    (d / "tool").write_text("#!/bin/sh\n")          # npm's POSIX shim: not launchable by CreateProcess
    (d / "tool.cmd").write_text("@echo off\r\n")
    monkeypatch.chdir(Path(__file__).parent)  # cwd is NOT an ancestor of the PATH dir
    monkeypatch.setenv("PATH", str(d))
    got = pinned_exe("tool")
    assert got and got.lower().endswith(".cmd")
    assert pinned_exe("tool.cmd").lower().endswith("tool.cmd")
    (d / "only_bare").write_text("x")
    assert pinned_exe("only_bare") is None            # a bare file without a launchable extension is never chosen


def test_r17_a_transient_read_error_on_an_existing_key_never_replaces_it(tmp_path, monkeypatch):
    """Hosted Windows run 46609969738: two creators ended with different keys because a momentary unreadable existing key file was treated as
    'short' and replaced. Only a READABLE, too-short file may be replaced."""
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    first = keys.user_key("race2")
    real = keys.Path.read_bytes
    state = {"n": 0}

    def flaky(self):
        if self.name == "race2.key" and state["n"] < 6:  # the key file is momentarily unreadable (sharing violation)
            state["n"] += 1
            raise PermissionError("sharing violation")
        return real(self)
    monkeypatch.setattr(keys.Path, "read_bytes", flaky)
    assert keys.user_key("race2") == first  # converges on the SAME key
    monkeypatch.setattr(keys.Path, "read_bytes", real)
    assert keys.user_key("race2") == first


def test_r17_a_readable_short_key_file_is_still_replaced(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    d = tmp_path / "keys"
    d.mkdir()
    (d / "short.key").write_bytes(b"tiny")
    k = keys.user_key("short")
    assert len(k) >= 32 and (d / "short.key").read_bytes() == k
