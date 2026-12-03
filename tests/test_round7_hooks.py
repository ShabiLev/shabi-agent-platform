"""Round 7: push-gate argv parsing (P1-D5-07) and byte-identical settings restore (P1-D5-05)."""
import json
import os
from pathlib import Path

import pytest

from shabi_platform.engineering import gitcmd
from shabi_platform.engineering import hook_dispatcher as hd
from shabi_platform.engineering import hook_install as hi
from execution_fixtures import git, make_repo, needs_git, write

KEY = b"k" * 32

FORCE_PUSHES = [
    "git push --force", "git push -f", "git -C . push --force", "git -C /some/dir push -f origin main",
    "git --git-dir=x push -f", "git --git-dir x push -f", "git --work-tree=. push --force", "git push origin +main",
    "git push origin +HEAD:main", "git push --force-with-lease", "git push --force-with-lease=main:abc123",
    "git push --force-if-includes", "git -c x=y push -f", "git -c push.default=current push --force",
    "git -cx=y push -f", "git 'push' -f", 'git "push" --force', "git pu\\sh -f", "git push -fu origin main",
    "git push -uf origin main", "git push origin main --force", "git push --mirror", "git push --delete origin topic",
    "git push -d origin topic", "git push origin :topic", "env GIT_TERMINAL_PROMPT=0 git push -f",
    "GIT_SSH_COMMAND=ssh git push --force", "sudo -u deploy git push -f", "command git push -f", "/usr/bin/git push -f",
    "git.exe push --force", "cd repo && git add . && git push origin HEAD:main --force", "git commit -m x && git push -f",
    "git status; git push -f", "true || git push -f", "bash -c 'git push -f'", 'sh -c "git -C . push --force"',
    "eval 'git push --force'", "git -c alias.p=push p -f", "git -c alias.go='push --force' go",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p -f", "git --paginate push --force",
    "git --no-pager -C . push -f", "git $(echo push) -f", "git `echo push` --force", "git push --force 'unbalanced",
    "git -c remote.origin.push=+refs/heads/*:refs/heads/* push",
]
SAFE_PUSHES = ["git push", "git push origin feature", "git -C . push origin feature", "git push -u origin feature",
               "git push --set-upstream origin feature"]
NOT_PUSH_CLASS = ["git log --oneline", "git status", "echo hello", "git commit -m x"]


def _feat(_path=None):
    return "feature"


@pytest.mark.parametrize("cmd", FORCE_PUSHES)
def test_every_force_push_form_is_denied_by_the_allowlist(cmd):
    """Round 8: the gate is an allowlist (fail closed), not a force-flag detector; see tests/test_round8_hooks.py."""
    v = gitcmd.assess_push(cmd, branch_resolver=_feat)
    assert v["push_class"] and not v["allowed"], cmd


@pytest.mark.parametrize("cmd", SAFE_PUSHES)
def test_plain_pushes_to_a_non_protected_branch_are_allowed(cmd):
    assert gitcmd.assess_push(cmd, branch_resolver=_feat)["allowed"] is True, cmd


@pytest.mark.parametrize("cmd", NOT_PUSH_CLASS)
def test_non_push_commands_are_not_push_class(cmd):
    assert gitcmd.assess_push(cmd, branch_resolver=_feat)["push_class"] is False, cmd


@pytest.mark.parametrize("cmd,sub", [("git -C . push", "push"), ("git --git-dir=x commit -m a", "commit"),
                                     ("git -c a=b -C d push origin main", "push"), ("env X=1 git push", "push"),
                                     ("bash -c 'git push'", "push"), ("git add . && git commit -m x", "commit")])
def test_subcommand_is_found_after_global_options(cmd, sub):
    assert sub in gitcmd.git_subcommands(cmd)


def test_repo_config_alias_is_resolved_through_the_injected_resolver():
    resolver = lambda name: {"yolo": "push --force", "sh": "!git push -f"}.get(name)  # noqa: E731
    assert gitcmd.assess_push("git yolo", branch_resolver=_feat, alias_resolver=resolver)["allowed"] is False
    assert gitcmd.assess_push("git sh", branch_resolver=_feat, alias_resolver=resolver)["allowed"] is False
    # round 9: an unknown subcommand/alias is no longer assumed harmless
    assert gitcmd.assess_push("git st", branch_resolver=_feat, alias_resolver=resolver)["allowed"] is False
    assert gitcmd.assess_push("git status", branch_resolver=_feat, alias_resolver=resolver)["push_class"] is False


# ------------------------------------------------------------------ dispatcher integration

def signed(ev):
    ev = dict(ev)
    ev["signature"] = hd.sign_event(ev, KEY)
    return ev


@pytest.fixture
def project(tmp_path):
    repo = make_repo(tmp_path / "proj")
    git(repo, "checkout", "-q", "-B", "main")  # force pushes are denied on protected branches
    return repo


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("SHABI_HOOK_KEY", raising=False)
    monkeypatch.delenv("SHABI_HOOK_ACTIVE", raising=False)


def pre_tool(project, cmd, eid):
    return signed({"schema_version": 1, "event_id": eid, "harness": "claude", "event": "pre_tool", "project_dir": str(project),
                   "session_id": "s", "payload": {"tool_name": "Bash", "tool_input": {"command": cmd}}, "context": {}})


@needs_git
@pytest.mark.parametrize("i,cmd", list(enumerate(FORCE_PUSHES[:24])))
def test_dispatcher_denies_the_reviewers_bypass_forms(project, tmp_path, i, cmd):
    d = hd.HookDispatcher(project, tmp_path / "state", key=KEY)
    res = d.handle(json.dumps(pre_tool(project, cmd, f"p{i}")))
    assert res["lifecycle_event"] == "before_push" and res["decision"]["action"] == "DENY", (cmd, res["decision"])


@needs_git
def test_dispatcher_gates_a_commit_and_push_chain_as_a_push(project, tmp_path):
    d = hd.HookDispatcher(project, tmp_path / "state", key=KEY)
    res = d.handle(json.dumps(pre_tool(project, "git commit -am x && git -C . push --force", "c1")))
    assert res["lifecycle_event"] == "before_push" and res["decision"]["action"] == "DENY"
    ok = d.handle(json.dumps(pre_tool(project, "git -C . push origin feature", "c2")))
    assert ok["lifecycle_event"] == "before_push" and ok["decision"]["action"] == "ALLOW"


@needs_git
def test_dispatcher_resolves_a_repo_config_alias(project, tmp_path):
    git(project, "config", "alias.yolo", "push --force")
    d = hd.HookDispatcher(project, tmp_path / "state", key=KEY)
    res = d.handle(json.dumps(pre_tool(project, "git yolo origin main", "a1")))
    assert res["lifecycle_event"] == "before_push" and res["decision"]["action"] == "DENY"


@needs_git
def test_event_cannot_supply_force_or_branch_or_evidence_claims(project, tmp_path):
    d = hd.HookDispatcher(project, tmp_path / "state", key=KEY)
    ev = pre_tool(project, "git push -f", "x1")
    ev.pop("signature")
    ev["context"] = {"force": False, "branch": "feature"}
    res = d.handle(json.dumps(signed(ev)))
    assert res["decision"]["action"] == "DENY"


# ------------------------------------------------------------------ installer: byte-identical restore

USER = {"permissions": {"allow": ["Bash(ls:*)"]}, "env": {"FOO": "bär"},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo user"}]}]}}


def render(data, *, indent=2, newline="\n", bom=False, trailing=True, compact=False, sort_keys=False):
    text = json.dumps(data, indent=None if compact else indent, separators=(",", ":") if compact else None,
                      ensure_ascii=False, sort_keys=sort_keys)
    text = text.replace("\n", newline)
    if trailing:
        text += newline
    return (("﻿" if bom else "") + text).encode("utf-8")


FORMATS = {
    "indent2-lf": render(USER),
    "indent4": render(USER, indent=4),
    "tab": render(USER, indent="\t"),
    "compact": render(USER, compact=True),
    "compact-no-newline": render(USER, compact=True, trailing=False),
    "crlf": render(USER, newline="\r\n"),
    "crlf-no-trailing": render(USER, newline="\r\n", trailing=False),
    "bom": render(USER, bom=True),
    "bom-crlf-indent4": render(USER, bom=True, newline="\r\n", indent=4),
    "no-trailing-newline": render(USER, trailing=False),
    "sorted-keys": render(USER, sort_keys=True),
    "reordered-keys": render({"hooks": USER["hooks"], "env": USER["env"], "permissions": USER["permissions"]}),
}


def put(project, raw):
    p = Path(project) / ".claude" / "settings.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    return p


@needs_git
@pytest.mark.parametrize("name", list(FORMATS))
def test_uninstall_restores_the_original_bytes_exactly(project, tmp_path, name):
    raw = FORMATS[name]
    p = put(project, raw)
    res = hi.apply_install(project, ["pre_tool", "stop"], apply=True, state_dir=str(tmp_path / "state"))
    assert res["applied"] and p.read_bytes() != raw
    after = json.loads(p.read_bytes().decode("utf-8-sig"))
    assert after["permissions"] == USER["permissions"] and after["env"] == USER["env"]
    # the rewrite itself keeps the user's formatting conventions
    written = p.read_bytes()
    assert written.startswith(b"\xef\xbb\xbf") == raw.startswith(b"\xef\xbb\xbf")
    assert (b"\r\n" in written) == (b"\r\n" in raw)
    assert written.endswith((b"\n", b"\r\n")) == raw.endswith((b"\n", b"\r\n"))
    out = hi.apply_uninstall(project, apply=True)
    assert out["applied"] and p.read_bytes() == raw, name


@needs_git
def test_install_twice_then_uninstall_still_restores_the_very_first_bytes(project, tmp_path):
    raw = FORMATS["bom-crlf-indent4"]
    p = put(project, raw)
    st = str(tmp_path / "state")
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=st)
    hi.apply_install(project, ["pre_tool", "stop"], apply=True, state_dir=st)
    hi.apply_uninstall(project, apply=True)
    assert p.read_bytes() == raw


@needs_git
def test_user_edit_after_install_is_a_conflict_and_uninstall_refuses(project, tmp_path):
    raw = FORMATS["indent4"]
    p = put(project, raw)
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    data = json.loads(p.read_text(encoding="utf-8"))
    data["env"]["EXTRA"] = "1"
    p.write_text(json.dumps(data, indent=4), encoding="utf-8")
    plan = hi.plan_uninstall(project)
    assert plan["conflicts"] and any("edited after install" in c["reason"] for c in plan["conflicts"]) and not plan["byte_restore"]
    with pytest.raises(hi.HookInstallError, match="conflict"):
        hi.apply_uninstall(project, apply=True)
    assert json.loads(p.read_text(encoding="utf-8"))["env"]["EXTRA"] == "1"
    # explicit force falls back to the structural merge and keeps the user's edit
    hi.apply_uninstall(project, apply=True, force_owned=True)
    final = json.loads(p.read_text(encoding="utf-8"))
    assert final["env"]["EXTRA"] == "1" and final["hooks"] == USER["hooks"]


@needs_git
def test_uninstall_deletes_a_file_the_installer_created_and_tampered_manifest_original_is_refused(project, tmp_path):
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    p = Path(project) / ".claude" / "settings.json"
    hi.apply_uninstall(project, apply=True)
    assert not p.exists()
    put(project, FORMATS["indent2-lf"])
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    mpath = Path(project) / ".claude" / hi.MANIFEST_NAME
    m = json.loads(mpath.read_text(encoding="utf-8"))
    m["original_b64"] = "dGFtcGVyZWQ="  # not the recorded original
    from shabi_platform.execution import keys
    mpath.write_text(json.dumps(keys.sign_record("hooks", m)), encoding="utf-8")  # round 8: a re-signed edit still fails the hash check
    with pytest.raises(hi.HookInstallError, match="hash"):
        hi.plan_uninstall(project)


@needs_git
def test_rollback_also_restores_exact_bytes(project, tmp_path):
    raw = FORMATS["crlf"]
    p = put(project, raw)
    hi.apply_install(project, ["pre_tool"], apply=True, state_dir=str(tmp_path / "state"))
    hi.rollback(project)
    assert p.read_bytes() == raw
