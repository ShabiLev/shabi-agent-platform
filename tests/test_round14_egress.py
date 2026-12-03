"""Round 14 (independent security re-review): a token split ACROSS zip entries and 9-byte %PDF-/%%EOF prefixed comments must be seen."""
import io
import pathlib
import tempfile
import zipfile

from shabi_platform.artifacts import egress as E
from test_round13_egress import TOK, _ux

T = TOK.encode()


def _zip_entries(extras):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, ex in enumerate(extras):
            zi = zipfile.ZipInfo(f"f{i}.txt")
            zi.extra = ex
            z.writestr(zi, b"hello\n")
    return buf.getvalue()


def _scan(data, suffix):
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / ("x" + suffix)
        p.write_bytes(data)
        try:
            return E.scan_artifact(p, E._policy(None))
        except E.Unscannable:
            return 1


def test_token_split_across_zip_entries_is_flagged():
    e1 = _ux(T[0:8], T[8:16]) + _ux(T[16:24], T[24:28])
    e2 = _ux(T[28:36], T[36:40])
    assert _scan(_zip_entries([e1, e2]), ".zip") >= 1


def test_clean_multi_entry_zip_is_allowed():
    ok = _ux(b"\xe8\x03\x00\x00", b"\xe8\x03\x00\x00")
    assert _scan(_zip_entries([ok, ok, ok]), ".zip") == 0


def test_nine_byte_pdf_prefix_comments_are_joined_and_scanned():
    base = pathlib.Path("tests/fixtures/artifacts/report-he.pdf").read_bytes()
    nl = base.index(b"\n") + 1
    inject = b"".join((b"%PDF-" if i % 2 else b"%%EOF") + T[i * 4:i * 4 + 4] + b"\n" for i in range(10))
    assert _scan(base[:nl] + inject + base[nl:], ".pdf") >= 1


def test_clean_pdf_header_and_eof_still_pass():
    base = pathlib.Path("tests/fixtures/artifacts/report-he.pdf").read_bytes()
    assert _scan(base, ".pdf") == 0


def test_token_split_across_two_long_pdf_comments_is_flagged():
    base = pathlib.Path("tests/fixtures/artifacts/report-he.pdf").read_bytes()
    nl = base.index(b"\n") + 1
    inject = b"%" + T[:20] + b"\n%" + T[20:40] + b"\n"
    assert _scan(base[:nl] + inject + base[nl:], ".pdf") >= 1


def test_token_split_across_unknown_id_zip_extra_fields_is_flagged():
    import struct
    def unk(chunk):
        return struct.pack("<HH", 0xCAFE, len(chunk)) + chunk
    z = _zip_entries([unk(T[0:10]), unk(T[10:20]), unk(T[20:30]), unk(T[30:40])])
    assert _scan(z, ".zip") >= 1
