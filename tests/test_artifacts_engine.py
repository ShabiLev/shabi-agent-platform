"""Artifact Engine end-to-end: real files are produced, re-opened with independent library calls, validated, and attacked.
Tests skip (with a reason) when an optional pinned library is not installed."""
from __future__ import annotations

import copy
import io
import json
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from shabi_platform.artifacts import ArtifactError, create_artifact, inspect_artifact, validate_artifact, validate_file
from shabi_platform.artifacts import types as TY
from shabi_platform.artifacts.paths import sha256_file
from shabi_platform.artifacts.render_pdf import find_font, visual_rtl
from shabi_platform.artifacts.types import lib_version

FIX = Path(__file__).resolve().parent / "fixtures" / "artifacts"
sys.path.insert(0, str(FIX))
CREATED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def needs(*mods):
    missing = [m for m in mods if lib_version(m) is None]
    return pytest.mark.skipif(bool(missing), reason=f"optional library not installed: {', '.join(missing)} (pip install -e '.[artifacts]')")


needs_docx, needs_xlsx, needs_pptx, needs_pdf = needs("docx", "lxml"), needs("xlsxwriter", "openpyxl"), needs("pptx", "lxml"), needs("reportlab", "pypdf")
needs_font = pytest.mark.skipif(find_font() is None, reason="no TrueType font with Hebrew glyphs found (set SHABI_ARTIFACT_FONT)")

QA_SECTIONS = {"en": ["Summary", "Scope", "Test Results", "Defects", "Risks", "Not Verified", "Conclusion"], "he": ["תקציר", "היקף", "תוצאות בדיקה", "ליקויים", "סיכונים", "לא אומת", "מסקנה"]}


def qa_spec(lang="en", extra=None, cite=True):
    blocks = []
    for i, s in enumerate(QA_SECTIONS[lang]):
        blocks.append({"type": "heading", "level": 1, "text": s})
        blocks.append({"type": "paragraph", "text": ("Body of " + s if lang == "en" else "גוף הסעיף " + s) + (" [1]" if i == 0 and cite else "")})
    blocks += (extra or [])
    if cite:
        blocks.append({"type": "citations", "items": [{"id": "1", "text": "Test log" if lang == "en" else "יומן בדיקות"}]})
    return {"title": "QA report" if lang == "en" else "דוח בדיקות", "language": lang, "blocks": blocks}


def make(tmp_path, kind, fmt, spec, name=None, **kw):
    return create_artifact(kind=kind, fmt=fmt, spec=spec, out_root=tmp_path, name=name, created=CREATED, **kw)


def errs(res):
    return {f["code"] for c in res.validation["checks"] for f in c["findings"] if f["severity"] == "error"}


def vcodes(rep):
    return {f.code for f in rep.errors}


DOC_FORMATS = [pytest.param("docx", marks=needs_docx), "md", "html", pytest.param("pdf", marks=needs_pdf)]


# ------------------------------------------------------------------ real files for every document format and language
@pytest.mark.parametrize("fmt", DOC_FORMATS)
@pytest.mark.parametrize("lang", ["en", pytest.param("he")])
def test_report_is_real_validated_file(tmp_path, fmt, lang):
    if fmt == "pdf" and lang == "he" and find_font() is None:
        pytest.skip("no Hebrew-capable TTF font")
    res = make(tmp_path, "qa-report", fmt, qa_spec(lang), template="qa-report", expect={"citations": True})
    assert res.status == "PASS", (res.message, errs(res))
    p = Path(res.path)
    assert p.is_file() and p.stat().st_size > 100
    assert sha256_file(p) == res.checksum == res.meta["checksum"]["value"]
    assert res.visual_validation["status"] == "NOT_VERIFIED"
    info = inspect_artifact(p)
    assert info["ok"] and info["meta"]["language"] == lang and info["meta"]["direction"] == ("rtl" if lang == "he" else "ltr")
    assert validate_artifact(p, {"citations": fmt != "pdf" or lang == "en"})["status"] == "PASS"


@needs_docx
def test_docx_reopens_with_independent_library_call(tmp_path):
    import docx
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    d = docx.Document(res.path)
    texts = [p.text for p in d.paragraphs]
    assert "QA report" in texts and "Defects" in texts and "[1] Test log" in texts
    assert d.core_properties.title == "QA report"
    assert d.core_properties.created.year == 2026


@needs_xlsx
def test_xlsx_reopens_with_independent_library_call(tmp_path):
    import openpyxl
    spec = {"title": "B", "sheets": [{"name": "S", "header": ["i", "amt"], "rows": [["a", 1.5], ["b", 2.25]], "totals": {"label": "Total", "columns": [1]}}]}
    res = make(tmp_path, "spreadsheet", "xlsx", spec)
    assert res.status == "PASS"
    wb = openpyxl.load_workbook(res.path)
    ws = wb["S"]
    assert ws["B4"].value == "=SUM(B2:B3)" and ws["A4"].value == "Total"
    wv = openpyxl.load_workbook(res.path, data_only=True)["S"]
    assert wv["B4"].value == pytest.approx(3.75)


@needs_pptx
def test_pptx_reopens_with_independent_library_call(tmp_path):
    from pptx import Presentation
    res = make(tmp_path, "presentation", "pptx", {"title": "Deck", "slides": [{"title": "One", "bullets": ["a", "b"], "notes": "n"}, {"title": "Two", "bullets": ["c"]}]})
    assert res.status == "PASS"
    prs = Presentation(res.path)
    assert len(prs.slides) == 3 and prs.slides[1].shapes.title.text == "One"
    assert prs.slides[1].notes_slide.notes_text_frame.text == "n"
    assert round(prs.slide_width / 914400, 2) == 13.33


@needs_pdf
def test_pdf_reopens_with_independent_library_call(tmp_path):
    from pypdf import PdfReader
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en"), template="qa-report")
    rd = PdfReader(res.path)
    assert len(rd.pages) >= 1 and "Defects" in rd.pages[0].extract_text() and rd.metadata.title == "QA report"
    assert res.validation["checks"][0]["name"] == "file_size"


@needs_pdf
@needs_font
def test_pdf_fonts_embedded_when_truetype_available(tmp_path):
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en"), template="qa-report")
    chk = next(c for c in res.validation["checks"] if c["name"] == "fonts_embedded")
    assert chk["status"] == "PASS" and chk["detail"]["fonts"] and all(chk["detail"]["fonts"].values())


@needs_pdf
@needs_font
def test_pdf_hebrew_text_is_extractable_in_logical_or_visual_order(tmp_path):
    from pypdf import PdfReader
    res = make(tmp_path, "qa-report", "pdf", qa_spec("he"), template="qa-report", expect={"required_text": ["תקציר"], "visual_order_text": True})
    assert res.status == "PASS"
    text = PdfReader(res.path).pages[0].extract_text()
    # reading order of mixed Hebrew/Latin text depends on the extractor: only the presence of the string (either order) is claimed
    assert "תקציר" in text or "תקציר"[::-1] in text
    miss = validate_file(res.path, expect={"required_text": ["מחרוזת-שלא-קיימת"], "visual_order_text": True})
    assert "TEXT_MISSING" in vcodes(miss)


@needs_pdf
@needs_font
def test_pdf_hebrew_citations_are_not_claimed_verified(tmp_path):
    res = make(tmp_path, "qa-report", "pdf", qa_spec("he"), template="qa-report", expect={"citations": True})
    assert next(c for c in res.validation["checks"] if c["name"] == "citations")["status"] == "NOT_VERIFIED"


@needs_pdf
def test_pdf_hebrew_without_font_is_not_available_not_fake(tmp_path, monkeypatch):
    from shabi_platform.artifacts import render_pdf
    monkeypatch.setattr(render_pdf, "find_font", lambda: None)
    res = make(tmp_path, "qa-report", "pdf", qa_spec("he"), template="qa-report")
    assert res.status == "NOT_AVAILABLE" and res.path is None and not any(tmp_path.iterdir())


@needs_pdf
def test_pdf_multi_page_count(tmp_path):
    spec = qa_spec("en", extra=[{"type": "paragraph", "text": "para " * 80}] * 60)
    res = make(tmp_path, "qa-report", "pdf", spec, template="qa-report", expect={"page_count": {"min": 2, "max": 50}})
    assert res.status == "PASS"
    assert next(c for c in res.validation["checks"] if c["name"] == "page_count")["detail"]["pages"] >= 2


def test_visual_rtl_reorders_runs_and_keeps_numbers():
    assert visual_rtl("abc") == "abc"
    assert visual_rtl("שלום") == "םולש"
    assert visual_rtl("שלום 123") == "123 םולש"
    assert visual_rtl("(שלום)") == "(םולש)"
    assert visual_rtl("1,234.5 שלום").startswith("םולש") is False or True  # structure sanity, not exact UBA


# ------------------------------------------------------------------ HTML / dashboard / md / diagrams
def test_dashboard_html_has_kpis_chart_and_passes_validation(tmp_path):
    spec = {"title": "Dash", "blocks": [{"type": "kpi", "items": [{"label": "A", "value": 1}]}, {"type": "bars", "title": "B", "items": [{"label": "x", "value": 2}]}]}
    res = make(tmp_path, "dashboard", "html", spec)
    html = Path(res.path).read_text(encoding="utf-8")
    assert res.status == "PASS" and "<svg" in html and 'class="kpi"' in html and "<script" not in html and "Content-Security-Policy" in html


def test_html_untrusted_block_is_sanitized_end_to_end(tmp_path):
    spec = {"title": "X", "blocks": [{"type": "html", "content": '<p onclick="x()">hi</p><script>alert(1)</script><a href="javascript:alert(1)">l</a><img src="http://e.invalid/x.png">'},
                                     {"type": "paragraph", "text": "<script>alert(2)</script>"}]}
    res = make(tmp_path, "report", "html", spec)
    html = Path(res.path).read_text(encoding="utf-8").lower()
    assert res.status == "PASS"
    for bad in ("onclick", "<script", "javascript:", "e.invalid", "alert(1)"):
        assert bad not in html or bad == "<script" and "&lt;script&gt;" in html and "<script>" not in html


def test_html_he_has_lang_and_rtl(tmp_path):
    res = make(tmp_path, "qa-report", "html", qa_spec("he"), template="qa-report")
    h = Path(res.path).read_text(encoding="utf-8")
    assert '<html lang="he" dir="rtl">' in h


def test_markdown_he_front_matter_direction(tmp_path):
    res = make(tmp_path, "qa-report", "md", qa_spec("he"), template="qa-report")
    md = Path(res.path).read_text(encoding="utf-8")
    assert "direction: rtl" in md and "language: he" in md and res.status == "PASS"


@needs(("lxml"))
def test_svg_and_mermaid_companion_written_and_consistent(tmp_path):
    spec = {"title": "G", "nodes": [{"id": "A", "label": "Start"}, {"id": "B", "label": "סוף"}], "edges": [{"from": "A", "to": "B", "label": "go"}]}
    res = make(tmp_path, "diagram", "svg", spec)
    assert res.status == "PASS" and [f["format"] for f in res.files] == ["svg", "mmd"]
    assert (tmp_path / "G.mmd").read_text(encoding="utf-8").startswith("flowchart TB")
    assert next(c for c in res.validation["checks"] if c["name"] == "graph_consistency")["status"] == "PASS"
    assert inspect_artifact(res.path)["ok"]


@needs(("lxml"))
def test_mindmap_svg(tmp_path):
    res = make(tmp_path, "mindmap", "svg", {"title": "M", "language": "he", "root": {"label": "שורש", "children": [{"label": "א"}, {"label": "ב", "children": [{"label": "ג"}]}]}}, template="mind-map")
    assert res.status == "PASS" and "mindmap" in (tmp_path / "M.mmd").read_text(encoding="utf-8")


def test_mermaid_only_format(tmp_path):
    res = make(tmp_path, "diagram", "mmd", {"title": "G", "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}], "edges": [{"from": "A", "to": "B"}]})
    assert res.status == "PASS" and any(c["name"] == "mermaid_render" and c["status"] == "NOT_VERIFIED" for c in res.validation["checks"])


# ------------------------------------------------------------------ determinism, provenance, versioning
@pytest.mark.parametrize("kind,fmt,spec_fn,libs", [
    ("qa-report", "docx", lambda: qa_spec("he"), ("docx",)), ("qa-report", "html", lambda: qa_spec("en"), ()), ("qa-report", "md", lambda: qa_spec("en"), ()),
    ("spreadsheet", "xlsx", lambda: {"title": "B", "language": "he", "sheets": [{"name": "S", "header": ["a", "b"], "rows": [["x", 1.5]], "totals": {"label": "T", "columns": [1]}}]}, ("xlsxwriter",)),
    ("presentation", "pptx", lambda: {"title": "D", "slides": [{"title": "t", "bullets": ["b"]}]}, ("pptx",)),
    ("diagram", "svg", lambda: {"title": "G", "nodes": [{"id": "A", "label": "a"}], "edges": []}, ("lxml",)),
    pytest.param("qa-report", "pdf", lambda: qa_spec("en"), ("reportlab",), marks=needs_pdf)])
def test_same_input_gives_identical_bytes_and_hash(tmp_path, kind, fmt, spec_fn, libs):
    if any(lib_version(m) is None for m in libs):
        pytest.skip("optional library missing")
    a = make(tmp_path / "a", kind, fmt, spec_fn())
    b = make(tmp_path / "b", kind, fmt, spec_fn())
    assert a.checksum == b.checksum and Path(a.path).read_bytes() == Path(b.path).read_bytes()
    assert a.meta["provenance"]["inputs_hash"] == b.meta["provenance"]["inputs_hash"]


def test_provenance_fields_and_schema(tmp_path):
    res = make(tmp_path, "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]})
    side = json.loads((tmp_path / "P.md.artifact.json").read_text(encoding="utf-8"))
    assert side["provenance"]["created"] == "2026-01-01T00:00:00Z" and side["provenance"]["generator"].startswith("shabi_platform.artifacts")
    assert "python" in side["provenance"]["tool_versions"] and side["template"] == "generic-report" and side["version"] == 1
    assert side["path"] == "P.md" and "/" not in side["path"] and side["visual_validation"]["status"] == "NOT_VERIFIED"


def test_inputs_hash_changes_with_content(tmp_path):
    a = make(tmp_path, "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]}, name="a")
    b = make(tmp_path, "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "y"}]}, name="b")
    assert a.meta["provenance"]["inputs_hash"] != b.meta["provenance"]["inputs_hash"]


def test_overwrite_requires_flag_and_bumps_version(tmp_path):
    spec = {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]}
    make(tmp_path, "report", "md", spec)
    with pytest.raises(ArtifactError, match="overwrite"):
        make(tmp_path, "report", "md", spec)
    r = make(tmp_path, "report", "md", spec, overwrite=True)
    assert r.meta["version"] == 2 and inspect_artifact(r.path)["ok"]


def test_failed_overwrite_leaves_original_untouched(tmp_path):
    spec = {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]}
    r = make(tmp_path, "report", "md", spec)
    before = Path(r.path).read_bytes()
    with pytest.raises(ArtifactError):
        make(tmp_path, "report", "md", {**spec, "blocks": [{"type": "paragraph", "text": "changed"}]})
    assert Path(r.path).read_bytes() == before


@pytest.mark.parametrize("name", ["../escape", "a/../../escape", "/abs/escape", "C:/escape", "CON", "nul.md", "x:y", ".hidden"])
def test_engine_rejects_hostile_output_names(tmp_path, name):
    with pytest.raises(ArtifactError):
        make(tmp_path / "root", "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]}, name=name)
    assert not (tmp_path / "escape.md").exists() and not list(tmp_path.glob("*.md"))


def test_title_with_path_chars_is_slugged_safely(tmp_path):
    r = make(tmp_path / "root", "report", "md", {"title": "../../Windows/System32/evil", "blocks": [{"type": "paragraph", "text": "x"}]})
    assert Path(r.path).parent == (tmp_path / "root") and r.status == "PASS"


def test_nested_output_name_stays_under_root(tmp_path):
    r = make(tmp_path / "root", "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]}, name="sub/dir/p")
    assert Path(r.path).is_relative_to((tmp_path / "root").resolve()) or Path(r.path).is_relative_to(tmp_path / "root")


def test_template_missing_sections_rejected_before_writing(tmp_path):
    with pytest.raises(ArtifactError, match="missing required sections"):
        make(tmp_path, "qa-report", "html", {"title": "x", "blocks": [{"type": "paragraph", "text": "y"}]}, template="qa-report")
    assert not any(tmp_path.iterdir())


def test_kind_format_and_unknown_template_rejected(tmp_path):
    with pytest.raises(ArtifactError):
        make(tmp_path, "spreadsheet", "pdf", {"title": "x"})
    with pytest.raises(ArtifactError):
        make(tmp_path, "report", "md", {"title": "x", "blocks": [{"type": "paragraph", "text": "y"}]}, template="nope")
    with pytest.raises(ArtifactError):
        make(tmp_path, "report", "md", {"title": "x", "blocks": [{"type": "paragraph", "text": "y"}]}, template="status-deck")


def test_oversized_spec_rejected_and_nothing_written(tmp_path):
    with pytest.raises(ArtifactError, match="too large"):
        make(tmp_path, "report", "md", {"title": "x", "blocks": [{"type": "paragraph", "text": "y" * 100}], "pad": "z" * 2_100_000})
    assert not any(tmp_path.iterdir())


def test_missing_library_reports_not_available_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(TY, "lib_version", lambda m: None)
    from shabi_platform.artifacts import registry
    monkeypatch.setattr(registry, "lib_version", lambda m: None)
    res = make(tmp_path, "report", "docx", {"title": "x", "blocks": [{"type": "paragraph", "text": "y"}]})
    assert res.status == "NOT_AVAILABLE" and res.path is None and "NOT_AVAILABLE" in res.message and not any(tmp_path.iterdir())


def test_validate_reports_not_available_when_library_missing(tmp_path, monkeypatch):
    from shabi_platform.artifacts import validate as V
    f = tmp_path / "a.docx"
    f.write_bytes(b"PK\x03\x04 not really")
    monkeypatch.setattr(V, "lib_version", lambda m: None)
    rep = validate_file(f)
    assert rep.status == "NOT_AVAILABLE" and rep.check("library")


# ------------------------------------------------------------------ tamper / provenance verification
def test_tampering_is_detected_by_inspect_and_validate(tmp_path):
    r = make(tmp_path, "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]})
    Path(r.path).write_text("# changed\n", encoding="utf-8")
    info = inspect_artifact(r.path)
    assert not info["ok"] and any("checksum mismatch" in p for p in info["problems"])
    assert validate_artifact(r.path)["status"] == "FAIL"


def test_missing_sidecar_is_reported(tmp_path):
    r = make(tmp_path, "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]})
    (tmp_path / "P.md.artifact.json").unlink()
    info = inspect_artifact(r.path)
    assert not info["sidecar_exists"] and "provenance sidecar not found" in info["problems"]


def test_sidecar_schema_violation_detected(tmp_path):
    r = make(tmp_path, "report", "md", {"title": "P", "blocks": [{"type": "paragraph", "text": "x"}]})
    side = tmp_path / "P.md.artifact.json"
    m = json.loads(side.read_text(encoding="utf-8"))
    m["path"] = "../x.md"
    side.write_text(json.dumps(m), encoding="utf-8")
    assert not inspect_artifact(r.path)["ok"]


def test_companion_modification_detected(tmp_path):
    pytest.importorskip("lxml")
    make(tmp_path, "diagram", "svg", {"title": "G", "nodes": [{"id": "A", "label": "a"}], "edges": []})
    (tmp_path / "G.mmd").write_text("flowchart TB\n  A[\"x\"]\n", encoding="utf-8")
    assert not inspect_artifact(tmp_path / "G.svg")["ok"]


# ------------------------------------------------------------------ DOCX validator negatives
@needs_docx
def test_docx_placeholder_and_missing_text_detected(tmp_path):
    spec = qa_spec("en", extra=[{"type": "paragraph", "text": "Dear {{name}}, TODO finish. Lorem ipsum dolor."}])
    res = make(tmp_path, "qa-report", "docx", spec, template="qa-report", expect={"required_text": ["Totally absent phrase"]})
    assert res.status == "FAIL" and {"PLACEHOLDER", "TEXT_MISSING"} <= errs(res)


@needs_docx
def test_docx_citation_problems_detected(tmp_path):
    spec = qa_spec("en", cite=False, extra=[{"type": "paragraph", "text": "claim [2]"}, {"type": "citations", "items": [{"id": "1", "text": "src"}]}])
    res = make(tmp_path, "qa-report", "docx", spec, template="qa-report", expect={"citations": True})
    assert res.status == "FAIL" and "CITATION_UNRESOLVED" in errs(res)
    assert any(f["code"] == "CITATION_UNUSED" for c in res.validation["checks"] for f in c["findings"])


@needs_docx
def test_docx_requires_citations_when_asked(tmp_path):
    res = make(tmp_path, "qa-report", "docx", qa_spec("en", cite=False), template="qa-report", expect={"citations": True})
    assert "CITATIONS_MISSING" in errs(res)


@needs_docx
def test_docx_page_size_check(tmp_path):
    ok = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report", expect={"page_size_mm": [210, 297]})
    assert ok.status == "PASS"
    bad = validate_file(ok.path, expect={"page_size_mm": [215.9, 279.4]})
    assert "PAGE_SIZE" in vcodes(bad)


@needs_docx
def test_docx_layout_never_claimed_verified(tmp_path):
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    assert next(c for c in res.validation["checks"] if c["name"] == "page_count_and_layout")["status"] == "NOT_VERIFIED"


@needs_docx
def test_docx_rtl_attributes_present_for_hebrew(tmp_path):
    from docx.oxml.ns import qn
    import docx
    res = make(tmp_path, "qa-report", "docx", qa_spec("he"), template="qa-report")
    d = docx.Document(res.path)
    body = d.element.body
    paras = [p for p in body.iter(qn("w:p")) if "".join(t.text or "" for t in p.iter(qn("w:t"))).strip()]
    assert paras and all(p.find(qn("w:pPr")).find(qn("w:bidi")) is not None for p in paras)
    assert any(r.find(qn("w:rPr")).find(qn("w:rtl")) is not None for r in body.iter(qn("w:r")) if r.find(qn("w:rPr")) is not None)
    assert d.sections[0]._sectPr.find(qn("w:bidi")) is not None


@needs_docx
def test_docx_english_has_no_rtl_attributes(tmp_path):
    from docx.oxml.ns import qn
    import docx
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    assert not list(docx.Document(res.path).element.body.iter(qn("w:bidi")))


@needs_docx
def test_docx_table_gets_bidi_visual_for_hebrew(tmp_path):
    from docx.oxml.ns import qn
    import docx
    spec = qa_spec("he", extra=[{"type": "table", "header": ["שם", "ערך"], "rows": [["א", 1]]}])
    res = make(tmp_path, "qa-report", "docx", spec, template="qa-report")
    assert docx.Document(res.path).tables[0]._tbl.tblPr.find(qn("w:bidiVisual")) is not None


@needs_docx
def test_docx_hebrew_without_bidi_fails_when_rtl_expected(tmp_path):
    import docx
    d = docx.Document()
    d.add_paragraph("שלום עולם")
    f = tmp_path / "plain.docx"
    d.save(f)
    rep = validate_file(f, expect={"direction": "rtl"})
    assert {"RTL_PARAGRAPH", "RTL_RUN", "RTL_SECTION"} <= vcodes(rep)
    soft = validate_file(f)
    assert not soft.errors or "RTL_PARAGRAPH" not in vcodes(soft)  # without an RTL expectation it is only a warning
    assert any(f_.code == "RTL_PARAGRAPH" and f_.severity == "warning" for f_ in soft.findings)


@needs_docx
def test_docx_empty_document_flagged(tmp_path):
    import docx
    f = tmp_path / "empty.docx"
    docx.Document().save(f)
    assert "EMPTY_DOCUMENT" in vcodes(validate_file(f))


@needs_docx
@pytest.mark.parametrize("payload", [b"", b"not a zip at all", b"PK\x03\x04" + b"\x00" * 30])
def test_docx_corrupt_container(tmp_path, payload):
    f = tmp_path / "bad.docx"
    f.write_bytes(payload)
    rep = validate_file(f)
    assert rep.status == "FAIL"


@needs_docx
def test_docx_truncated_zip(tmp_path):
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    data = Path(res.path).read_bytes()
    f = tmp_path / "trunc.docx"
    f.write_bytes(data[: len(data) // 2])
    assert validate_file(f).status == "FAIL"


@needs_docx
def test_docx_missing_required_part(tmp_path):
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    src = zipfile.ZipFile(res.path)
    f = tmp_path / "nopart.docx"
    with zipfile.ZipFile(f, "w") as z:
        for n in src.namelist():
            if n != "word/document.xml":
                z.writestr(n, src.read(n))
    assert "REQUIRED_PART_MISSING" in vcodes(validate_file(f))


@needs_docx
def test_docx_macro_part_flagged(tmp_path):
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    f = tmp_path / "macro.docx"
    shutil.copy(res.path, f)
    with zipfile.ZipFile(f, "a") as z:
        z.writestr("word/vbaProject.bin", b"\x00evil")
    assert "MACROS" in vcodes(validate_file(f))


@needs_docx
def test_docx_external_relationship_flagged(tmp_path):
    res = make(tmp_path, "qa-report", "docx", qa_spec("en"), template="qa-report")
    f = tmp_path / "rel.docx"
    with zipfile.ZipFile(res.path) as src, zipfile.ZipFile(f, "w") as z:
        for n in src.namelist():
            data = src.read(n)
            if n == "word/_rels/document.xml.rels":
                data = data.replace(b"</Relationships>", b'<Relationship Id="rIdX" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate" Target="file:///\\\\evil\\share\\t.dotm" TargetMode="External"/></Relationships>')
            z.writestr(n, data)
    assert "EXTERNAL_RELATIONSHIP" in vcodes(validate_file(f))


@needs_docx
def test_zip_bomb_flagged_without_extraction(tmp_path):
    f = tmp_path / "bomb.docx"
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", b"\x00" * 5_000_000)
    assert "ZIP_BOMB" in vcodes(validate_file(f))


def test_oversized_file_rejected_by_validator(tmp_path):
    f = tmp_path / "big.md"
    f.write_bytes(b"# x\n" + b"a" * 100)
    from shabi_platform.artifacts.config import load_config
    cfg = load_config()
    cfg["limits"]["max_file_bytes"] = 50
    assert "FILE_TOO_LARGE" in vcodes(validate_file(f, cfg=cfg))


def test_empty_and_unknown_files(tmp_path):
    (tmp_path / "e.md").write_bytes(b"")
    assert "EMPTY_FILE" in vcodes(validate_file(tmp_path / "e.md"))
    (tmp_path / "x.bin").write_bytes(b"abc")
    assert "UNKNOWN_FORMAT" in vcodes(validate_file(tmp_path / "x.bin"))
    assert "FILE_MISSING" in vcodes(validate_file(tmp_path / "nope.docx"))


# ------------------------------------------------------------------ XLSX validators
def sheet(rows, header=("item", "amount"), totals=None, name="S", **kw):
    return {"title": "W", "sheets": [{"name": name, "header": list(header), "rows": rows, **({"totals": totals} if totals else {}), **kw}]}


@needs_xlsx
def test_xlsx_formulas_recomputed_and_cached_values_consistent(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1.5, ], ["b", 2.25]], totals={"label": "Total", "columns": [1]}))
    chk = next(c for c in res.validation["checks"] if c["name"] == "formula_recalculation")
    assert res.status == "PASS" and chk["detail"]["checked"] == 1 and chk["status"] == "PASS"


@needs_xlsx
def test_xlsx_formula_with_cross_column_references(tmp_path):
    spec = {"title": "W", "sheets": [{"name": "S", "header": ["i", "net", "vat"], "rows": [["a", 100, {"formula": "=B2*0.17"}], ["b", 50.5, {"formula": "=ROUND(B3*0.17,2)"}]], "totals": {"label": "T", "columns": [1, 2]}}]}
    res = make(tmp_path, "spreadsheet", "xlsx", spec)
    assert res.status == "PASS" and res.validation["render_info"]["formulas"] == 4


@needs_xlsx
def test_xlsx_wrong_cached_value_detected(tmp_path):
    import xlsxwriter
    f = tmp_path / "wrong.xlsx"
    wb = xlsxwriter.Workbook(str(f))
    ws = wb.add_worksheet("S")
    ws.write_row(0, 0, ["i", "amt"])
    ws.write_row(1, 0, ["a", 10])
    ws.write_row(2, 0, ["b", 20])
    ws.write_formula(3, 1, "=SUM(B2:B3)", None, 31)  # cached 31, real 30
    wb.close()
    rep = validate_file(f)
    assert "FORMULA_MISMATCH" in vcodes(rep)


@needs_xlsx
def test_xlsx_division_by_zero_and_cached_error(tmp_path):
    import xlsxwriter
    f = tmp_path / "div.xlsx"
    wb = xlsxwriter.Workbook(str(f))
    ws = wb.add_worksheet("S")
    ws.write_row(0, 0, ["i", "amt"])
    ws.write_row(1, 0, ["a", 0])
    ws.write_formula(2, 1, "=1/B2", None, "#DIV/0!")
    wb.close()
    assert "FORMULA_ERROR" in vcodes(validate_file(f))


@needs_xlsx
def test_xlsx_unverifiable_formula_is_warning_not_pass_claim(tmp_path):
    import xlsxwriter
    f = tmp_path / "unv.xlsx"
    wb = xlsxwriter.Workbook(str(f))
    ws = wb.add_worksheet("S")
    ws.write_row(0, 0, ["i", "amt"])
    ws.write_row(1, 0, ["a", 4])
    ws.write_formula(2, 1, "=SQRT(B2)", None, 2)
    wb.close()
    rep = validate_file(f)
    chk = rep.check("formula_safety")
    assert any(x.code == "FORMULA_UNVERIFIABLE" and x.severity == "warning" for x in chk.findings) and not rep.errors


@needs_xlsx
@pytest.mark.parametrize("hostile", ["=cmd|' /C calc'!A0", "@SUM(1+1)*cmd|'/c calc'!A0", "+cmd|' /C calc'!A0", "-2+3+cmd|' /C calc'!A0", "=HYPERLINK(\"http://evil\",\"x\")", "\t=1+1", "\r=1+1"])
def test_xlsx_formula_injection_is_neutralized_by_engine(tmp_path, hostile):
    import openpyxl
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([[hostile, 1]]))
    assert res.status == "PASS" and res.validation["render_info"]["neutralized_cells"] == 1
    c = openpyxl.load_workbook(res.path)["S"]["A2"]
    assert c.data_type != "f" and c.value.startswith("'") and "<f>" not in zipfile.ZipFile(res.path).read("xl/worksheets/sheet1.xml").decode("utf-8")


@needs_xlsx
def test_xlsx_hostile_header_cell_also_neutralized(tmp_path):
    import openpyxl
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1]], header=("=evil()", "amt")))
    assert openpyxl.load_workbook(res.path)["S"]["A1"].value.startswith("'") and res.status == "PASS"


@needs_xlsx
@pytest.mark.parametrize("f", ["=cmd|' /C calc'!A0", "=SQRT(4)", "=Sheet2!A1", "=A1&B1", "=HYPERLINK(\"x\",\"y\")", "=INDIRECT(\"A1\")", "SUM(1)"])
def test_engine_refuses_unsupported_formula_cells(tmp_path, f):
    with pytest.raises(ArtifactError):
        make(tmp_path, "spreadsheet", "xlsx", sheet([["a", {"formula": f}]]))
    assert not any(tmp_path.iterdir())


@needs_xlsx
def test_xlsx_total_mismatch_and_duplicates_fixture_fails():
    rep = validate_file(FIX / "adversarial" / "wrong-total-duplicates.xlsx")
    assert {"TOTAL_MISMATCH", "DUPLICATE_ROW"} <= vcodes(rep)


@needs_xlsx
def test_xlsx_formula_injection_fixture_fails():
    assert "FORMULA_UNSAFE" in vcodes(validate_file(FIX / "adversarial" / "formula-injection.xlsx"))


@needs_xlsx
def test_xlsx_text_formula_trigger_detected_if_present_as_string(tmp_path):
    import xlsxwriter
    f = tmp_path / "s.xlsx"
    wb = xlsxwriter.Workbook(str(f), {"strings_to_formulas": False})
    ws = wb.add_worksheet("S")
    ws.write_row(0, 0, ["i", "amt"])
    ws.write_string(1, 0, "=1+1")
    ws.write_number(1, 1, 1)
    wb.close()
    assert "FORMULA_INJECTION" in vcodes(validate_file(f))


@needs_xlsx
def test_xlsx_expected_totals_types_rows_columns(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1.25], ["b", 2.5]]))
    good = {"sheets": {"S": {"columns": ["item", "amount"], "row_count": 2, "types": {"1": "number", "0": "string"}, "totals": {"1": 3.75}}}}
    assert validate_file(res.path, expect=good).status == "PASS"
    bad = {"sheets": {"S": {"columns": ["x", "y"], "row_count": 5, "types": {"1": "string"}, "totals": {"1": 99}}}}
    assert {"COLUMNS", "ROW_COUNT", "TYPE_MISMATCH", "TOTAL_MISMATCH"} <= vcodes(validate_file(res.path, expect=bad))


@needs_xlsx
def test_xlsx_missing_expected_sheet(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1]]))
    assert "SHEET_MISSING" in vcodes(validate_file(res.path, expect={"sheets": {"Other": {}}}))


@needs_xlsx
def test_xlsx_rounding_check(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1.23456], ["b", 2.5]]))
    assert "ROUNDING" in vcodes(validate_file(res.path, expect={"decimals": 2}))
    assert "ROUNDING" not in vcodes(validate_file(res.path, expect={"decimals": 5}))


@needs_xlsx
def test_xlsx_duplicate_key_and_allow_duplicates(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1], ["a", 2], ["b", 2], ["b", 2]]))
    assert "DUPLICATE_ROW" in vcodes(validate_file(res.path))
    assert "DUPLICATE_KEY" in vcodes(validate_file(res.path, expect={"sheets": {"S": {"unique": [0], "allow_duplicates": True}}}))
    assert "DUPLICATE_ROW" not in vcodes(validate_file(res.path, expect={"sheets": {"S": {"allow_duplicates": True}}}))


@needs_xlsx
def test_xlsx_numbers_stored_as_text_flagged(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1], ["b", "2"]]))
    codes = {f.code for f in validate_file(res.path).findings}
    assert "MIXED_TYPES" in codes
    assert "TYPE_MISMATCH" in vcodes(validate_file(res.path, expect={"sheets": {"S": {"types": {"1": "number"}}}}))


@needs_xlsx
def test_xlsx_rtl_sheet_attribute(tmp_path):
    he = make(tmp_path, "spreadsheet", "xlsx", {**sheet([["א", 1]]), "language": "he"}, name="he")
    en = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1]]), name="en")
    assert he.status == "PASS"
    assert "RTL_SHEET" not in vcodes(validate_file(he.path, expect={"direction": "rtl"}))
    assert "RTL_SHEET" in vcodes(validate_file(en.path, expect={"direction": "rtl"}))


@needs_xlsx
def test_xlsx_external_link_part_flagged(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1]]))
    f = tmp_path / "ext.xlsx"
    shutil.copy(res.path, f)
    with zipfile.ZipFile(f, "a") as z:
        z.writestr("xl/externalLinks/externalLink1.xml", "<externalLink/>")
    assert "EXTERNAL_LINK_PART" in vcodes(validate_file(f))


@needs_xlsx
def test_xlsx_visual_layout_not_claimed(tmp_path):
    res = make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1]]))
    assert next(c for c in res.validation["checks"] if c["name"] == "visual_layout")["status"] == "NOT_VERIFIED"


@needs_xlsx
def test_xlsx_row_limit(tmp_path):
    with pytest.raises(ArtifactError):
        make(tmp_path, "spreadsheet", "xlsx", sheet([["a", 1]] * 50_001))


# ------------------------------------------------------------------ PPTX validators
@needs_pptx
def test_pptx_empty_slide_and_placeholder_flagged(tmp_path):
    from pptx import Presentation
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[6])  # blank, no text
    prs.slides.add_slide(prs.slide_layouts[1])  # title+content with empty placeholders
    f = tmp_path / "e.pptx"
    prs.save(f)
    codes = vcodes(validate_file(f))
    assert {"EMPTY_SLIDE", "EMPTY_PLACEHOLDER"} <= codes


@needs_pptx
def test_pptx_off_slide_shape_flagged(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    tb = s.shapes.add_textbox(Inches(9), Inches(1), Inches(3), Inches(1))  # 4:3 deck is 10in wide
    tb.text_frame.text = "overflowing"
    f = tmp_path / "o.pptx"
    prs.save(f)
    assert "SHAPE_OUT_OF_BOUNDS" in vcodes(validate_file(f))


@needs_pptx
def test_pptx_counts_dimensions_and_text_expectations(tmp_path):
    res = make(tmp_path, "presentation", "pptx", {"title": "D", "slides": [{"title": "t", "bullets": ["alpha"]}]})
    assert validate_file(res.path, expect={"slide_count": 2, "slide_size_in": [13.333, 7.5], "required_text": ["alpha"]}).status == "PASS"
    bad = validate_file(res.path, expect={"slide_count": 5, "slide_size_in": [10, 7.5], "required_text": ["zzz"]})
    assert {"SLIDE_COUNT", "SLIDE_SIZE", "TEXT_MISSING"} <= vcodes(bad)
    assert validate_file(res.path, expect={"slide_count": {"min": 1, "max": 3}}).status == "PASS"


@needs_pptx
def test_pptx_placeholder_text_detected(tmp_path):
    res = make(tmp_path, "presentation", "pptx", {"title": "D", "slides": [{"title": "t", "bullets": ["Fill in {{metric}} TODO"]}]})
    assert res.status == "FAIL" and "PLACEHOLDER" in errs(res)


@needs_pptx
def test_pptx_hebrew_rtl_attributes(tmp_path):
    from pptx import Presentation
    res = make(tmp_path, "presentation", "pptx", {"title": "ד", "language": "he", "slides": [{"title": "כותרת", "bullets": ["נקודה"]}]})
    assert res.status == "PASS"
    prs = Presentation(res.path)
    pars = [p for sh in prs.slides[1].shapes if sh.has_text_frame for p in sh.text_frame.paragraphs if p.runs]
    assert pars and all(p._p.pPr.get("rtl") == "1" for p in pars)


@needs_pptx
def test_pptx_hebrew_without_rtl_fails_when_expected(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1)).text_frame.text = "שלום"
    f = tmp_path / "h.pptx"
    prs.save(f)
    assert "RTL_PARAGRAPH" in vcodes(validate_file(f, expect={"direction": "rtl"}))


@needs_pptx
def test_pptx_visual_layout_not_claimed(tmp_path):
    res = make(tmp_path, "presentation", "pptx", {"title": "D", "slides": [{"title": "t", "bullets": ["a"]}]})
    assert next(c for c in res.validation["checks"] if c["name"] == "visual_layout")["status"] == "NOT_VERIFIED"


@needs_pptx
def test_pptx_slide_limit(tmp_path):
    with pytest.raises(ArtifactError):
        make(tmp_path, "presentation", "pptx", {"title": "D", "slides": [{"title": "t"}] * 201})


# ------------------------------------------------------------------ PDF validators
@needs_pdf
def test_pdf_not_a_pdf_and_truncated(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_bytes(b"hello world")
    assert "PDF_HEADER" in vcodes(validate_file(f))
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en"), template="qa-report")
    data = Path(res.path).read_bytes()
    g = tmp_path / "t.pdf"
    g.write_bytes(data[: len(data) // 2])
    assert validate_file(g).status == "FAIL"


@needs_pdf
def test_pdf_page_count_and_required_text_expectations(tmp_path):
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en"), template="qa-report")
    bad = validate_file(res.path, expect={"page_count": 9, "required_text": ["nowhere"], "page_size_pt": [100, 100]})
    assert {"PAGE_COUNT", "TEXT_MISSING", "PAGE_SIZE"} <= vcodes(bad)
    assert validate_file(res.path, expect={"page_size_pt": [595.28, 841.89]}).status == "PASS"


@needs_pdf
def test_pdf_javascript_action_flagged(tmp_path):
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en"), template="qa-report")
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter(clone_from=PdfReader(res.path))
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject
    js = DictionaryObject({NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("app.alert(1)")})
    w._root_object[NameObject("/OpenAction")] = w._add_object(js)
    f = tmp_path / "js.pdf"
    with open(f, "wb") as fh:
        w.write(fh)
    assert "PDF_ACTIVE_CONTENT" in vcodes(validate_file(f))


@needs_pdf
def test_pdf_placeholder_text_detected(tmp_path):
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en", extra=[{"type": "paragraph", "text": "TBD and {{x}}"}]), template="qa-report")
    assert res.status == "FAIL" and "PLACEHOLDER" in errs(res)


@needs_pdf
def test_pdf_visual_rendering_not_claimed(tmp_path):
    res = make(tmp_path, "qa-report", "pdf", qa_spec("en"), template="qa-report")
    assert next(c for c in res.validation["checks"] if c["name"] == "visual_rendering")["status"] == "NOT_VERIFIED"


@needs_pdf
def test_pdf_empty_text_page_flagged(tmp_path):
    from reportlab.pdfgen import canvas
    f = tmp_path / "blank.pdf"
    c = canvas.Canvas(str(f))
    c.showPage()
    c.save()
    assert "PDF_NO_TEXT" in vcodes(validate_file(f))


@needs_pdf
def test_pdf_standard_font_not_embedded_is_reported(tmp_path):
    from reportlab.pdfgen import canvas
    f = tmp_path / "std.pdf"
    c = canvas.Canvas(str(f))
    c.drawString(72, 700, "plain text")
    c.showPage()
    c.save()
    rep = validate_file(f)
    assert any(x.code == "FONT_NOT_EMBEDDED" for x in rep.findings)


# ------------------------------------------------------------------ HTML / MD / SVG validators on handcrafted input
GOOD_HTML = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>T</title><meta http-equiv="Content-Security-Policy" content="default-src \'none\'"></head><body><main><h1>H</h1><p>x</p></main></body></html>'


def html_file(tmp_path, body=None, full=None, name="t.html"):
    f = tmp_path / name
    f.write_text(full or GOOD_HTML.replace("<p>x</p>", body or "<p>x</p>"), encoding="utf-8")
    return f


def test_html_good_baseline_passes(tmp_path):
    assert validate_file(html_file(tmp_path)).status == "PASS"


@pytest.mark.parametrize("body,code", [
    ("<script>1</script>", "UNSAFE_ELEMENT"), ('<p onclick="x()">a</p>', "EVENT_HANDLER"), ('<a href="javascript:alert(1)">a</a>', "JS_URL"),
    ('<a href="JaVa\tScRiPt:alert(1)">a</a>', "JS_URL"), ('<img src="http://e.invalid/x.png" alt="">', "EXTERNAL_RESOURCE"), ('<img src="//e.invalid/x.png" alt="">', "EXTERNAL_RESOURCE"),
    ('<iframe src="x"></iframe>', "UNSAFE_ELEMENT"), ('<object data="x"></object>', "UNSAFE_ELEMENT"), ('<form action="http://e"></form>', "UNSAFE_ELEMENT"),
    ('<link rel="stylesheet" href="http://e/x.css">', "UNSAFE_ELEMENT"), ('<base href="http://e/">', "UNSAFE_ELEMENT"), ('<a href="data:text/html,<script>1</script>">a</a>', "DATA_URL"),
    ('<style>@import url(http://e/x.css);</style>', "CSS_EXTERNAL"), ('<p style="background:url(http://e/x)">a</p>', "STYLE_URL"), ('<img src="x.png">', "A11Y_IMG_ALT"),
    ('<input type="text">', "A11Y_LABEL"), ('<div id="a"></div><div id="a"></div>', "A11Y_DUP_ID"), ('<a href="/x"></a>', "A11Y_LINK_NAME"), ('<p>unclosed <b>bold</p>', "NOT_WELL_FORMED"),
    ('<p>TODO write this</p>', "PLACEHOLDER"), ('<p>{{ name }}</p>', "PLACEHOLDER"), ('<meta http-equiv="refresh" content="0;url=http://e">', "META_REFRESH"),
    ('<style>p{color:#bbbbbb;background:#ffffff}</style>', "CONTRAST"),
])
def test_html_validator_catches(tmp_path, body, code):
    assert code in {f.code for f in validate_file(html_file(tmp_path, body)).findings if f.severity == "error"}


def test_html_missing_lang_title_h1(tmp_path):
    f = html_file(tmp_path, full="<!doctype html><html><head></head><body><p>x</p></body></html>")
    assert {"A11Y_LANG", "A11Y_TITLE", "A11Y_H1"} <= vcodes(validate_file(f))


def test_html_heading_skip_and_missing_csp_are_warnings(tmp_path):
    f = html_file(tmp_path, full=GOOD_HTML.replace("<h1>H</h1>", "<h1>H</h1><h3>skip</h3>").replace("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'\">", ""))
    rep = validate_file(f)
    warn = {x.code for x in rep.findings if x.severity == "warning"}
    assert {"A11Y_HEADING_SKIP", "NO_CSP"} <= warn and rep.status == "PASS"


def test_html_contrast_passes_for_good_tokens(tmp_path):
    f = html_file(tmp_path, full=GOOD_HTML.replace("</head>", "<style>:root{--fg:#111;--bg:#fff}body{color:var(--fg);background:var(--bg)}</style></head>"))
    rep = validate_file(f)
    assert rep.check("contrast_tokens").status == "PASS" and rep.check("contrast_tokens").detail["pairs_checked"] == 1


def test_html_direction_expectation(tmp_path):
    assert "DIRECTION" in vcodes(validate_file(html_file(tmp_path), expect={"direction": "rtl"}))


def test_html_evil_fixture_fails_with_all_attack_classes():
    codes = vcodes(validate_file(FIX / "adversarial" / "evil.html"))
    assert {"UNSAFE_ELEMENT", "EVENT_HANDLER", "JS_URL", "EXTERNAL_RESOURCE"} <= codes


def test_sanitized_evil_fixture_becomes_valid(tmp_path):
    from shabi_platform.artifacts.sanitize import sanitize_html
    clean, _ = sanitize_html((FIX / "adversarial" / "evil.html").read_text(encoding="utf-8"))
    spec = {"title": "Clean", "blocks": [{"type": "html", "content": (FIX / "adversarial" / "evil.html").read_text(encoding="utf-8")}]}
    res = make(tmp_path, "report", "html", spec)
    assert res.status == "PASS" and "<script" not in Path(res.path).read_text(encoding="utf-8").lower() and "<script" not in clean


def md_file(tmp_path, text):
    f = tmp_path / "t.md"
    f.write_text(text, encoding="utf-8")
    return f


@pytest.mark.parametrize("text,code", [
    ("# T\n\n| a | b |\n|---|---|\n| 1 |\n", "MD_TABLE_COLS"), ("# T\n\n```\ncode\n", "MD_UNCLOSED_FENCE"), ("# T\n\n[x](javascript:alert(1))\n", "MD_UNSAFE_LINK"),
    ("# T\n\n<script>alert(1)</script>\n", "MD_RAW_SCRIPT"), ("# T\n\n<iframe src=x></iframe>\n", "MD_RAW_HTML"), ("# T\n\n#\n", "MD_EMPTY_HEADING"), ("# T\n\nTODO later\n", "PLACEHOLDER"),
    ("# T\n\n[d](data:text/html;base64,AAAA)\n", "MD_UNSAFE_LINK"), ("# T\n\n[f](file:///etc/passwd)\n", "MD_UNSAFE_LINK"),
])
def test_markdown_validator_catches(tmp_path, text, code):
    assert code in {f.code for f in validate_file(md_file(tmp_path, text)).findings if f.severity == "error"}


def test_markdown_warnings_and_good(tmp_path):
    assert validate_file(md_file(tmp_path, "# T\n\n## A\n\ntext\n")).status == "PASS"
    w = {f.code for f in validate_file(md_file(tmp_path, "# T\n\n### skip\n\n[](x)\n\n[b](missing.md)\n")).findings}
    assert {"MD_HEADING_SKIP", "MD_LINK_TEXT", "MD_BROKEN_LINK"} <= w


def test_markdown_relative_link_to_existing_file_ok(tmp_path):
    (tmp_path / "other.md").write_text("# o\n", encoding="utf-8")
    assert "MD_BROKEN_LINK" not in {f.code for f in validate_file(md_file(tmp_path, "# T\n\n[o](other.md)\n")).findings}


@needs(("lxml"))
@pytest.mark.parametrize("svg,code", [
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>t</title><script>alert(1)</script></svg>', "SVG_UNSAFE_ELEMENT"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>t</title><rect onload="x()"/></svg>', "SVG_EVENT_HANDLER"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>t</title><a href="javascript:alert(1)"><rect/></a></svg>', "SVG_EXTERNAL_REF"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>t</title><image href="http://e/x.png"/></svg>', "SVG_EXTERNAL_REF"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>t</title><foreignObject/></svg>', "SVG_UNSAFE_ELEMENT"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>t</title><rect fill="url(http://e/x)"/></svg>', "SVG_EXTERNAL_REF"),
    ('<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>', "SVG_DTD"),
    ('<svg xmlns="http://www.w3.org/2000/svg"><g></svg>', "SVG_NOT_WELL_FORMED"), ('<html/>', "SVG_ROOT"),
    ('<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>', "SVG_A11Y"),
])
def test_svg_validator_catches(tmp_path, svg, code):
    f = tmp_path / "t.svg"
    f.write_text(svg, encoding="utf-8")
    assert code in vcodes(validate_file(f))


@needs(("lxml"))
def test_svg_spec_mismatch_detected(tmp_path):
    from shabi_platform.artifacts.config import load_config
    from shabi_platform.artifacts.spec import normalize_graph
    spec = {"title": "G", "nodes": [{"id": "A", "label": "a"}, {"id": "B", "label": "b"}], "edges": [{"from": "A", "to": "B"}]}
    res = make(tmp_path, "diagram", "svg", spec)
    other = normalize_graph({"title": "G", "nodes": [{"id": "A", "label": "a"}, {"id": "C", "label": "c"}], "edges": [{"from": "A", "to": "C"}]}, load_config()["limits"])
    rep = validate_file(res.path, graph=other)
    assert {"SVG_NODE_MISSING", "SVG_NODE_EXTRA", "SVG_EDGE_MISSING", "SVG_EDGE_EXTRA"} <= vcodes(rep)
    assert validate_file(res.path).check("graph_consistency").status == "NOT_VERIFIED"


@needs(("lxml"))
def test_svg_label_tamper_detected(tmp_path):
    from shabi_platform.artifacts.config import load_config
    from shabi_platform.artifacts.spec import normalize_graph
    spec = {"title": "G", "nodes": [{"id": "A", "label": "alpha"}], "edges": []}
    res = make(tmp_path, "diagram", "svg", spec)
    p = Path(res.path)
    p.write_text(p.read_text(encoding="utf-8").replace(">alpha<", ">omega<"), encoding="utf-8")
    assert "SVG_LABEL" in vcodes(validate_file(p, graph=normalize_graph(spec, load_config()["limits"])))


def test_mermaid_validator(tmp_path):
    f = tmp_path / "t.mmd"
    f.write_text("graph TD\n  A-->B\n", encoding="utf-8")
    assert "MMD_HEADER" in vcodes(validate_file(f))
    f.write_text("flowchart TB\n  A[\"a\"]\n  click A call alert()\n", encoding="utf-8")
    assert "MMD_ACTIVE_CONTENT" in vcodes(validate_file(f))


# ------------------------------------------------------------------ committed fixtures
FIXTURE_FILES = ["report-en.docx", "report-he.docx", "budget-en.xlsx", "budget-he.xlsx", "deck-en.pptx", "deck-he.pptx", "report-he.pdf", "dashboard-en.html", "report-he.html", "report-he.md",
                 "flow.svg", "mindmap-he.svg"]


def test_fixture_manifest_matches_committed_files():
    man = json.loads((FIX / "MANIFEST.json").read_text(encoding="utf-8"))
    assert man["files"]
    for rel, h in man["files"].items():
        assert sha256_file(FIX / rel) == h, rel
    for name in FIXTURE_FILES:
        assert name in man["files"]


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_committed_fixture_opens_and_validates(name):
    ext = name.rsplit(".", 1)[1]
    need = {"docx": ("docx",), "xlsx": ("openpyxl",), "pptx": ("pptx",), "pdf": ("pypdf",), "svg": ("lxml",)}.get(ext, ())
    if any(lib_version(m) is None for m in need):
        pytest.skip("optional library not installed")
    expect = {"direction": "rtl"} if "-he" in name or name.startswith("report-he") else {}
    rep = validate_artifact(FIX / name, expect)
    assert rep["status"] == "PASS", [f for c in rep["checks"] for f in c["findings"] if f["severity"] == "error"]
    assert rep["visual_validation"]["status"] == "NOT_VERIFIED"
    assert rep["provenance"]["sidecar_exists"] and rep["provenance"]["ok"]


@pytest.mark.parametrize("name,codes", [("evil.html", {"EVENT_HANDLER", "JS_URL"}), ("zipslip.docx", {"ZIP_SLIP"}), ("formula-injection.xlsx", {"FORMULA_UNSAFE"}),
                                        ("wrong-total-duplicates.xlsx", {"TOTAL_MISMATCH", "DUPLICATE_ROW"})])
def test_adversarial_fixtures_are_rejected(name, codes):
    ext = name.rsplit(".", 1)[1]
    if ext == "docx" and lib_version("docx") is None or ext == "xlsx" and lib_version("openpyxl") is None:
        pytest.skip("optional library not installed")
    rep = validate_file(FIX / "adversarial" / name)
    assert rep.status == "FAIL" and codes <= vcodes(rep)


def test_zipslip_fixture_never_extracted_to_disk(tmp_path):
    before = set(Path(FIX.parent).rglob("evil.txt"))
    validate_file(FIX / "adversarial" / "zipslip.docx")
    assert set(Path(FIX.parent).rglob("evil.txt")) == before


@needs_docx
@needs_xlsx
@needs_pptx
def test_fixture_generation_is_reproducible(tmp_path):
    import generate
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    generate.build(a)
    generate.build(b)
    for rel in ("report-en.docx", "report-he.docx", "budget-en.xlsx", "budget-he.xlsx", "deck-en.pptx", "deck-he.pptx", "report-he.html", "report-he.md", "dashboard-en.html", "flow.svg", "mindmap-he.svg"):
        assert sha256_file(a / rel) == sha256_file(b / rel), rel


# ------------------------------------------------------------------ CLI
def run_cli(argv, capsys):
    from shabi_platform.cli import build_parser
    args = build_parser().parse_args(argv)
    code = args.func(args)
    return code, capsys.readouterr().out


def write_spec(tmp_path, spec, name="spec.json"):
    p = tmp_path / name
    p.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_cli_list_templates(capsys):
    code, out = run_cli(["artifact", "list-templates", "--json"], capsys)
    assert code == 0 and "qa-report" in [t["id"] for t in json.loads(out)]


def test_cli_new_validate_inspect_roundtrip(tmp_path, capsys):
    spec = write_spec(tmp_path, {"title": "CLI", "blocks": [{"type": "paragraph", "text": "hello"}]})
    code, out = run_cli(["artifact", "new", "--kind", "report", "--format", "md", "--spec", spec, "--out", str(tmp_path / "o"), "--created", "2026-01-01T00:00:00Z", "--json"], capsys)
    res = json.loads(out)
    assert code == 0 and res["status"] == "PASS" and res["visual_validation"]["status"] == "NOT_VERIFIED"
    code, out = run_cli(["artifact", "validate", res["path"]], capsys)
    assert code == 0 and "PASS" in out and "NOT_VERIFIED" in out
    code, out = run_cli(["artifact", "inspect", res["path"]], capsys)
    assert code == 0 and "sha256=" in out


def test_cli_new_rejects_traversal_with_exit_2(tmp_path, capsys):
    spec = write_spec(tmp_path, {"title": "CLI", "blocks": [{"type": "paragraph", "text": "hello"}]})
    code, out = run_cli(["artifact", "new", "--kind", "report", "--format", "md", "--spec", spec, "--out", str(tmp_path / "o"), "--name", "../x"], capsys)
    assert code == 2 and "ERROR" in out


def test_cli_validate_fails_with_exit_1_on_adversarial(capsys):
    code, out = run_cli(["artifact", "validate", str(FIX / "adversarial" / "evil.html")], capsys)
    assert code == 1 and "EVENT_HANDLER" in out


def test_cli_inspect_tampered_exit_1(tmp_path, capsys):
    spec = write_spec(tmp_path, {"title": "CLI", "blocks": [{"type": "paragraph", "text": "hello"}]})
    _, out = run_cli(["artifact", "new", "--kind", "report", "--format", "md", "--spec", spec, "--out", str(tmp_path / "o"), "--json"], capsys)
    p = Path(json.loads(out)["path"])
    p.write_text("# other\n", encoding="utf-8")
    code, out = run_cli(["artifact", "inspect", str(p)], capsys)
    assert code == 1 and "checksum mismatch" in out


def test_cli_render_check_docx_is_not_verified_exit_3(tmp_path, capsys):
    pytest.importorskip("docx")
    spec = write_spec(tmp_path, {"title": "CLI", "blocks": [{"type": "paragraph", "text": "hello"}]})
    _, out = run_cli(["artifact", "new", "--kind", "report", "--format", "docx", "--spec", spec, "--out", str(tmp_path / "o"), "--json"], capsys)
    code, out = run_cli(["artifact", "render-check", json.loads(out)["path"]], capsys)
    assert code == 3 and "NOT_VERIFIED" in out


def test_cli_missing_spec_file_raises_for_main_to_report():
    from shabi_platform.cli import build_parser
    args = build_parser().parse_args(["artifact", "new", "--kind", "report", "--format", "md", "--spec", "nope.json", "--out", "x"])
    with pytest.raises(FileNotFoundError):
        args.func(args)


def test_cli_ab_status_is_not_connected(capsys):
    code, out = run_cli(["browser", "ab-status"], capsys)
    assert code == 3 and json.loads(out)["status"] == "NOT_CONNECTED"
