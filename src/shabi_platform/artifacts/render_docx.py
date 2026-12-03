"""DOCX renderer (python-docx). RTL: paragraph w:bidi, run w:rtl + complex-script font + bidi language, table w:bidiVisual, section w:bidi."""
from __future__ import annotations

import io
import re
from datetime import datetime

from .paths import normalize_zip
from .types import require

_TAG = re.compile(r"<[^>]+>")


def _rtl_run(run, rtl: bool) -> None:
    if not rtl:
        return
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    rPr = run._r.get_or_add_rPr()
    fonts = rPr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rPr.insert(0, fonts)
    fonts.set(qn("w:cs"), "Arial")
    rPr.append(OxmlElement("w:rtl"))
    lang = OxmlElement("w:lang")
    lang.set(qn("w:bidi"), "he-IL")
    rPr.append(lang)


def _para(container, text: str, rtl: bool, style: str | None = None):
    from docx.oxml import OxmlElement
    p = container.add_paragraph(style=style) if style else container.add_paragraph()
    if rtl:
        p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))  # pPr holds only pStyle so far: schema order preserved
    r = p.add_run(text)
    _rtl_run(r, rtl)
    return p


def render_docx(doc: dict, cfg: dict, created: datetime) -> bytes:
    require("docx", "lxml")
    from docx import Document
    from docx.enum.text import WD_BREAK  # noqa: F401
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    rtl = doc["direction"] == "rtl"
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    if rtl:
        grid = sec._sectPr.find(qn("w:docGrid"))
        bidi = OxmlElement("w:bidi")
        if grid is not None:
            grid.addprevious(bidi)
        else:
            sec._sectPr.append(bidi)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(11)
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:cs"), "Arial")

    t = d.add_heading(level=0)
    if rtl:
        t._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
    _rtl_run(t.add_run(doc["title"]), rtl)
    if doc.get("subtitle"):
        _para(d, doc["subtitle"], rtl)

    for b in doc["blocks"]:
        k = b["type"]
        if k == "heading":
            h = d.add_heading(level=b["level"])
            if rtl:
                h._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
            _rtl_run(h.add_run(b["text"]), rtl)
        elif k == "paragraph":
            _para(d, b["text"], rtl)
        elif k in ("bullets", "numbered"):
            for i in b["items"]:
                _para(d, i, rtl, "List Bullet" if k == "bullets" else "List Number")
        elif k == "quote":
            _para(d, b["text"], rtl, "Quote")
        elif k == "code":
            p = d.add_paragraph()
            r = p.add_run(b["text"])
            r.font.name, r.font.size = "Consolas", Pt(9)
        elif k in ("table", "kpi", "bars"):
            if k == "table":
                header, rows, cap = b["header"], b["rows"], b.get("caption")
            else:
                header, rows, cap = ["Label" if not rtl else "תווית", "Value" if not rtl else "ערך"], [[i["label"], i["value"]] for i in b["items"]], b.get("title")
            if cap:
                _para(d, cap, rtl)
            tbl = d.add_table(rows=1 + len(rows), cols=len(header), style="Table Grid")
            if rtl:
                tblPr = tbl._tbl.tblPr
                bv = OxmlElement("w:bidiVisual")
                style_el = tblPr.find(qn("w:tblStyle"))
                if style_el is not None:
                    style_el.addnext(bv)
                else:
                    tblPr.insert(0, bv)
            for ci, hname in enumerate(header):
                cell = tbl.rows[0].cells[ci]
                cell.text = ""
                p = cell.paragraphs[0]
                if rtl:
                    p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
                r = p.add_run(str(hname))
                r.bold = True
                _rtl_run(r, rtl)
            tbl.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            for ri, row in enumerate(rows, 1):
                for ci, v in enumerate(row):
                    cell = tbl.rows[ri].cells[ci]
                    cell.text = ""
                    p = cell.paragraphs[0]
                    if rtl:
                        p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
                    _rtl_run(p.add_run(str(v)), rtl)
            d.add_paragraph()
        elif k == "citations":
            for it in b["items"]:
                _para(d, f"[{it['id']}] {it['text']}", rtl)
        elif k == "html":
            from .sanitize import sanitize_html
            clean, _ = sanitize_html(b["content"])
            txt = re.sub(r"\s+", " ", _TAG.sub(" ", clean)).strip()
            import html as _h
            _para(d, _h.unescape(txt), rtl)
        elif k == "pagebreak":
            d.add_page_break()

    cp = d.core_properties
    cp.title, cp.author, cp.last_modified_by = doc["title"], doc.get("author") or "shabi-agent-platform", "shabi-agent-platform"
    cp.language = "he-IL" if rtl else "en-US"
    cp.created = cp.modified = created.replace(tzinfo=None)
    cp.revision = 1
    buf = io.BytesIO()
    d.save(buf)
    return normalize_zip(buf.getvalue())
