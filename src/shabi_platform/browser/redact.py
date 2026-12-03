"""Redaction for browser evidence. Cookies/headers are never captured; URLs and console text still pass through the SHARED
redactor (``shabi_platform.redaction``): Basic/Bearer/Digest credentials, JSON-quoted keys, userinfo for any scheme,
query-string tokens, provider tokens, PEM blocks and high-entropy strings."""
from __future__ import annotations

from urllib.parse import urlsplit

from ..redaction import redact_text as _shared


def redact_text(s: str, limit: int = 400) -> str:
    # redact the WHOLE text first, then cut: truncating first could split a secret and leave a recognizable prefix
    return _shared(s, strict_runs=True)[0][:limit]


def redact_url(u: str) -> str:
    """Drop credentials, query values and fragment; keep scheme/host/path."""
    try:
        p = urlsplit(u)
        port = p.port
    except ValueError:
        return "[unparseable-url]"
    if p.scheme in ("data", "blob", "about"):
        return p.scheme + ":[omitted]"
    host = p.hostname or ""
    if port:
        host += f":{port}"
    q = "?[redacted]" if p.query else ""
    return redact_text(f"{p.scheme}://{host}{p.path}{q}", 300)
