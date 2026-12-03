"""Round 9 (HIGH): egress fails closed on anything it does not recognise. The reviewer proved allowed=True with ghp_/AKIA tokens in
each of these containers/encodings; every one must now be refused (FAIL when the secret is found, UNSCANNABLE when it cannot be read)."""
import bz2
import gzip
import io
import lzma
import tarfile
import zipfile
import zlib

import pytest

from shabi_platform.artifacts import egress as E

URL = "https://files.example.org/up"
GH = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
AK = "AKIA" + "IOSFODNN7EXAMPLE"
SECRET_TEXT = f"token {GH} and {AK} here\n"
BAD = ("FAIL", "UNSCANNABLE")


def cfg(**kw):
    return {"egress": {"allowed_hosts": ["files.example.org"], **kw}}


def check(path):
    return E.check_upload(path, destination=URL, classification="public", cfg=cfg(), allow_unverified_provenance=True, override_reason="test")


def deny(tmp_path, data, name="x.bin"):
    p = tmp_path / name
    p.write_bytes(data)
    r = check(p)
    assert r["allowed"] is False and r["checks"]["secret_scan"] in BAD, r
    return r


def zipbytes(entries, method=zipfile.ZIP_DEFLATED):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", method) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return b.getvalue()


def tarbytes(entries):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for k, v in entries.items():
            ti = tarfile.TarInfo(k)
            ti.size = len(v)
            t.addfile(ti, io.BytesIO(v))
    return b.getvalue()


T = SECRET_TEXT.encode()


def test_top_level_gzip(tmp_path):
    assert deny(tmp_path, gzip.compress(T), "a.gz")["checks"]["secret_scan"] == "FAIL"


def test_top_level_bz2(tmp_path):
    assert deny(tmp_path, bz2.compress(T), "a.bz2")["checks"]["secret_scan"] == "FAIL"


def test_top_level_xz_and_zlib(tmp_path):
    assert deny(tmp_path, lzma.compress(T), "a.xz")["checks"]["secret_scan"] == "FAIL"
    assert deny(tmp_path, zlib.compress(T), "a.z")["checks"]["secret_scan"] == "FAIL"


def test_top_level_tar_gz_and_plain_tar(tmp_path):
    assert deny(tmp_path, gzip.compress(tarbytes({"a.txt": T})), "a.tar.gz")["checks"]["secret_scan"] == "FAIL"
    assert deny(tmp_path, tarbytes({"a.txt": T}), "a.tar")["checks"]["secret_scan"] == "FAIL"


@pytest.mark.parametrize("enc", ["utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"])
def test_utf16_and_utf32_text_with_and_without_bom(tmp_path, enc):
    assert deny(tmp_path, SECRET_TEXT.encode(enc), "a.txt")["checks"]["secret_scan"] == "FAIL"


def test_utf16_bomless_longer_text(tmp_path):
    assert deny(tmp_path, ("hello world " * 20 + SECRET_TEXT).encode("utf-16-le"), "a.txt")["checks"]["secret_scan"] == "FAIL"


def test_zip_with_junk_prepended(tmp_path):
    assert deny(tmp_path, b"MZ junk stub " * 10 + zipbytes({"a.txt": T}), "a.exe")["checks"]["secret_scan"] == "FAIL"


def test_junk_prefix_itself_is_scanned(tmp_path):
    assert deny(tmp_path, b"\x00\x01" + T + b"\x00" + zipbytes({"a.txt": b"clean"}), "a.exe")["checks"]["secret_scan"] == "FAIL"


def test_zip_entry_that_is_a_bz2_file(tmp_path):
    assert deny(tmp_path, zipbytes({"a.bz2": bz2.compress(T)}), "a.zip")["checks"]["secret_scan"] == "FAIL"


def test_zip_entry_compressed_with_bz2_method(tmp_path):
    assert deny(tmp_path, zipbytes({"a.txt": T}, method=zipfile.ZIP_BZIP2), "a.zip")["checks"]["secret_scan"] == "FAIL"


def test_zip_entry_in_utf16(tmp_path):
    assert deny(tmp_path, zipbytes({"a.txt": SECRET_TEXT.encode("utf-16")}), "a.zip")["checks"]["secret_scan"] == "FAIL"


def test_ole2_magic_wrapping_gzip(tmp_path):
    r = deny(tmp_path, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 24 + gzip.compress(T), "a.doc")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE" and "OLE2" in " ".join(r["reasons"])


def test_docx_token_split_across_w_t_runs(tmp_path):
    xml = ('<w:document><w:body><w:p><w:r><w:t>' + GH[:10] + '</w:t></w:r><w:r><w:t>' + GH[10:] + '</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>' + AK[:6] + '</w:t></w:r><w:r><w:t xml:space="preserve">' + AK[6:] + '</w:t></w:r></w:p></w:body></w:document>')
    assert deny(tmp_path, zipbytes({"word/document.xml": xml, "[Content_Types].xml": "<Types/>"}), "a.docx")["checks"]["secret_scan"] == "FAIL"


def test_pptx_and_xlsx_style_split_runs(tmp_path):
    a = '<a:p><a:r><a:t>' + GH[:8] + '</a:t></a:r><a:r><a:t>' + GH[8:] + '</a:t></a:r></a:p>'
    assert deny(tmp_path, zipbytes({"ppt/slides/slide1.xml": a}), "a.pptx")["checks"]["secret_scan"] == "FAIL"
    t = '<sst><si><t>' + AK[:7] + '</t><t>' + AK[7:] + '</t></si></sst>'
    assert deny(tmp_path, zipbytes({"xl/sharedStrings.xml": t}), "a.xlsx")["checks"]["secret_scan"] == "FAIL"


@pytest.mark.parametrize("blob,name", [(b"\x28\xb5\x2f\xfd" + b"\x00" * 30, "zstd"), (b"7z\xbc\xaf\x27\x1c" + b"\x00" * 30, "7z"),
                                       (b"Rar!\x1a\x07\x00" + b"\x00" * 30, "RAR")])
def test_unsupported_containers_are_denied(tmp_path, blob, name):
    r = deny(tmp_path, blob, "a.bin")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE" and name in " ".join(r["reasons"])


def test_unknown_binary_is_denied(tmp_path):
    import os
    r = deny(tmp_path, bytes(range(256)) * 40 + os.urandom(2000), "a.dat")
    assert "unscannable content type" in " ".join(r["reasons"])


def test_nul_bytes_are_denied(tmp_path):
    deny(tmp_path, b"hello\x00world\x00" * 100, "a.txt")


def test_truncated_and_corrupt_compressed_streams_are_denied(tmp_path):
    deny(tmp_path, gzip.compress(T)[:-12], "a.gz")
    deny(tmp_path, bz2.compress(T)[:-10], "a.bz2")


def test_decompression_bomb_is_denied(tmp_path):
    p = tmp_path / "bomb.gz"
    p.write_bytes(gzip.compress(b"A" * 5_000_000))
    r = E.check_upload(p, destination=URL, classification="public", cfg=cfg(max_total_bytes=1_000_000), allow_unverified_provenance=True, override_reason="t")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE"


def test_nesting_beyond_max_depth_is_denied(tmp_path):
    data = T
    for _ in range(6):
        data = gzip.compress(data)
    p = tmp_path / "deep.gz"
    p.write_bytes(data)
    r = check(p)
    assert r["allowed"] is False and r["checks"]["secret_scan"] == "UNSCANNABLE"


# --- legitimate content still passes -------------------------------------------------------------------------------------
def test_clean_text_zip_gzip_and_utf16_are_allowed(tmp_path):
    for name, data in [("a.txt", b"hello clean world\n"), ("a.gz", gzip.compress(b"clean")), ("b.txt", "clean".encode("utf-16")),
                       ("c.docx", zipbytes({"word/document.xml": "<w:p><w:t>clean</w:t></w:p>"})), ("d.bz2", bz2.compress(b"clean")),
                       ("e.txt", "שלום עולם".encode("utf-8")), ("f.tar", tarbytes({"a.txt": b"clean"}))]:
        p = tmp_path / name
        p.write_bytes(data)
        r = check(p)
        assert r["checks"]["secret_scan"] == "PASS", (name, r)


def test_png_with_clean_text_chunks_passes_and_compressed_secret_chunk_fails(tmp_path):
    import struct

    def chunk(t, body):
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\x00"))
    ok = tmp_path / "ok.png"
    ok.write_bytes(png + chunk(b"IEND", b""))
    assert check(ok)["checks"]["secret_scan"] == "PASS"
    bad = tmp_path / "bad.png"
    bad.write_bytes(png + chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(T)) + chunk(b"IEND", b""))
    assert check(bad)["checks"]["secret_scan"] == "FAIL"
