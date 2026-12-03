"""Markdown renderer. Text is escaped so untrusted content cannot inject raw HTML, links or table structure."""
from __future__ import annotations

import json
import re

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#|~])")


def esc(s: str) -> str:
    return _MD_SPECIAL.sub(r"\\\1", str(s).replace("\r", "")).replace("\n", " ")


_TRIGGER = ("=", "+", "-", "@", chr(9), chr(13))
_NUMERIC = re.compile(r"[+-]?\d+(?:[.,]\d+)?")


def neutralize_cell(c) -> str:
    """Table cells in Markdown/HTML artifacts get the same formula-injection protection as XLSX: text that a spreadsheet would
    read as a formula (leading = + - @ TAB CR) gets a single-quote prefix. Plain signed numbers are left alone."""
    t = str(c)
    return "'" + t if t.startswith(_TRIGGER) and not _NUMERIC.fullmatch(t.strip()) else t


def _cell(c) -> str:
    return esc(neutralize_cell(c))  # esc() already backslash-escapes '|'; escaping twice would leave a bare pipe (table-structure injection)


def render_md(doc: dict, cfg: dict) -> bytes:
    out = [f"---\ntitle: {json.dumps(doc['title'], ensure_ascii=False)}\nlanguage: {doc['language']}\ndirection: {doc['direction']}\n---\n", f"# {esc(doc['title'])}\n"]
    if doc.get("subtitle"):
        out.append(f"*{esc(doc['subtitle'])}*\n")
    for b in doc["blocks"]:
        t = b["type"]
        if t == "heading":
            out.append(f"{'#' * min(6, b['level'] + 1)} {esc(b['text'])}\n")
        elif t == "paragraph":
            out.append(esc(b["text"]) + "\n")
        elif t == "bullets":
            out.append("\n".join(f"- {esc(i)}" for i in b["items"]) + "\n")
        elif t == "numbered":
            out.append("\n".join(f"{n}. {esc(i)}" for n, i in enumerate(b["items"], 1)) + "\n")
        elif t == "table":
            if b.get("caption"):
                out.append(f"**{esc(b['caption'])}**\n")
            out.append("| " + " | ".join(_cell(h) for h in b["header"]) + " |")
            out.append("| " + " | ".join("---" for _ in b["header"]) + " |")
            out.extend("| " + " | ".join(_cell(c) for c in r) + " |" for r in b["rows"])
            out.append("")
        elif t == "code":
            fence = "```"
            while fence in b["text"]:
                fence += "`"
            out.append(f"{fence}\n{b['text']}\n{fence}\n")
        elif t == "quote":
            out.append(f"> {esc(b['text'])}\n")
        elif t in ("kpi", "bars"):
            if b.get("title"):
                out.append(f"**{esc(b['title'])}**\n")
            out.append("\n".join(f"- {esc(i['label'])}: {esc(i['value'])}" for i in b["items"]) + "\n")
        elif t == "citations":
            out.append("\n".join(f"{n}. \\[{esc(i['id'])}\\] {esc(i['text'])}" for n, i in enumerate(b["items"], 1)) + "\n")
        elif t == "html":
            from .sanitize import sanitize_html
            from html.parser import HTMLParser

            class _T(HTMLParser):
                def __init__(self):
                    super().__init__(convert_charrefs=True)
                    self.t: list[str] = []

                def handle_data(self, d):
                    self.t.append(d)
            clean, _ = sanitize_html(b["content"])
            p = _T()
            p.feed(clean)
            out.append(esc(" ".join(p.t).strip()) + "\n")  # raw HTML is never emitted into Markdown; only its text
        elif t == "pagebreak":
            out.append("---\n")
    return ("\n".join(out).rstrip() + "\n").encode("utf-8")
