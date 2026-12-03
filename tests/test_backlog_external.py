"""BLOCKED_EXTERNAL_INDEX.md is generated from the backlog; plus residual W0 evidence (migration temp cleanup)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from shabi_platform import backlog as bk
from shabi_platform import backlog_report as be

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "setup.py").is_file(), reason="needs a source checkout")
COMMITTED = ROOT / be.INDEX_RELPATH


def _data():
    return bk.load_backlog(ROOT / bk.DEFAULT_BACKLOG_RELPATH)


def test_committed_index_equals_generated_output():
    committed = COMMITTED.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == be.render_external_index(_data()), "regenerate: python -m shabi_platform.backlog_report --external"


def test_every_blocked_external_requirement_has_a_known_category_and_is_listed():
    data = _data()
    text = be.render_external_index(data)
    for r in data["requirements"]:
        if r["status"] == "BLOCKED_EXTERNAL":
            assert be.category_of(r) in be.CATEGORY_TITLES, f"{r['id']}: external.prerequisite must start with [B1]..[B5]"
            assert f"| {r['id']} |" in text


def test_failed_atomic_write_leaves_no_temp_file(tmp_path, monkeypatch):
    from shabi_platform import migration

    def boom(src, dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", boom)
    target = tmp_path / "project.yaml"
    with pytest.raises(OSError):
        migration._atomic_write_bytes(target, b"x: 1\n")
    assert [p.name for p in tmp_path.iterdir()] == []


def test_no_vendor_tool_id_comparison_branch_in_platform_source():
    """P2-1-03 / P1-A-03: no `if x == "<tool id>"` / `x in ("<tool id>", ...)` routing branch in src/shabi_platform."""
    import ast
    import yaml

    reg = yaml.safe_load((ROOT / "tools" / "registry.yaml").read_text(encoding="utf-8"))
    tool_ids = set(reg["tools"]) if isinstance(reg, dict) and isinstance(reg.get("tools"), (dict, list)) else set()
    tool_ids |= {"context7", "codebase-memory", "serena", "graft", "headroom", "tokview", "litellm", "omniroute",
                 "agency-agents", "repomix", "gitnexus", "claude-mem", "openmontage", "mcp-inspector"}
    generic = {"python", "node", "docker", "github", "curl", "pytest", "playwright", "postman"}  # CORE primitives used as ordinary words
    vendor = tool_ids - generic
    offenders = []
    for path in (ROOT / "src" / "shabi_platform").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Compare):
                continue
            for operand in [node.left, *node.comparators]:
                values = operand.elts if isinstance(operand, (ast.Tuple, ast.List, ast.Set)) else [operand]
                if any(isinstance(v, ast.Constant) and v.value in vendor for v in values):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
