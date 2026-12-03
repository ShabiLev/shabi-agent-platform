"""PPTX renderer (python-pptx), 16:9. RTL: paragraph rtl="1" + right alignment + he-IL language on runs."""
from __future__ import annotations

import io
from datetime import datetime

from .paths import normalize_zip
from .types import require

W_IN, H_IN = 13.333, 7.5


def _fill(tf, lines: list[str], rtl: bool, size: int, bullet_prefix: str = "") -> None:
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt
    tf.clear()
    tf.word_wrap = True
    for n, line in enumerate(lines):
        p = tf.paragraphs[0] if n == 0 else tf.add_paragraph()
        r = p.add_run()
        r.text = bullet_prefix + line
        r.font.size = Pt(size)
        if rtl:
            p._p.get_or_add_pPr().set("rtl", "1")
            p.alignment = PP_ALIGN.RIGHT
            r._r.get_or_add_rPr().set("lang", "he-IL")


def render_pptx(deck: dict, cfg: dict, created: datetime) -> bytes:
    require("pptx", "lxml")
    from pptx import Presentation
    from pptx.util import Inches, Pt

    rtl = deck["direction"] == "rtl"
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W_IN), Inches(H_IN)
    L, TW = Inches(0.6), Inches(W_IN - 1.2)

    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.left, s.shapes.title.top, s.shapes.title.width, s.shapes.title.height = L, Inches(2.2), TW, Inches(1.5)
    _fill(s.shapes.title.text_frame, [deck["title"]], rtl, 40)
    sub = s.placeholders[1]
    sub.left, sub.top, sub.width, sub.height = L, Inches(3.9), TW, Inches(1.2)
    if deck.get("subtitle") or deck.get("author"):
        _fill(sub.text_frame, [deck.get("subtitle") or deck.get("author")], rtl, 22)
    else:
        sub._element.getparent().remove(sub._element)

    for sl in deck["slides"]:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        t, body = s.shapes.title, s.placeholders[1]
        t.left, t.top, t.width, t.height = L, Inches(0.4), TW, Inches(1.2)
        body.left, body.top, body.width, body.height = L, Inches(1.8), TW, Inches(4.6)
        _fill(t.text_frame, [sl["title"]], rtl, 32)
        bullets = sl["bullets"]
        if bullets:
            _fill(body.text_frame, bullets, rtl, 24 if len(bullets) <= 6 else 18)
        else:
            body._element.getparent().remove(body._element)
        if sl["sources"]:
            tb = s.shapes.add_textbox(L, Inches(6.6), TW, Inches(0.7))
            _fill(tb.text_frame, ["Sources: " + "; ".join(sl["sources"]) if not rtl else "מקורות: " + "; ".join(sl["sources"])], rtl, 12)
        if sl["notes"]:
            s.notes_slide.notes_text_frame.text = sl["notes"]

    cp = prs.core_properties
    cp.title, cp.author, cp.last_modified_by = deck["title"], deck.get("author") or "shabi-agent-platform", "shabi-agent-platform"
    cp.language = "he-IL" if rtl else "en-US"
    cp.created = cp.modified = created.replace(tzinfo=None)
    cp.revision = 1
    buf = io.BytesIO()
    prs.save(buf)
    return normalize_zip(buf.getvalue())
