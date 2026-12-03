"""Diagram renderer: validated graph spec -> deterministic SVG (own layout, no external service) + Mermaid source text.

SVG output contains no scripts, no foreignObject, no external references; every label is XML-escaped."""
from __future__ import annotations

import math
from xml.sax.saxutils import escape, quoteattr

from .types import ArtifactError, has_hebrew

NODE_H, GAP_X, GAP_Y, PAD = 40, 40, 60, 24
MAX_LABEL = 80
FILL, STROKE, TEXT = "#f1f4f7", "#0b4f8a", "#1a1a1a"


def _w(label: str) -> int:
    return int(min(420, max(80, len(label) * 8.5 + 28)))


def _ranks(nodes: list[dict], edges: list[dict]) -> dict[str, int]:
    adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for e in edges:
        adj[e["from"]].append(e["to"])
    state: dict[str, int] = {}
    order: list[str] = []
    back: set[tuple[str, str]] = set()

    def dfs(u: str) -> None:
        state[u] = 1
        for v in adj[u]:
            if state.get(v) == 1:
                back.add((u, v))
            elif v not in state:
                dfs(v)
        state[u] = 2
        order.append(u)

    import sys
    old = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old, 2000))
    try:
        for n in nodes:
            if n["id"] not in state:
                dfs(n["id"])
    finally:
        sys.setrecursionlimit(old)
    rank = {n["id"]: 0 for n in nodes}
    for u in reversed(order):
        for v in adj[u]:
            if (u, v) not in back and u != v:
                rank[v] = max(rank[v], rank[u] + 1)
    return rank


def layout(g: dict) -> dict[str, tuple[float, float, int, int]]:
    """Return id -> (cx, cy, w, h)."""
    nodes, edges = g["nodes"], g["edges"]
    pos: dict[str, tuple[float, float, int, int]] = {}
    if g["layout"] == "mindmap":
        children: dict[str, list[str]] = {n["id"]: [] for n in nodes}
        for e in edges:
            children[e["from"]].append(e["to"])
        leaves: dict[str, int] = {}

        def count(u: str) -> int:
            leaves[u] = max(1, sum(count(c) for c in children[u]))
            return leaves[u]
        root = nodes[0]["id"]
        count(root)
        label = {n["id"]: n["label"] for n in nodes}

        def place(u: str, depth: int, a0: float, a1: float) -> None:
            ang = (a0 + a1) / 2
            r = depth * 200
            pos[u] = (r * math.cos(ang), r * math.sin(ang), _w(label[u]), NODE_H)
            total, cur = leaves[u], a0
            for c in children[u]:
                share = (a1 - a0) * leaves[c] / total
                place(c, depth + 1, cur, cur + share)
                cur += share
        place(root, 0, -math.pi / 2, 3 * math.pi / 2)
        pos[root] = (0.0, 0.0, _w(label[root]), NODE_H)
        return pos
    rank = _ranks(nodes, edges)
    by_rank: dict[int, list[dict]] = {}
    for n in nodes:
        by_rank.setdefault(rank[n["id"]], []).append(n)
    maxw = max(_w(n["label"]) for n in nodes)
    widest = max(len(v) for v in by_rank.values())
    for r, row in by_rank.items():
        for i, n in enumerate(row):
            w = _w(n["label"])
            if g["direction"] == "TB":
                span = len(row) * (maxw + GAP_X)
                x = (widest * (maxw + GAP_X) - span) / 2 + i * (maxw + GAP_X) + (maxw + GAP_X) / 2
                y = r * (NODE_H + GAP_Y) + NODE_H / 2
            else:
                span = len(row) * (NODE_H + 30)
                x = r * (maxw + GAP_X + 40) + maxw / 2
                y = (widest * (NODE_H + 30) - span) / 2 + i * (NODE_H + 30) + (NODE_H + 30) / 2
            pos[n["id"]] = (x, y, w, NODE_H)
    return pos


def _anchor(p, q, direction, flow):
    """Edge endpoint on node p's boundary toward node q."""
    (x, y, w, h), (x2, y2, _, _) = p, q
    if flow:
        if direction == "TB":
            return (x, y + h / 2) if y2 >= y else (x, y - h / 2)
        return (x + w / 2, y) if x2 >= x else (x - w / 2, y)
    dx, dy = x2 - x, y2 - y
    if dx == 0 and dy == 0:
        return x, y
    t = min((w / 2) / abs(dx) if dx else 1e9, (h / 2) / abs(dy) if dy else 1e9)
    return x + dx * t, y + dy * t


def render_svg(g: dict) -> bytes:
    for n in g["nodes"]:
        if len(n["label"]) > MAX_LABEL:
            raise ArtifactError(f"node {n['id']!r} label longer than {MAX_LABEL} characters")
    pos = layout(g)
    minx = min(x - w / 2 for x, y, w, h in pos.values()) - PAD
    miny = min(y - h / 2 for x, y, w, h in pos.values()) - PAD
    maxx = max(x + w / 2 for x, y, w, h in pos.values()) + PAD
    maxy = max(y + h / 2 for x, y, w, h in pos.values()) + PAD
    W, H = maxx - minx, maxy - miny
    flow = g["layout"] == "flow"
    out = [f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx:.1f} {miny:.1f} {W:.1f} {H:.1f}" width="{W:.0f}" height="{H:.0f}" '
           f'role="img" aria-labelledby="t d" lang="{g["language"]}">',
           f'<title id="t">{escape(g["title"])}</title><desc id="d">{"Mind map" if not flow else "Flow diagram"} with {len(g["nodes"])} nodes and {len(g["edges"])} edges</desc>',
           f'<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{STROKE}"/></marker></defs>',
           f'<rect x="{minx:.1f}" y="{miny:.1f}" width="{W:.1f}" height="{H:.1f}" fill="#ffffff"/>']
    for e in g["edges"]:
        p, q = pos[e["from"]], pos[e["to"]]
        ax, ay = _anchor(p, q, g["direction"], flow)
        bx, by = _anchor(q, p, g["direction"], flow)
        arrow = ' marker-end="url(#arrow)"' if flow else ""
        if e["from"] == e["to"]:
            x, y, w, h = p
            out.append(f'<g class="edge" data-from="{e["from"]}" data-to="{e["to"]}"><path d="M{x + w / 2:.1f},{y:.1f} C{x + w / 2 + 40:.1f},{y - 30:.1f} {x + w / 2 + 40:.1f},{y + 30:.1f} {x + w / 2:.1f},{y + 8:.1f}" fill="none" stroke="{STROKE}" stroke-width="1.5"{arrow}/></g>')
            continue
        lab = ""
        if e.get("label"):
            lab = f'<text x="{(ax + bx) / 2:.1f}" y="{(ay + by) / 2 - 4:.1f}" text-anchor="middle" font-size="12" font-family="Arial,sans-serif" fill="{TEXT}">{escape(e["label"])}</text>'
        out.append(f'<g class="edge" data-from="{e["from"]}" data-to="{e["to"]}"><line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="{STROKE}" stroke-width="1.5"{arrow}/>{lab}</g>')
    for n in g["nodes"]:
        x, y, w, h = pos[n["id"]]
        d = ' direction="rtl" unicode-bidi="plaintext"' if has_hebrew(n["label"]) else ""
        out.append(f'<g class="node" data-id="{n["id"]}"><rect x="{x - w / 2:.1f}" y="{y - h / 2:.1f}" width="{w}" height="{h}" rx="6" fill="{FILL}" stroke="{STROKE}" stroke-width="1.5"/>'
                   f'<text x="{x:.1f}" y="{y + 5:.1f}" text-anchor="middle" font-size="14" font-family="Arial,sans-serif" fill="{TEXT}"{d}>{escape(n["label"])}</text></g>')
    out.append("</svg>\n")
    return "\n".join(out).encode("utf-8")


def _mq(s: str) -> str:
    return s.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;").replace("\n", " ").replace("\r", " ")


def render_mermaid(g: dict) -> bytes:
    lines: list[str] = []
    if g["layout"] == "mindmap":
        lines.append("mindmap")
        for n in g["nodes"]:
            lines.append("  " * (n["depth"] + 1) + f'{n["id"]}["{_mq(n["label"])}"]')
    else:
        lines.append(f"flowchart {g['direction']}")
        for n in g["nodes"]:
            lines.append(f'  {n["id"]}["{_mq(n["label"])}"]')
        for e in g["edges"]:
            lab = f'|"{_mq(e["label"])}"|' if e.get("label") else ""
            lines.append(f'  {e["from"]} -->{lab} {e["to"]}')
    return ("\n".join(lines) + "\n").encode("utf-8")
