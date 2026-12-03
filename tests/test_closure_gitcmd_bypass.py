"""v0.4.0 closure (P1-A1-03/04): destructive-git detection bypasses found by round-10 review. ADVISORY gate."""
import pytest

from shabi_platform.engineering import gitcmd

BYPASSES = [
    "git restore --staged --worktree .", "git restore -SW .", "git reset --har", "git reset --hard", "git checkout HEAD file.txt",
    "git checkout main -- f", "git checkout abc1234 f.txt", "git switch -f other", "git switch --discard-changes other",
    "git switch --discard other", "git rm -rf .", "git rm -r .", "rm -rf .", "rm -fr ./", "git branch -f main HEAD~3",
    "git worktree remove --force w", "git worktree remove -f w", "git checkout-index -f -a", "git checkout-index --force --all",
    "git update-ref -d refs/heads/x", "git update-ref --delete refs/heads/x", "g=git; $g reset --hard", "$G clean -fd",
    "`which git` reset --hard", "bash -c \"$CMD reset --hard\"", "git clean --forc", "git checkout --discard-chan x",
]
SAFE = ["git status", "git restore --staged f.txt", "git checkout main", "git checkout -b topic", "git switch main", "git branch topic",
        "git branch -d merged", "git clean -n", "git rm --cached f", "git worktree add ../w",
        "git reset --soft HEAD~1", "echo reset --hard", "rm file.txt", "git log --oneline", "git worktree list"]


@pytest.mark.parametrize("cmd", BYPASSES)
def test_bypass_is_reported(cmd):
    assert gitcmd.destructive_reason(cmd), cmd


@pytest.mark.parametrize("cmd", SAFE)
def test_safe_forms_still_allowed(cmd):
    assert gitcmd.destructive_reason(cmd) is None, cmd


def test_unresolvable_command_word_fails_closed_without_destructive_word_is_not_blocked():
    assert gitcmd.destructive_reason("$EDITOR notes.txt") is None
    assert "unresolvable" in gitcmd.destructive_reason("$g reset --hard")


def test_abbreviation_resolution_is_guarded():
    # removing the abbreviation expansion must make this fail
    assert gitcmd._expand_long("--har", gitcmd._LONG_OPTS["reset"]) == "--hard"
    assert gitcmd._expand_long("--so", gitcmd._LONG_OPTS["reset"]) == "--soft"
    assert gitcmd.destructive_reason("git reset --so HEAD~1") is None


def test_gate_is_documented_as_advisory():
    assert "ADVISORY" in (gitcmd.destructive_reason.__doc__ or "")
