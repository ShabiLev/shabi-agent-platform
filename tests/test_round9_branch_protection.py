"""Round 9: read-only branch-protection verification (fake provider; never real gh/network) and its release-gate criterion."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from shabi_platform import branch_protection as bp
from shabi_platform import release_gate as rg

pytestmark = pytest.mark.real_branch_protection

FULL = {
    "required_pull_request_reviews": {"required_approving_review_count": 2, "dismiss_stale_reviews": True, "require_code_owner_reviews": False},
    "required_status_checks": {"strict": True, "contexts": ["ci / test"], "checks": [{"context": "ci / lint", "app_id": 1}]},
    "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
    "required_conversation_resolution": {"enabled": True},
}


class Fake(bp.Provider):
    def __init__(self, result):
        self.result, self.calls = result, []

    def fetch(self, owner, repo, branch):
        self.calls.append((owner, repo, branch))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def ok(**over):
    d = json.loads(json.dumps(FULL))
    d.update(over)
    return Fake({"status": "OK", "data": d})


def test_fully_protected():
    f = ok()
    rep = bp.assess("o/r", "main", provider=f)
    assert rep["verdict"] == bp.PROTECTED and rep["gaps"] == [] and f.calls == [("o", "r", "main")]
    facts = rep["facts"]
    assert facts["required_reviews"] == 2 and facts["dismiss_stale_reviews"] is True
    assert facts["required_status_checks"] == ["ci / lint", "ci / test"]
    assert facts["enforce_admins"] is True and facts["allow_force_pushes"] is False and facts["allow_deletions"] is False
    assert facts["required_conversation_resolution"] is True
    assert rep["operator_action"] == "none" and rep["read_only"] is True


@pytest.mark.parametrize("over,gap", [
    ({"required_pull_request_reviews": {"required_approving_review_count": 0, "dismiss_stale_reviews": True}}, "approving"),
    ({"required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": False}}, "stale"),
    ({"required_pull_request_reviews": None}, "approving"),
    ({"required_status_checks": {"contexts": [], "checks": []}}, "status checks"),
    ({"required_status_checks": None}, "status checks"),
    ({"enforce_admins": {"enabled": False}}, "administrators"),
    ({"allow_force_pushes": {"enabled": True}}, "force pushes"),
    ({"allow_deletions": {"enabled": True}}, "deletion"),
    ({"required_conversation_resolution": {"enabled": False}}, "conversation"),
])
def test_each_missing_criterion_is_partial(over, gap):
    rep = bp.assess("o/r", "main", provider=ok(**over))
    assert rep["verdict"] == bp.PARTIAL and any(gap in g for g in rep["gaps"]), rep["gaps"]
    assert "Complete the protection" in rep["operator_action"]


def test_a_field_the_api_did_not_report_is_not_satisfied():
    d = json.loads(json.dumps(FULL))
    for k in ("enforce_admins", "allow_force_pushes", "allow_deletions", "required_conversation_resolution"):
        d.pop(k)
    rep = bp.assess("o/r", "main", provider=Fake({"status": "OK", "data": d}))
    assert rep["verdict"] == bp.PARTIAL and len(rep["gaps"]) == 4


def test_unprotected_and_not_verified_have_exact_meanings():
    rep = bp.assess("o/r", "main", provider=Fake({"status": bp.UNPROTECTED, "reason": "Branch not protected"}))
    assert rep["verdict"] == bp.UNPROTECTED and "Enable branch protection" in rep["operator_action"]
    rep = bp.assess("o/r", "main", provider=Fake({"status": bp.NOT_VERIFIED, "reason": "gh unavailable"}))
    assert rep["verdict"] == bp.NOT_VERIFIED and "could NOT be verified" in rep["operator_action"]
    assert bp.assess("o/r", "main", provider=Fake(RuntimeError("x")))["verdict"] == bp.NOT_VERIFIED
    assert bp.assess("o/r", "main", provider=Fake("garbage"))["verdict"] == bp.NOT_VERIFIED
    assert bp.assess("o/r", "main", provider=Fake({"status": "OK", "data": "nope"}))["verdict"] == bp.NOT_VERIFIED
    assert bp.assess("o/r", "main")["verdict"] == bp.NOT_VERIFIED  # no provider


@pytest.mark.parametrize("repo,branch", [("nonsense", "main"), ("o/r", "bad branch"), ("o/r", "../x"), ("o/..", "main"), ("", "main"), ("o/r;rm", "main")])
def test_invalid_names_are_never_passed_to_the_provider(repo, branch):
    f = ok()
    rep = bp.assess(repo, branch, provider=f)
    assert rep["verdict"] == bp.NOT_VERIFIED and f.calls == []


def _run(rc, out="", err=""):
    seen = []

    def runner(argv, **kw):
        seen.append((argv, kw))
        return SimpleNamespace(returncode=rc, stdout=out, stderr=err)
    return runner, seen


def test_gh_provider_uses_fixed_read_only_argv():
    runner, seen = _run(0, json.dumps(FULL))
    res = bp.GhCLIProvider(runner=runner).fetch("o", "r", "main")
    assert res["status"] == "OK"
    assert seen[0][0] == ["gh", "api", "repos/o/r/branches/main/protection"]
    assert "-X" not in seen[0][0] and "--method" not in seen[0][0] and "shell" not in seen[0][1]


@pytest.mark.parametrize("rc,out,err,status,needle", [
    (1, "", "gh: Branch not protected (HTTP 404)", bp.UNPROTECTED, "not protected"),
    (1, "", "gh: Not Found (HTTP 404)", bp.NOT_VERIFIED, "cannot be told apart"),
    (1, "", "gh: Resource not accessible by integration (HTTP 403)", bp.NOT_VERIFIED, "permission"),
    (1, "", "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)", bp.NOT_VERIFIED, "current github plan"),
    (1, "", "To get started with GitHub CLI, please run:  gh auth login", bp.NOT_VERIFIED, "authenticated"),
    (1, "", "dial tcp: lookup api.github.com", bp.NOT_VERIFIED, "failed"),
    (0, "not json", "", bp.NOT_VERIFIED, "unparseable"),
    (0, "[1]", "", bp.NOT_VERIFIED, "shape"),
])
def test_gh_error_mapping_never_guesses(rc, out, err, status, needle):
    runner, _ = _run(rc, out, err)
    res = bp.GhCLIProvider(runner=runner).fetch("o", "r", "main")
    assert res["status"] == status and needle in res["reason"].lower()


def test_gh_missing_is_not_verified():
    def boom(*a, **k):
        raise FileNotFoundError("gh")
    assert bp.GhCLIProvider(runner=boom).fetch("o", "r", "main")["status"] == bp.NOT_VERIFIED


def test_parse_remote():
    assert bp.parse_remote("https://github.com/Owner/repo.git") == ("Owner", "repo")
    assert bp.parse_remote("git\x40github.com:Owner/re.po") == ("Owner", "re.po")
    assert bp.parse_remote("https://example.com/x/y") is None


def test_cli_exit_code_and_json(monkeypatch, capsys):
    from shabi_platform.cli import build_parser
    monkeypatch.setattr(bp, "GhCLIProvider", lambda: ok())
    args = build_parser().parse_args(["branch-protection", "--repo", "o/r", "--branch", "main", "--json"])
    assert args.func(args) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "PROTECTED"
    monkeypatch.setattr(bp, "GhCLIProvider", lambda: Fake({"status": bp.UNPROTECTED, "reason": "Branch not protected"}))
    args = build_parser().parse_args(["branch-protection", "--repo", "o/r"])
    assert args.func(args) == 1
    assert "UNPROTECTED" in capsys.readouterr().out
