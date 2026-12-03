"""Codebase-intelligence routing (spec section 9): taxonomy tags, no redundant tags, one provider per capability."""
from __future__ import annotations

import pytest

from shabi_platform.classify import classify_task
from shabi_platform.governance import broker_select, governed_candidates
from shabi_platform.registry import load_bundle, platform_root

SPEC_TAGS = ["codebase-investigation", "impact-analysis", "symbol-navigation", "repository-orientation", "cross-layer-trace"]


@pytest.fixture(scope="module")
def bundle():
    return load_bundle()


def tags(bundle, text):
    return set(classify_task(text, {}, bundle)["tags"])


def test_all_spec_section_9_tags_exist_in_the_taxonomy(bundle):
    defined = set(bundle.task_taxonomy["tags"])
    assert [t for t in SPEC_TAGS if t not in defined] == []
    assert bundle.load_errors == []


@pytest.mark.parametrize("text,tag", [
    ("Trace across layers how a save request travels from the UI to the database", "cross-layer-trace"),
    ("Cross-layer trace of the invoice export flow", "cross-layer-trace"),
    ("Explain the request flow through the gateway, service and repository", "cross-layer-trace"),
    ("Find references to parse_config", "symbol-navigation"),
    ("What is the blast radius of changing the ledger schema", "impact-analysis"),
    ("Orient me in this repository: give me a codebase overview", "repository-orientation"),
    ("Who calls the billing function; trace the call chain", "codebase-investigation"),
])
def test_task_text_classifies_to_expected_codebase_tag(bundle, text, tag):
    assert tag in tags(bundle, text)


def test_unrelated_tasks_do_not_get_cross_layer_trace(bundle):
    for text in ("Fix the typo in the README", "Add a unit test for the parser", "Write release notes for 0.4.0"):
        assert "cross-layer-trace" not in tags(bundle, text), text


def test_cross_layer_trace_routes_to_codebase_memory_not_serena_or_graft(bundle):
    cands = governed_candidates(bundle.tools, {"cross-layer-trace"})
    assert "codebase-memory" in cands and "serena" not in cands and "graft" not in cands
    assert "cross-layer-trace" in bundle.tools["codebase-memory"]["governance"]["prefer_when_tags"]


def test_providers_are_not_loaded_together(bundle):
    project = {"schemaVersion": 3, "data": {"classification": "INTERNAL"}, "tool_policy": {"profile": "private"},
               "tools": {t: True for t in ("codebase-memory", "serena", "graft")}}
    res = broker_select(bundle.tools, {"codebase-memory", "serena", "graft"}, project,
                        {"task_tags": {"codebase-investigation", "cross-layer-trace"}, "write_required": False})
    assert len(res["selected"]) <= 1 and "graft" not in res["selected"]  # Graft is BLOCKED; one provider per capability


def test_adr_records_the_justification_for_each_new_tag():
    adr = (platform_root() / "docs" / "release" / "v0.4.0" / "ADR-codebase-routing.md").read_text(encoding="utf-8")
    for tag in SPEC_TAGS:
        assert tag in adr
    assert "cross-layer-trace" in adr and "Do not add redundant tags" in adr
