"""The obra/superpowers intake (spec D) must record one decision with provenance per upstream skill, and every Shabi
capability it maps to must exist in the registries."""
from __future__ import annotations

from pathlib import Path

import yaml

from shabi_platform.packs import _registry_ids

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "release" / "v0.4.0" / "intake" / "superpowers-dispositions.yaml"
UPSTREAM = {
    "brainstorming", "diagnosing-superpowers", "dispatching-parallel-agents", "executing-plans",
    "finishing-a-development-branch", "receiving-code-review", "requesting-code-review", "subagent-driven-development",
    "systematic-debugging", "test-driven-development", "using-git-worktrees", "using-superpowers",
    "verification-before-completion", "writing-plans", "writing-skills",
}
DECISIONS = {"adopt-concept", "extend", "replace", "reject"}


def _doc():
    return yaml.safe_load(DOC.read_text(encoding="utf-8"))


def test_provenance_recorded():
    src = _doc()["source"]
    assert len(src["commit_sha"]) == 40 and src["license_spdx"] == "MIT" and src["retrieved"] == "2026-11-28"


def test_fifteen_unique_skills_with_decisions():
    skills = _doc()["skills"]
    assert len(skills) == 15
    assert {s["upstream_skill"] for s in skills} == UPSTREAM
    for s in skills:
        assert s["decision"] in DECISIONS, s["upstream_skill"]
        for k in ("purpose", "rationale", "license_notice", "gaps", "upstream_files"):
            assert s[k], (s["upstream_skill"], k)


def test_all_referenced_capabilities_exist():
    ids = _registry_ids(ROOT)
    for s in _doc()["skills"]:
        m = s["shabi_mapping"]
        for kind in ("agents", "skills", "workflows"):
            for ref in m.get(kind) or []:
                assert ref in ids[kind], (s["upstream_skill"], kind, ref)
        for path in m.get("code") or []:
            assert (ROOT / path).is_file(), (s["upstream_skill"], path)
        if s["decision"] != "reject":
            assert any(m.get(k) for k in ("agents", "skills", "workflows", "code")), s["upstream_skill"]


def test_rejections_are_the_conflicting_or_inapplicable_ones():
    rejected = {s["upstream_skill"] for s in _doc()["skills"] if s["decision"] == "reject"}
    assert rejected == {"using-superpowers", "diagnosing-superpowers"}
