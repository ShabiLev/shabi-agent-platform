"""Round 9: the push gate is an ADVISORY speed bump (not a boundary). Hardening: unrecognised git subcommand, shell
metacharacters, gh write verbs, cwd outside the project root."""
import pytest

from shabi_platform.engineering import gitcmd
from shabi_platform.engineering import hook_dispatcher as hd


def v(cmd, branch="feat"):
    return gitcmd.assess_push(cmd, protected=("main", "master"), branch_resolver=lambda _p=None: branch)


REVIEWER_BYPASSES_NOW_DENIED = [
    "git pu{s..s}h -f origin main", "git pus[h]", "cmd /c git pu^sh", "git pu%X%sh", "git pu~sh", "git p!ush",
    "git -c alias.p=push p", "git ps", "git lfs push origin main",
]


@pytest.mark.parametrize("cmd", REVIEWER_BYPASSES_NOW_DENIED)
def test_reviewer_bypass_forms_are_push_class_and_denied(cmd):
    r = v(cmd)
    assert r["push_class"] is True and r["allowed"] is False, cmd


def test_reason_names_the_unrecognised_subcommand():
    assert "unrecognised git subcommand" in v("git pu{s..s}h -f origin main")["reason"]


GH_DENIED = ["gh pr merge 5", "gh pr merge --squash", "gh api -X PUT repos/o/r/pulls/1/merge", "gh api --method POST repos/o/r/merges",
             "gh api -XDELETE repos/o/r/git/refs/heads/x", "gh api --method=PATCH repos/o/r", "gh api repos/o/r/issues -f title=x",
             "gh release create v1", "gh repo delete o/r --yes", "gh repo edit o/r", "gh repo archive o/r", "bash -c 'gh pr merge 1'"]


@pytest.mark.parametrize("cmd", GH_DENIED)
def test_gh_write_verbs_are_push_class(cmd):
    r = v(cmd)
    assert r["push_class"] is True and r["allowed"] is False, cmd


@pytest.mark.parametrize("cmd", ["gh pr view 5", "gh pr list", "gh api repos/o/r/branches/main/protection", "gh api -X GET repos/o/r",
                                 "gh repo view o/r", "gh run list"])
def test_gh_read_only_forms_are_not_push_class(cmd):
    assert v(cmd)["push_class"] is False, cmd


@pytest.mark.parametrize("cmd", ["git status", "git diff HEAD~1", "git log --format=%H -n 3", "git commit -m 'fix #12 (done)!'",
                                 "git show stash@{0}", "git checkout -b feat/x", "git fetch origin", "git remote -v",
                                 "git config --get user.name", "git add -A && git commit -m wip", "git rev-parse HEAD^",
                                 "git -C C:\\repo status"])
def test_known_safe_subcommands_are_not_push_class(cmd):
    assert v(cmd)["push_class"] is False, cmd


@pytest.mark.parametrize("cmd", ["git remote add o u", "git remote set-url --push o u", "git config alias.x '!sh'",
                                 "git config push.default current", "git frobnicate", "git status; git yolo", "git status {a,b}"])
def test_unsafe_remote_config_and_unknown_are_denied(cmd):
    assert v(cmd)["push_class"] is True and v(cmd)["allowed"] is False, cmd


def test_plain_push_still_allowed_on_feature_branch():
    assert v("git push origin feat")["allowed"] is True


# documented limits: forms the gate CANNOT catch (it is not a security boundary)
@pytest.mark.parametrize("cmd", ["make push", "npm run push", "./push.sh",
                                 "python -c \"import subprocess as s; s.run(['gi'+'t','pu'+'sh'])\""])
def test_documented_limit_wrapper_scripts_are_not_detected(cmd):
    assert v(cmd)["push_class"] is False  # advisory only; server-side branch protection is the control


def test_cwd_outside_project_root_resolves_to_none(tmp_path):
    proj, other = tmp_path / "proj", tmp_path / "other"
    proj.mkdir()
    other.mkdir()
    assert hd.make_branch_resolver(str(proj), str(other))(None) is None
    assert hd.make_branch_resolver(str(proj), None)("../other") is None


def test_payload_cwd_is_read_from_payload_or_tool_input():
    assert hd._payload_cwd({"cwd": "/a"}) == "/a"
    assert hd._payload_cwd({"tool_input": {"cwd": "/b"}}) == "/b"
    assert hd._payload_cwd({}) is None


def test_push_with_cwd_outside_project_is_denied_via_compute_local_evidence(tmp_path):
    proj, other = tmp_path / "proj", tmp_path / "other"
    proj.mkdir()
    other.mkdir()
    payload = {"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": str(other)}
    ctx = hd.compute_local_evidence("before_push", payload, str(proj), {"protected_branches": ["main"]})
    assert ctx["force"] is True and ctx["push_unverifiable"] is True
