"""Input specs for the renderers. All text is cleaned and size-bounded here, once, before any renderer sees it."""
from __future__ import annotations

import json
import re
from typing import Any

from .types import KIND_FORMATS, LANGUAGES, ArtifactError, clean_text

BLOCK_TYPES = {"heading", "paragraph", "bullets", "numbered", "table", "code", "quote", "kpi", "bars", "citations", "pagebreak", "html"}
NODE_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
MERMAID_RESERVED = {"end", "graph", "subgraph", "flowchart", "class", "classdef", "style", "click", "default", "direction", "mindmap", "linkstyle"}
CELL_REF = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def check_size(spec: Any, limits: dict) -> None:
    n = len(canonical_json(spec).encode("utf-8"))
    if n > limits["max_spec_bytes"]:
        raise ArtifactError(f"input spec too large ({n} bytes > {limits['max_spec_bytes']})")


def _text(v: Any, limits: dict) -> str:
    return clean_text("" if v is None else v, limits["max_text_chars"])


def _cell(v: Any, limits: dict) -> Any:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    return _text(v, limits)


def normalize_doc(spec: dict, limits: dict) -> dict:
    """Validate/clean a document spec (title, language, blocks). Returns a new dict."""
    if not isinstance(spec, dict):
        raise ArtifactError("spec must be a mapping")
    title = _text(spec.get("title"), limits).strip()
    if not title:
        raise ArtifactError("spec.title is required")
    lang = spec.get("language", "en")
    if lang not in LANGUAGES:
        raise ArtifactError(f"unsupported language {lang!r}; supported: {', '.join(LANGUAGES)}")
    blocks_in = spec.get("blocks")
    if not isinstance(blocks_in, list) or not blocks_in:
        raise ArtifactError("spec.blocks must be a non-empty list")
    if len(blocks_in) > limits["max_blocks"]:
        raise ArtifactError(f"too many blocks ({len(blocks_in)} > {limits['max_blocks']})")
    blocks: list[dict] = []
    for i, b in enumerate(blocks_in):
        if not isinstance(b, dict) or b.get("type") not in BLOCK_TYPES:
            raise ArtifactError(f"blocks[{i}]: unknown or missing type (allowed: {', '.join(sorted(BLOCK_TYPES))})")
        t = b["type"]
        nb: dict[str, Any] = {"type": t}
        if t == "heading":
            lvl = b.get("level", 1)
            if not isinstance(lvl, int) or not 1 <= lvl <= 4:
                raise ArtifactError(f"blocks[{i}]: heading level must be 1..4")
            nb.update(level=lvl, text=_text(b.get("text"), limits))
        elif t in ("paragraph", "code", "quote"):
            nb["text"] = _text(b.get("text"), limits)
        elif t in ("bullets", "numbered"):
            items = b.get("items")
            if not isinstance(items, list):
                raise ArtifactError(f"blocks[{i}]: items must be a list")
            nb["items"] = [_text(x, limits) for x in items]
        elif t == "table":
            header, rows = b.get("header") or [], b.get("rows") or []
            if not isinstance(header, list) or not isinstance(rows, list) or not header:
                raise ArtifactError(f"blocks[{i}]: table needs header list and rows list")
            if len(rows) > limits["max_rows"]:
                raise ArtifactError(f"blocks[{i}]: too many rows")
            for r in rows:
                if not isinstance(r, list) or len(r) != len(header):
                    raise ArtifactError(f"blocks[{i}]: every row must have {len(header)} cells")
            nb.update(header=[_text(h, limits) for h in header], rows=[[_cell(c, limits) for c in r] for r in rows], caption=_text(b.get("caption"), limits))
        elif t in ("kpi", "bars"):
            items = b.get("items")
            if not isinstance(items, list) or not items:
                raise ArtifactError(f"blocks[{i}]: items must be a non-empty list of {{label, value}}")
            norm = []
            for it in items:
                if not isinstance(it, dict) or "label" not in it or "value" not in it:
                    raise ArtifactError(f"blocks[{i}]: each item needs label and value")
                v = it["value"]
                if t == "bars" and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
                    raise ArtifactError(f"blocks[{i}]: bar values must be non-negative numbers")
                norm.append({"label": _text(it["label"], limits), "value": v if isinstance(v, (int, float)) and not isinstance(v, bool) else _text(v, limits)})
            nb.update(items=norm, title=_text(b.get("title"), limits))
        elif t == "citations":
            items = b.get("items")
            if not isinstance(items, list) or not items:
                raise ArtifactError(f"blocks[{i}]: citations need items [{{id, text}}]")
            nb["items"] = [{"id": _text(it.get("id"), limits), "text": _text(it.get("text"), limits)} for it in items if isinstance(it, dict)]
        elif t == "html":
            nb["content"] = str(b.get("content", ""))[: limits["max_text_chars"]]
        blocks.append(nb)
    return {"title": title, "language": lang, "subtitle": _text(spec.get("subtitle"), limits), "author": _text(spec.get("author"), limits),
            "blocks": blocks, "direction": "rtl" if lang == "he" else "ltr"}


def normalize_deck(spec: dict, limits: dict) -> dict:
    if not isinstance(spec, dict):
        raise ArtifactError("spec must be a mapping")
    title = _text(spec.get("title"), limits).strip()
    if not title:
        raise ArtifactError("spec.title is required")
    lang = spec.get("language", "en")
    if lang not in LANGUAGES:
        raise ArtifactError(f"unsupported language {lang!r}")
    slides = spec.get("slides")
    if not isinstance(slides, list) or not slides:
        raise ArtifactError("spec.slides must be a non-empty list")
    if len(slides) > limits["max_slides"]:
        raise ArtifactError("too many slides")
    out = []
    for i, s in enumerate(slides):
        if not isinstance(s, dict) or not _text(s.get("title"), limits).strip():
            raise ArtifactError(f"slides[{i}]: title is required")
        out.append({"title": _text(s["title"], limits), "bullets": [_text(x, limits) for x in (s.get("bullets") or [])],
                    "notes": _text(s.get("notes"), limits), "sources": [_text(x, limits) for x in (s.get("sources") or [])]})
    return {"title": title, "language": lang, "subtitle": _text(spec.get("subtitle"), limits), "author": _text(spec.get("author"), limits),
            "slides": out, "direction": "rtl" if lang == "he" else "ltr"}


def normalize_workbook(spec: dict, limits: dict) -> dict:
    if not isinstance(spec, dict):
        raise ArtifactError("spec must be a mapping")
    title = _text(spec.get("title"), limits).strip()
    if not title:
        raise ArtifactError("spec.title is required")
    lang = spec.get("language", "en")
    if lang not in LANGUAGES:
        raise ArtifactError(f"unsupported language {lang!r}")
    sheets = spec.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        raise ArtifactError("spec.sheets must be a non-empty list")
    if len(sheets) > limits["max_sheets"]:
        raise ArtifactError("too many sheets")
    out, names = [], set()
    for i, sh in enumerate(sheets):
        name = _text(sh.get("name"), limits).strip() if isinstance(sh, dict) else ""
        if not name or len(name) > 31 or re.search(r"[\[\]:*?/\\]", name) or name.startswith("'") or name.endswith("'"):
            raise ArtifactError(f"sheets[{i}]: invalid sheet name {name!r} (<=31 chars, none of []:*?/\\)")
        if name.lower() in names:
            raise ArtifactError(f"sheets[{i}]: duplicate sheet name")
        names.add(name.lower())
        header, rows = sh.get("header"), sh.get("rows", [])
        if not isinstance(header, list) or not header or not isinstance(rows, list):
            raise ArtifactError(f"sheets[{i}]: header (list) and rows (list) are required")
        if len(rows) > limits["max_rows"]:
            raise ArtifactError(f"sheets[{i}]: too many rows")
        for r in rows:
            if not isinstance(r, list) or len(r) != len(header):
                raise ArtifactError(f"sheets[{i}]: every row must have {len(header)} cells")
        norm_rows = []
        for r in rows:
            nr = []
            for c in r:
                if isinstance(c, dict):
                    if set(c) != {"formula"} or not isinstance(c["formula"], str):
                        raise ArtifactError(f"sheets[{i}]: dict cells must be exactly {{'formula': '=...'}}")
                    nr.append({"formula": c["formula"]})
                else:
                    nr.append(_cell(c, limits))
            norm_rows.append(nr)
        totals = sh.get("totals")
        if totals is not None:
            cols = totals.get("columns") if isinstance(totals, dict) else None
            if not isinstance(cols, list) or any(not isinstance(c, int) or not 0 <= c < len(header) for c in cols):
                raise ArtifactError(f"sheets[{i}]: totals.columns must be 0-based column indexes")
            totals = {"label": _text(totals.get("label", "Total"), limits), "columns": cols}
        out.append({"name": name, "header": [_text(h, limits) for h in header], "rows": norm_rows, "totals": totals,
                    "decimals": int(sh.get("decimals", 2)) if isinstance(sh.get("decimals", 2), int) and 0 <= sh.get("decimals", 2) <= 8 else 2})
    return {"title": title, "language": lang, "author": _text(spec.get("author"), limits), "sheets": out, "direction": "rtl" if lang == "he" else "ltr"}


def normalize_graph(spec: dict, limits: dict) -> dict:
    """Graph spec for diagrams: {title, language, direction: TB|LR, nodes:[{id,label}], edges:[{from,to,label?}]}; mindmap: {root:{label,children}}."""
    if not isinstance(spec, dict):
        raise ArtifactError("spec must be a mapping")
    title = _text(spec.get("title"), limits).strip()
    if not title:
        raise ArtifactError("spec.title is required")
    lang = spec.get("language", "en")
    if lang not in LANGUAGES:
        raise ArtifactError(f"unsupported language {lang!r}")
    mind = spec.get("root")
    if mind is not None:
        nodes, edges = _flatten_mindmap(mind, limits)
        layout = "mindmap"
    else:
        layout = "flow"
        nodes_in, edges_in = spec.get("nodes"), spec.get("edges", [])
        if not isinstance(nodes_in, list) or not nodes_in or not isinstance(edges_in, list):
            raise ArtifactError("spec.nodes (non-empty list) and spec.edges (list) are required")
        nodes = [{"id": n.get("id") if isinstance(n, dict) else None, "label": _text(n.get("label", n.get("id")) if isinstance(n, dict) else "", limits)} for n in nodes_in]
        edges = [{"from": e.get("from") if isinstance(e, dict) else None, "to": e.get("to") if isinstance(e, dict) else None,
                  "label": _text(e.get("label", "") if isinstance(e, dict) else "", limits)} for e in edges_in]
    if len(nodes) > limits["max_nodes"] or len(edges) > limits["max_edges"]:
        raise ArtifactError("graph too large")
    ids = set()
    for n in nodes:
        if not isinstance(n["id"], str) or not NODE_ID.match(n["id"]):
            raise ArtifactError(f"invalid node id {n['id']!r} (letters/digits/underscore, must start with a letter)")
        if n["id"].lower() in MERMAID_RESERVED:
            raise ArtifactError(f"node id {n['id']!r} is a reserved Mermaid word")
        if n["id"] in ids:
            raise ArtifactError(f"duplicate node id {n['id']!r}")
        ids.add(n["id"])
        if not n["label"].strip():
            raise ArtifactError(f"node {n['id']!r} has an empty label")
    for e in edges:
        if e["from"] not in ids or e["to"] not in ids:
            raise ArtifactError(f"edge {e['from']!r}->{e['to']!r} references an unknown node")
    d = spec.get("direction", "TB")
    if d not in ("TB", "LR"):
        raise ArtifactError("direction must be TB or LR")
    return {"title": title, "language": lang, "layout": layout, "direction": d, "nodes": nodes, "edges": edges, "text_direction": "rtl" if lang == "he" else "ltr"}


def _flatten_mindmap(root: Any, limits: dict) -> tuple[list[dict], list[dict]]:
    nodes: list[dict] = []
    edges: list[dict] = []

    def walk(n: Any, parent: str | None, depth: int) -> None:
        if not isinstance(n, dict) or depth > 6:
            raise ArtifactError("mindmap nodes must be mappings (max depth 6)")
        nid = f"n{len(nodes)}"
        nodes.append({"id": nid, "label": _text(n.get("label"), limits), "depth": depth})
        if len(nodes) > limits["max_nodes"]:
            raise ArtifactError("graph too large")
        if parent:
            edges.append({"from": parent, "to": nid, "label": ""})
        for c in n.get("children") or []:
            walk(c, nid, depth + 1)

    walk(root, None, 0)
    return nodes, edges


def check_kind_format(kind: str, fmt: str) -> None:
    if kind not in KIND_FORMATS:
        raise ArtifactError(f"unknown artifact kind {kind!r}; known: {', '.join(KIND_FORMATS)}")
    if fmt not in KIND_FORMATS[kind]:
        raise ArtifactError(f"kind {kind!r} cannot be produced as {fmt!r}; allowed: {', '.join(KIND_FORMATS[kind])}")
