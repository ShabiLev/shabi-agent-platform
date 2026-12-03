"""Round 11: the destructive-git / push gates (ADVISORY speed bumps, not a security boundary) fail CLOSED on inputs they cannot evaluate
(deep shell nesting, huge commands, control characters) and cover the remaining destructive forms."""
import time

import pytest

from shabi_platform.engineering import gitcmd


def nest(inner: str, levels: int) -> str:
    cmd = inner
    for _ in range(levels):
        cmd = "sh -c " + "'" + cmd.replace("'", "'\"'\"'") + "'"
    return cmd


@pytest.mark.parametrize("levels", [5, 6, 8])
def test_deep_shell_nesting_fails_closed(levels):
    assert gitcmd.destructive_reason(nest("git reset --hard", levels)), levels


def test_shallow_nesting_is_still_classified_and_harmless_stays_allowed():
    assert "reset --hard" in gitcmd.destructive_reason(nest("git reset --hard", 3))
    assert gitcmd.destructive_reason(nest("git status", 3)) is None
    assert gitcmd.destructive_reason(nest("echo hello", 7)) is None  # no git / deletion tool: nothing to gate


def test_huge_command_is_rejected_quickly_not_evaluated():
    for cmd in ("git " + "a" * 1_000_000, "git reset --hard " + "x" * 1_000_000):
        t0 = time.time()
        assert gitcmd.destructive_reason(cmd)
        assert gitcmd.is_push_class(cmd) is True
        assert gitcmd.assess_push(cmd)["allowed"] is False
        assert gitcmd.git_subcommands(cmd) == {"push"}
        assert time.time() - t0 < 2
    assert gitcmd.destructive_reason("echo " + "a" * 1_000_000) is None  # unrelated large payloads are not blocked
    assert gitcmd.is_push_class("echo " + "a" * 1_000_000) is False


def test_evaluation_is_roughly_linear_below_the_cap():
    t0 = time.time()
    assert gitcmd.destructive_reason("git status " + "a" * (gitcmd.MAX_COMMAND_CHARS - 100)) is None
    assert time.time() - t0 < 2


@pytest.mark.parametrize("cmd", ["git status\x00", "git reset --hard\x00", "git\x0cstatus", "git push\x00", "git log\x01", "rm -rf x\x7f"])
def test_trailing_nul_and_control_characters_are_unparseable_and_blocked(cmd):
    assert gitcmd.destructive_reason(cmd) == gitcmd._UNEVALUABLE
    assert gitcmd.is_push_class(cmd) is (not cmd.startswith("rm"))
    assert gitcmd.assess_push(cmd)["allowed"] is False or not gitcmd.is_push_class(cmd)


def test_tabs_and_newlines_are_still_ordinary_whitespace():
    assert gitcmd.destructive_reason("git status\n") is None
    assert gitcmd.destructive_reason("git\tstatus") is None


NEW_DESTRUCTIVE = [
    "git read-tree --reset -u HEAD", "git read-tree -u --reset HEAD", "git read-tree --res -u HEAD",
    "git checkout -B main origin/main", "git checkout -bB x", "git switch -C main", "git switch --force-create main",
    "git branch -M main", "git branch -M old new", "git branch -C a b",
    "git update-ref refs/heads/main HEAD", "git update-ref -d refs/heads/x", "git update-ref --stdin", "git -C . update-ref HEAD abc1234",
    "git filter-branch --tree-filter x HEAD", "git filter-repo --path a", "git filter-repo --invert-paths",
    "git tag -d v1", "git tag --delete v1", "git tag -f v1 HEAD", "git tag --force v1",
    "git commit --amend", "git commit --amend --no-edit", "git commit -a --amen", "bash -c 'git commit --amend'",
    "git fetch origin +refs/heads/*:refs/heads/*", "git fetch origin +main:main", "git fetch --force origin", "git fetch -f origin",
    "git pull --force", "git pull -f origin main", "git pull origin +a:b",
    "rm -rf /", "rm -rf /*", "rm -rf ~", "rm -rf ~/", "rm -fr $HOME", "rm -rf --no-preserve-root /", "sudo rm -rf /", "bash -c 'rm -rf /'",
    "rm -rf C:/", "Remove-Item -Recurse -Force .", "Remove-Item -Recurse -Force C:\\Users\\x", "remove-item -r -fo build", "ri -Recurse -Force x",
    "powershell -Command \"Remove-Item -Recurse -Force .\"", "pwsh -c 'Remove-Item -Force -Recurse x'",
    "rd /s /q build", "RD /S /Q C:\\x", "rmdir /s /q x", "cmd /c \"rd /s /q x\"", "del /s /q *.txt",
]
STILL_SAFE = [
    "git status", "git tag", "git tag v1", "git tag -a v1 -m msg", "git tag -l", "git commit -m 'amend the docs'", "git commit -am wip",
    "git fetch origin", "git fetch --prune", "git pull", "git pull --rebase", "git branch -m new", "git branch -d merged",
    "git checkout -b topic", "git switch -c topic", "git read-tree HEAD", "git read-tree -m HEAD", "git update-index --refresh",
    "rm file.txt", "rm -rf build", "rm -r ./build", "Remove-Item old.txt", "Remove-Item -Recurse build", "Remove-Item -Force x.txt",
    "rd build", "rd /s build", "rmdir empty", "del x.txt", "echo rm -rf /",
]


@pytest.mark.parametrize("cmd", NEW_DESTRUCTIVE)
def test_new_destructive_forms_are_reported(cmd):
    assert gitcmd.destructive_reason(cmd), cmd


@pytest.mark.parametrize("cmd", STILL_SAFE)
def test_ordinary_forms_are_still_allowed(cmd):
    assert gitcmd.destructive_reason(cmd) is None, cmd


def test_expansion_built_command_word_with_new_destructive_subcommands():
    for sub in ("read-tree", "filter-branch", "filter-repo", "update-ref"):
        assert gitcmd.destructive_reason(f"$g {sub} x"), sub


def test_still_documented_as_advisory():
    assert "ADVISORY" in (gitcmd.destructive_reason.__doc__ or "")
