"""Clean files made by the platform's own artifact engine (DOCX/XLSX/PPTX/PDF, en + he) must be ALLOWED for a public upload (all other checks
satisfied), while the same files carrying a token (text run, split runs, metadata, zip extra field, PDF tail/object) stay DENIED. Regression for
false positives from OOXML namespace URLs, joined metadata words, filler runs, the PDF trailer /ID and python-pptx's printer-settings blob.
Token-shaped values are built at runtime."""
import io
import re
import shutil
import zipfile
from pathlib import Path

import pytest

from shabi_platform.artifacts import egress as E
from shabi_platform.redaction import redact_text

FIX = Path(__file__).parent / "fixtures" / "artifacts"
URL = "https://files.example.org/up"
GH = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
RAND = "Zq8" + "Xv3Lm9Kp2Rt7Wn5Yb4Hc6Jd1Fg0Sa8Ue3Ni7Ok5Pl2"  # 45-char mixed-case/digit token-shaped run
CLEAN = ["report-en.docx", "report-he.docx", "budget-en.xlsx", "budget-he.xlsx", "deck-en.pptx", "deck-he.pptx", "report-he.pdf"]
ZIPS = [n for n in CLEAN if not n.endswith(".pdf")]


def cfg():
    return {"egress": {"allowed_hosts": ["files.example.org"]}}


def up(path, **kw):
    return E.check_upload(path, destination=URL, classification="public", cfg=cfg(), **kw)


def rewrite(src: Path, dst: Path, edit, extra: dict | None = None):
    """Copy a zip, passing each (name, bytes) through ``edit``; ``extra`` maps a member name to a zip extra-field payload."""
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            zinfo = zipfile.ZipInfo(i.filename, i.date_time)
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            if extra and i.filename in extra:
                zinfo.extra = extra[i.filename]
            zo.writestr(zinfo, edit(i.filename, zi.read(i)))


@pytest.mark.parametrize("name", CLEAN)
def test_clean_engine_artifact_is_allowed(name, tmp_path):
    p = tmp_path / name
    shutil.copy(FIX / name, p)
    shutil.copy(FIX / (name + ".artifact.json"), tmp_path / (name + ".artifact.json"))
    r = up(p)
    assert r["allowed"] is True, r
    assert r["checks"]["integrity"] == "PASS" and r["checks"]["secret_scan"] == "PASS"


def first_text_part(name):
    return {"docx": "word/document.xml", "xlsx": "xl/sharedStrings.xml", "pptx": "ppt/slides/slide1.xml"}[name.rsplit(".", 1)[1]]


def first_text_tag(name):
    return {"docx": "</w:t>", "xlsx": "</t>", "pptx": "</a:t>"}[name.rsplit(".", 1)[1]]


def injected(tmp_path, name, how):
    src = FIX / name
    dst = tmp_path / ("bad-" + name)
    part, tag = first_text_part(name), first_text_tag(name)
    extra = None

    def edit(n, b):
        if how == "run" and n == part:
            return b.replace(tag.encode(), (" " + GH + tag).encode(), 1)
        if how == "split" and n == part:
            cut = len(GH) // 2
            close = tag.encode()
            open_ = close.replace(b"/", b"")
            return b.replace(close, GH[:cut].encode() + close + open_ + GH[cut:].encode() + close, 1)
        if how == "meta" and n == "docProps/core.xml":
            return re.sub(rb"(<dc:title>)", b"\1" + GH.encode() + b" ", b, count=1) if b"<dc:title>" in b else b.replace(b"</cp:coreProperties>", b"<dc:description>" + GH.encode() + b"</dc:description></cp:coreProperties>")
        return b
    if how == "extra":
        extra = {part: b"\xfe\xca" + len(GH).to_bytes(2, "little") + GH.encode()}
    rewrite(src, dst, edit, extra)
    return dst


@pytest.mark.parametrize("how", ["run", "split", "meta", "extra"])
@pytest.mark.parametrize("name", ZIPS)
def test_token_injected_into_engine_ooxml_is_denied(name, how, tmp_path):
    p = injected(tmp_path, name, how)
    r = up(p, allow_unverified_provenance=True, override_reason="test")
    assert r["allowed"] is False and r["checks"]["secret_scan"] in ("FAIL", "UNSCANNABLE"), r
    if how != "extra":
        assert r["checks"]["secret_scan"] == "FAIL", r


@pytest.mark.parametrize("how", ["tail", "info", "stream_obj"])
def test_token_injected_into_engine_pdf_is_denied(how, tmp_path):
    raw = (FIX / "report-he.pdf").read_bytes()
    if how == "tail":
        raw += b"\n% " + GH.encode() + b"\n"
    elif how == "info":
        raw = raw.replace(b"/Producer (", b"/Producer (" + GH.encode() + b" ", 1)
        assert GH.encode() in raw
    else:
        i = raw.rindex(b"xref")
        raw = raw[:i] + b"99 0 obj\n(" + GH.encode() + b")\nendobj\n" + raw[i:]
    p = tmp_path / "bad.pdf"
    p.write_bytes(raw)
    r = up(p, allow_unverified_provenance=True, override_reason="test")
    assert r["allowed"] is False and r["checks"]["secret_scan"] in ("FAIL", "UNSCANNABLE"), r


def test_modified_printer_settings_blob_is_not_exempt(tmp_path):
    src = FIX / "deck-en.pptx"
    dst = tmp_path / "x.pptx"
    rewrite(src, dst, lambda n, b: b + GH.encode() if n.endswith("printerSettings1.bin") else b)
    r = up(dst, allow_unverified_provenance=True, override_reason="test")
    assert r["allowed"] is False and r["checks"]["secret_scan"] in ("FAIL", "UNSCANNABLE"), r


def test_pdf_id_exemption_is_narrow(tmp_path):
    """The engine writes a non-secret-shaped /ID (no exemption exists any more): the clean fixture passes, any 32-hex /ID is flagged."""
    raw = (FIX / "report-he.pdf").read_bytes()
    assert b"/ID [(shabi-agent-platform-pdf)(shabi-agent-platform-pdf)]" in raw
    hexid = b"a1b2c3d4e5f60718293a4b5c6d7e8f90"
    for new in (b"/ID [<" + hexid + b"><" + hexid + b">]", b"/ID [<5c34356526af9ab189e0e183a7c4bc3b><" + hexid + b">]"):
        p = tmp_path / "x.pdf"
        p.write_bytes(raw.replace(b"/ID [(shabi-agent-platform-pdf)(shabi-agent-platform-pdf)]", new))
        assert up(p, allow_unverified_provenance=True, override_reason="test")["checks"]["secret_scan"] in ("FAIL", "UNSCANNABLE")


# ---- the strict redactor: benign structure passes, secret-shaped runs are still caught
BENIGN = [
    "org/officeDocument/2006/relationships/customXmlProps",
    "com/office/word/2010/wordprocessingDrawing/2006/styles",
    "overrideTableStyleFontSizeAndJustification",
    "Budgetshabi-agent-platformGenerated2026-01-01",
    "+s+tu++++++++++++++stus+stustu+++t+EiDEiDEiDEiD",
    "Z" * 60,
]


@pytest.mark.parametrize("txt", BENIGN)
def test_strict_runs_ignore_benign_structure(txt):
    assert redact_text(txt, strict_runs=True)[1] == 0


@pytest.mark.parametrize("txt", [
    RAND, "x" + RAND + "/" + RAND[:10], RAND.lower(), ("a1b2c3d4" * 6), GH,
    "AKIA" + "IOSFODNN7EXAMPLE", "sk-" + "proj-" + RAND, RAND[:20] + "/" + RAND[20:], "ab" * 20 + RAND,
])
def test_strict_runs_still_catch_secret_shaped_runs(txt):
    assert redact_text(txt, strict_runs=True)[1] >= 1
