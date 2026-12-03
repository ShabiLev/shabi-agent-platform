"""Release gate tooling (P1-A1-06, P1-C-02, P1-R-09, P1-S-03, P2-2-02, P2-3-02): preliminary assessment, never a GO."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from shabi_platform import release_gate as rg

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")

IMPLEMENTER = ("Impl Dev", "impl.dev@example.invalid")
REVIEWER = ("Gate Reviewer", "gate.reviewer@example.invalid")
REVIEW_OK = "INDEPENDENT_ROUND_2"


# ------------------------------------------------------------------------------------------------ helpers
def git(repo: Path, *args: str, who=IMPLEMENTER, message_trailer: str = "") -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME=who[0], GIT_AUTHOR_EMAIL=who[1], GIT_COMMITTER_NAME=who[0], GIT_COMMITTER_EMAIL=who[1],
               GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, message: str = "change", who=IMPLEMENTER, trailer: str = "") -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message + (("\n\n" + trailer) if trailer else ""), who=who)
    return git(repo, "rev-parse", "HEAD")


def req(rid: str, status: str = "IMPLEMENTED_AND_VERIFIED", review: str = REVIEW_OK, **over) -> dict:
    r = {"id": rid, "section": "P1:A", "title": f"Requirement {rid}", "acceptance": ["it works"], "depends_on": [], "owner": "W0",
         "verification": ["unit"], "evidence": ["docs/ev.md"], "review_status": review, "status": status, "next_action": "none", "blocker": None}
    if status == "BLOCKED_EXTERNAL":
        r["blocker"] = "needs operator"
        r["external"] = {k: "x" for k in ("prerequisite", "security_impact", "operator_action", "verification_command", "resume_procedure")}
    if status == "BLOCKED":
        r["blocker"] = "blocked"
    r.update(over)
    return r


def write_backlog(repo: Path, reqs: list[dict], **top) -> None:
    path = repo / "docs" / "release" / "v0.4.0" / "backlog.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": 1, "release": "v0.4.0", "required_sections": ["P1:A"], "requirements": reqs}
    data.update(top)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def make_repo(tmp_path: Path, *, version: str = "0.4.0", pyproject_version: str | None = None, changelog: str | None = None,
              reqs: list[dict] | None = None, flowproof: bool = False) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "core.autocrlf", "false")
    (repo / "VERSION").write_text(version + "\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{pyproject_version or version}"\n', encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(changelog if changelog is not None else "# Changelog\n\n## [0.4.0] - 2026-12-01\n- done\n", encoding="utf-8")
    (repo / "docs").mkdir()
    (repo / "docs" / "ev.md").write_text("evidence\n", encoding="utf-8")
    write_backlog(repo, reqs if reqs is not None else [req("R-1"), req("R-2")])
    if flowproof:
        (repo / ".shabi").mkdir()
        (repo / ".shabi" / "project.yaml").write_text("flowproof:\n  enabled: true\n", encoding="utf-8")
    commit(repo, "initial implementation")
    return repo


class FakeCI(rg.CIProvider):
    def __init__(self, status: str = "PASS", sha: str | None = None, reason: str = "fake") -> None:
        self.status, self.sha, self.reason, self.calls = status, sha, reason, []

    def check(self, repo, sha):
        self.calls.append(sha)
        return {"status": self.status, "sha": self.sha or sha, "runs": [], "reason": self.reason}


def write_record(repo: Path, relpath: str = rg.VERDICT_RELPATH, **over) -> Path:
    head = git(repo, "rev-parse", "HEAD")
    rec = {"verdict": "GO", "reviewer": {"identity": REVIEWER[0], "role": "release-quality-gatekeeper"}, "head_sha": head,
           "date": date.today().isoformat(), "evidence": ["docs/ev.md"]}
    rec.update(over)
    path = repo / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
    return path


def commit_record(repo: Path) -> str:
    return commit(repo, "record independent gate verdict", who=REVIEWER)


def ids(result) -> set[str]:
    return {b["code"] for b in result["blockers"]}


@pytest.fixture()
def ready(tmp_path):
    return make_repo(tmp_path)


# ------------------------------------------------------------------------------------------------ pure helpers
@pytest.mark.parametrize("recorded,head,expected", [
    ("a" * 40, "a" * 40, True), ("a" * 40, "b" * 40, False), ("a" * 12, "a" * 40, True), ("a" * 11, "a" * 40, False),
    ("A" * 40, "a" * 40, True), (None, "a" * 40, False), ("zzzz", "a" * 40, False), ("a" * 40, None, False), ("", "a" * 40, False),
])
def test_shas_match(recorded, head, expected):
    assert rg.shas_match(recorded, head) is expected


def test_check_evidence_sha_refuses_other_sha_missing_and_mixed_lists():
    head = "c" * 40
    assert rg.check_evidence_sha({"head_sha": head}, head)["ok"] is True
    assert rg.check_evidence_sha({"sha": head}, head)["ok"] is True
    assert rg.check_evidence_sha({"head_sha": "d" * 40}, head)["ok"] is False
    assert rg.check_evidence_sha({}, head)["ok"] is False
    assert rg.check_evidence_sha([], head)["ok"] is False
    assert rg.check_evidence_sha([{"head_sha": head}, {"head_sha": "d" * 40}], head)["ok"] is False
    assert rg.check_evidence_sha([{"head_sha": head}, {"head_sha": head}], head)["ok"] is True


def test_refuse_go_when_all_mandatory_verified_is_not_refused():
    bl = {"requirements": [req("A"), req("B"), req("C", "NOT_APPLICABLE", "NONE", notes=["not applicable: no UI"]),
                           req("D", "CANDIDATE_DISABLED", "NONE", next_action="stays disabled until benchmark justifies")]}
    out = rg.refuse_go_if_mandatory_incomplete(bl)
    assert out["refused"] is False and out["unmet"] == []


@pytest.mark.parametrize("status", ["BLOCKED_EXTERNAL", "BLOCKED", "NOT_STARTED", "PARTIAL", "IMPLEMENTED_NOT_VERIFIED"])
def test_each_unmet_status_refuses_go(status):
    bl = {"requirements": [req("A"), req("B", status, "NONE")]}
    out = rg.refuse_go_if_mandatory_incomplete(bl)
    assert out["refused"] is True and [u["id"] for u in out["unmet"]] == ["B"]


def test_empty_backlog_refuses_go():
    assert rg.refuse_go_if_mandatory_incomplete({"requirements": []})["refused"] is True


def test_verified_without_independent_review_or_evidence_does_not_count():
    bl = {"requirements": [req("A", review="SELF"), req("B", review="NONE"), req("C", evidence=[])]}
    out = rg.refuse_go_if_mandatory_incomplete(bl)
    assert out["refused"] is True and {u["id"] for u in out["unmet"]} == {"A", "B", "C"}


def test_not_applicable_or_disabled_without_disposition_does_not_count():
    bl = {"requirements": [req("A", "NOT_APPLICABLE", "NONE", next_action="", notes=[]),
                           req("B", "CANDIDATE_DISABLED", "NONE", next_action="  ")]}
    assert {u["id"] for u in rg.refuse_go_if_mandatory_incomplete(bl)["unmet"]} == {"A", "B"}


def test_verdict_lists_every_non_verified_item_and_issues_nothing():
    bl = {"requirements": [req("A"), req("B", "PARTIAL", "NONE"), req("C", "NOT_STARTED", "NONE")]}
    out = rg.verdict(bl)
    assert out["go_refused_by_backlog"] is True and {u["id"] for u in out["non_verified"]} == {"B", "C"}
    assert "verdict" not in out and out["issued_by"].startswith("NOBODY")


@pytest.mark.parametrize("identity,implementers,ok", [
    ("Gate Reviewer", {"impl dev"}, True), ("Impl Dev", {"impl dev"}, False), ("impl.dev@example.invalid", {"impl.dev@example.invalid"}, False),
    ("", set(), False), ("release-gate", set(), False), ("CI", set(), False), (None, set(), False),
])
def test_distinct_identity(identity, implementers, ok):
    assert rg.check_distinct_identity(identity, implementers)["ok"] is ok


# ------------------------------------------------------------------------------------------------ CI providers
def run(wf="ci", status="completed", conclusion="success", sha="e" * 40):
    return {"workflowName": wf, "status": status, "conclusion": conclusion, "headSha": sha, "url": "https://example.invalid/run", "event": "push"}


def test_classify_runs_outcomes():
    sha = "e" * 40
    assert rg.classify_runs([run(), run("lint", conclusion="skipped")], sha)["status"] == "PASS"
    assert rg.classify_runs([run(), run("lint", conclusion="failure")], sha)["status"] == "FAIL"
    assert rg.classify_runs([run(), run("lint", conclusion="cancelled")], sha)["status"] == "FAIL"
    assert rg.classify_runs([run(), run("lint", status="in_progress", conclusion=None)], sha)["status"] == "PENDING"
    assert rg.classify_runs([], sha)["status"] == "NOT_VERIFIED"
    assert rg.classify_runs([run(conclusion="skipped")], sha)["status"] == "NOT_VERIFIED"


def test_classify_runs_never_counts_runs_for_another_sha():
    out = rg.classify_runs([run(sha="f" * 40)], "e" * 40)
    assert out["status"] == "NOT_VERIFIED" and out["ignored_other_sha_runs"] == 1
    mixed = rg.classify_runs([run(sha="f" * 40), run(conclusion="failure")], "e" * 40)
    assert mixed["status"] == "FAIL" and mixed["ignored_other_sha_runs"] == 1


class Proc:
    def __init__(self, rc=0, out="[]"):
        self.returncode, self.stdout = rc, out


def test_github_cli_provider_uses_fixed_readonly_argv_and_no_shell():
    seen = {}

    def runner(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return Proc(0, json.dumps([run(sha="a" * 40)]))

    out = rg.GitHubCLIProvider(runner=runner).check(Path("."), "a" * 40)
    assert out["status"] == "PASS"
    argv = seen["argv"]
    assert argv[:3] == ["gh", "run", "list"] and isinstance(argv, list) and "a" * 40 in argv
    assert not (set(argv) & {"create", "delete", "cancel", "rerun", "edit", "release", "workflow", "api", "push", "merge"})
    assert seen["kw"].get("shell", False) is False and seen["kw"]["timeout"] > 0


@pytest.mark.parametrize("proc,exc", [(Proc(1, ""), None), (Proc(0, "not json"), None), (Proc(0, '{"a": 1}'), None), (None, FileNotFoundError()),
                                      (None, subprocess.TimeoutExpired("gh", 1))])
def test_github_cli_provider_unavailable_is_not_verified(proc, exc):
    def runner(argv, **kw):
        if exc:
            raise exc
        return proc

    assert rg.GitHubCLIProvider(runner=runner).check(Path("."), "a" * 40)["status"] == "NOT_VERIFIED"


def test_github_cli_provider_refuses_non_commit_ids_without_calling_gh():
    called = []
    out = rg.GitHubCLIProvider(runner=lambda *a, **k: called.append(1)).check(Path("."), "--help; rm -rf /")
    assert out["status"] == "NOT_VERIFIED" and not called


# ------------------------------------------------------------------------------------------------ branch protection criterion (round 9)
def _bp_ok(**over):
    from shabi_platform import branch_protection as bp
    data = {"required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": True},
            "required_status_checks": {"contexts": ["ci"], "strict": True}, "enforce_admins": {"enabled": True},
            "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
            "required_conversation_resolution": {"enabled": True}}
    data.update(over)

    class P(bp.Provider):
        def fetch(self, owner, repo, branch):
            return {"status": "OK", "data": data}
    return P()


@pytest.mark.real_branch_protection
def test_release_gate_blocks_on_every_non_protected_verdict(ready):
    from shabi_platform import branch_protection as bp

    class Fixed(bp.Provider):
        def __init__(self, res):
            self.res = res

        def fetch(self, owner, repo, branch):
            return self.res

    cases = [(Fixed({"status": bp.UNPROTECTED, "reason": "Branch not protected"}), "BRANCH_PROTECTION_UNPROTECTED", "Enable branch protection"),
             (Fixed({"status": bp.NOT_VERIFIED, "reason": "gh unavailable"}), "BRANCH_PROTECTION_NOT_VERIFIED", "could NOT be verified"),
             (_bp_ok(enforce_admins={"enabled": False}), "BRANCH_PROTECTION_PARTIAL", "administrators")]
    for provider, code, action in cases:
        res = rg.evaluate_release(ready, ci_provider=FakeCI(), branch_protection_provider=provider, protected_repo="o/r")
        assert res["status"] == rg.NOT_READY, code
        found = [b for b in res["blockers"] if b["code"] == code]
        assert found and action in found[0]["detail"], res["blockers"]
    good = rg.evaluate_release(ready, ci_provider=FakeCI(), branch_protection_provider=_bp_ok(), protected_repo="o/r")
    assert good["status"] == rg.CANDIDATE and good["branch_protection"]["verdict"] == "PROTECTED"


@pytest.mark.real_branch_protection
def test_release_gate_without_a_provider_or_remote_is_not_verified(ready, monkeypatch):
    from shabi_platform import branch_protection as bp
    monkeypatch.setattr(rg, "default_branch_protection_provider", lambda: bp.UnavailableProvider())
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert any(b["code"] == "BRANCH_PROTECTION_NOT_VERIFIED" for b in res["blockers"])
    assert res["status"] == rg.NOT_READY and "branch protection: NOT_VERIFIED" in rg.render_text(res)


# ------------------------------------------------------------------------------------------------ evaluate_release
def test_fully_met_repo_is_candidate_for_gate_and_never_go(ready):
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["status"] == rg.CANDIDATE and res["blockers"] == []
    assert res["status"] != "GO" and res["reported_verdict"] == {"state": "NOT_RECORDED", "verdict": None}
    assert res["public_actions"].startswith("NONE")


def test_ci_is_checked_for_the_exact_head_sha(ready):
    ci = FakeCI()
    res = rg.evaluate_release(ready, ci_provider=ci)
    assert ci.calls == [res["head"]["sha"]] and len(ci.calls[0]) == 40


def test_dirty_tree_blocks(ready):
    (ready / "stray.txt").write_text("x", encoding="utf-8")
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["status"] == rg.NOT_READY and "DIRTY_TREE" in ids(res) and "stray.txt" in res["head"]["dirty_paths"]


def test_modified_tracked_file_blocks(ready):
    (ready / "docs" / "ev.md").write_text("changed", encoding="utf-8")
    assert "DIRTY_TREE" in ids(rg.evaluate_release(ready, ci_provider=FakeCI()))


def test_not_a_git_repository_is_not_ready(tmp_path):
    (tmp_path / "VERSION").write_text("0.4.0", encoding="utf-8")
    res = rg.evaluate_release(tmp_path, ci_provider=FakeCI())
    assert res["status"] == rg.NOT_READY and "GIT_UNAVAILABLE" in ids(res) and res["head"]["sha"] is None


@pytest.mark.parametrize("status", ["BLOCKED_EXTERNAL", "BLOCKED", "NOT_STARTED", "PARTIAL", "IMPLEMENTED_NOT_VERIFIED"])
def test_any_unmet_requirement_makes_it_not_ready_and_lists_it(tmp_path, status):
    repo = make_repo(tmp_path, version="0.3.0", reqs=[req("R-1"), req("R-2", status, "NONE")])
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["status"] == rg.NOT_READY and "REQUIREMENTS_UNMET" in ids(res)
    assert [u["id"] for u in res["requirements"]["unmet"]] == ["R-2"]


def test_version_bumped_early_is_refused(tmp_path):
    repo = make_repo(tmp_path, version="0.4.0", reqs=[req("R-1"), req("R-2", "PARTIAL", "NONE")])
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert "VERSION_BUMPED_EARLY" in ids(res) and res["version"]["early_bump"] is True and res["status"] == rg.NOT_READY


def test_version_not_at_target_blocks_even_when_everything_is_verified(tmp_path):
    repo = make_repo(tmp_path, version="0.3.0")
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert ids(res) == {"VERSION_NOT_AT_TARGET"} and res["version"]["early_bump"] is False


def test_version_and_pyproject_must_be_in_sync(tmp_path):
    repo = make_repo(tmp_path, version="0.4.0", pyproject_version="0.3.0")
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert "VERSION_OUT_OF_SYNC" in ids(res) and res["version"]["in_sync"] is False


def test_missing_version_files_block(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "VERSION").unlink()
    commit(repo, "drop VERSION")
    assert "VERSION_UNREADABLE" in ids(rg.evaluate_release(repo, ci_provider=FakeCI()))


@pytest.mark.parametrize("changelog", ["# Changelog\n\n## [Unreleased] - v0.4.0 (in progress)\n", "# Changelog\n", "# Changelog\n\n## [0.3.0]\n"])
def test_changelog_must_have_a_finalized_target_section(tmp_path, changelog):
    repo = make_repo(tmp_path, changelog=changelog)
    assert "CHANGELOG_NOT_FINALIZED" in ids(rg.evaluate_release(repo, ci_provider=FakeCI()))


@pytest.mark.parametrize("provider,fragment", [
    (FakeCI("NOT_VERIFIED", reason="gh unavailable"), "NOT_VERIFIED"), (rg.UnavailableCIProvider(), "NOT_VERIFIED"), (FakeCI("FAIL"), "FAIL"),
    (FakeCI("PENDING"), "PENDING"), (None, "NOT_VERIFIED"),
])
def test_ci_unavailable_failing_or_pending_blocks(ready, provider, fragment):
    res = rg.evaluate_release(ready, ci_provider=provider)
    assert "CI_NOT_GREEN_AT_HEAD" in ids(res) and res["ci"]["status"] == fragment and res["status"] == rg.NOT_READY


def test_ci_pass_for_a_different_sha_is_not_accepted(ready):
    res = rg.evaluate_release(ready, ci_provider=FakeCI("PASS", sha="0" * 40))
    assert res["ci"]["status"] == "NOT_VERIFIED" and "CI_NOT_GREEN_AT_HEAD" in ids(res)


def test_invalid_ci_provider_result_is_not_trusted(ready):
    class Bad(rg.CIProvider):
        def check(self, repo, sha):
            return {"status": "GREEN!"}

    assert rg.evaluate_release(ready, ci_provider=Bad())["ci"]["status"] == "NOT_VERIFIED"


def test_unreadable_backlog_is_not_ready(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "docs" / "release" / "v0.4.0" / "backlog.yaml").write_text("requirements: [", encoding="utf-8")
    commit(repo, "corrupt backlog")
    assert "BACKLOG_UNREADABLE" in ids(rg.evaluate_release(repo, ci_provider=FakeCI()))


def test_invalid_backlog_structure_is_not_ready(tmp_path):
    bad = req("R-1")
    del bad["acceptance"]
    repo = make_repo(tmp_path, reqs=[bad])
    assert "BACKLOG_INVALID" in ids(rg.evaluate_release(repo, ci_provider=FakeCI()))


def test_evaluate_never_writes_into_the_repository(ready):
    before = git(ready, "status", "--porcelain", "--untracked-files=all")
    rg.evaluate_release(ready, ci_provider=FakeCI())
    assert git(ready, "status", "--porcelain", "--untracked-files=all") == before == ""
    assert not (ready / rg.GATE_DIR).exists()


# ------------------------------------------------------------------------------------------------ independent verdict record
def test_valid_independent_go_is_echoed_only_when_everything_is_green(ready):
    write_record(ready)
    commit_record(ready)
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "VALID" and res["status"] == rg.CANDIDATE
    assert res["reported_verdict"]["verdict"] == "GO" and res["reported_verdict"]["reviewer"]["identity"] == REVIEWER[0]


def test_go_record_without_verified_requirements_is_refused(tmp_path):
    repo = make_repo(tmp_path, reqs=[req("R-1"), req("R-2", "PARTIAL", "NONE")])
    write_record(repo)
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["reported_verdict"]["verdict"] is None and res["reported_verdict"]["state"] == "REFUSED"
    assert res["reported_verdict"]["recorded_verdict"] == "GO" and res["status"] == rg.NOT_READY


def test_go_record_with_ci_not_green_is_refused(ready):
    write_record(ready)
    commit_record(ready)
    res = rg.evaluate_release(ready, ci_provider=FakeCI("FAIL"))
    assert res["reported_verdict"]["state"] == "REFUSED" and res["reported_verdict"]["verdict"] is None


def test_go_record_with_early_version_bump_is_refused(tmp_path):
    repo = make_repo(tmp_path, version="0.4.0", reqs=[req("R-1"), req("R-2", "NOT_STARTED", "NONE")])
    write_record(repo)
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["reported_verdict"]["verdict"] is None and "VERSION_BUMPED_EARLY" in ids(res)


def test_forged_verdict_for_an_older_sha_is_stale_and_never_reported(ready):
    old = git(ready, "rev-parse", "HEAD")
    write_record(ready, head_sha=old)
    commit_record(ready)
    (ready / "src.py").write_text("print('changed after review')\n", encoding="utf-8")
    commit(ready, "code changed after the review")
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "STALE" and res["reported_verdict"] == {"state": "STALE", "verdict": None}
    assert res["status"] != "GO" and any("STALE" in w for w in res["warnings"])


def test_verdict_copied_from_an_unrelated_sha_is_stale(ready):
    write_record(ready, head_sha="1" * 40)
    commit_record(ready)
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "STALE" and res["reported_verdict"]["verdict"] is None


def test_verdict_record_commit_alone_does_not_make_the_review_stale(ready):
    reviewed = git(ready, "rev-parse", "HEAD")
    write_record(ready, head_sha=reviewed)
    assert commit_record(ready) != reviewed
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["gate_record"]["state"] == "VALID"


def test_validate_gate_record_exact_head_match_is_valid(ready):
    head = git(ready, "rev-parse", "HEAD")
    rec = yaml.safe_load(write_record(ready).read_text(encoding="utf-8"))
    out = rg.validate_gate_record(rec, ready, head, verdicts=rg.VERDICTS, implementers=rg.implementer_identities(ready))
    assert out["state"] == "VALID"


def test_record_by_the_implementer_is_invalid(ready):
    write_record(ready, reviewer={"identity": IMPLEMENTER[0], "role": "release-quality-gatekeeper"})
    commit_record(ready)
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "INVALID" and "GATE_RECORD_INVALID" in ids(res) and res["reported_verdict"]["verdict"] is None


def test_record_by_implementer_email_or_coauthor_trailer_is_invalid(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "more.py").write_text("x = 1\n", encoding="utf-8")
    commit(repo, "pair work", trailer="Co-Authored-By: Pair Programmer <pair@example.invalid>")
    for identity in (IMPLEMENTER[1].upper(), "Pair Programmer", "pair@example.invalid"):
        write_record(repo, reviewer={"identity": identity, "role": "gatekeeper"})
        commit_record(repo)
        res = rg.evaluate_release(repo, ci_provider=FakeCI())
        assert res["gate_record"]["state"] == "INVALID", identity


@pytest.mark.parametrize("identity", ["release-gate", "shabi", "CI", "github-actions", "", "bot"])
def test_synthesized_identities_are_invalid(ready, identity):
    write_record(ready, reviewer={"identity": identity, "role": "gatekeeper"})
    commit_record(ready)
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["gate_record"]["state"] == "INVALID"


@pytest.mark.parametrize("over", [
    {"verdict": "APPROVED"}, {"verdict": "go"}, {"verdict": None}, {"reviewer": "someone"}, {"reviewer": {"identity": "A Reviewer"}},
    {"head_sha": None}, {"head_sha": "not-a-sha"}, {"date": "yesterday-ish"}, {"date": (date.today() + timedelta(days=30)).isoformat()},
    {"evidence": []}, {"evidence": None}, {"evidence": ["docs/does-not-exist.md"]}, {"evidence": ["../outside.md"]},
])
def test_malformed_gate_records_are_invalid(ready, over):
    write_record(ready, **over)
    commit_record(ready)
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "INVALID" and res["reported_verdict"]["verdict"] is None and res["status"] == rg.NOT_READY


def test_unparseable_gate_record_is_invalid(ready):
    (ready / rg.GATE_DIR).mkdir(parents=True)
    (ready / rg.VERDICT_RELPATH).write_text("verdict: [", encoding="utf-8")
    commit_record(ready)
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["gate_record"]["state"] == "INVALID"


def test_non_positive_independent_verdicts_are_reported_and_block(ready):
    for verdict in ("FIX BEFORE RELEASE", "CANNOT CONFIRM"):
        write_record(ready, verdict=verdict)
        commit_record(ready)
        res = rg.evaluate_release(ready, ci_provider=FakeCI())
        assert res["reported_verdict"]["verdict"] == verdict and res["status"] == rg.NOT_READY


def test_go_with_monitoring_is_subject_to_the_same_refusals(tmp_path):
    repo = make_repo(tmp_path, reqs=[req("R-1"), req("R-2", "BLOCKED_EXTERNAL", "NONE")])
    write_record(repo, verdict="GO WITH MONITORING")
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["reported_verdict"]["state"] == "REFUSED" and res["reported_verdict"]["verdict"] is None


# P2-3-02: external tool output is an evidence provider, never authoritative on its own
def test_gate_satisfied_only_by_external_tool_output_is_invalid(ready):
    write_record(ready, evidence=[{"path": "scanner-report.json", "kind": "external_tool_output", "provenance": "tool 1.0 retrieved 2026-11-28"}])
    commit_record(ready)
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "INVALID" and "external-tool output alone" in " ".join(res["gate_record"]["problems"])


def test_external_tool_output_without_provenance_is_invalid(ready):
    write_record(ready, evidence=["docs/ev.md", {"path": "scanner-report.json", "kind": "external_tool_output"}])
    commit_record(ready)
    assert "provenance" in " ".join(rg.evaluate_release(ready, ci_provider=FakeCI())["gate_record"]["problems"])


def test_external_tool_output_with_provenance_alongside_repo_evidence_is_accepted(ready):
    write_record(ready, evidence=["docs/ev.md", {"path": "scanner-report.json", "kind": "external_tool_output", "provenance": "tool 1.0, sha256 abc"}])
    commit_record(ready)
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["gate_record"]["state"] == "VALID"


def test_unknown_evidence_kind_is_invalid(ready):
    write_record(ready, evidence=[{"path": "docs/ev.md", "kind": "trust-me"}])
    commit_record(ready)
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["gate_record"]["state"] == "INVALID"


# ------------------------------------------------------------------------------------------------ FlowProof (P1-R-09)
def test_flowproof_enabled_without_independent_record_is_not_run_and_blocks(tmp_path):
    repo = make_repo(tmp_path, flowproof=True)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["flowproof"]["state"] == "NOT_RUN" and "FLOWPROOF_NOT_RUN" in ids(res) and res["status"] == rg.NOT_READY
    assert not (repo / rg.FLOWPROOF_RELPATH).exists()  # never synthesized


def test_flowproof_disabled_or_absent_is_not_applicable(ready):
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["flowproof"]["state"] == "NOT_APPLICABLE" and res["flowproof"]["enabled"] is False
    (ready / ".shabi").mkdir()
    (ready / ".shabi" / "project.yaml").write_text("flowproof:\n  enabled: false\n", encoding="utf-8")
    commit(ready, "manifest")
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["flowproof"]["state"] == "NOT_APPLICABLE"


def test_flowproof_pass_from_independent_record_unblocks(tmp_path):
    repo = make_repo(tmp_path, flowproof=True)
    write_record(repo, rg.FLOWPROOF_RELPATH, verdict="PASS", reviewer={"identity": "FlowProof Operator", "role": "external-gate"})
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["flowproof"]["state"] == "PASS" and res["status"] == rg.CANDIDATE


@pytest.mark.parametrize("over,state", [({"verdict": "FAIL"}, "FAIL"), ({"verdict": "NOT_RUN"}, "NOT_RUN"), ({"head_sha": "2" * 40}, "STALE"),
                                        ({"reviewer": {"identity": IMPLEMENTER[0], "role": "x"}}, "INVALID"), ({"verdict": "GO"}, "INVALID")])
def test_flowproof_record_problems_block(tmp_path, over, state):
    repo = make_repo(tmp_path, flowproof=True)
    base = {"verdict": "PASS", "reviewer": {"identity": "FlowProof Operator", "role": "external-gate"}}
    base.update(over)
    write_record(repo, rg.FLOWPROOF_RELPATH, **base)
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["flowproof"]["state"] == state and res["flowproof"]["blocking"] is True and res["status"] == rg.NOT_READY


def test_flowproof_manifest_can_be_supplied_explicitly(ready, tmp_path):
    manifest = tmp_path / "project.yaml"
    manifest.write_text("flowproof:\n  enabled: true\n", encoding="utf-8")
    res = rg.evaluate_release(ready, ci_provider=FakeCI(), manifest_path=manifest)
    assert res["flowproof"]["state"] == "NOT_RUN"


# ------------------------------------------------------------------------------------------------ global invariants and CLI
def test_assessment_status_is_only_ever_one_of_two_values_across_scenarios(tmp_path):
    seen = set()
    for i, kwargs in enumerate([{}, {"version": "0.3.0"}, {"reqs": [req("R-1", "PARTIAL", "NONE")]}, {"flowproof": True}]):
        sub = tmp_path / f"s{i}"
        sub.mkdir()
        repo = make_repo(sub, **kwargs)
        write_record(repo)
        commit_record(repo)
        seen.add(rg.evaluate_release(repo, ci_provider=FakeCI())["status"])
    assert seen <= {rg.NOT_READY, rg.CANDIDATE} and "GO" not in seen


def test_module_only_invokes_read_only_git_and_gh_verbs():
    import re
    src = Path(rg.__file__).read_text(encoding="utf-8")
    git_verbs = set(re.findall(r'_git\((?:root|repo),\s*"([a-z-]+)"', src))
    assert git_verbs <= {"rev-parse", "status", "log", "merge-base", "diff", "describe", "ls-tree"} and git_verbs
    assert rg.GitHubCLIProvider.argv("a" * 40)[:3] == ["gh", "run", "list"]


def _cli(monkeypatch, repo, *argv):
    from shabi_platform.cli import build_parser
    monkeypatch.setattr(rg, "GitHubCLIProvider", lambda *a, **k: FakeCI())
    args = build_parser().parse_args(["release-gate", "--repo", str(repo), *argv])
    return args.func(args)


def test_cli_exit_codes_and_json(ready, tmp_path, capsys, monkeypatch):
    assert _cli(monkeypatch, ready, "--json") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == rg.CANDIDATE and out["schema"] == "shabi-release-gate-assessment/1"
    (ready / "dirty.txt").write_text("x", encoding="utf-8")
    assert _cli(monkeypatch, ready, "--json") == 1
    assert json.loads(capsys.readouterr().out)["status"] == rg.NOT_READY
    assert _cli(monkeypatch, ready) == 1 and "Blockers" in capsys.readouterr().out


# ------------------------------------------------------------------------------------------------ P1-H-14 browser evidence rule
def _ui_branch(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "feat")
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "app.js").write_text("console.log(1)\n", encoding="utf-8")


def _browser_evidence(repo: Path, head: str, failed: int = 0, passed: int = 3) -> None:
    d = repo / "docs" / "release" / "v0.4.0" / "evidence"
    d.mkdir(parents=True, exist_ok=True)
    (d / "ui-browser.json").write_text(json.dumps({"head_sha": head, "summary": {"failed": failed, "passed": passed, "skipped": 0}}), encoding="utf-8")


@pytest.mark.parametrize("path,expected", [("src/a/static/app.js", True), ("x/index.html", True), ("a/b.tsx", True), ("tests/browser/a.js", False),
                                           ("docs/site.css", False), ("src/vendor/x.js", False), ("src/a.py", False), ("README.md", False)])
def test_is_functional_ui_path(path, expected):
    assert rg.is_functional_ui_path(path) is expected


def test_changed_ui_without_browser_evidence_is_not_verified_and_blocks(ready):
    _ui_branch(ready)
    commit(ready, "ui change")
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert "UI_CHANGES_WITHOUT_BROWSER_EVIDENCE" in ids(res) and res["status"] == rg.NOT_READY
    assert res["browser_evidence"]["state"] == "NOT_VERIFIED" and res["browser_evidence"]["ui_files"] == ["src/app.js"]


def test_failing_browser_evidence_does_not_satisfy_the_rule(ready):
    _ui_branch(ready)
    head = commit(ready, "ui change")
    _browser_evidence(ready, head, failed=1)
    commit(ready, "evidence")
    assert "UI_CHANGES_WITHOUT_BROWSER_EVIDENCE" in ids(rg.evaluate_release(ready, ci_provider=FakeCI()))


def test_passing_browser_evidence_after_the_ui_change_satisfies_the_rule(ready):
    _ui_branch(ready)
    head = commit(ready, "ui change")
    _browser_evidence(ready, head)
    commit(ready, "evidence")
    res = rg.evaluate_release(ready, ci_provider=FakeCI())
    assert res["browser_evidence"]["state"] == "VERIFIED" and "UI_CHANGES_WITHOUT_BROWSER_EVIDENCE" not in ids(res)


def test_ui_change_after_the_evidence_sha_makes_it_stale(ready):
    _ui_branch(ready)
    head = commit(ready, "ui change")
    _browser_evidence(ready, head)
    commit(ready, "evidence")
    (ready / "src" / "app.js").write_text("console.log(2)\n", encoding="utf-8")
    commit(ready, "later ui change")
    assert "UI_CHANGES_WITHOUT_BROWSER_EVIDENCE" in ids(rg.evaluate_release(ready, ci_provider=FakeCI()))


def test_non_ui_change_is_not_applicable(ready):
    git(ready, "checkout", "-q", "-b", "feat")
    (ready / "note.py").write_text("x = 1\n", encoding="utf-8")
    commit(ready, "py only")
    assert rg.evaluate_release(ready, ci_provider=FakeCI())["browser_evidence"]["state"] == "NOT_APPLICABLE"
