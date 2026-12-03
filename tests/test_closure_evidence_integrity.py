"""v0.4.0 closure: evidence integrity (records are CANDIDATE-strength unless HMAC-attested) + browser evidence on the default branch."""
import json
import shutil

import pytest

from shabi_platform import release_gate as rg
from tests.test_release_gate import FakeCI, commit, commit_record, git, make_repo, write_record

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")


@pytest.fixture(autouse=True)
def _keys(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))


def test_unsigned_verdict_is_reported_unauthenticated(tmp_path):
    repo = make_repo(tmp_path)
    write_record(repo)
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["gate_record"]["state"] == "VALID" and res["gate_record"]["authenticated"] is False
    assert res["reported_verdict"]["authenticated"] is False
    assert res["evidence_authentication"]["all_authenticated"] is False
    assert any("unauthenticated" in w for w in res["warnings"])
    assert res["status"] in (rg.CANDIDATE, rg.NOT_READY) and res["status"] != "GO"


def test_signed_verdict_is_authenticated_and_tamper_breaks_it(tmp_path):
    import yaml
    repo = make_repo(tmp_path)
    path = write_record(repo)
    rec = yaml.safe_load(path.read_text(encoding="utf-8"))
    signed = rg.sign_gate_record(rec)
    assert rg.record_authenticated(signed)
    path.write_text(yaml.safe_dump(signed, sort_keys=False), encoding="utf-8")
    commit_record(repo)
    res = rg.evaluate_release(repo, ci_provider=FakeCI())
    assert res["gate_record"]["authenticated"] is True
    forged = dict(signed, verdict="GO WITH MONITORING")
    assert not rg.record_authenticated(forged)
    assert not rg.record_authenticated({k: v for k, v in signed.items() if k != "sig"})


def test_browser_evidence_unsigned_is_flagged(tmp_path):
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "feat")
    (repo / "app").mkdir()
    (repo / "app" / "view.tsx").write_text("export const V = 1\n", encoding="utf-8")
    commit(repo, "ui")
    ev = repo / "docs" / "release" / "v0.4.0" / "evidence"
    ev.mkdir(parents=True)
    head = git(repo, "rev-parse", "HEAD")
    (ev / "x-browser.json").write_text(json.dumps({"head_sha": head, "summary": {"passed": 3, "failed": 0}}), encoding="utf-8")
    commit(repo, "evidence")
    res = rg.browser_evidence_assessment(repo, git(repo, "rev-parse", "HEAD"))
    assert res["state"] == "VERIFIED" and res["authenticated"] is False and "unauthenticated" in res["reason"]


def test_tsx_and_ts_are_functional_ui():
    for p in ("web/a.tsx", "web/a.ts", "web/a.scss", "web/a.astro"):
        assert rg.is_functional_ui_path(p), p
    assert not rg.is_functional_ui_path("tests/a.ts") and not rg.is_functional_ui_path("web/vendor/a.ts")


def test_default_branch_ui_change_is_not_silently_not_applicable(tmp_path):
    """On the default branch ``merge-base main HEAD`` == HEAD; the old code reported NOT_APPLICABLE for any UI change."""
    repo = make_repo(tmp_path)
    git(repo, "tag", "v0.3.9")
    (repo / "app").mkdir()
    (repo / "app" / "page.html").write_text("<p>x</p>\n", encoding="utf-8")
    commit(repo, "ui change on main")
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    res = rg.browser_evidence_assessment(repo, git(repo, "rev-parse", "HEAD"))
    assert res["state"] == "NOT_VERIFIED" and res["blocking"] and "app/page.html" in res["ui_files"]
    assert "tag v0.3.9" in res["reason"]


def test_default_branch_without_tag_uses_empty_tree_fail_closed(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "app").mkdir()
    (repo / "app" / "page.html").write_text("<p>x</p>\n", encoding="utf-8")
    commit(repo, "ui")
    res = rg.browser_evidence_assessment(repo, git(repo, "rev-parse", "HEAD"))
    assert res["state"] == "NOT_VERIFIED" and res["blocking"]


class _Boom:
    def fetch(self, owner, name, branch):  # pragma: no cover - must never be reached for an invalid name
        raise AssertionError("provider must not be called for an invalid name")


@pytest.mark.parametrize("repo,branch", [("owner/name\n", "main"), ("owner\n/name", "main"), ("owner/name", "main\n"),
                                         ("owner/name", "main\n\n")])
def test_branch_protection_names_reject_trailing_newline(repo, branch):
    from shabi_platform import branch_protection as bp
    res = bp.assess(repo, branch, provider=_Boom())
    assert res["verdict"] == bp.NOT_VERIFIED and "invalid" in res["reason"]


def test_remote_url_regex_has_no_dollar_anchor():
    from shabi_platform import branch_protection as bp
    assert bp._REMOTE.pattern.endswith(r"\Z") and bp._OWNER.pattern.endswith(r"\Z") and bp._REPO.pattern.endswith(r"\Z")
    assert bp._BRANCH.pattern.endswith(r"\Z")
