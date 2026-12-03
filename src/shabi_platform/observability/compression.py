"""Lossless-safe context compression (spec sections 12-13). Offline, stdlib only.

Implemented, and verified by an automatic round trip + exactness probes:
  * exact run-length dedupe of repeated identical lines (with counts),
  * trailing-space and blank-line normalization (recorded in a header so it is reversible),
  * JSON minification when the original formatting is exactly reproducible.

NOT implemented (NOT_CONNECTED): every lossy mode, and the Headroom pilot (BLOCKED_EXTERNAL).
Compression only runs when ``compression_decision`` allows the payload class under the project policy;
exact-evidence classes are bypassed, and strong exact-evidence signals in the text (diff, stack trace,
secret, hash, test failure) bypass it even when the class label is wrong.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from ..context_policy import compression_decision, exactness_probe

MAGIC = "SHABI-LOSSLESS/1 "
SENTINEL_CANDIDATES = ("⟦shabi-rle⟧", "@@shabi-rle@@", "%%shabi-rle%%", "\x01shabi-rle\x01")
MIN_RUN = 3
MAX_PROBES = 2000
MAX_INPUT_BYTES = 5_000_000   # larger payloads are not processed at all (bounded work, bounded allocation)
MAX_LINE_CHARS = 100_000      # a single line longer than this is treated as not compressible (also bounds regex work)

_SIGNALS = {
    "diff": re.compile(r"(^diff --git |^@@ -\d+(,\d+)? \+\d+(,\d+)? @@|^--- a/|^\+\+\+ b/)", re.M),
    # [ \t] instead of \s (which also matches newlines and made `^\s+File` quadratic); every repeat is bounded
    "stack_trace": re.compile(r"(Traceback \(most recent call last\)|^[ \t]{1,200}File \"[^\"\n]{1,500}\", line \d+|"
                              r"^[ \t]{0,200}at [\w$.<>]{1,200}\([^)\n]{0,500}:\d+(:\d+)?\))", re.M),
    "hash": re.compile(r"\b[0-9a-fA-F]{40}\b|\b[0-9a-fA-F]{64}\b"),
    "secret": re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|"
                         r"\bsk-[A-Za-z0-9_-]{20,}\b|(?i:password|passwd|secret|api[_-]?key|bearer)\s{0,100}[:=]\s{0,100}\S+)"),
    "test_failure": re.compile(r"(^FAILED\s+\S+|^=+ FAILURES =+|AssertionError|^[ \t]{0,200}\d+ (failed|failing)\b)", re.M),
    "command": re.compile(r"^[ \t]{0,200}(\$|PS [A-Z]:\\[^>\n]{0,300}>) \S+", re.M),
}

PROBE_PATTERNS = {
    "number": re.compile(r"[-+\u2212\u2013]?\d[\d,]*(?:\.\d+)?"),
    "hex_id": re.compile(r"\b[0-9a-fA-F]{7,64}\b"),
    "uuid": re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    "error_code": re.compile(r"\b[A-Z]{2,64}[-_]?\d{2,64}\b"),
    # token-boundary anchored + bounded: a 40k-character run of path characters is examined once, not once per start position
    "path_line": re.compile(r"(?<![\w./\\-])[\w./\\-]{1,200}\.\w{1,5}:\d+(?::\d+)?"),
    "http_status": re.compile(r"\bHTTP/\d(?:\.\d)? \d{3}\b|\bstatus[= :]{1,10}\d{3}\b"),
    "tz_offset": re.compile(r"[+-]\d{2}:\d{2}\b|\bUTC[+-]?\d*\b|(?<=\d)Z\b|\bZ\b"),
    # monetary sign (P2-13-01): the currency symbol/code, the sign and accounting parentheses are part of the probe, so
    # "-$45.00" -> "$45.00" or "(45.00)" -> "45.00" removes a probe even though the digits survive
    "money": re.compile(r"\(?[-+]?[$€£₪¥]\s?[-+]?\d[\d,]*(?:\.\d+)?\)?|\b(?:USD|EUR|GBP|ILS|NIS)\s?[-+]?\d[\d,]*(?:\.\d+)?"
                        r"|\(\d[\d,]*(?:\.\d+)?\)|(?<![\d,])\d[\d,]*\.\d+\s?(?:CR|DR)\b"),
    "tz_name": re.compile(r"\b[A-Z][a-z]+/[A-Z][A-Za-z_]+\b|\b(?:UTC|GMT|IST|IDT|EST|EDT|PST|PDT|CET|CEST)\b"),
    "null_token": re.compile(r"\bNULL\b|\bnull\b|\bNone\b"),
    "row_count": re.compile(r"\b\d{1,18} rows?\b"),
    # security severity (P2-13-01): "[CRITICAL]" -> "[HIGH]" and "1 critical, 1 high" swaps change the finding class while every
    # digit survives; the bracketed label and the "<n> <severity>" summary are probes (both bounded, linear)
    "severity": re.compile(r"\[(?:CRITICAL|HIGH|MEDIUM|LOW|INFO)\]|\b\d{1,9} (?:critical|high|medium|low)\b"),
    # failing/passing test names: swapping one name for a similar one ("..._even" -> "..._odd") keeps every number
    "test_name": re.compile(r"\btest_\w{1,150}"),
    # test verdicts (P2-13-01 round 12): FAILED->PASSED / FAILED->ERROR keeps every digit and name, so the verdict WORD is a probe,
    # both bare (occurrence-counted) and bound to its test id ("FAILED tests/x.py::test_a", "tests/x.py::test_a PASSED")
    "verdict_word": re.compile(r"\b(?:PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b"),
    "verdict_then_id": re.compile(r"\b(?:PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)[ \t]{1,8}[\w./\\-]{1,200}(?:::[\w\[\]./,=-]{1,150}){0,3}"),
    "id_then_verdict": re.compile(r"[\w./\\-]{1,200}(?:::[\w\[\]./,=-]{1,150}){1,3}[ \t]{1,8}(?:PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b"),
    # pytest/unittest summary counts: "2 failed, 410 passed" -> "2 passed, 410 failed" keeps both numbers, so each "<n> <outcome>"
    # pair is a probe; unittest "(failures=2, errors=1)" likewise
    "summary_count": re.compile(r"\b\d{1,9} (?:failed|passed|skipped|errors?|xfailed|xpassed|warnings?|deselected|rerun)\b", re.I),
    "unittest_counts": re.compile(r"\b(?:failures|errors|skipped|expected failures|unexpected successes)=\d{1,9}"),
    # ---- probe corpus v2 (P2-13-01, round 14): the classes the round-13 verification showed a plausible-but-different edit could slip
    # through. Every pattern is bounded and anchored to a token boundary (linear on pathological input).
    # unittest verbosity: "test_a (m.T.test_a) ... ok" -> "... FAIL", and the final "OK" / "FAILED (failures=1)" line
    "unittest_verdict": re.compile(r"[^\s]{1,200}[ \t]\.\.\.[ \t](?:ok|FAIL|ERROR|skipped|expected failure|unexpected success)\b|^(?:OK|FAILED)\b(?: \([^)\n]{1,80}\))?", re.M),
    # prose severity / confidence / risk words bound to their noun: "high severity" -> "low severity", "confidence: high" -> "confidence: low"
    "prose_severity": re.compile(r"\b(?:critical|high|medium|low|severe|major|minor|blocker|informational)[- ](?:severity|risk|priority|confidence|impact)\b|"
                                 r"\b(?:severity|risk|priority|confidence|impact)\b[ \t]{0,3}[:=]?[ \t]{0,3}(?:critical|high|medium|low|severe|major|minor|blocker|informational)\b", re.I),
    # prose pass/fail counts: "3 tests passed", "2 failures", "all tests passed" -> "no tests passed"
    "prose_counts": re.compile(r"\b\d{1,9} (?:(?:unit |integration )?(?:tests?|checks?|cases?|assertions?|specs?|scenarios?) )?(?:pass(?:ed|es|ing)?|fail(?:ed|ures?|ing)?|errors?|skipped)\b|"
                               r"\b(?:all|no|zero|some|none of the) (?:(?:unit |integration )?(?:tests?|checks?|cases?|assertions?) )?(?:pass(?:ed|es)?|fail(?:ed|ures?)?|errors?)\b", re.I),
    # exception / error class names, dotted (java.lang.NullPointerException) or bare (KeyError)
    "exception_name": re.compile(r"(?<![\w.])(?:[A-Za-z_]\w{0,60}\.){0,8}[A-Z][A-Za-z0-9]{0,60}(?:Error|Exception|Warning|Timeout|Fault|Interrupt)\b"),
    # bare file names (no :line), by extension
    "file_name": re.compile(r"(?<![\w.-])[\w.-]{1,100}\.(?:py|pyi|js|jsx|ts|tsx|java|kt|go|rs|rb|php|cs|cpp|cc|c|h|hpp|sql|ya?ml|json|toml|ini|cfg|conf|md|txt|log|csv|xml|html?|css|sh|ps1|bat|gradle|lock)\b"),
    # HTTP endpoints: "POST /api/v1/orders", a rooted API path, or a full URL
    "endpoint": re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)[ \t]{1,4}/[\w\-./{}:%~?=&]{0,200}|"
                           r"(?<![\w:/.])/(?:api|v\d+|rest|graphql|auth|oauth|admin|users?|orders?|health|internal)(?:/[\w\-.{}:%~]{1,100}){0,12}|"
                           r"\bhttps?://[^\s\"'<>)]{1,300}"),
    # symbolic error codes without digits (ECONNRESET, EACCES, INVALID_TOKEN, errno=ENOSPC)
    "symbolic_code": re.compile(r"\bE[A-Z]{3,14}\b|\b[A-Z][A-Z0-9]{1,20}(?:_[A-Z0-9]{1,20}){1,6}\b"),
    # bare severity / triage words: "HIGH: ...", "Critical:", "Risk level: High", "exploitable", "false positive"
    "bare_severity": re.compile(r"\b(?:critical|high|medium|low|informational|info|minor|major|blocker)\b(?=[ \t]{0,3}[:\-])|"
                                r"\b(?:risk|severity|priority)[ \t]{1,3}level[ \t]{0,3}[:=]?[ \t]{0,3}(?:critical|high|medium|low|informational|minor|major)\b|"
                                r"\b(?:not[ \t]{1,3})?exploitable\b|\b(?:false|true)[ \t]{1,3}positive\b", re.I),
    # other frameworks' test verdicts: Go "--- FAIL: TestLogin", Jest/Vitest "FAIL src/x.spec.ts", gtest "[  FAILED  ] A.B"
    "framework_verdict": re.compile(r"---[ \t]{1,3}(?:FAIL|PASS|SKIP):[ \t]{1,3}\w{1,150}|\b(?:FAIL|PASS)[ \t]{1,3}[\w./\\-]{1,200}\.(?:spec|test)\.\w{1,5}|"
                                    r"\[[ \t]{1,3}(?:FAILED|PASSED|OK|SKIPPED)[ \t]{1,3}\][ \t]{1,3}[\w.]{1,150}"),
    # any identifier token that contains a digit, whole ("ord-1234a", "INC-100x", "build7f"): the digits-only probe alone would miss a changed suffix
    "alnum_id": re.compile(r"(?<![\w-])[A-Za-z0-9_-]{0,63}\d[A-Za-z0-9_-]{0,63}(?![\w-])"),
    # ---- probe corpus v4 (P2-13-01, round 17): the classes an independent verifier showed the v3 probes missed. Bounded and linear.
    # a number BOUND to its unit: "100 MB" -> "100 KB", "30 s" -> "30 ms", "5 %" -> "5"
    "unit_number": re.compile(r"(?<![\w.])[-+\u2212]?\d[\d,]{0,30}(?:\.\d{1,20})?[ \t]?(?:[KMGTP]i?B|kB|[kKMGT]bit/s|req/(?:s|sec|min)|[a-z]{2,10}/(?:s|sec|min)|bytes?|mins?|secs?|ms|\u00b5s|ns|sec(?:onds?)?|min(?:utes?)?|hours?|days?|%|px|rem|kg|mg|cm|mm|km|GHz|MHz|kHz|Hz|kW|\u00b0[CF]|[smhdgBKMGTW])(?![A-Za-z0-9_])"),
    # a whole version incl. pre-release suffix: "v1.2.10" vs "v1.2.1", "3.13.0rc1" vs "3.13.0"
    "version": re.compile(r"(?<![\w.])v?\d{1,9}(?:\.\d{1,9}){1,4}(?:[-+._]?(?:rc|alpha|beta|dev|post|pre|a|b)[-.]?\d{0,9})?(?![\w])"),
    "ipv4": re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])"),
    # a comparison operator bound to its operand: "x >= 10" -> "x > 10"
    "comparison": re.compile(r"(?:>=|<=|==|!=|=>|<>|>|<)[ \t]{0,3}[-+\u2212]?\d[\d,]{0,30}(?:\.\d{1,20})?"),
    # a boolean/enum setting bound to its key: "enabled: true" -> "enabled: false"
    "setting_flag": re.compile(r"(?<![\w.-])[\w.-]{1,60}[ \t]{0,3}[:=][ \t]{0,3}(?:true|false|yes|no|on|off|enabled|disabled|allow|deny)(?![A-Za-z0-9_])", re.I),
    # negation bound to the word it negates (English and Hebrew): "do not delete" -> "delete", "לא נמצאו" -> "נמצאו"
    "negation": re.compile(r"(?<![A-Za-z])(?:do not|does not|did not|don't|doesn't|didn't|cannot|can't|must not|should not|never|not|no|without|failed to|unable to|isn't|aren't|wasn't)[ \t]{1,3}[A-Za-z][A-Za-z'-]{1,30}(?![A-Za-z])|"
                           r"(?<![\u0590-\u05FF])(?:\u05dc\u05d0|\u05d0\u05d9\u05df|\u05dc\u05dc\u05d0|\u05d1\u05dc\u05d9)[ \t]{1,3}[\u0590-\u05FF]{2,30}", re.I),
    # polarity and quantifier words whose swap reverses a statement while every digit survives ("at least" -> "at most", "enabled" -> "disabled",
    # "approved" -> "rejected", "success" -> "failure"); counted per occurrence like every other probe
    "polarity_word": re.compile(r"\b(?:at least|at most|more than|fewer than|less than|greater than|no more than|no less than|enabled|disabled|allowed|denied|approved|rejected|"
                                r"success|successful|failure|failed|increase[ds]?|decrease[ds]?|required|optional|safe|unsafe|before|after|must|may|true|false|"
                                r"passed|granted|revoked|accepted|declined)\b", re.I),
    # absolute POSIX and Windows paths: "/etc/passwd" -> "/etc/shadow"
    "abs_path": re.compile(r"(?<![\w:/.])/[A-Za-z0-9_.-]{1,60}(?:/[A-Za-z0-9_.-]{1,60}){1,12}|(?<![\w])[A-Za-z]:\\[^\s\"'<>|:*?]{1,200}"),
}
# Versioned, finite probe corpus: the class list is the contract (tests/fixtures/compression/probe_corpus_v2.json pins one plausible-but-
# different edit per class). Bump the version when a class is added. HEURISTIC LIMIT: probes catch the enumerated classes, not every
# possible semantic edit; the lossless path is additionally guarded by byte-exact round-trip equality, and a failed probe REJECTS the
# compression and returns the original text.
PROBE_CORPUS_VERSION = "4"
# the 11 classes of spec section 13 -> probe pattern(s) that carry them
SPEC_PROBE_CLASSES = {
    "error code": ("error_code", "symbolic_code"), "SQL row count": ("row_count", "number"), "SHA": ("hex_id", "uuid"),
    "file path and line number": ("path_line",), "failing test name": ("test_name", "verdict_then_id", "id_then_verdict", "framework_verdict"),
    "HTTP status": ("http_status",), "duplicate identifiers": ("hex_id", "uuid", "alnum_id"),
    "monetary sign": ("money",), "NULL vs zero": ("null_token",), "timezone offset": ("tz_offset", "tz_name"),
    "security finding": ("severity", "prose_severity", "bare_severity"),
}
_LONG_LINE = re.compile("[^\n]{%d}" % (MAX_LINE_CHARS + 1))


class CompressionError(ValueError):
    pass


def exact_evidence_signals(text: str) -> list[str]:
    """Names of exact-evidence patterns present in ``text`` (defence in depth against a wrong class label)."""
    return sorted(name for name, rx in _SIGNALS.items() if rx.search(text))


def extract_probes(text: str) -> list[str]:
    """Curated exactness probes drawn from the ORIGINAL text (numbers, ids, codes, path:line, statuses, offsets...)."""
    return sorted(_probe_set(text))[:MAX_PROBES]


def _probe_set(text: str) -> set[str]:
    found: set[str] = set()
    for rx in PROBE_PATTERNS.values():
        found.update(m.group(0) for m in rx.finditer(text))
        if len(found) >= MAX_PROBES:
            break
    return found


# ---------------------------------------------------------------- transforms

def _detect_json(text: str) -> tuple[dict, str] | None:
    """Return (format, minified) only if the exact original formatting can be reproduced."""
    core = text[:-1] if text.endswith("\n") else text
    nl = text.endswith("\n")
    if not core or core[0] not in "[{":
        return None
    try:
        obj = json.loads(core)
    except (ValueError, RecursionError):
        return None
    for indent in (None, 2, 4, 1, 3, "\t"):
        for ascii_ in (True, False):
            kw: dict[str, Any] = {"ensure_ascii": ascii_}
            if indent is not None:
                kw["indent"] = indent
            try:
                if json.dumps(obj, **kw) != core:
                    continue
                mini = json.dumps(obj, separators=(",", ":"), ensure_ascii=ascii_)
            except (ValueError, RecursionError):
                continue
            return {"indent": indent, "ascii": ascii_, "nl": nl}, mini
    return None


def _expand_json(body: str, fmt: dict) -> str:
    kw: dict[str, Any] = {"ensure_ascii": bool(fmt["ascii"])}
    if fmt.get("indent") is not None:
        kw["indent"] = fmt["indent"]
    return json.dumps(json.loads(body), **kw) + ("\n" if fmt.get("nl") else "")


def _pick_sentinel(text: str) -> str | None:
    return next((s for s in SENTINEL_CANDIDATES if s not in text), None)


def _rle(lines: list[str], sent: str) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and lines[j + 1] == lines[i]:
            j += 1
        n = j - i + 1
        if n >= MIN_RUN:
            out.extend([f"{sent}{n}", lines[i]])
        else:
            out.extend(lines[i:j + 1])
        i = j + 1
    return out


def _unrle(lines: list[str], sent: str, budget: int) -> list[str]:
    """Expand run-length markers. ``budget`` is the declared original size in characters: a marker whose count would exceed it
    is refused BEFORE anything is allocated (``[line] * 50_000_000`` must fail fast, not exhaust memory)."""
    out: list[str] = []
    used = 0
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(sent):
            digits = ln[len(sent):]
            if not (digits.isascii() and digits.isdigit() and len(digits) <= 9) or i + 1 >= len(lines):
                raise CompressionError("corrupt run-length marker")
            n = int(digits)
            if n < 1 or n > budget or used + n * (len(lines[i + 1]) + 1) > budget + 1:
                raise CompressionError("run-length count exceeds the declared original size")
            out.extend([lines[i + 1]] * n)
            used += n * (len(lines[i + 1]) + 1)
            i += 2
        else:
            out.append(ln)
            used += len(ln) + 1
            if used > budget + 1:
                raise CompressionError("expanded size exceeds the declared original size")
            i += 1
    return out


def _strip_trailing_spaces(lines: list[str]) -> tuple[list[str], list[list[int]]]:
    """Strip trailing SPACES only (tabs/other whitespace are left alone), recording [index, count] pairs."""
    out, rec = [], []
    for idx, ln in enumerate(lines):
        stripped = ln.rstrip(" ")
        if stripped != ln:
            rec.append([idx, len(ln) - len(stripped)])
        out.append(stripped)
    return out, rec


def _restore_spaces(lines: list[str], rec: list[list[int]], budget: int) -> list[str]:
    out = list(lines)
    added = 0
    for idx, n in rec:
        if not (isinstance(idx, int) and isinstance(n, int) and 0 <= idx < len(out) and 0 < n <= budget):
            raise CompressionError("corrupt whitespace table")
        added += n
        if added > budget:
            raise CompressionError("whitespace table exceeds the declared original size")
        out[idx] += " " * n
    return out


def _pack_ws(rec: list[list[int]]) -> list:
    """Compact table: run-length over consecutive indexes with the same count: [start, count, run]."""
    packed: list[list[int]] = []
    for idx, n in rec:
        if packed and packed[-1][1] == n and packed[-1][0] + packed[-1][2] == idx:
            packed[-1][2] += 1
        else:
            packed.append([idx, n, 1])
    return packed


def _unpack_ws(packed: list, max_rows: int) -> list[list[int]]:
    """Expand the [start, count, run] table; at most ``max_rows`` (the number of lines) entries can exist, so a huge ``run`` is
    refused before it is materialised."""
    if not isinstance(packed, list):
        raise CompressionError("corrupt whitespace table")
    out: list[list[int]] = []
    total = 0
    for item in packed:
        if not (isinstance(item, list) and len(item) == 3 and all(isinstance(x, int) and not isinstance(x, bool) for x in item)):
            raise CompressionError("corrupt whitespace table")
        start, n, run = item
        total += run
        if start < 0 or n < 1 or run < 1 or total > max_rows:
            raise CompressionError("whitespace table exceeds the declared original size")
        out.extend([start + k, n] for k in range(run))
    return out


def compress_lossless(text: str) -> dict:
    """Pure transform. Returns {"output", "applied", "transforms"}; the output is the original text when no
    transform pays for its own header. No class/policy decision here: see ``compress``."""
    if not isinstance(text, str):
        raise CompressionError("text required")
    if text.startswith(MAGIC):
        return {"output": text, "applied": False, "transforms": [], "note": "text already starts with the container magic"}
    if len(text) > MAX_INPUT_BYTES:
        raise CompressionError(f"input larger than {MAX_INPUT_BYTES} characters is not compressed")
    sha = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
    header: dict[str, Any] = {"sha256": sha, "n": len(text), "t": []}
    js = _detect_json(text)
    if js is not None:
        fmt, mini = js
        header.update(t=["json-minify"], json=fmt)
        body = mini
    else:
        sent = _pick_sentinel(text)
        lines = text.split("\n")
        lines, ws = _strip_trailing_spaces(lines)
        if ws:
            header["t"].append("trailing-space")
            header["ws"] = _pack_ws(ws)
        if sent is not None:
            rl = _rle(lines, sent)
            if len(rl) != len(lines):
                header["t"].append("run-length")
                header["sent"] = sent
            lines = rl
        body = "\n".join(lines)
    if not header["t"]:
        return {"output": text, "applied": False, "transforms": []}
    out = MAGIC + json.dumps(header, separators=(",", ":"), ensure_ascii=True) + "\n" + body
    if len(out.encode("utf-8")) >= len(text.encode("utf-8")):
        return {"output": text, "applied": False, "transforms": [], "note": "no net gain after header"}
    return {"output": out, "applied": True, "transforms": header["t"]}


def expand(compressed: str) -> str:
    """Inverse of ``compress_lossless``; verifies the embedded SHA-256 of the original."""
    if not isinstance(compressed, str) or not compressed.startswith(MAGIC):
        raise CompressionError("not a shabi lossless container")
    if len(compressed) > MAX_INPUT_BYTES + 4096:
        raise CompressionError("container larger than the supported maximum")
    head, sep, body = compressed[len(MAGIC):].partition("\n")
    if not sep:
        raise CompressionError("truncated container")
    try:
        header = json.loads(head)
        transforms = header["t"]
        sha = header["sha256"]
    except (ValueError, KeyError, TypeError) as exc:
        raise CompressionError("corrupt container header") from exc
    declared = header.get("n")
    if declared is None:
        declared = MAX_INPUT_BYTES  # containers written before the size field existed: the global cap applies
    if isinstance(declared, bool) or not isinstance(declared, int) or not 0 <= declared <= MAX_INPUT_BYTES:
        raise CompressionError("declared original size is invalid or exceeds the supported maximum")
    if "json-minify" in transforms:
        text = _expand_json(body, header["json"])
    else:
        lines = body.split("\n")
        if "run-length" in transforms:
            lines = _unrle(lines, header["sent"], declared)
        if "trailing-space" in transforms:
            lines = _restore_spaces(lines, _unpack_ws(header["ws"], len(lines)), declared)
        text = "\n".join(lines)
    if header.get("n") is not None and len(text) != header["n"]:
        raise CompressionError("expanded length does not match the declared original size")
    if hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest() != sha:
        raise CompressionError("round trip does not match the recorded SHA-256")
    return text


# ------------------------------------------------------------------ public API

LOSSY_NOT_CONNECTED = ("lossy_low_risk",)


def compress(text: str, payload_class: str, mode: str = "lossless", project: dict | None = None,
             workflow_force_disabled: bool = False, extra_probes: list[str] | None = None) -> dict:
    """Policy-gated, self-verifying compression. ``project=None`` means the platform defaults, under which
    compression is OFF (``compression_decision``); a project must opt in with ``context.compression.mode``.

    status: COMPRESSED | BYPASSED | NO_GAIN | REJECTED | NOT_CONNECTED. On anything but COMPRESSED the
    ``output`` is the ORIGINAL text, byte for byte."""
    if not isinstance(text, str):
        raise CompressionError("text required")
    base = {"payload_class": payload_class, "requested_mode": mode, "original_bytes": len(text.encode("utf-8", "surrogatepass")),
            "output": text, "label": "offline-library; token figures are chars/4 ESTIMATES"}

    def done(status: str, reason: str, **kw: Any) -> dict:
        out = {**base, "status": status, "reason": reason, "applied": status == "COMPRESSED", **kw}
        out["output_bytes"] = len(out["output"].encode("utf-8", "surrogatepass"))
        return out

    try:
        text.encode("utf-8")
    except UnicodeEncodeError:  # unpaired surrogates cannot be hashed/round-tripped as UTF-8: keep the original, never raise
        return done("BYPASSED", "text contains unpaired surrogate code points; returned unchanged")

    if mode in LOSSY_NOT_CONNECTED:
        return done("NOT_CONNECTED", "lossy compression is not implemented (NOT_CONNECTED); no lossy transform exists in this repository")
    if mode not in ("lossless", "off"):
        return done("BYPASSED", f"unknown mode {mode!r} fails closed")
    decision = compression_decision(payload_class, project or {}, requested_mode=mode,
                                    workflow_force_disabled=workflow_force_disabled)
    if not decision["compress"]:
        return done("BYPASSED", decision["reason"], decision=decision)
    if decision["mode"] != "lossless":
        return done("NOT_CONNECTED", f"effective mode {decision['mode']!r} is not implemented", decision=decision)
    if base["original_bytes"] > MAX_INPUT_BYTES:
        return done("BYPASSED", f"input larger than {MAX_INPUT_BYTES} bytes is not processed", decision=decision)
    if _LONG_LINE.search(text):
        return done("BYPASSED", f"a line longer than {MAX_LINE_CHARS} characters is not processed", decision=decision)
    signals = exact_evidence_signals(text)
    if signals:
        return done("BYPASSED", "exact-evidence signals present: " + ", ".join(signals), decision=decision, signals=signals)
    res = compress_lossless(text)
    if not res["applied"]:
        return done("NO_GAIN", res.get("note", "no lossless transform applies"), decision=decision)
    try:
        round_trip = expand(res["output"])
    except CompressionError as exc:
        return done("REJECTED", f"round trip failed: {exc}", decision=decision)
    found = _probe_set(text)
    truncated = len(found) >= MAX_PROBES  # the byte-exact round-trip equality below still covers every byte; the flag keeps the bound honest
    probes = sorted(set(sorted(found)[:MAX_PROBES]) | set(extra_probes or []))
    missing = exactness_probe(text, round_trip, probes)
    if round_trip != text or missing:
        return done("REJECTED", "exactness probe failed", decision=decision, probe_failures=missing[:20])
    return done("COMPRESSED", "lossless round trip verified", output=res["output"], decision=decision,
                transforms=res["transforms"], probes_checked=len(probes), probe_failures=[], probes_truncated=truncated,
                probe_corpus_version=PROBE_CORPUS_VERSION,
                original_sha256=hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest())
