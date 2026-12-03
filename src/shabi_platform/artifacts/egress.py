"""Egress policy check for artifacts (P1-H-08): decide whether an artifact MAY be uploaded to an external destination.

This module only DECIDES; it never opens a socket and the engine makes no network calls. Default is deny (fail closed):
the destination host must be allow-listed in ``config/artifacts.yaml`` (``egress.allowed_hosts``, empty by default), the caller must
declare a classification that is not blocked (``confidential`` etc.; an undeclared classification is blocked), the artifact must
match its provenance sidecar (not tampered), and its extracted text must contain no secret-shaped content.
"""
from __future__ import annotations

import bz2
import gzip
import hashlib
import html
import io
import lzma
import re
import struct
import tarfile
import zipfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..redaction import redact_text
from .config import load_config

DEFAULT_EGRESS = {"allowed_hosts": [], "blocked_classifications": ["confidential", "restricted", "secret", "internal", "pii", "customer-data"],
                  "allowed_classifications": ["public"], "require_classification": True, "max_scan_bytes": 20_000_000,
                  "max_entries": 2000, "max_total_bytes": 100_000_000, "max_ratio": 200, "max_pdf_pages": 5000, "max_depth": 4}
_TAGS = re.compile(r"<[^>]{0,200000}>")
_PARA_END = re.compile(r"</(?:w|a):p>|</p>|<(?:w|a):br\s*/?>|</row>|</si>|</w:tc>|</a:tc>")
_XMLISH = (".xml", ".rels", ".txt", ".csv", ".json", ".html", ".htm", ".svg", ".md", ".yaml", ".yml")
_WINDOW = 1_000_000
_OVERLAP = 1024
_MAGIC_ZLIB = (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda")
# containers this module cannot open: recognised and DENIED (never treated as opaque text)
_UNSUPPORTED = (
    (b"\x28\xb5\x2f\xfd", "zstd"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"Rar!\x1a\x07", "RAR"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "OLE2/CFB"),
    (b"MSCF", "CAB"), (b"\x1f\x9d", "compress(.Z)"), (b"LZIP", "lzip"), (b"\x04\x22\x4d\x18", "lz4"), (b"\x5d\x00\x00", "lzma-alone"),
    (b"\x89LZO", "lzo"), (b"070701", "cpio"), (b"070707", "cpio"), (b"!<arch>", "ar"), (b"\x60\xea", "ARJ"), (b"ZOO ", "zoo"),
)
_CONTAINER_KINDS = {"zip", "pdf", "gzip", "bz2", "xz", "zlib", "tar", "png"}


class Unscannable(Exception):
    """The content could not be scanned completely (truncated, unreadable, or over a decompression budget). Egress fails closed."""


class _Ctx:
    """Scan state shared across nested containers: the remaining decompressed-byte budget and the nesting depth."""

    def __init__(self, pol: dict, budget: list[int] | None = None, depth: int = 0, zip_struct: list | None = None):
        self.pol = pol
        self.budget = budget if budget is not None else [int(pol["max_total_bytes"])]
        self.depth = depth
        self.zip_struct = zip_struct if zip_struct is not None else [b"", 0]  # [tail kept for overlap, total structural bytes seen]

    def deeper(self) -> "_Ctx":
        if self.depth + 1 > int(self.pol.get("max_depth", 4)):
            raise Unscannable("containers are nested deeper than egress.max_depth")
        return _Ctx(self.pol, self.budget, self.depth + 1, self.zip_struct)


def _policy(cfg: dict | None) -> dict[str, Any]:
    cfg = cfg or load_config()
    out = dict(DEFAULT_EGRESS)
    out.update(cfg.get("egress") or {})
    return out


def _scan_window(text: str) -> int:
    return redact_text(text, strict_runs=True)[1]


_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
_PI = re.compile(r"<\?(.*?)\?>", re.S)
_DECL = re.compile(r"<![A-Za-z][^<>]*>")
# a tag whose quoted attribute values may contain '>' ; neither alternative can cross a '<', so an unterminated quote never rescans (linear)
_TAGQ = re.compile(r"<(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*>")
_ATTR = re.compile(r"\"([^\"<]*)\"|'([^'<]*)'")
_INSTR = re.compile(r"<(?:w:)?(?:instrText|delText|delInstrText)\b[^<>]*>.*?</(?:w:)?(?:instrText|delText|delInstrText)>", re.S)


def _neutralise(txt: str) -> tuple[str, str]:
    """(text with CDATA unwrapped and comments / processing instructions / declarations removed, the removed bodies for a separate scan).
    CDATA content is escaped so that a literal ``<`` inside it is not later mistaken for a tag."""
    bodies = [m.group(1) for m in _COMMENT.finditer(txt)] + [m.group(1) for m in _PI.finditer(txt)]
    if "<!" in txt or "<?" in txt:
        txt = _CDATA.sub(lambda m: html.escape(m.group(1), quote=False), txt)
        txt = _PI.sub("", _COMMENT.sub("", txt))
        txt = _DECL.sub("", txt)
    return txt, "\n".join(bodies)


def _attr_glue(txt: str) -> str:
    """Attribute values glued to the ELEMENT TEXT next to them (attribute-less tags are transparent): ``<r id="ab"><t>cd</t>`` reads ``abcd``.
    Attribute values of tags that touch no text stay space-separated, so a long run of attribute-only tags does not become one huge run."""
    parts: list[tuple[bool, str]] = []  # (is_attribute_tag, text)
    pos = 0
    txt = _PARA_END.sub(chr(10), txt)
    for m in _TAGQ.finditer(txt):
        if m.start() > pos:
            parts.append((False, txt[pos:m.start()]))
        vals = [x or y for x, y in _ATTR.findall(m.group(0))]
        if vals:
            parts.append((True, " ".join(vals)))
        pos = m.end()
    if pos < len(txt):
        parts.append((False, txt[pos:]))
    out: list[str] = []
    for i, (is_attr, t) in enumerate(parts):
        if is_attr:
            out.append(("" if i and not parts[i - 1][0] else " ") + t + ("" if i + 1 < len(parts) and not parts[i + 1][0] else " "))
        else:
            out.append(t)
    return "".join(out)


def _join_ooxml(txt: str) -> str:
    """Text runs (``<w:t>``/``<a:t>``/``<t>``) of one paragraph joined with no separator: a secret split across runs is contiguous."""
    joined = _TAGQ.sub("", _PARA_END.sub("\n", txt))
    return html.unescape(joined) if "&" in joined else joined


def _ooxml_variants(txt: str) -> list[str]:
    """Every textual reading of an XML-ish window that a split secret could hide in (deduplicated): tags as spaces, runs joined, runs joined with
    field-code / deleted-text elements removed (a token split by ``instrText``/``delText`` between runs), CDATA unwrapped, comments / PIs
    removed from the join and scanned on their own, and attribute values glued to adjacent element text."""
    base, bodies = _neutralise(txt)
    naive = _TAGS.sub("", _PARA_END.sub(chr(10), txt))  # the plain "strip up to the first '>'" reading (also covers an unterminated quote)
    out = [_TAGS.sub(" ", txt), html.unescape(naive) if "&" in naive else naive, _join_ooxml(txt), _TAGQ.sub(" ", base), _join_ooxml(base)]
    if _INSTR.search(base):
        out.append(_join_ooxml(_INSTR.sub("", base)))
    if "=" in base:
        out.append(html.unescape(_attr_glue(base)))
    if bodies:
        out.append(bodies)
        out.append(html.unescape(bodies))
    seen: set[str] = set()
    return [v for v in out if v and not (v in seen or seen.add(v))]


def _scan_text(txt: str, xmlish: bool) -> int:
    hits = _scan_window(txt)
    if xmlish or txt.lstrip()[:1] == "<":
        hits += sum(_scan_window(v) for v in _ooxml_variants(txt))
    return hits


def _looks_binary(chunk: bytes) -> bool:
    if not chunk:
        return False
    if b"\x00" in chunk:
        return True
    ctrl = len(chunk.translate(None, _TEXT_BYTES))
    return ctrl / len(chunk) > 0.02


_TEXT_BYTES = bytes([9, 10, 12, 13]) + bytes(range(32, 127)) + bytes(range(128, 256))


def _utf_kind(head: bytes) -> str | None:
    """UTF-16/32 text by BOM, or heuristically for BOM-less data (NULs on a fixed stride)."""
    if head.startswith(b"\xff\xfe\x00\x00"):
        return "utf32le"
    if head.startswith(b"\x00\x00\xfe\xff"):
        return "utf32be"
    if head.startswith(b"\xff\xfe"):
        return "utf16le"
    if head.startswith(b"\xfe\xff"):
        return "utf16be"
    s = head[:4096]
    n = len(s) // 4
    if n >= 4:
        z = [s[i:n * 4:4].count(0) for i in range(4)]
        if z[0] < n * 0.05 and z[1] > n * 0.5 and z[2] > n * 0.5 and z[3] > n * 0.5:
            return "utf32le"
        if z[3] < n * 0.05 and z[0] > n * 0.5 and z[1] > n * 0.5 and z[2] > n * 0.5:
            return "utf32be"
    n = len(s) // 2
    if n >= 4:
        even, odd = s[0:n * 2:2].count(0), s[1:n * 2:2].count(0)
        if odd > n * 0.7 and even < n * 0.05:
            return "utf16le"
        if even > n * 0.7 and odd < n * 0.05:
            return "utf16be"
    return None


def _sniff(head: bytes) -> str:
    """Classify by magic bytes / content. Containers are recognised BY MAGIC, never by file name."""
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip"
    if head[:1024].find(b"%PDF-") >= 0 and (head.startswith(b"%PDF-") or _looks_binary(head[:2048])):
        return "pdf"
    if head.startswith(b"\x1f\x8b"):
        return "gzip"
    if head.startswith(b"BZh") and head[3:4].isdigit():
        return "bz2"
    if head.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    if head[:2] in _MAGIC_ZLIB and ((head[0] << 8) | head[1]) % 31 == 0:
        return "zlib"
    for magic, name in _UNSUPPORTED:
        if head.startswith(magic):
            return "unsupported:" + name
    if head[257:262] == b"ustar":
        return "tar"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith((b"\xff\xd8\xff", b"GIF87a", b"GIF89a")) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return "image"
    utf = _utf_kind(head)
    if utf:
        return utf
    return "binary" if _looks_binary(head) else "text"


def _read_rest(head: bytes, read, ctx: _Ctx, cap: int | None = None) -> bytes:
    buf = bytearray(head)
    ctx.budget[0] -= len(head)
    while True:
        if ctx.budget[0] < 0 or (cap is not None and len(buf) > cap):
            raise Unscannable("decompressed content exceeds the scan budget")
        chunk = read(_WINDOW)
        if not chunk:
            break
        ctx.budget[0] -= len(chunk)
        buf += chunk
    if ctx.budget[0] < 0:
        raise Unscannable("decompressed content exceeds the scan budget")
    return bytes(buf)


def _loose_scan(data: bytes) -> int:
    """Hit count over bytes that are NOT trusted to be one text encoding (junk prefixes, trailers, image bytes, binary blobs)."""
    hits = 0
    step = _WINDOW
    for off in range(0, max(len(data), 1), step):
        seg = data[max(0, off - _OVERLAP):off + step]
        hits += _scan_window(seg.decode("utf-8", "replace")) + _scan_window(seg.decode("latin-1"))
        for sub in (seg, seg[1:]):
            hits += _scan_window(sub[: len(sub) - len(sub) % 2].decode("utf-16-le", "replace"))
    return hits


def _scan_stream(read, ctx: _Ctx, *, xmlish: bool = False, entry_cap: int | None = None) -> int:
    """Scan a byte stream. Content is classified by magic from its first window: containers are opened and scanned recursively (within
    ``ctx``'s budget/depth); text (UTF-8/16/32, cp125x) is scanned in overlapping windows; anything else is DENIED as an unscannable
    content type (after still counting any secret-shaped hits, so a real secret is reported as FAIL, not just UNSCANNABLE)."""
    head = read(_WINDOW)
    if not head:
        return 0
    kind = _sniff(head)
    if kind.startswith("unsupported:"):
        raise Unscannable(f"{kind[12:]} container cannot be scanned")
    if kind == "image":
        data = _read_rest(head, read, ctx, entry_cap)
        return _scan_image(data, ctx)
    if kind in _CONTAINER_KINDS or kind == "binary":
        data = _read_rest(head, read, ctx, entry_cap)
        if kind == "binary":
            kind = _classify_binary(data)
        return _scan_container(data, kind, ctx)
    return _scan_text_stream(head, read, kind, ctx, xmlish=xmlish, entry_cap=entry_cap)


def _classify_binary(data: bytes) -> str:
    eocd = data.rfind(b"PK\x05\x06", max(0, len(data) - 65_557 - 22))
    if eocd >= 0:
        return "zip"  # zip with a junk prefix (self-extracting style): Python locates the central directory from the end
    try:
        if tarfile.is_tarfile(io.BytesIO(data)):
            return "tar"
    except Exception:  # noqa: BLE001
        pass
    return "binary"


def _scan_text_stream(head: bytes, read, kind: str, ctx: _Ctx, *, xmlish: bool, entry_cap: int | None) -> int:
    enc = {"utf16le": "utf-16-le", "utf16be": "utf-16-be", "utf32le": "utf-32-le", "utf32be": "utf-32-be"}.get(kind)
    unit = 4 if enc and "32" in enc else 2
    hits = 0
    tail = b""
    seen = 0
    chunk = head
    binary = False
    while chunk:
        seen += len(chunk)
        ctx.budget[0] -= len(chunk)
        if ctx.budget[0] < 0 or (entry_cap is not None and seen > entry_cap):
            raise Unscannable("decompressed content exceeds the scan budget")
        data = tail + chunk
        if enc:
            usable = len(data) - len(data) % unit
            body, carry = data[:usable], data[usable:]
            btxt = body.decode(enc, "replace")
            xmlish = xmlish or btxt.lstrip("﻿ \t\r\n")[:1] == "<"  # XML treatment is a property of the whole file, not of one window
            hits += _scan_text(btxt, xmlish)
            tail = body[-_OVERLAP:] + carry
        else:
            if _looks_binary(chunk):
                binary = True
            dtxt = data.decode("utf-8", "replace")
            xmlish = xmlish or dtxt.lstrip("﻿ \t\r\n")[:1] == "<"
            hits += _scan_text(dtxt, xmlish)
            hits += _scan_window(data.decode("latin-1"))
            tail = data[-_OVERLAP:]
        chunk = read(_WINDOW)
    if kind == "image":
        return hits
    if binary and not hits:
        raise Unscannable("unscannable content type (binary data that is not a recognised, scannable format)")
    return hits


class _NotZip(Unscannable):
    """The bytes are not a readable zip (callers probing candidate regions may treat this as 'not a zip'; everything else fails closed)."""


_MAX_PAD = 65_536  # zero / whitespace padding tolerated in one unaccounted range
_MAX_PROBES = 2048  # candidate compressed-stream starts examined in one unknown region before the scan fails closed
_MAX_MEMBERS = 1000
_PROBE_RE = re.compile(rb"\x1f\x8b\x08|BZh[1-9]|\xfd7zXZ\x00|PK\x03\x04|\x78[\x01\x5e\x9c\xda]")
_ZIP_EXTRA_OK = {0x0001, 0x000A, 0x5455, 0x5855, 0x7855, 0x7875}  # zip64 sizes, NTFS/unix timestamps, uid/gid: skipped ONLY if the fixed layout matches
_JPEG_MARK = re.compile(rb"\xff[\x01-\xcf\xd8-\xfe]")
_WS = b" \t\r\n\f\x00"


def _scan_unaccounted(data: bytes, ctx: _Ctx) -> int:
    """STRUCTURAL RULE (best effort, see docs/THREAT_MODEL.md "Egress residual risks, PROPOSED"): every byte RANGE that a parser of this module does
    not itself consume is parsed-and-scanned or provably structural; this does not cover pixel/entropy-coded data or encodings the scanner does not
    model. A byte range that no parser accounts for must be (a) bounded zero padding, or (b) decodable: it is scanned as text / opened as a nested container, probed for embedded
    compressed streams, and anything opaque (binary of no recognised format, undecodable compressed data) raises ``Unscannable``."""
    if not data:
        return 0
    if not data.strip(b"\x00"):
        if len(data) > _MAX_PAD:
            raise Unscannable(f"{len(data)} bytes of padding where none belongs")
        return 0
    hits = _loose_scan(data)
    if hits:
        return hits
    hits += _scan_stream(io.BytesIO(data).read, ctx)  # opaque binary raises Unscannable here
    return hits + _probe_region(data, ctx)


def _partial(dec, mv, ctx: _Ctx) -> bytes:
    """Decode as much of ``mv`` as the decompressor accepts (errors end the attempt, the decoded prefix is kept), within the budget."""
    out = bytearray()
    step = 4096
    try:
        for i in range(0, len(mv), step):
            out += dec.decompress(bytes(mv[i:i + step]))
            if len(out) > max(ctx.budget[0], 0):
                raise Unscannable("decompressed content exceeds the scan budget")
            if getattr(dec, "eof", False):
                break
    except (zlib.error, OSError, ValueError, EOFError, lzma.LZMAError):
        pass
    return bytes(out)


def _probe_region(data: bytes, ctx: _Ctx) -> int:
    """Bounded, fail-closed probe of an UNKNOWN region for compressed payloads that start inside it. Linear: candidates are located by one
    regex pass and decoded from a zero-copy view. More than ``_MAX_PROBES`` candidates means the region cannot be vetted -> Unscannable."""
    hits = 0
    n = 0
    mv = memoryview(data)
    inner = None
    for m in _PROBE_RE.finditer(data):
        n += 1
        if n > _MAX_PROBES:
            raise Unscannable("too many embedded-stream candidates in an unaccounted region")
        pos = m.start()
        magic = m.group(0)
        if inner is None:
            inner = ctx.deeper()
        if magic[:2] == b"PK":
            try:
                hits += _scan_zip(bytes(data[pos:]), inner)
            except _NotZip:
                try:
                    hits += _scan_local_entries(bytes(data[pos:]), inner, strict=False)[0]
                except (zlib.error, OSError, ValueError, EOFError):
                    pass
            else:
                break  # a real zip: everything after it is its own members
            continue
        if magic[:1] == b"B":
            dec = bz2.BZ2Decompressor()
        elif magic[:1] == b"\xfd":
            dec = lzma.LZMADecompressor()
        elif magic[:1] == b"\x1f":
            dec = zlib.decompressobj(31)
        else:
            dec = zlib.decompressobj(15)
        out = _partial(dec, mv[pos:], ctx)
        if out:
            hits += _loose_scan(out)
            if _sniff(out[:64]) in _CONTAINER_KINDS | {"image"}:
                hits += _scan_stream(io.BytesIO(out).read, inner)
    return hits


def _scan_container(data: bytes, kind: str, ctx: _Ctx) -> int:
    if kind == "zip":
        return _scan_zip(data, ctx)
    if kind == "pdf":
        return _scan_pdf(data, ctx)
    if kind == "png":
        return _scan_png(data, ctx)
    if kind == "tar":
        return _scan_tar(data, ctx)
    if kind in ("gzip", "bz2", "xz", "zlib"):
        return _scan_compressed(data, kind, ctx)
    # unknown binary: still report real secrets, but never allow content we cannot read
    hits = _loose_scan(data)
    if hits:
        return hits
    raise Unscannable("unscannable content type (binary data that is not a recognised, scannable format)")


def _inflate_run(dec, mv, pos: int, out: bytearray, limit: int) -> int:
    """Feed ``mv[pos:]`` to ``dec`` until its stream ends; returns the offset just past the stream. Truncation / budget -> Unscannable."""
    bz = not hasattr(dec, "unconsumed_tail")
    while not dec.eof:
        if bz:
            if dec.needs_input:
                if pos >= len(mv):
                    raise Unscannable("truncated compressed stream")
                chunk = bytes(mv[pos:pos + 65_536])
                pos += len(chunk)
                piece = dec.decompress(chunk, _WINDOW)
            else:
                piece = dec.decompress(b"", _WINDOW)
        else:
            tail = dec.unconsumed_tail
            if tail:
                piece = dec.decompress(tail, _WINDOW)
            elif pos < len(mv):
                chunk = bytes(mv[pos:pos + 65_536])
                pos += len(chunk)
                piece = dec.decompress(chunk, _WINDOW)
            else:
                raise Unscannable("truncated compressed stream")
        out += piece
        if len(out) > limit:
            raise Unscannable("decompressed content exceeds the scan budget")
    return pos - len(dec.unused_data)


def _gzip_header(data: bytes, pos: int) -> tuple[int, bytes]:
    """Parse one gzip member header; returns (offset of the deflate data, the free-text header fields FEXTRA/FNAME/FCOMMENT)."""
    if data[pos:pos + 3] != b"\x1f\x8b\x08" or len(data) < pos + 10:
        raise Unscannable("gzip member header unreadable")
    flg = data[pos + 3]
    p = pos + 10
    fields = bytearray()
    if flg & 4:
        xlen = int.from_bytes(data[p:p + 2], "little")
        fields += data[p + 2:p + 2 + xlen]
        p += 2 + xlen
    for bit in (8, 16):
        if flg & bit:
            end = data.find(b"\x00", p)
            if end < 0:
                raise Unscannable("gzip header string unterminated")
            fields += data[p:end] + b"\n"
            p = end + 1
    if flg & 2:
        p += 2
    if flg & 0xE0 or p > len(data):
        raise Unscannable("gzip header has reserved flags or is truncated")
    return p, bytes(fields)


def _decompress_all(data: bytes, kind: str, ctx: _Ctx) -> tuple[bytes, bytes, bytes]:
    """-> (decompressed output, trailing bytes after the stream(s), header free-text fields). kind: gzip|bz2|xz|zlib|deflate."""
    limit = max(ctx.budget[0], 0)
    out = bytearray()
    hdr = b""
    mv = memoryview(data)
    try:
        if kind == "gzip":
            pos = 0
            for _ in range(_MAX_MEMBERS + 1):
                p, fields = _gzip_header(data, pos)
                hdr += fields
                pos = _inflate_run(zlib.decompressobj(-15), mv, p, out, limit) + 8  # + CRC32/ISIZE trailer
                if pos > len(data):
                    raise Unscannable("truncated gzip trailer")
                if data[pos:pos + 2] != b"\x1f\x8b":
                    break
            else:
                raise Unscannable("too many concatenated gzip members")
            trailing = data[pos:]
        else:
            dec = {"bz2": bz2.BZ2Decompressor, "xz": lzma.LZMADecompressor, "zlib": zlib.decompressobj,
                   "deflate": lambda: zlib.decompressobj(-15)}[kind]()
            trailing = data[_inflate_run(dec, mv, 0, out, limit):]
    except Unscannable:
        raise
    except (OSError, EOFError, ValueError, lzma.LZMAError, zlib.error) as exc:
        raise Unscannable(f"{kind} stream unreadable ({type(exc).__name__})") from exc
    return bytes(out), trailing, hdr


def _scan_compressed(data: bytes, kind: str, ctx: _Ctx) -> int:
    inner = ctx.deeper()
    out, trailing, hdr = _decompress_all(data, kind, ctx)
    hits = _scan_unaccounted(hdr, inner)  # header fields (FNAME / FCOMMENT / FEXTRA) must be text: binary there is unaccounted
    hits += _scan_unaccounted(trailing, inner)  # data after the end of the stream (concatenated streams / junk)
    return hits + _scan_stream(io.BytesIO(out).read, inner)


def _scan_tar_header(blk: bytes, ctx: _Ctx) -> int:
    """512-byte header: text fields are scanned; bytes after the terminating NUL of a text field must be NUL (else unaccounted)."""
    hits = 0
    vals = []
    for a, b in ((0, 100), (157, 257), (265, 297), (297, 329), (345, 500), (500, 512)):
        val, _, rest = blk[a:b].partition(b"\x00")
        vals.append(val)
        if rest.strip(b"\x00"):
            hits += _scan_unaccounted(rest.lstrip(b"\x00"), ctx)
    return hits + _scan_unaccounted(b"\n".join(vals), ctx)


def _scan_tar(data: bytes, ctx: _Ctx) -> int:
    """Walk every 512-byte block: headers, member data, block padding, end-of-archive blocks and whatever follows them."""
    inner = ctx.deeper()
    hits = 0
    pos, n, zeros, count = 0, len(data), 0, 0
    try:
        while pos + 512 <= n:
            blk = data[pos:pos + 512]
            if not blk.strip(b"\x00"):
                pos += 512
                zeros += 1
                if zeros >= 2:
                    break
                continue
            zeros = 0
            ti = tarfile.TarInfo.frombuf(blk, "utf-8", "surrogateescape")
            count += 1
            if count > int(ctx.pol["max_entries"]):
                raise Unscannable(f"more than {ctx.pol['max_entries']} tar entries (egress.max_entries)")
            hits += _scan_tar_header(blk, inner)
            dstart = pos + 512
            dend = dstart + ti.size
            if dend > n:
                raise Unscannable("truncated tar member")
            body = data[dstart:dend]
            typ = ti.type
            if typ in (b"0", b"\x00", b"7"):
                if ti.size > max(ctx.budget[0], 0):
                    raise Unscannable("tar entry exceeds the scan budget")
                hits += _scan_stream(io.BytesIO(body).read, inner, xmlish=ti.name.lower().endswith(_XMLISH))
            elif typ in (b"x", b"g"):
                hits += _loose_scan(body)
            elif typ in (b"L", b"K"):
                val, _, rest = body.partition(b"\x00")
                hits += _loose_scan(val) + _scan_unaccounted(rest.lstrip(b"\x00"), inner)
            elif typ == b"S":
                raise Unscannable("GNU sparse tar members cannot be scanned")
            elif ti.size:
                hits += _scan_unaccounted(body, inner)
            padded = -(-ti.size // 512) * 512
            hits += _scan_unaccounted(data[dend:dstart + padded], inner)
            pos = dstart + padded
    except Unscannable:
        raise
    except (tarfile.TarError, OSError, EOFError, ValueError) as exc:
        raise Unscannable(f"tar archive unreadable ({type(exc).__name__})") from exc
    return hits + _scan_unaccounted(data[pos:], inner)  # anything after the end-of-archive marker


def _inflate(blob: bytes, ctx: _Ctx, limit: int = 2_000_000) -> int:
    d = zlib.decompressobj()
    out = d.decompress(blob, limit)
    if d.unconsumed_tail:
        raise Unscannable("PNG text chunk exceeds the scan budget")
    return _loose_scan(out) + _scan_unaccounted(d.unused_data, ctx)


def _scan_png(data: bytes, ctx: _Ctx) -> int:
    """Every chunk is walked: text / metadata / unknown chunks are scanned (and probed), compressed text chunks are inflated, the IDAT
    stream must end exactly (no junk inside it), and anything after IEND is an accounted stream or the scan refuses."""
    hits = _loose_scan(data)
    pos = 8
    idat: list[bytes] = []
    end_seen = False
    try:
        while pos + 12 <= len(data):
            length = int.from_bytes(data[pos:pos + 4], "big")
            typ = data[pos + 4:pos + 8]
            if pos + 12 + length > len(data):
                raise Unscannable("truncated PNG chunk")
            body = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if typ == b"IDAT":
                idat.append(body)
                continue
            if typ == b"zTXt":
                _kw, _, rest = body.partition(b"\x00")
                hits += _inflate(rest[1:], ctx)
            elif typ == b"iTXt":
                _kw, _, rest = body.partition(b"\x00")
                if rest[:1] == b"\x01":
                    parts = rest[2:].split(b"\x00", 2)
                    hits += _inflate(parts[2], ctx) if len(parts) == 3 else 0
            if typ != b"IEND":
                hits += _probe_region(body, ctx)
            else:
                end_seen = True
                break
    except zlib.error as exc:
        raise Unscannable("PNG text chunk unreadable") from exc
    if not end_seen:
        raise Unscannable("PNG has no IEND chunk (truncated or malformed)")
    if idat:
        _pix, trailing, _h = _decompress_all(b"".join(idat), "zlib", ctx)
        hits += _scan_unaccounted(trailing, ctx)  # junk after the end of the image's zlib stream
    return hits + _scan_unaccounted(data[pos:], ctx)  # data after IEND


_RUNS = re.compile(rb"(.)\1{3,}", re.S)
_HEX_BYTES = re.compile(rb"[0-9A-Fa-f]{32,}")


def _scan_coded(data: bytes) -> int:
    """Scan fixed-format / entropy-coded image bytes (quantisation & Huffman tables, scan data, palettes). Runs of one repeated byte
    (e.g. the 50 x 0x32 tail of a standard quantisation table, flat image areas) are collapsed first: they are not secret-shaped, but the
    strict-run redactor would flag them in every ordinary JPEG. Real tokens contain no 4-byte uniform runs and are still found."""
    if not data:
        return 0
    hits = _loose_scan(_RUNS.sub(rb"\1\1\1", data))
    # the collapse above drops characters of a secret that itself has a 4-run (``aaaa`` inside 32 hex): also scan the hex digits alone,
    # un-collapsed, so a 32+ hex run is never lost to it (uniform fills such as the 0x32 tail of a quantisation table have < 8 distinct digits).
    return hits + _loose_scan(b"\n".join(m.group(0) for m in _HEX_BYTES.finditer(data) if len(set(m.group(0))) >= 8))


def _seg(payload: bytes, ctx: _Ctx) -> int:
    return (_loose_scan(payload) if payload else 0) + _probe_region(payload, ctx)


def _scan_jpeg(data: bytes, ctx: _Ctx) -> int:
    """Walk SOI/marker segments: every segment payload (APPn/COM/DQT/...) is scanned and probed, entropy-coded data is scanned, bytes
    between segments are unaccounted, and everything after EOI is an accounted stream (or the scan refuses)."""
    hits, pos, n, eoi = 0, 2, len(data), False
    while pos < n:
        if data[pos] != 0xFF:
            m = _JPEG_MARK.search(data, pos)
            end = m.start() if m else n
            hits += _scan_unaccounted(data[pos:end], ctx)
            pos = end
            continue
        while pos + 1 < n and data[pos + 1] == 0xFF:
            pos += 1
        if pos + 1 >= n:
            break
        mk = data[pos + 1]
        if mk == 0xD9:
            pos += 2
            eoi = True
            break
        if mk == 0x00 or mk == 0x01 or 0xD0 <= mk <= 0xD8:
            pos += 2
            continue
        if pos + 4 > n:
            raise Unscannable("truncated JPEG segment")
        length = int.from_bytes(data[pos + 2:pos + 4], "big")
        if length < 2 or pos + 2 + length > n:
            raise Unscannable("malformed JPEG segment length")
        if 0xC0 <= mk <= 0xCF or mk in (0xDB, 0xDD, 0xDA):  # SOF / DHT / DQT / DRI / SOS header: fixed-format tables
            hits += _scan_coded(data[pos + 4:pos + 2 + length])
        else:
            hits += _seg(data[pos + 4:pos + 2 + length], ctx)  # APPn / COM / unknown: free-form payloads
        pos += 2 + length
        if mk == 0xDA:  # start of scan: entropy-coded image data up to the next real marker
            m = _JPEG_MARK.search(data, pos)
            end = m.start() if m else n
            hits += _scan_coded(data[pos:end])
            pos = end
    if not eoi:
        raise Unscannable("JPEG has no EOI marker (truncated or malformed)")
    return hits + _scan_unaccounted(data[pos:], ctx)


def _gif_blocks(data: bytes, pos: int, out: list[bytes]) -> int:
    n = len(data)
    while True:
        if pos >= n:
            raise Unscannable("truncated GIF data sub-block")
        size = data[pos]
        pos += 1
        if size == 0:
            return pos
        if pos + size > n:
            raise Unscannable("truncated GIF data sub-block")
        out.append(data[pos:pos + size])
        pos += size


def _scan_gif(data: bytes, ctx: _Ctx) -> int:
    n = len(data)
    if n < 13:
        raise Unscannable("truncated GIF")
    pos = 13
    if data[10] & 0x80:
        pos += 3 * (2 << (data[10] & 7))
    hits = _scan_coded(data[:pos])
    while True:
        if pos >= n:
            raise Unscannable("GIF has no trailer (truncated or malformed)")
        b = data[pos]
        if b == 0x3B:
            pos += 1
            break
        sub: list[bytes] = []
        if b == 0x21:
            pos = _gif_blocks(data, pos + 2, sub)
            hits += _seg(b"".join(sub), ctx)  # comment / application / plain-text extension payloads, sub-block framing removed
        elif b == 0x2C:
            if pos + 10 > n:
                raise Unscannable("truncated GIF image descriptor")
            lflags = data[pos + 9]
            pos += 10
            if lflags & 0x80:
                pos += 3 * (2 << (lflags & 7))
            pos = _gif_blocks(data, pos + 1, sub)
            hits += _scan_coded(b"".join(sub))
        else:
            raise Unscannable("unexpected byte where a GIF block should start")
    return hits + _scan_unaccounted(data[pos:], ctx)


def _scan_webp(data: bytes, ctx: _Ctx) -> int:
    if len(data) < 12:
        raise Unscannable("truncated WEBP")
    riff = int.from_bytes(data[4:8], "little") + 8
    if riff < 12 or riff > len(data):
        raise Unscannable("RIFF size does not match the file (truncated or malformed)")
    pos, hits = 12, 0
    while pos < riff:
        if pos + 8 > riff:
            hits += _scan_unaccounted(data[pos:riff], ctx)
            break
        cc = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        end = pos + 8 + size
        if end > riff:
            raise Unscannable("RIFF chunk extends past the container")
        payload = data[pos + 8:end]
        hits += _scan_coded(payload) if cc in (b"VP8 ", b"VP8L", b"ALPH") else _seg(payload, ctx)
        pad = size & 1
        if pad:
            hits += _scan_unaccounted(data[end:min(end + 1, riff)], ctx)
        pos = end + pad
    return hits + _scan_unaccounted(data[riff:], ctx)


def _scan_image(data: bytes, ctx: _Ctx) -> int:
    if data.startswith(b"\xff\xd8"):
        return _scan_jpeg(data, ctx)
    if data.startswith(b"GIF8"):
        return _scan_gif(data, ctx)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _scan_webp(data, ctx)
    raise Unscannable("unrecognised image format")


_LOCAL = struct.Struct("<4sHHHHHIIIHH")


_PRINTABLE_RUN = re.compile(rb"[ -~]{8,}")


def _extra_layout_ok(hid: int, body: bytes) -> bool:
    """True only when ``body`` has EXACTLY the fixed binary layout of the structural extra field ``hid`` (Info-ZIP / PKWARE appnotes). A field
    of an allowed id whose size or internal structure does not match is not structure: it is free data and is scanned / refused."""
    n = len(body)
    if hid == 0x5455:  # UT: flags byte + up to three 4-byte times (the central copy keeps only the mtime)
        return n in (1, 5, 9, 13) and body[0] & ~7 == 0 and (n - 1) // 4 <= bin(body[0] & 7).count("1")
    if hid == 0x5855:  # UX (old unix): atime, mtime [+ uid, gid as 2 bytes each]
        return n in (8, 12)
    if hid == 0x7855:  # Ux (old unix uid/gid, 2 bytes each; empty in the central directory)
        return n in (0, 4)
    if hid == 0x7875:  # ux (new unix): version 1, uid size + uid, gid size + gid
        if n == 0:
            return True
        if n < 3 or body[0] != 1 or body[1] not in (1, 2, 4, 8) or n < 3 + body[1]:
            return False
        return body[2 + body[1]] in (1, 2, 4, 8) and n == 3 + body[1] + body[2 + body[1]]
    if hid == 0x000A:  # NTFS: 4 reserved zero bytes, then attribute tag 1 (size 24 = mtime, atime, ctime as 8-byte FILETIMEs)
        return n == 32 and body[:4] == b"\x00\x00\x00\x00" and body[4:8] == b"\x01\x00\x18\x00"
    if hid == 0x0001:  # zip64 sizes / offset / disk number
        return n in (8, 16, 24, 28)
    return False


_ZIP_STRUCT_CAP = 1 << 20
_ZIP_STRUCT_TAIL = 256


def _zip_extra(extra: bytes, ctx: _Ctx) -> int:
    """ZIP extra fields: an id on the structural allowlist is skipped only if its payload has the fixed layout of that id AND holds no printable
    ASCII run of >= 8 bytes (which is scanned anyway); every other field's payload (or a malformed one) is unaccounted and scanned / refused."""
    hits, i = 0, 0
    structural = bytearray()  # printable bytes of ALL structural fields, scanned TOGETHER (a token can be chunked across fields)
    while i + 4 <= len(extra):
        hid = int.from_bytes(extra[i:i + 2], "little")
        size = int.from_bytes(extra[i + 2:i + 4], "little")
        body = extra[i + 4:i + 4 + size]
        if len(body) < size:
            break
        if hid in _ZIP_EXTRA_OK and _extra_layout_ok(hid, body):
            structural += bytes(b for b in body if 32 <= b < 127)
            for run in _PRINTABLE_RUN.findall(body):
                hits += _loose_scan(run)
        else:
            hits += _scan_unaccounted(body, ctx)
            structural += bytes(b for b in body if 32 <= b < 127)  # non-allowlisted ids join the archive-wide stream too
        i += 4 + size
    if structural:
        # ARCHIVE-WIDE join (round 14): printable structural bytes of every entry (local and central copies) form one stream; each new chunk is
        # scanned together with the retained tail of the stream so a token split ACROSS entries is still seen. Total volume is capped.
        tail, total = ctx.zip_struct
        total += len(structural)
        if total > _ZIP_STRUCT_CAP:
            raise Unscannable("ZIP structural extra fields carry an implausible amount of printable data")
        hits += _loose_scan(tail + bytes(structural))
        ctx.zip_struct[0], ctx.zip_struct[1] = (tail + bytes(structural))[-_ZIP_STRUCT_TAIL:], total
    return hits + _scan_unaccounted(extra[i:], ctx)


# Exact, well-known binary boilerplate the platform's own OOXML engines emit (python-pptx's default template). Matched by SHA-256 of the
# WHOLE decoded entry, so any modification (e.g. a secret appended or substituted) no longer matches and is scanned / fails closed.
_KNOWN_BENIGN_BLOBS = frozenset({
    "d7768f87e07d29634782e448ece1cddd05a52b9499254222b1190bc8f6dc579e",  # ppt/printerSettings/printerSettings1.bin (python-pptx default template)
})


def _zip_member(blob: bytes, method: int, name: str, ctx: _Ctx) -> int:
    if method == 0:
        out, trailing = blob, b""
    elif method == 8:
        out, trailing, _h = _decompress_all(blob, "deflate", ctx)
    elif method == 12:
        out, trailing, _h = _decompress_all(blob, "bz2", ctx)
    else:
        raise Unscannable(f"entry {name[:60]!r} uses unsupported compression method {method}")
    hits = _scan_unaccounted(trailing, ctx)  # junk after the end of the compressed stream, inside the declared size
    if not trailing and hashlib.sha256(out).hexdigest() in _KNOWN_BENIGN_BLOBS:
        return hits
    return hits + _scan_stream(io.BytesIO(out).read, ctx, xmlish=name.lower().endswith(_XMLISH))


def _descriptor_len(raw: bytes, pos: int, crc: int, csize: int, usize: int) -> int:
    for sig in (True, False):
        for w in (4, 8):
            n = (4 if sig else 0) + 4 + 2 * w
            blk = raw[pos:pos + n]
            base = 4 if sig else 0
            if len(blk) < n or (sig and blk[:4] != b"PK\x07\x08"):
                continue
            if (int.from_bytes(blk[base:base + 4], "little") == crc and int.from_bytes(blk[base + 4:base + 4 + w], "little") == csize
                    and int.from_bytes(blk[base + 4 + w:base + 4 + 2 * w], "little") == usize):
                return n
    return 0


def _scan_local_entries(region: bytes, ctx: _Ctx, strict: bool = True) -> tuple[int, int]:
    """Orphan local-file entries (not referenced by the central directory): decoded and scanned. -> (hits, bytes consumed)."""
    hits, pos = 0, 0
    while region[pos:pos + 4] == b"PK\x03\x04":
        if pos + 30 > len(region):
            raise Unscannable("truncated orphan zip entry")
        _s, _v, flags, method, _t, _d, crc, csize, _us, nlen, elen = _LOCAL.unpack_from(region, pos)
        nstart = pos + 30
        dstart = nstart + nlen + elen
        name = region[nstart:nstart + nlen]
        hits += _scan_unaccounted(name, ctx) + _zip_extra(region[nstart + nlen:dstart], ctx)
        if flags & 1:
            raise Unscannable("orphan zip entry is encrypted")
        if dstart > len(region):
            raise Unscannable("truncated orphan zip entry")
        nm = name.decode("latin-1")
        if flags & 8:  # sizes live in a trailing data descriptor: decode to the end of the stream to find it
            if method != 8:
                raise Unscannable("orphan zip entry with a data descriptor and no deflate framing")
            out, trailing, _h = _decompress_all(region[dstart:], "deflate", ctx)
            hits += _scan_stream(io.BytesIO(out).read, ctx, xmlish=nm.lower().endswith(_XMLISH))
            end = len(region) - len(trailing)
            crc_out = zlib.crc32(out) & 0xFFFFFFFF
            for sig, n in ((True, 16), (False, 12)):
                blk = region[end:end + n]
                if len(blk) == n and (not sig or blk[:4] == b"PK\x07\x08") and int.from_bytes(blk[4 if sig else 0:(8 if sig else 4)], "little") == crc_out:
                    end += n
                    break
            pos = end
        else:
            if dstart + csize > len(region):
                raise Unscannable("truncated orphan zip entry")
            hits += _zip_member(region[dstart:dstart + csize], method, nm, ctx)
            pos = dstart + csize
    return hits, pos


def _zip_gap(region: bytes, ctx: _Ctx) -> int:
    """Bytes between referenced entries (or before the first / before the central directory): orphan local entries are decoded; the rest
    is unaccounted."""
    hits, pos = 0, 0
    while pos < len(region):
        nxt = region.find(b"PK\x03\x04", pos)
        if nxt < 0:
            hits += _scan_unaccounted(region[pos:], ctx)
            break
        if nxt > pos:
            hits += _scan_unaccounted(region[pos:nxt], ctx)
        h, used = _scan_local_entries(region[nxt:], ctx)
        hits += h
        pos = nxt + used
    return hits


def _scan_zip_cd(cd: bytes, ctx: _Ctx) -> int:
    """Central directory records (names, extras, comments), zip64 end records and signature records; then whatever else is in the region."""
    hits, pos = 0, 0
    while cd[pos:pos + 4] == b"PK\x01\x02":
        if pos + 46 > len(cd):
            raise Unscannable("truncated central directory")
        nlen, elen, clen = struct.unpack_from("<HHH", cd, pos + 28)
        a = pos + 46
        if a + nlen + elen + clen > len(cd):
            raise Unscannable("truncated central directory")
        hits += _scan_unaccounted(cd[a:a + nlen] + b"\n" + cd[a + nlen + elen:a + nlen + elen + clen], ctx)
        hits += _zip_extra(cd[a + nlen:a + nlen + elen], ctx)
        pos = a + nlen + elen + clen
    while pos < len(cd):
        sig = cd[pos:pos + 4]
        if sig == b"PK\x06\x06":
            total = 12 + int.from_bytes(cd[pos + 4:pos + 12], "little")
            if total < 56 or pos + total > len(cd):
                raise Unscannable("malformed zip64 end-of-central-directory record")
            hits += _scan_unaccounted(cd[pos + 56:pos + total], ctx)
        elif sig == b"PK\x06\x07":
            total = 20
        elif sig == b"PK\x05\x05":
            total = 6 + int.from_bytes(cd[pos + 4:pos + 6], "little")
            hits += _scan_unaccounted(cd[pos + 6:pos + total], ctx)
        else:
            return hits + _scan_unaccounted(cd[pos:], ctx)
        if pos + total > len(cd):
            raise Unscannable("truncated zip record")
        pos += total
    return hits


def _scan_zip(raw: bytes, ctx: _Ctx) -> int:
    """Account for EVERY byte: prefix, each referenced local entry (header, name, extra, compressed data to the end of its stream, data
    descriptor), gaps and orphan entries between them, the central directory (names / extras / comments), the EOCD comment and trailer."""
    pol = ctx.pol
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise _NotZip("container is not a readable zip") from exc
    infos = z.infolist()
    if len(infos) > int(pol["max_entries"]):
        raise Unscannable(f"{len(infos)} archive entries exceeds max_entries={pol['max_entries']}")
    total = sum(i.file_size for i in infos)
    if total > int(pol["max_total_bytes"]):
        raise Unscannable(f"declared decompressed size {total} exceeds max_total_bytes={pol['max_total_bytes']}")
    ratio = int(pol["max_ratio"])
    for i in infos:
        if i.file_size > 100_000 and i.file_size / max(i.compress_size, 1) > ratio:
            raise Unscannable(f"entry {i.filename[:60]!r} has a compression ratio above {ratio} (possible decompression bomb)")
    eocd = raw.rfind(b"PK\x05\x06", max(0, len(raw) - 65_557 - 22))
    if eocd < 0 or z.start_dir > eocd:
        raise Unscannable("zip end-of-central-directory record not locatable")
    inner = ctx.deeper()
    hits = 0
    cursor = 0
    by_off = {}
    for i in infos:
        by_off.setdefault(i.header_offset, i)
    for off in sorted(by_off):
        i = by_off[off]
        if off < cursor:
            raise Unscannable("overlapping zip entries")
        hits += _zip_gap(raw[cursor:off], inner)
        if raw[off:off + 4] != b"PK\x03\x04" or off + 30 > len(raw):
            raise Unscannable(f"entry {i.filename[:60]!r} has no local header at its recorded offset")
        nlen, elen = struct.unpack_from("<HH", raw, off + 26)
        nstart = off + 30
        dstart = nstart + nlen + elen
        dend = dstart + i.compress_size
        if dend > len(raw):
            raise Unscannable(f"entry {i.filename[:60]!r} extends past the end of the file")
        hits += _scan_unaccounted(raw[nstart:nstart + nlen], inner) + _zip_extra(raw[nstart + nlen:dstart], inner)
        if i.flag_bits & 0x1:
            raise Unscannable(f"entry {i.filename[:60]!r} is encrypted")
        cursor = dend
        if i.flag_bits & 0x8:
            cursor += _descriptor_len(raw, dend, i.CRC, i.compress_size, i.file_size)
        try:
            hits += _zip_member(raw[dstart:dend], i.compress_type, i.filename, inner)
        except Unscannable:
            raise
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
            raise Unscannable(f"entry {i.filename[:60]!r} unreadable ({type(exc).__name__})") from exc
    if z.start_dir < cursor:
        raise Unscannable("zip entries overlap the central directory")
    hits += _zip_gap(raw[cursor:z.start_dir], inner)  # data between the last member and the central directory
    hits += _scan_zip_cd(raw[z.start_dir:eocd], inner)
    clen = int.from_bytes(raw[eocd + 20:eocd + 22], "little")
    hits += _scan_unaccounted(raw[eocd + 22:eocd + 22 + clen], inner)
    return hits + _scan_unaccounted(raw[eocd + 22 + clen:], inner)  # trailing data after the EOCD


_PDF_TOKEN = re.compile(rb"(\d{1,10})[ \t\r\n\f\0]+(\d{1,5})[ \t\r\n\f\0]+obj(?![A-Za-z0-9])|(?<![A-Za-z])xref(?![A-Za-z])|trailer(?![A-Za-z])|startxref|%[^\r\n]*")
_PDF_ENDOBJ = re.compile(rb"[ \t\r\n\f\0]*endobj")
_PDF_STARTXREF = re.compile(rb"startxref[ \t\r\n\f\0]*\d*")
_PDF_XREF_OK = re.compile(rb"[0-9 nf\r\n\t\0]*")
_PDF_LIT = re.compile(rb"\((?:\\.|[^\\()])*\)", re.S)
_PDF_HEX = re.compile(rb"<([0-9A-Fa-f \t\r\n]{2,})>")
_PDF_ESC = re.compile(rb"\\([0-7]{1,3}|[\s\S])")


def _pdf_unescape(m) -> bytes:
    g = m.group(1)
    if g[:1].isdigit():
        return bytes([int(g, 8) & 0xFF])
    return {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(g, g if g not in (b"\n", b"\r") else b"")


def _pdf_content_strings(data: bytes) -> int:
    """String operands of a content stream with PDF escapes / hex decoded (``(pass\\167ord)`` -> ``password``), joined two ways."""
    parts = [_PDF_ESC.sub(_pdf_unescape, s[1:-1]) for s in _PDF_LIT.findall(data)]
    parts += [bytes.fromhex(re.sub(rb"\s", b"", h).decode() + ("0" if len(re.sub(rb"\s", b"", h)) % 2 else "")) for h in _PDF_HEX.findall(data)]
    if not parts:
        return 0
    return _loose_scan(b"\n".join(parts)) + _loose_scan(b"".join(parts))


def _pdf_object_at(raw: bytes, pos: int, rd):
    from pypdf.generic import read_object
    while pos < len(raw) and raw[pos] in _WS:
        pos += 1
    bio = io.BytesIO(raw)
    bio.seek(pos)
    return read_object(bio, rd), bio.tell()


def _pdf_walk(obj, rd, ctx: _Ctx, texts: list[str], budget: list[int]) -> int:
    """Every string / name / key reachable inside one object (pypdf-DECODED: escapes, hex, UTF-16 BOM), plus its stream. Never follows
    references (every object body in the file is visited on its own); the node budget failing is Unscannable, never a silent stop."""
    from pypdf.generic import IndirectObject, StreamObject
    hits = 0
    stack = [obj]
    while stack:
        budget[0] -= 1
        if budget[0] < 0:
            raise Unscannable("PDF object graph exceeds the scan budget")
        o = stack.pop()
        if isinstance(o, IndirectObject):
            continue
        if isinstance(o, dict):
            for k, v in o.items():
                texts.append(str(k))
                stack.append(v)
            if isinstance(o, StreamObject):
                hits += _pdf_stream(o, rd, ctx, texts, budget)
        elif isinstance(o, (list, tuple)):
            stack.extend(o)
        elif isinstance(o, bytes):
            texts.append(o.decode("latin-1"))
        elif isinstance(o, str):
            texts.append(str(o))
            ob = getattr(o, "original_bytes", None)
            if ob:
                texts.append(bytes(ob).decode("latin-1"))
    return hits


def _pdf_stream(o, rd, ctx: _Ctx, texts: list[str], budget: list[int]) -> int:
    try:
        data = o.get_data()
    except Exception as exc:  # noqa: BLE001
        raise Unscannable(f"PDF stream could not be decoded ({type(exc).__name__})") from exc
    ctx.budget[0] -= len(data)
    if ctx.budget[0] < 0:
        raise Unscannable("PDF streams exceed the scan budget")
    hits = 0
    filt = o.get("/Filter")
    raw_enc = getattr(o, "_data", b"")
    if filt in ("/FlateDecode", ["/FlateDecode"]) and raw_enc and "/DecodeParms" not in o:
        d = zlib.decompressobj()
        try:
            d.decompress(bytes(raw_enc))
            hits += _scan_unaccounted(d.unused_data, ctx)  # junk after the end of the Flate stream
        except zlib.error:
            pass
    typ = o.get("/Type")
    if typ == "/ObjStm":
        hits += _loose_scan(data)
        try:
            first, cnt = int(o["/First"]), int(o["/N"])
            nums = data[:first].split()
            for k in range(cnt):
                sub, _ = _pdf_object_at(data, first + int(nums[2 * k + 1]), rd)
                hits += _pdf_walk(sub, rd, ctx, texts, budget)
        except Unscannable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise Unscannable(f"PDF object stream unreadable ({type(exc).__name__})") from exc
    elif typ == "/EmbeddedFile" or _sniff(data[:64]) in _CONTAINER_KINDS | {"image"}:
        hits += _scan_stream(io.BytesIO(data).read, ctx.deeper())
    else:
        hits += _loose_scan(data)
        if not _looks_binary(data[:4096]):
            hits += _pdf_content_strings(data)
    return hits


def _scan_pdf(raw: bytes, ctx: _Ctx) -> int:
    """pypdf supplies page text (font-decoded); then the WHOLE file is walked token by token: every ``N G obj`` body (in-xref or not, current
    or superseded by an incremental update) is parsed and its decoded strings / streams scanned, trailers parsed, xref tables checked
    structural, and every remaining byte range (junk between objects, data after the last %%EOF) is unaccounted."""
    pol = ctx.pol
    try:
        from pypdf import PdfReader
        rd = PdfReader(io.BytesIO(raw))
        if rd.is_encrypted:
            raise Unscannable("PDF is encrypted")
        n = len(rd.pages)
        if n > int(pol["max_pdf_pages"]):
            raise Unscannable(f"PDF has {n} pages (> max_pdf_pages)")
        texts: list[str] = [pg.extract_text() or "" for pg in rd.pages]
        budget = [int(pol["max_entries"]) * 1000]
        hits = _loose_scan(raw)  # no /ID exemption: the engine writes a non-secret-shaped /ID (render_pdf.PDF_TRAILER_ID); a 32-hex /ID is flagged
        inner = ctx.deeper()
        pos, count = 0, 0
        short_comments: list[bytes] = []
        payloads: list[bytes] = []

        def gap(b: bytes) -> int:
            if not b.strip(_WS):
                if len(b) > _MAX_PAD:
                    raise Unscannable("excessive whitespace padding in PDF")
                return 0
            return _scan_unaccounted(b, inner)

        while pos < len(raw):
            m = _PDF_TOKEN.search(raw, pos)
            if m is None:
                hits += gap(raw[pos:])
                break
            hits += gap(raw[pos:m.start()])
            tok = m.group(0)
            if m.group(1) is not None:
                count += 1
                if count > int(pol["max_entries"]) * 100:
                    raise Unscannable("PDF has too many objects to scan")
                obj, end = _pdf_object_at(raw, m.end(), rd)
                hits += _pdf_walk(obj, rd, inner, texts, budget)
                e = _PDF_ENDOBJ.match(raw, end)
                pos = e.end() if e else end
            elif tok == b"xref":
                t = raw.find(b"trailer", m.end())
                if t < 0:
                    raise Unscannable("PDF xref section without a trailer")
                body = raw[m.end():t]
                hits += 0 if _PDF_XREF_OK.fullmatch(body) else _scan_unaccounted(body, inner)
                pos = t
            elif tok == b"trailer":
                obj, pos = _pdf_object_at(raw, m.end(), rd)
                hits += _pdf_walk(obj, rd, inner, texts, budget)
            elif tok == b"startxref":
                pos = _PDF_STARTXREF.match(raw, m.start()).end()
            else:  # comment line: header / %%EOF / short binary marker are structural; a long one is free text
                if _PDF_HEADER_OR_EOF.fullmatch(tok):
                    pass  # exactly the header ("%PDF-1.7") or end marker ("%%EOF"); every other comment, however short, is joined and scanned
                elif tok.startswith((b"%PDF-", b"%%EOF")) and len(tok) <= 32:
                    short_comments.append(tok[1:])
                    payloads.append(tok[5:])  # the payload AFTER the structural prefix: a token split over many such comments joins without the prefixes
                elif len(tok) <= 16:
                    short_comments.append(tok[1:])  # short comments are tolerated one by one but scanned TOGETHER (a token can be split over many)
                else:
                    short_comments.append(tok[1:])  # longer comments are ALSO joined (a token split over two 20-byte comments), and scanned on their own
                    hits += _scan_unaccounted(tok, inner)
                pos = m.end()
    except Unscannable:
        raise
    except Exception as exc:
        raise Unscannable(f"PDF could not be parsed ({type(exc).__name__})") from exc
    if len(short_comments) > 256:
        raise Unscannable("PDF carries an implausible number of comments")
    if payloads:
        hits += _loose_scan(b"".join(payloads)) + _loose_scan(b"\n".join(payloads))
    if short_comments:
        hits += _loose_scan(b"".join(short_comments)) + _loose_scan(b"\n".join(short_comments))
    return hits + sum(_scan_window(t) for t in texts if t)


_PDF_HEADER_OR_EOF = re.compile(rb"%PDF-\d\.\d|%%EOF")


def scan_artifact(path: Path, pol: dict) -> int:
    """Return the number of secret-shaped values found. Raises ``Unscannable`` whenever the content cannot be scanned COMPLETELY
    (file over max_scan_bytes -- container files are never truncated --, unreadable, encrypted, too deeply nested, over a decompression
    budget, an unsupported container, or binary data of no recognised type). Anything not recognised FAILS CLOSED."""
    size = path.stat().st_size
    if size > int(pol["max_scan_bytes"]):
        raise Unscannable(f"file is {size} bytes, over max_scan_bytes={pol['max_scan_bytes']}; it is not truncated, so it cannot be scanned")
    raw = path.read_bytes()
    return _scan_stream(io.BytesIO(raw).read, _Ctx(pol))


def extract_text(path: Path, limit: int) -> str:
    """Legacy helper (plain text of a non-container file, bounded). Egress decisions use :func:`scan_artifact`, which never truncates."""
    return Path(path).read_bytes()[:limit].decode("utf-8", "replace")


def check_upload(path, *, destination: str, classification: str | None = None, cfg: dict | None = None,
                 allow_unverified_provenance: bool = False, override_reason: str | None = None) -> dict[str, Any]:
    """Return ``{"allowed": bool, "reasons": [...], ...}``. ``allowed`` is True only when EVERY check passes."""
    pol = _policy(cfg)
    p = Path(path)
    reasons: list[str] = []
    checks: dict[str, str] = {}
    if not p.is_file():
        return {"allowed": False, "reasons": [f"artifact not found: {p.name}"], "checks": {}, "destination": destination, "classification": classification}
    parts = urlsplit(destination or "")
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        reasons.append("destination must be an https URL without embedded credentials")
        checks["destination"] = "FAIL"
    elif host not in [str(h).lower() for h in pol["allowed_hosts"]]:
        reasons.append(f"destination host {host!r} is not in egress.allowed_hosts (default deny; nothing is uploaded without policy)")
        checks["destination"] = "FAIL"
    else:
        checks["destination"] = "PASS"
    cls = (classification or "").strip().lower()
    allowed_cls = [str(c).strip().lower() for c in pol["allowed_classifications"]]
    if not cls and pol["require_classification"]:
        reasons.append("no classification declared (--classification); an undeclared artifact is treated as confidential")
        checks["classification"] = "FAIL"
    elif cls in [str(c).lower() for c in pol["blocked_classifications"]]:
        reasons.append(f"classification {cls!r} is blocked from upload")
        checks["classification"] = "FAIL"
    elif cls and cls not in allowed_cls:
        reasons.append(f"classification {cls!r} is not an allowed class for external egress (allowed: {allowed_cls}); unknown or mistyped values are denied")
        checks["classification"] = "FAIL"
    else:
        checks["classification"] = "PASS"
    overrides: list[str] = []
    from .engine import inspect_artifact
    info = inspect_artifact(p)
    if info.get("sidecar_exists") and not info.get("ok"):
        reasons.append("artifact does not match its provenance sidecar (modified after generation): " + "; ".join(info["problems"][:2]))
        checks["integrity"] = "FAIL"
    elif info.get("sidecar_exists"):
        checks["integrity"] = "PASS"
    elif allow_unverified_provenance and (override_reason or "").strip():
        checks["integrity"] = "NOT_VERIFIED_OVERRIDDEN"
        overrides.append(f"provenance sidecar missing; operator override: {(override_reason or '').strip()[:200]}")
    else:
        checks["integrity"] = "NOT_VERIFIED"
        reasons.append("no provenance sidecar: integrity cannot be verified, so egress is denied"
                       + (" (an override needs a non-empty reason)" if allow_unverified_provenance else " (explicit operator override required)"))
    try:
        n = scan_artifact(p, pol)
    except Unscannable as exc:
        reasons.append(f"unscannable: {exc}; egress fails closed")
        checks["secret_scan"] = "UNSCANNABLE"
    except Exception as exc:  # any unexpected scanner failure must also fail closed
        reasons.append(f"unscannable: scanner error ({type(exc).__name__}); egress fails closed")
        checks["secret_scan"] = "UNSCANNABLE"
    else:
        if n:
            reasons.append(f"content contains {n} secret-shaped value(s); upload refused")
            checks["secret_scan"] = "FAIL"
        else:
            checks["secret_scan"] = "PASS"
    return {"allowed": not reasons, "reasons": reasons, "checks": checks, "destination": host or destination, "classification": cls or None, "overrides": overrides,
            "note": "decision only: this check performs no upload and no network access"}
