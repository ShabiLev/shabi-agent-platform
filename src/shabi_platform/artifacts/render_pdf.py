"""PDF renderer (reportlab). Hebrew: reportlab has no bidi engine, so RTL lines are wrapped in logical order and then
visually reordered here (see ``visual_rtl``); the text is stored in visual order, so extraction returns visual order.
A Hebrew-capable TrueType font is required (SHABI_ARTIFACT_FONT or a common system font); without one the render is NOT_AVAILABLE."""
from __future__ import annotations

import io
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .types import NotAvailable, require

_MIRROR = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "<": ">", ">": "<"}
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\david.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
]


# ReportLab writes the trailer /ID as an md5 digest in hex (``[<32 hex><32 hex>]``): a 32-hex value is exactly what a leaked hash/secret
# looks like, so the egress scanner cannot tell the two apart. The engine therefore writes a fixed, human-readable, non-secret-shaped ID.
PDF_TRAILER_ID = b"/ID [(shabi-agent-platform-pdf)(shabi-agent-platform-pdf)]\n"
_RL_TRAILER_ID = re.compile(rb"/ID\s*\[\s*<[0-9A-Fa-f]{32}>\s*<[0-9A-Fa-f]{32}>\s*\]\s*(?:%[^\r\n]*[\r\n]+)?")


def _plain_trailer_id(pdf: bytes) -> bytes:
    """Replace ReportLab's hex /ID (in the trailer, after the xref offset it never affects) with ``PDF_TRAILER_ID``; fail loudly if absent."""
    out, n = _RL_TRAILER_ID.subn(lambda _m: PDF_TRAILER_ID, pdf)
    if n != 1:
        raise RuntimeError(f"expected exactly one ReportLab trailer /ID, found {n}")
    return out


def find_font() -> str | None:
    env = os.environ.get("SHABI_ARTIFACT_FONT")
    for c in ([env] if env else []) + FONT_CANDIDATES:
        if c and Path(c).is_file():
            return c
    return None


def _dir(ch: str) -> str:
    c = unicodedata.bidirectional(ch)
    if c in ("R", "AL"):
        return "R"
    if c in ("L", "EN", "AN"):
        return "L"
    return "N"


def visual_rtl(text: str) -> str:
    """Reorder one logical line for left-to-right rendering of an RTL paragraph (simplified UBA: strong runs, digits stay LTR)."""
    if not text:
        return text
    dirs = [_dir(c) for c in text]
    cls = [unicodedata.bidirectional(c) for c in text]
    n = len(text)
    i = 0
    while i < n:
        if dirs[i] != "N":
            i += 1
            continue
        j = i
        while j < n and dirs[j] == "N":
            j += 1
        before = dirs[i - 1] if i > 0 else "R"
        after = dirs[j] if j < n else "R"
        # separators inside a number (1,234.5) stay with the digits
        if i > 0 and j < n and cls[i - 1] == "EN" and cls[j] == "EN" and all(cls[k] in ("CS", "ES", "ET") for k in range(i, j)):
            fill = "L"
        else:
            fill = before if before == after else "R"
        for k in range(i, j):
            dirs[k] = fill
        i = j
    runs: list[tuple[str, str]] = []
    for ch, d in zip(text, dirs):
        if runs and runs[-1][0] == d:
            runs[-1] = (d, runs[-1][1] + ch)
        else:
            runs.append((d, ch))
    out = []
    for d, s in reversed(runs):
        out.append("".join(_MIRROR.get(c, c) for c in reversed(s)) if d == "R" else s)
    return "".join(out)


_registered: dict[str, str] = {}


def _font_name(path: str | None) -> str:
    if not path:
        return "Helvetica"
    if path not in _registered:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        name = f"ShabiBody{len(_registered)}"
        pdfmetrics.registerFont(TTFont(name, path))
        _registered[path] = name
    return _registered[path]


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = word if not cur else cur + " " + word
            if cur and stringWidth(cand, font, size) > width:
                lines.append(cur)
                cur = word
            else:
                cur = cand
        lines.append(cur)
    return lines


def render_pdf(doc: dict, cfg: dict, created: datetime) -> bytes:
    require("reportlab")
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    rtl = doc["direction"] == "rtl"
    fpath = find_font()
    if rtl and not fpath:
        raise NotAvailable("NOT_AVAILABLE: no Hebrew-capable TrueType font found (set SHABI_ARTIFACT_FONT to a .ttf with Hebrew glyphs); Hebrew PDF was not produced")
    font = _font_name(fpath)
    align = TA_RIGHT if rtl else TA_LEFT
    text_w = A4[0] - 4 * cm

    def style(size: float, lead: float | None = None, **kw) -> ParagraphStyle:
        return ParagraphStyle(f"s{size}{len(kw)}", fontName=font, fontSize=size, leading=lead or size * 1.35, alignment=align, textColor=colors.black, **kw)

    body = style(11)

    def para(text: str, st: ParagraphStyle, width: float = text_w, prefix: str = "") -> list:
        text = prefix + text
        if rtl:
            return [Paragraph(escape(visual_rtl(line)) or "&nbsp;", st) for line in wrap(text, font, st.fontSize, width)]
        return [Paragraph(escape(text).replace("\n", "<br/>") or "&nbsp;", st)]

    flow: list = []
    flow += para(doc["title"], style(22, spaceAfter=10))
    if doc.get("subtitle"):
        flow += para(doc["subtitle"], style(13, spaceAfter=10))
    for b in doc["blocks"]:
        k = b["type"]
        if k == "heading":
            flow += para(b["text"], style({1: 17, 2: 14, 3: 12.5, 4: 11.5}[b["level"]], spaceBefore=10, spaceAfter=4))
        elif k == "paragraph":
            flow += para(b["text"], style(11, spaceAfter=6))
        elif k in ("bullets", "numbered"):
            for n, it in enumerate(b["items"], 1):
                flow += para(it, style(11, leftIndent=0, spaceAfter=2), prefix=("• " if k == "bullets" else f"{n}. "))
        elif k == "quote":
            flow += para(b["text"], style(11, leftIndent=0 if rtl else 14, rightIndent=14 if rtl else 0, textColor=colors.HexColor("#333333"), spaceAfter=6))
        elif k == "code":
            for line in b["text"].split("\n"):
                flow.append(Paragraph(escape(line) or "&nbsp;", ParagraphStyle("code", fontName=font, fontSize=9, leading=11, alignment=TA_LEFT)))
            flow.append(Spacer(1, 6))
        elif k in ("table", "kpi", "bars"):
            if k == "table":
                header, rows, cap = b["header"], b["rows"], b.get("caption")
            else:
                header, rows, cap = ["Label" if not rtl else "תווית", "Value" if not rtl else "ערך"], [[i["label"], i["value"]] for i in b["items"]], b.get("title")
            if cap:
                flow += para(cap, style(10.5, spaceAfter=3))
            ncol = len(header)
            cw = text_w / ncol
            cs = style(9.5, 12)
            order = list(reversed(range(ncol))) if rtl else list(range(ncol))
            data = [[para(str(header[c]), cs, cw - 10) for c in order]] + [[para(str(r[c]), cs, cw - 10) for c in order] for r in rows]
            t = Table(data, colWidths=[cw] * ncol, repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#555555")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EDF2")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            flow += [t, Spacer(1, 8)]
        elif k == "citations":
            for it in b["items"]:
                flow += para(f"[{it['id']}] {it['text']}", style(10, spaceAfter=2))
        elif k == "html":
            import re
            from .sanitize import sanitize_html
            clean, _ = sanitize_html(b["content"])
            import html as _h
            flow += para(_h.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", clean)).strip()), style(11, spaceAfter=6))
        elif k == "pagebreak":
            flow.append(PageBreak())

    def footer(canvas, d):
        canvas.setFont(font, 9)
        canvas.drawCentredString(A4[0] / 2, 1.2 * cm, str(d.page))

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm, title=doc["title"],
                      author=doc.get("author") or "shabi-agent-platform", creator="shabi_platform.artifacts", subject=doc.get("subtitle") or "",
                      invariant=1, initialFontName=font).build(flow, onFirstPage=footer, onLaterPages=footer)
    return _plain_trailer_id(buf.getvalue())
