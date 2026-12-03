"""Round 13: chunked printable data across structural zip extra fields and long PDF structural comments must be scanned."""
import io
import struct
import zipfile

from shabi_platform.artifacts import egress as E

TOK = "ghp" + "_" + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5"  # built at runtime (no token-shaped literal in the tree)


def _zip_with_extra(extra: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        zi = zipfile.ZipInfo("a.txt")
        zi.extra = extra
        z.writestr(zi, b"hello world\n")
    return buf.getvalue()


def _ux(uid: bytes, gid: bytes) -> bytes:  # Info-ZIP "new unix" 0x7875 with 8-byte uid / gid
    body = bytes([1, len(uid)]) + uid + bytes([len(gid)]) + gid
    return struct.pack("<HH", 0x7875, len(body)) + body


def _scan(data: bytes) -> int:
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "x.zip"
        p.write_bytes(data)
        try:
            return E.scan_artifact(p, E._policy(None))
        except E.Unscannable:
            return 1


def test_token_chunked_across_ux_fields_is_flagged():
    t = TOK.encode()
    extra = _ux(t[0:8], t[8:16]) + _ux(t[16:24], t[24:32]) + _ux(t[32:40], b"\x00")
    assert _scan(_zip_with_extra(extra)) >= 1


def test_clean_ux_field_still_allowed():
    extra = _ux(b"\xe8\x03\x00\x00", b"\xe8\x03\x00\x00")
    assert _scan(_zip_with_extra(extra)) == 0


def test_pdf_structural_prefix_comments_are_joined_and_scanned():
    import tempfile, pathlib
    from shabi_platform.artifacts import egress as eg
    t = TOK.encode()
    base = pathlib.Path("tests/fixtures/artifacts/report-he.pdf").read_bytes()
    nl = base.index(b"\n") + 1
    inject = b"%%EOF" + t[:14] + b"\n" + b"%%EOF" + t[14:28] + b"\n" + b"%PDF-" + t[28:40] + b"\n"
    data = base[:nl] + inject + base[nl:]
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "x.pdf"
        p.write_bytes(data)
        try:
            n = eg.scan_artifact(p, eg._policy(None))
        except eg.Unscannable:
            n = 1
    assert n >= 1
