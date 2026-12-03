"""Round 14: the recorded test summary is bound to a content identity of the TESTED code tree (``code_tree_id``), so regenerating
release records after a run does not make the run look stale, while any change to the tested tree does."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from shabi_platform import evidence_summary as es

needs_git = pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0, reason="git required")


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t" + chr(64) + "example.test", *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    rec = tmp_path / "docs" / "release" / "v0.4.0"
    (rec / "evidence").mkdir(parents=True)
    (rec / "QA_REPORT.md").write_text("v1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def _record(repo: Path, tree_clean=True):
    head = git(repo, "rev-parse", "HEAD")
    doc = {"schema": es.SCHEMA, "head_sha": head, "tree_clean": tree_clean, "code_tree_id": es.code_tree_id(repo),
           "summary": {"passed": 5, "failed": 0, "skipped": 0, "total": 5, "errors": 0}, "generated_at": "2026-01-01T00:00:00Z", "source": "test"}
    es.write_summary(repo, doc)
    return doc


@needs_git
def test_records_only_commit_keeps_the_recorded_run_current(repo):
    _record(repo)
    (repo / "docs" / "release" / "v0.4.0" / "QA_REPORT.md").write_text("v2 regenerated\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "regenerate records")
    st = es.read_summary(repo, git(repo, "rev-parse", "HEAD"))
    assert st["state"] == "CURRENT" and st["bound_by"] == "code_tree_id" and "identical" in st["reason"]


@needs_git
def test_committing_the_summary_itself_does_not_make_it_stale(repo):
    _record(repo, tree_clean=False)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "commit the summary")
    assert es.read_summary(repo, git(repo, "rev-parse", "HEAD"))["state"] == "CURRENT"


@needs_git
def test_any_change_to_the_tested_tree_makes_it_stale(repo):
    _record(repo)
    (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "code change")
    assert es.read_summary(repo, git(repo, "rev-parse", "HEAD"))["state"] == "STALE"


@needs_git
def test_a_new_untracked_source_file_changes_the_identity(repo):
    before = es.code_tree_id(repo)
    (repo / "src" / "b.py").write_text("y = 1\n", encoding="utf-8")
    assert es.code_tree_id(repo) != before


@needs_git
def test_excluded_records_and_the_verdict_ledger_do_not_change_the_identity_but_code_and_tests_do(repo):
    before = es.code_tree_id(repo)
    (repo / "docs" / "release" / "v0.4.0" / "evidence" / "x.json").write_text("{}", encoding="utf-8")
    (repo / "docs" / "release" / "v0.4.0" / "QA_REPORT.md").write_text("other\n", encoding="utf-8")
    assert es.code_tree_id(repo) == before
    (repo / "docs" / "release" / "v0.4.0" / "backlog.yaml").write_text("a: 1\n", encoding="utf-8")  # verdict ledger: written after the run
    assert es.code_tree_id(repo) == before
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    assert es.code_tree_id(repo) != before


@needs_git
def test_a_summary_without_a_code_tree_id_keeps_the_old_head_rule(repo):
    doc = _record(repo)
    doc.pop("code_tree_id")
    es.write_summary(repo, doc)
    (repo / "src" / "a.py").write_text("x = 3\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "move head")
    assert es.read_summary(repo, git(repo, "rev-parse", "HEAD"))["state"] == "STALE"


@needs_git
def test_private_launch_preparation_does_not_change_the_identity(repo):
    before = es.code_tree_id(repo)
    (repo / "launch").mkdir()
    (repo / "launch" / "draft.md").write_text("draft\n", encoding="utf-8")
    (repo / "launch" / "tool.py").write_text("x = 1\n", encoding="utf-8")
    assert es.code_tree_id(repo) == before
