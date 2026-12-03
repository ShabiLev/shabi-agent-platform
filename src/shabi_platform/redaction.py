"""ONE shared, linear-time secret redactor (used by evidence refs, Mission Control, browser evidence, token ledger ids).

Design rules (security review round 6):

* every regular expression is linear: bounded quantifiers, no nested/overlapping quantifiers, starts anchored by a
  lookbehind so a long run is scanned once (``tests/test_redaction.py::test_redos_*`` feeds 200k-char adversarial input);
* PEM blocks are removed procedurally (``str.find``), BEGIN to END inclusive, and an unterminated block is removed to the
  end of the text (never left half visible);
* ``redact_text`` is idempotent and returns ``(clean, count)``; ``count`` is the number of redacted spans;
* ``decode_text`` turns UTF-8 / UTF-8-BOM / UTF-16 / UTF-32 bytes into text BEFORE redaction (a UTF-16 secret is invisible to
  a byte-level scan); ``None`` means "binary/undecodable" and the caller must refuse it or store its hash only;
* high-entropy strings are redacted heuristically: 32+ hex digits, and 40+ base64/base64url characters that mix letter case
  and digits with a varied alphabet. ``keep_hashes=True`` keeps bare 40/64-digit hex (git commit ids, sha256 digests), which
  are public identifiers in evidence text; any ``key=<hex>`` pair is still redacted by the key rule.

This is best-effort pattern matching, not a guarantee: a secret in an unrecognized shape and an unrecognized context passes.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

REDACTED = "[REDACTED]"
_MAX_PEM_SCAN = 10_000_000

# ------------------------------------------------------------------ PEM (procedural, linear)
_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]{1,40}-----")


def _strip_pem(text: str) -> tuple[str, int]:
    if "-----BEGIN " not in text:
        return text, 0
    out: list[str] = []
    pos = n = 0
    while True:
        m = _PEM_BEGIN.search(text, pos)
        if not m:
            break
        out.append(text[pos:m.start()])
        out.append(REDACTED)
        n += 1
        end = text.find("-----END ", m.end())
        if end == -1:  # unterminated: nothing after BEGIN is trustworthy
            pos = len(text)
            break
        close = text.find("-----", end + 9)
        pos = len(text) if close == -1 else close + 5
    out.append(text[pos:])
    return "".join(out), n


# ------------------------------------------------------------------ keyed patterns
_WS = r"[ \t]{0,20}"
_KEYWORDS = (r"password|passwd|passphrase|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|accesskey|private[_-]?key|"
             r"credential|cookie|session[_-]?id|sessionid|csrf|x-api-key|accountkey|sharedaccesskey|client[_-]?secret|"
             r"authorization")
_VALUE = (r"\"(?:[^\"\\\r\n]|\\.){0,2000}\"|'[^'\r\n]{0,2000}'|[\"'][^\r\n]{0,300}|[^\s,;&\"'}\]\[]{1,500}")
_KEYVAL = re.compile(r"(?i)((?:" + _KEYWORDS + r")[\w.-]{0,40}[\"']?" + _WS + r"[:=]" + _WS + r")(" + _VALUE + r")")
_NUMERIC = re.compile(r"\d{1,20}(?:\.\d{1,10})?\Z")

# `Authorization: Basic xxx` / `Bearer` / `Digest ...` / `Token ...` and Cookie / Set-Cookie: redact to end of line
_HEADER = re.compile(r"(?i)((?:proxy-)?authorization|set-cookie|cookie)(" + _WS + r"[:=]" + _WS + r")([^\r\n]{1,4000})")
_BEARER = re.compile(r"(?i)(?<![A-Za-z0-9])bearer[ \t]{1,5}[A-Za-z0-9._~+/=-]{8,2000}")
_SAS = re.compile(r"(?i)SharedAccessSignature[ =][^\s;\"']{1,2000}")

# URL userinfo for ANY scheme (postgres://, mongodb+srv://, redis://, amqp://, https://...)
_USERINFO = re.compile(r"(?i)(?<![A-Za-z0-9+.-])([a-z][a-z0-9+.-]{1,30}://)[^/\s:@?#\"']{0,200}:[^/\s?#\"']{0,200}@")
# query-string / matrix parameters that carry credentials
_QUERY = re.compile(r"(?i)([?&;#](?:access[_-]?token|refresh[_-]?token|id[_-]?token|token|api[_-]?key|apikey|key|sig|signature|secret|"
                    r"client[_-]?secret|password|passwd|auth|x-amz-signature|x-amz-credential|x-amz-security-token|sv|code)=)"
                    r"[^&\s#\"']{1,2000}")

# provider tokens (shape-only, no context needed)
_PROVIDER = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-[A-Za-z0-9_-]{16,}"                                  # OpenAI / Anthropic (sk-ant-...)
    r"|[sr]k_(?:live|test)_[A-Za-z0-9]{10,}|whsec_[A-Za-z0-9]{10,}"  # Stripe
    r"|xox[abposr]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}"  # Slack
    r"|AIza[A-Za-z0-9_-]{30,}|ya29\.[A-Za-z0-9_-]{20,}"       # Google
    r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}"  # GitHub / GitLab
    r"|(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{16}"          # AWS access key ids
    r"|npm_[A-Za-z0-9]{30,}|pypi-[A-Za-z0-9_-]{30,}|hf_[A-Za-z0-9]{30,}"  # npm / PyPI / HuggingFace
    r"|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"            # SendGrid
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.?[A-Za-z0-9_-]{0,2000}"  # JWT (signed or two-part)
    r")")

# long base64 / hex runs (lookbehind => each run is scanned once)
_RUN = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{32,}={0,2}")
_RUN_STRICT = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{24,}={0,2}")
_HEXRUN = re.compile(r"[0-9A-Fa-f]+\Z")


# strict mode (egress). A long run is treated as STRUCTURE (not a secret) only when it is demonstrably structural:
#   (a) repeated / padding filler with < 10 distinct characters,
#   (b) a canonical 8-4-4-4-12 GUID (only for runs < 40 chars: a GUID is an identifier, not a credential),
#   (c) composed ENTIRELY of words from the bundled format vocabulary below (OOXML / ODF / PDF namespace + part names, camelCase
#       element names, joined platform metadata such as ``Budgetshabi-agent-platformGenerated``), separated by ``/ - _ .`` and short digit
#       groups (years, versions, timestamps).
# Everything else of >= 40 chars is flagged; a 24..39 char run is flagged when it mixes letters and digits, has high character diversity
# and is not structural. A namespace-host prefix (``purl.org/``) is deliberately NOT a reason to skip a run: an attacker can write it.
# Vocabulary derived from the clean platform fixtures (tests/fixtures/artifacts) plus the format nouns of the same namespaces.
_FORMAT_VOCAB = frozenset("""
app application artifacts agent and bibliography bin budget canvas com compatibility content core custom dc dcmitype doc docprops docx
document drawing drawingml effects elements excel extended false font fonts format generated group http image ink instance item jpeg
justification layout layouts library mac main markup master masters math metadata microsoft ms notes numbering office officedocument
openxmlformats org override package platform powerpoint ppt pptx pres presentation presentationml printer properties props purl python
relationships rels report schema schemas settings shabi shape shared sheet size slide slides spreadsheetml status strings style styles
table terms theme thumbnail true types view vnd vtypes web with word wordml wordprocessing wordprocessingml workbook worksheet worksheets
www xl xml xlsx lpstr xmlschema qa chart charts diagram picture pictures comments footer header endnotes footnotes sharedstrings calcchain relationship
""".split())
_MAX_WORD = max(len(w) for w in _FORMAT_VOCAB)
_GUID = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\Z")
_SEPS = re.compile(r"[/_.-]+")


def _covered_by_vocab(word: str) -> bool:
    """True when the lower-cased letter run ``word`` splits completely into vocabulary words (linear DP, words <= _MAX_WORD long)."""
    ok = [True] + [False] * len(word)
    for i in range(1, len(word) + 1):
        for j in range(max(0, i - _MAX_WORD), i):
            if ok[j] and word[j:i] in _FORMAT_VOCAB:
                ok[i] = True
                break
    return ok[-1]


def _vocab_composed(core: str) -> bool:
    if sum(c.isdigit() for c in core) > 0.4 * len(core):
        return False
    for seg in _SEPS.split(core):
        for m in re.finditer(r"[A-Za-z]+|\d+", seg):
            tok = m.group(0)
            if tok[0].isdigit():
                if len(tok) > 8:
                    return False
            elif len(tok) == 1:  # a lone letter is structural only as the ``T`` of a timestamp: it must touch a digit
                a, b = m.start() - 1, m.end()
                if not ((a >= 0 and seg[a].isdigit()) or (b < len(seg) and seg[b].isdigit())):
                    return False
            elif not _covered_by_vocab(tok.lower()):
                return False
    return True


def _strict_secret_shaped(core: str) -> bool:
    n = len(core)
    if len(set(core)) < 10:
        return False  # padding / repeated filler; a real token needs a varied alphabet
    if n < 40 and _GUID.match(core):
        return False
    if _vocab_composed(core):
        return False
    if n >= 40:
        return True
    return any(c.isdigit() for c in core) and any(c.isalpha() for c in core) and len(set(core)) >= 0.5 * n


def _looks_entropic(run: str, keep_hashes: bool, strict: bool = False) -> bool:
    core = run.rstrip("=")
    if _HEXRUN.match(core):
        if len(core) < 32:
            return False  # 24..31 hex (ObjectIds, short ids) is not treated as a secret
        return not (keep_hashes and len(core) in (40, 64))
    if strict:
        return _strict_secret_shaped(core)
    if len(core) < 40:
        return False
    return (any(c.isupper() for c in core) and any(c.islower() for c in core) and any(c.isdigit() for c in core)
            and len(set(core)) >= 20)


def redact_text(text: str, *, keep_hashes: bool = False, entropy: bool = True, strict_runs: bool = False) -> tuple[str, int]:
    """Return ``(clean_text, number_of_redactions)``. Linear time; idempotent."""
    if not isinstance(text, str):
        raise TypeError("redact_text needs str")
    count = 0
    text, n = _strip_pem(text)
    count += n

    def hdr(m: "re.Match[str]") -> str:
        nonlocal count
        if m.group(3).startswith(REDACTED):
            return m.group(0)
        count += 1
        return m.group(1) + m.group(2) + REDACTED

    text = _HEADER.sub(hdr, text)

    def kv(m: "re.Match[str]") -> str:
        nonlocal count
        key, val = m.group(1), m.group(2)
        if val.startswith(REDACTED) or val.strip("\"'").startswith(REDACTED):
            return m.group(0)
        low = key.lower()
        if "tokens" in low and _NUMERIC.match(val):  # token COUNTS (tokens_input=5000, max_tokens: 100) are not secrets
            return m.group(0)
        count += 1
        q = val[0] if val[:1] in ("\"", "'") else ""
        closed = len(val) > 1 and val[-1] == q if q else False
        return key + q + REDACTED + (q if closed else "")

    text = _KEYVAL.sub(kv, text)

    def simple(rep: str):
        def f(m: "re.Match[str]") -> str:
            nonlocal count
            count += 1
            return rep.replace("\\1", m.group(1)) if "\\1" in rep else rep
        return f

    text = _USERINFO.sub(simple("\\1" + REDACTED + "@"), text)
    text = _QUERY.sub(simple("\\1" + REDACTED), text)
    text = _SAS.sub(simple("SharedAccessSignature=" + REDACTED), text)
    text = _BEARER.sub(simple("Bearer " + REDACTED), text)
    text = _PROVIDER.sub(simple(REDACTED), text)
    if entropy:
        def run(m: "re.Match[str]") -> str:
            nonlocal count
            if _looks_entropic(m.group(0), keep_hashes, strict_runs):
                count += 1
                return REDACTED
            return m.group(0)
        text = (_RUN_STRICT if strict_runs else _RUN).sub(run, text)
    return text, count


def looks_secret(value: Any) -> bool:
    """True when ``value`` (as text) contains anything ``redact_text`` would redact. Used to refuse/hash identifiers."""
    s = value if isinstance(value, str) else str(value)
    return redact_text(s[:20000])[1] > 0


# ------------------------------------------------------------------ structured values
_SECRET_KEY = re.compile(r"(?i)(password|passwd|passphrase|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|"
                         r"credential|cookie|csrf|authorization|signature)")  # session ids are identifiers here, not dict-key secrets


def secret_key(name: Any) -> bool:
    return bool(_SECRET_KEY.search(str(name)))


def redact_value(value: Any, *, safe_keys: Iterable[str] = (), max_depth: int = 8, str_only: bool = False,
                 keep_hashes: bool = False, _depth: int = 0) -> tuple[Any, int]:
    """Recursively redact strings; mapping values under secret-looking keys are replaced wholesale.
    ``safe_keys`` are exempt (e.g. numeric token counts). Beyond ``max_depth`` the subtree is replaced."""
    safe = safe_keys if isinstance(safe_keys, (set, frozenset)) else frozenset(safe_keys)
    if _depth > max_depth:
        return REDACTED, 1
    if isinstance(value, str):
        return redact_text(value, keep_hashes=keep_hashes)
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        total = 0
        for k, v in value.items():
            key = str(k)
            if (key not in safe and secret_key(key) and not isinstance(v, (Mapping, list, tuple))
                    and (isinstance(v, str) or not str_only) and v is not None and not isinstance(v, bool)):
                if not (isinstance(v, (int, float)) and "tokens" in key.lower()):
                    out[key] = REDACTED
                    total += 1
                    continue
            out[key], n = redact_value(v, safe_keys=safe, max_depth=max_depth, str_only=str_only, keep_hashes=keep_hashes, _depth=_depth + 1)
            total += n
        return out, total
    if isinstance(value, (list, tuple)):
        items, total = [], 0
        for x in value:
            y, n = redact_value(x, safe_keys=safe, max_depth=max_depth, str_only=str_only, keep_hashes=keep_hashes, _depth=_depth + 1)
            items.append(y)
            total += n
        return items, total
    return value, 0


# ------------------------------------------------------------------ bytes -> text
def decode_text(blob: bytes) -> str | None:
    """Decode text bytes (UTF-8, UTF-8-BOM, UTF-16/32 with BOM, BOM-less UTF-16 heuristics). ``None`` = binary/undecodable."""
    if blob.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        enc = "utf-32"
    elif blob.startswith((b"\xff\xfe", b"\xfe\xff")):
        enc = "utf-16"
    elif blob.startswith(b"\xef\xbb\xbf"):
        enc = "utf-8-sig"
    else:
        enc = None
        sample = blob[:4096]
        if len(sample) >= 4 and b"\x00" in sample:
            even = sample[0::2].count(0)
            odd = sample[1::2].count(0)
            half = max(1, len(sample) // 2)
            if odd / half > 0.3 and even / half < 0.05:
                enc = "utf-16-le"
            elif even / half > 0.3 and odd / half < 0.05:
                enc = "utf-16-be"
            else:
                return None
        else:
            enc = "utf-8"
    try:
        text = blob.decode(enc)
    except (UnicodeDecodeError, ValueError):
        return None
    if "\x00" in text:
        return None
    return text


# ------------------------------------------------------------------ markdown
_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#~&!])")


def md_escape(value: Any) -> str:
    """Make an untrusted value inert inside a Markdown heading, list item or table cell (single line, no HTML/links)."""
    s = "-" if value is None else str(value)
    s = " ".join(s.split())
    return _MD_SPECIAL.sub(r"\\\1", s)
