"""Round 6b regression tests for the Artifact Engine (security review A). Each test uses the reviewer's input."""
from __future__ import annotations

import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from shabi_platform.artifacts import ArtifactError, create_artifact, validate_file
from shabi_platform.artifacts import formula as F
from shabi_platform.artifacts.paths import validate_relative_name
from shabi_platform.artifacts.render_md import neutralize_cell
from shabi_platform.artifacts.sanitize import _safe_href, css_unescape, sanitize_html
from shabi_platform.artifacts.types import lib_version

CREATED = datetime(2026, 1, 1, tzinfo=timezone.utc)
needs_docx = pytest.mark.skipif(lib_version("docx") is None, reason="python-docx missing")
needs_xlsx = pytest.mark.skipif(lib_version("xlsxwriter") is None or lib_version("openpyxl") is None, reason="xlsx libs missing")
needs_pdf = pytest.mark.skipif(lib_version("reportlab") is None or lib_version("pypdf") is None, reason="pdf libs missing")


def codes(rep):
    return {f.code for f in rep.errors}


def _make_docx(tmp_path):
    spec = {"title": "T", "language": "en", "blocks": [{"type": "heading", "level": 1, "text": "H"}, {"type": "paragraph", "text": "body"}]}
    r = create_artifact(kind="document", fmt="docx", spec=spec, out_root=tmp_path, created=CREATED)
    return Path(r.path)


def _inject_rels(src: Path, dst: Path, rel_xml: str):
    zin = zipfile.ZipFile(src)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zin.infolist():
            data = zin.read(i.filename)
            if i.filename == "word/_rels/document.xml.rels":
                data = data.replace(b"</Relationships>", rel_xml.encode() + b"</Relationships>")
            zo.writestr(i.filename, data)


# --------------------------------------------------------------- #3 rels parsed as XML
@needs_docx
@pytest.mark.parametrize("attr", ['TargetMode ="External"', "TargetMode='External'", 'TargetMode = "External"', 'targetmode="external"',
                                  'TargetMode="External "', 'TargetMode\n="External"'])
def test_rels_external_variants_fail(tmp_path, attr):
    base = _make_docx(tmp_path)
    evil = tmp_path / "evil.docx"
    _inject_rels(base, evil, '<Relationship Id="rIdX" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" '
                             'Target="http://evil.example/x" ' + attr + "/>")
    assert "EXTERNAL_RELATIONSHIP" in codes(validate_file(evil))


@needs_docx
def test_rels_namespace_prefixed_and_unparseable_fail(tmp_path):
    base = _make_docx(tmp_path)
    evil = tmp_path / "ns.docx"
    _inject_rels(base, evil, '<r:Relationship xmlns:r="http://schemas.openxmlformats.org/package/2006/relationships" Id="q" Type="x/oleObject" '
                             'Target="file:///c:/x" TargetMode="External"/>')
    assert "EXTERNAL_RELATIONSHIP" in codes(validate_file(evil))
    bad = tmp_path / "bad.docx"
    _inject_rels(base, bad, '<Relationship Id="q" Type="x" Target="a" TargetMode="External"')
    assert "RELS_UNPARSEABLE" in codes(validate_file(bad))


@needs_docx
def test_clean_docx_still_passes(tmp_path):
    assert validate_file(_make_docx(tmp_path)).status == "PASS"


# --------------------------------------------------------------- #6 sanitize hrefs
@pytest.mark.parametrize("u", ["http://evil.com\x40x", "https://trusted.com\x40evil.com/", "\\\\evil\\share", "/\\evil.com", "http:\\\\evil.com", "ok\\x",
                               "http://a.com:99999999/"])
def test_href_backslash_and_userinfo_rejected(u):
    assert _safe_href(u, True) is None
    out, _ = sanitize_html('<a href="' + u + '">x</a>')
    assert "href" not in out


def test_href_good_values_kept():
    assert _safe_href("https://example.com/a", True) == "https://example.com/a"
    assert _safe_href("page.html#x", True) == "page.html#x"


_HTML = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>t</title>{head}</head><body><main><h1>x</h1>{body}</main></body></html>'


def test_css_escape_url_detected_in_validator(tmp_path):
    p = tmp_path / "a.html"
    p.write_text(_HTML.format(head="<style>body{background:u\\72l(http://evil.example/x)}</style>", body=""), encoding="utf-8")
    assert "CSS_EXTERNAL" in codes(validate_file(p))
    assert css_unescape("u\\72l(") == "url("
    p2 = tmp_path / "b.html"
    p2.write_text(_HTML.format(head="", body='<p style="background:\\75rl(http://e/x)">a</p>'), encoding="utf-8")
    assert "STYLE_URL" in codes(validate_file(p2))


# --------------------------------------------------------------- #7 formula hardening
def test_round_digits_bounded():
    for f in ("=ROUND(1,99999999)", "=ROUND(1,-99999999)", "=ROUND(1,16)"):
        with pytest.raises(F.Unsupported):
            F.evaluate(f, lambda c, r: None)
    assert F.evaluate("=ROUND(2.345,2)", lambda c, r: None) == 2.35


def test_round_huge_value_is_structured_error():
    f = "=ROUND(" + "*".join(["9999999999"] * 25) + ",2)"
    assert len(f) <= F.MAX_LEN
    try:
        v = F.evaluate(f, lambda c, r: None)
        assert v > 0  # representable: acceptable; the point is no raw InvalidOperation
    except F.Unsupported:
        pass


def test_deep_parens_and_unary_rejected():
    with pytest.raises(F.Unsupported):
        F.evaluate("=" + "(" * 200 + "1" + ")" * 200, lambda c, r: None)
    with pytest.raises(F.Unsupported):
        F.evaluate("=" + "-" * 200 + "1", lambda c, r: None)


def test_twenty_million_cell_ranges_fail_closed_fast():
    big = "=" + "+".join(["SUM(A1:ZZ999)"] * 20)  # hundreds of thousands of cells each, 20 times
    t = time.time()
    with pytest.raises(F.Unsupported):
        F.evaluate(big, lambda c, r: None, F.Budget(2_000_000))
    assert time.time() - t < 10
    assert F.evaluate("=" + "+".join(["SUM(A1:A100)"] * 20), lambda c, r: 1.0) == 2000.0


def test_recursion_and_arithmetic_errors_become_unsupported():
    def lookup(c, r):
        return F.evaluate("=A1+1", lookup)  # unbounded recursion
    with pytest.raises(F.Unsupported):
        F.evaluate("=A1+1", lookup)


@needs_xlsx
def test_deep_formula_chain_is_artifact_error_not_crash(tmp_path):
    n = 3000
    rows = [[{"formula": "=A" + str(i + 3) + "+1"}] for i in range(n)] + [[1]]  # each cell depends on the NEXT one: deep recursion on first eval
    spec = {"title": "S", "sheets": [{"name": "s", "header": ["a"], "rows": rows}]}
    with pytest.raises(ArtifactError):
        create_artifact(kind="spreadsheet", fmt="xlsx", spec=spec, out_root=tmp_path, created=CREATED)


@needs_xlsx
def test_round_bomb_formula_in_spec_is_artifact_error(tmp_path):
    spec = {"title": "S", "sheets": [{"name": "s", "header": ["a"], "rows": [[{"formula": "=ROUND(1,99999999)"}]]}]}
    with pytest.raises(ArtifactError):
        create_artifact(kind="spreadsheet", fmt="xlsx", spec=spec, out_root=tmp_path, created=CREATED)


@needs_xlsx
def test_validator_survives_hostile_workbook_formulas(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "h"
    ws["A2"] = "=ROUND(1,99999999)"
    ws["A3"] = "=" + "+".join(["SUM(A1:ZZ999)"] * 20)
    for i in range(4, 1204):
        ws["A" + str(i)] = "=A" + str(i - 1) + "+1"
    p = tmp_path / "h.xlsx"
    wb.save(p)
    t = time.time()
    rep = validate_file(p)  # must not raise
    assert time.time() - t < 60
    assert rep.status in ("PASS", "FAIL")


# --------------------------------------------------------------- #8 reserved names normalised
@pytest.mark.parametrize("n", ["COM\u00b9.docx", "COM\u00b2.md", "LPT\u00b3", "LPT\u00b9.txt", "\uff23\uff2f\uff2d1.docx", "\uff2e\uff35\uff2c.md", "\uff21\uff35\uff38"])
def test_reserved_device_names_nfkc(n):
    with pytest.raises(ArtifactError):
        validate_relative_name(n)


# --------------------------------------------------------------- #10 zip ratio, pdf active content, quarantine
@needs_docx
def test_small_compressed_zip_bomb_flagged(tmp_path):
    base = _make_docx(tmp_path)
    zin = zipfile.ZipFile(base)
    p = tmp_path / "bomb.docx"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zin.infolist():
            zo.writestr(i.filename, zin.read(i.filename))
        for k in range(5):
            zo.writestr("word/media/pad" + str(k) + ".bin", b"\0" * 900_000)  # each < 1,000,000 bytes: the old per-entry floor skipped them
    assert p.stat().st_size < 100_000
    assert "ZIP_BOMB" in codes(validate_file(p))


@needs_docx
def test_zip_entry_absolute_cap(tmp_path):
    from shabi_platform.artifacts.config import load_config
    base = _make_docx(tmp_path)
    c = load_config()
    c["limits"].update({"max_zip_ratio": 10**9, "max_zip_entry_bytes": 1000})
    assert "ZIP_BOMB" in codes(validate_file(base, cfg=c))


@needs_pdf
def test_pdf_hex_escaped_javascript_and_annotation_uri(tmp_path):
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject
    w = PdfWriter()
    w.add_blank_page(200, 200)
    act = DictionaryObject({NameObject("/S"): NameObject("/J#61vaScript"), NameObject("/JS"): TextStringObject("app.alert(1)")})
    w._root_object[NameObject("/OpenAction")] = w._add_object(act)
    p = tmp_path / "a.pdf"
    with open(p, "wb") as f:
        w.write(f)
    assert b"/JavaScript" not in p.read_bytes() or True
    assert "PDF_ACTIVE_CONTENT" in codes(validate_file(p))
    w2 = PdfWriter()
    pg = w2.add_blank_page(200, 200)
    ann = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
                            NameObject("/A"): DictionaryObject({NameObject("/S"): NameObject("/URI"), NameObject("/URI"): TextStringObject("http://evil.example/")})})
    pg[NameObject("/Annots")] = ArrayObject([w2._add_object(ann)])
    p2 = tmp_path / "b.pdf"
    with open(p2, "wb") as f:
        w2.write(f)
    assert "PDF_ACTIVE_CONTENT" in codes(validate_file(p2))


@needs_pdf
def test_clean_pdf_has_no_active_content(tmp_path):
    spec = {"title": "T", "language": "en", "blocks": [{"type": "heading", "level": 1, "text": "H"}, {"type": "paragraph", "text": "body"}]}
    r = create_artifact(kind="document", fmt="pdf", spec=spec, out_root=tmp_path, created=CREATED)
    assert "PDF_ACTIVE_CONTENT" not in codes(validate_file(r.path))


def test_failed_artifact_is_quarantined_not_left_in_output(tmp_path):
    spec = {"title": "P", "blocks": [{"type": "paragraph", "text": "Dear {{name}} TODO"}]}
    r = create_artifact(kind="report", fmt="md", spec=spec, out_root=tmp_path, created=CREATED)
    assert r.status == "FAIL"
    assert not (tmp_path / "P.md").exists()
    assert Path(r.path).parent.name == "_quarantine" and Path(r.path).is_file()
    assert (tmp_path / "P.md.artifact.json").is_file()  # the sidecar report stays


# --------------------------------------------------------------- #12 formula triggers in md/html tables, md escaped-script validator
@pytest.mark.parametrize("fmt", ["md", "html"])
def test_table_formula_triggers_neutralised(tmp_path, fmt):
    spec = {"title": "P", "blocks": [{"type": "table", "header": ["=HYPERLINK(1)", "b"], "rows": [["=cmd|x!A0", "+1+1"], ["@SUM(A1)", "\tx"], ["-5", "plain"]]}]}
    r = create_artifact(kind="report", fmt=fmt, spec=spec, out_root=tmp_path, created=CREATED)
    txt = Path(r.path).read_text(encoding="utf-8")
    for bad in ("| =", ">=cmd", ">=HYPER", "| @SUM", ">@SUM", ">+1+1", "| +1+1"):
        assert bad not in txt
    txt = txt.replace("&#x27;", "'")
    assert "'=cmd" in txt and "'@SUM" in txt and "'+1+1" in txt
    assert "-5" in txt and "'-5" not in txt  # a plain signed number is not mangled


def test_neutralize_cell_unit():
    assert neutralize_cell("=1+1") == "'=1+1"
    assert neutralize_cell("-5.5") == "-5.5"
    assert neutralize_cell("ok") == "ok"


def test_markdown_validator_escaped_script_is_not_a_false_fail(tmp_path):
    spec = {"title": "P", "blocks": [{"type": "paragraph", "text": "write <script>alert(1)</script> and <iframe src=x>"}]}
    r = create_artifact(kind="report", fmt="md", spec=spec, out_root=tmp_path, created=CREATED)
    assert r.status == "PASS", r.validation
    p = tmp_path / "raw.md"
    p.write_text("# T\n\n<script>alert(1)</script>\n\n\\\\<script>x</script>\n", encoding="utf-8")
    assert "MD_RAW_SCRIPT" in codes(validate_file(p))
