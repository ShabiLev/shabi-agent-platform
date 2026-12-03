"""Round 10 (HIGH) regressions: compressed data that follows a first stream, appended to images, gzip header fields and PDF embedded
files were accepted without being decompressed/scanned."""
import bz2
import gzip
import io
import struct
import zlib

from shabi_platform.artifacts import egress as E
from tests.test_round9_egress import T, deny, zipbytes  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + b"\x00" * 13 + b"\x00" * 4
IEND = struct.pack(">I", 0) + b"IEND" + b"\x00" * 4
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x01" * 40 + b"\xff\xd9"


def test_concatenated_bz2_second_stream_is_scanned(tmp_path):
    deny(tmp_path, bz2.compress(b"hi") + bz2.compress(T), "a.bz2")


def test_trailing_zlib_stream_is_scanned(tmp_path):
    deny(tmp_path, zlib.compress(b"hi") + zlib.compress(T), "a.z")


def test_compressed_payload_after_png_and_jpeg_is_scanned(tmp_path):
    deny(tmp_path, PNG + IEND + gzip.compress(T), "a.png")
    deny(tmp_path, JPEG + gzip.compress(T), "a.jpg")
    deny(tmp_path, JPEG + zlib.compress(T), "b.jpg")
    deny(tmp_path, JPEG + zipbytes({"s.txt": T}), "c.jpg")


def test_gzip_header_filename_is_scanned(tmp_path):
    raw = bytearray(gzip.compress(b"hi"))
    raw[3] |= 0x08  # FNAME
    raw[10:10] = T.split()[1] + b"\x00"
    deny(tmp_path, bytes(raw), "a.gz")


def test_clean_image_with_trailing_junk_still_allowed_or_denied_never_crashes(tmp_path):
    p = tmp_path / "c.jpg"
    p.write_bytes(JPEG)
    r = E.check_upload(p, destination="https://files.example.org/up", classification="public",
                       cfg={"egress": {"allowed_hosts": ["files.example.org"]}}, allow_unverified_provenance=True, override_reason="t")
    assert r["checks"]["secret_scan"] in ("PASS", "UNSCANNABLE")


def test_pdf_embedded_flate_file_is_scanned(tmp_path):
    import pypdf
    from pypdf.generic import DecodedStreamObject, NameObject
    w = pypdf.PdfWriter()
    w.add_blank_page(100, 100)
    w.add_attachment("a.txt", T)
    for obj in w._objects:
        if hasattr(obj, "get") and obj.get("/Type") == "/EmbeddedFile" and hasattr(obj, "flate_encode") and "/Filter" not in obj:
            obj.set_data(obj.get_data())
    buf = io.BytesIO()
    w.write(buf)
    deny(tmp_path, buf.getvalue(), "a.pdf")
    # a compressed content stream hiding the token
    w2 = pypdf.PdfWriter()
    w2.add_blank_page(100, 100)
    s = DecodedStreamObject()
    s.set_data(T)
    fs = s.flate_encode()
    assert b"ghp_" not in fs._data
    w2._add_object(fs)
    buf2 = io.BytesIO()
    w2.write(buf2)
    deny(tmp_path, buf2.getvalue(), "b.pdf")


def test_xml_split_runs_after_first_megabyte_and_long_tags(tmp_path):
    gh = T.split()[1].decode()
    runs = "".join(f"<w:r><w:t>{c}</w:t></w:r>" for c in gh)
    big = "<root>" + "<a>x</a>" * 200_000 + "<w:p>" + runs + "</w:p></root>"
    deny(tmp_path, big.encode(), "big.xml")
    long_tag = "<w:p><w:r><w:t>" + gh[:10] + "</w:t></w:r><x " + "a" * 3000 + "/><w:r><w:t>" + gh[10:] + "</w:t></w:r></w:p>"
    deny(tmp_path, long_tag.encode(), "t.xml")
