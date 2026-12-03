"""validate_pdf deep integrity: catalog loads, every page walks, every stream decodes strictly. Corrupted fixtures must FAIL."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from shabi_platform.artifacts import create_artifact, validate_file
from shabi_platform.artifacts.types import lib_version

pytestmark = pytest.mark.skipif(lib_version("reportlab") is None or lib_version("pypdf") is None, reason="reportlab/pypdf not installed (pip install -e '.[artifacts]')")
SPEC = {"title": "Integrity", "blocks": [{"type": "heading", "level": 1, "text": "Hello"}, {"type": "paragraph", "text": "body text here"}]}
STREAM = re.compile(rb"(?<!end)stream\r?\n(.*?)endstream", re.S)


@pytest.fixture(scope="module")
def good(tmp_path_factory) -> bytes:
    res = create_artifact(kind="report", fmt="pdf", spec=SPEC, out_root=tmp_path_factory.mktemp("pdf"))
    assert res.status == "PASS", res.message
    return Path(res.path).read_bytes()


def _validate(tmp_path, data: bytes):
    p = tmp_path / "x.pdf"
    p.write_bytes(data)
    return validate_file(p, "pdf")


def _codes(rep):
    return {c.name: sorted({f.code for f in c.findings}) for c in rep.checks if c.status == "FAIL"}


def test_good_pdf_passes_and_reports_what_was_checked(tmp_path, good):
    rep = _validate(tmp_path, good)
    assert rep.status == "PASS"
    d = rep.check("integrity").detail
    assert d["pages_walked"] >= 1 and d["streams_decoded"] >= 3 and d["objects_checked"] >= 5


@pytest.mark.parametrize("old,new", [(rb"/Root \d+ 0 R", b"/Root 2 0 R"), (rb"/Type /Catalog", b"/Type /Xatalog"), (rb"/Root \d+ 0 R", b"/Root 999 0 R")])
def test_mangled_root_or_catalog_fails(tmp_path, good, old, new):
    bad = re.sub(old, new, good, count=1)
    assert bad != good
    rep = _validate(tmp_path, bad)
    assert rep.status == "FAIL" and _codes(rep)


def test_every_zeroed_stream_fails(tmp_path, good):
    spans = [m.span(1) for m in STREAM.finditer(good)]
    assert len(spans) >= 3
    for s, e in spans:
        out = bytearray(good)
        out[s:e] = bytes(e - s)
        rep = _validate(tmp_path, bytes(out))
        assert rep.status == "FAIL" and ("integrity" in _codes(rep) or "readable_text" in _codes(rep)), (s, e, _codes(rep))


def test_partially_zeroed_stream_fails(tmp_path, good):
    for s, e in [m.span(1) for m in STREAM.finditer(good)]:
        out = bytearray(good)
        mid = (s + e) // 2
        out[mid:mid + 30] = bytes(30)
        rep = _validate(tmp_path, bytes(out))
        assert rep.status == "FAIL" and "integrity" in _codes(rep)


def test_truncated_flate_stream_fails(tmp_path, good):
    s, e = next(m.span(1) for m in STREAM.finditer(good) if b"/FlateDecode" in good[max(0, m.start() - 80):m.start()])
    bad = good[:s + 20] + bytes([0x20]) * (e - s - 20) + good[e:]  # keep length, destroy the deflate data
    assert _validate(tmp_path, bad).status == "FAIL"


def test_garbage_and_truncated_pdfs_still_fail(tmp_path, good):
    assert _validate(tmp_path, b"%PDF-1.4\n" + b"\x00" * 200 + b"\n%%EOF\n").status == "FAIL"
    assert _validate(tmp_path, good[: len(good) // 2]).status == "FAIL"


def test_flate_decompression_bomb_is_refused_not_inflated(monkeypatch):
    import zlib

    from pypdf.generic import NameObject, StreamObject

    from shabi_platform.artifacts import validate as V
    monkeypatch.setattr(V, "MAX_PDF_STREAM_BYTES", 100_000)
    obj = StreamObject()
    obj._data = zlib.compress(b"\x00" * 5_000_000)
    obj[NameObject("/Filter")] = NameObject("/FlateDecode")
    with pytest.raises(V.PdfBudgetError):
        V._strict_stream_decode(obj)
    # total budget across streams is enforced too
    small = zlib.compress(b"A" * 50_000)
    obj2 = StreamObject()
    obj2._data = small
    obj2[NameObject("/Filter")] = NameObject("/FlateDecode")
    budget = [60_000]
    V._strict_stream_decode(obj2, budget)
    with pytest.raises(V.PdfBudgetError):
        V._strict_stream_decode(obj2, budget)
