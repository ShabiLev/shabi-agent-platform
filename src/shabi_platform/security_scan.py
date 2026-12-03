"""Deterministic, read-only static security scanner for local source trees."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
import os
import stat
import fnmatch
import re

import yaml

from .registry import platform_root
from .schemas import load_json_schema

DEFAULT_IGNORES = {".git", ".venv", ".coverage", "node_modules", "dist", "build", "htmlcov", "__pycache__"}
# Linear-time suppression grammar (round 9): every field is bounded, the line is length-capped before matching and there is
# no unbounded "." run, so a hostile 1 MB line cannot trigger quadratic backtracking (the previous reason=(.{8,}?)\s+owner=
# took 2.2 s on 100 KB and 10 s on 200 KB, blocking the hook thread).
SUPPRESSION = re.compile(
    r"shabi-security:[ \t]*ignore[ \t]+([A-Z0-9_-]{1,64})[ \t]+reason=([^\n]{8,300}?)[ \t]+owner=(\S{1,64})[ \t]+"
    r"expires=(\d{4}-\d{2}-\d{2})[ \t]*$",
    re.IGNORECASE,
)
MAX_SUPPRESSION_LINE = 2000          # longer lines are never parsed for suppressions (treated as NOT suppressed)
MAX_SUPPRESSION_HORIZON_DAYS = 400   # an expiry further out than this is not honoured (no near-permanent waivers)
_OWNER = re.compile(r"[A-Za-z0-9._-]{2,40}")
_BAD_OWNERS = {"-", "none", "n/a", "na", "x", "tbd", "unknown", "nobody"}
DEFAULT_MAX_FINDINGS_PER_FILE_RULE = 200
bs1 = chr(92)
bs2 = bs1 * 2


def load_rules(path: Path | None = None) -> list[dict[str, Any]]:
    source = path or (platform_root() / "security" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    rules = data.get("rules") or []
    seen: set[str] = set()
    for rule in rules:
        if rule.get("id") in seen:
            raise ValueError(f"duplicate security rule id: {rule.get('id')}")
        seen.add(rule.get("id"))
        re.compile(rule["pattern"])
    return rules


# An allowlist glob only ever covers a file that is GENUINELY binary: a known binary suffix AND no text-like content. A text file (or UTF-16
# text) under an allowlisted directory is scanned or reported as incomplete, never silently allowlisted (round 17 review of round 16).
BINARY_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".mp4", ".webm", ".mov", ".pdf", ".xlsx", ".docx", ".pptx", ".xlsm",
                             ".zip", ".gz", ".tar", ".woff", ".woff2", ".ttf", ".otf", ".bin", ".patch.bin", ".sqlite", ".db"})


def _is_genuinely_binary(path: Path) -> bool:
    """Known binary suffix, and (for the allowlist) the head of the file is not decodable text in any common encoding."""
    if path.suffix.casefold() not in BINARY_SUFFIXES:
        return False
    try:
        head = path.read_bytes()[:8192]
    except OSError:
        return False
    if head[:2] in (b"\xff\xfe", b"\xfe\xff") or head[:3] == b"\xef\xbb\xbf":
        try:
            return _decode_text(path) is None  # a BOM-marked file is binary only if it does not decode to text-like content
        except OSError:
            return False
    try:
        head.decode("utf-8")
        return b"\x00" in head  # valid UTF-8 without NUL is text; with NUL it is binary
    except UnicodeDecodeError:
        return True


def _decode_text(path: Path) -> list[str] | None:
    """Lines of a text file in UTF-8, or in UTF-16 when it carries a BOM; None when it is not text."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", ):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        # UTF-16/UTF-32 of ASCII text without a BOM is VALID UTF-8 (ASCII interleaved with NULs), so every regex would miss it and the file would
        # count as scanned and clean (round 18 re-reviews: BOM-less UTF-16, UTF-32, odd length, mixed encodings, NUL padding). Any text that contains
        # NULs is therefore scanned with the NULs REMOVED: that restores UTF-16/UTF-32 ASCII exactly, keeps line structure (newlines survive) and
        # cannot hide a secret by NUL padding. Non-ASCII BOM-less UTF-16 is not valid UTF-8, so it never reaches here and is reported incomplete.
        if "\x00" in text:
            text = text.replace("\x00", "")
        return text.splitlines()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
        # a BOM-prefixed binary can decode to arbitrary code points: accept as text only if it looks like text (Latin/Hebrew/Arabic range, printable)
        text = text.replace("\x00", "")   # U+0000 inside a BOM-prefixed file must not split a keyword (round 19 re-review)
        ok = sum(1 for c in text if ord(c) < 0x0800 and (c.isprintable() or c.isspace()))
        return text.splitlines() if len(text) >= 4 and ok / len(text) >= 0.7 else None
    return None


_BINARY_SECRET_RULE_IDS = ("SEC-PRIVATE-KEY", "SEC-AWS-ACCESS-KEY")
# boundary-free (no word-boundary anchor: in UTF-16/32 views the neighbouring code unit is often a "word" character and would defeat it)
_BINARY_MARKERS = {"SEC-PRIVATE-KEY": re.compile(r"-----BEGIN (?:[A-Z0-9]{1,12} ){0,4}PRIVATE KEY(?: BLOCK)?-----"),
                   "SEC-AWS-ACCESS-KEY": re.compile(r"AKIA[0-9A-Z]{16}")}
_CHUNK, _OVERLAP = 1_048_576, 512


def _binary_secret_rules(rules: list[dict[str, Any]]) -> list[tuple[dict[str, Any], "re.Pattern[str]"]]:
    return [(r, _BINARY_MARKERS[r["id"]]) for r in rules if r.get("id") in _BINARY_SECRET_RULE_IDS]


def binary_secret_hits(path: Path, compiled: list[tuple[dict[str, Any], "re.Pattern[str]"]]) -> list[dict[str, Any]]:
    """Byte-level search of an ALLOWLISTED binary file for high-confidence secret markers (private-key header, AWS access key id), over the whole
    file in overlapping chunks (also for oversized files), in two views: the raw bytes (latin-1) and the bytes with every NUL removed, which turns
    UTF-16LE/BE and UTF-32LE/BE text of any alignment into plain ASCII. A real PNG/webm/zip never contains these. NOT covered (documented in
    SECURITY.md): other secret classes, base64/hex/compressed encodings."""
    hit_ids: dict[str, dict[str, Any]] = {}
    if not compiled:
        return []
    try:
        with path.open("rb") as fh:
            tail = b""
            stail = b""
            while True:
                block = fh.read(_CHUNK)
                if not block:
                    break
                data = tail + block
                stripped = stail + block.replace(b"\x00", b"")   # overlap kept in the NUL-STRIPPED domain too (round 19 re-review)
                views = (data.decode("latin-1"), stripped.decode("latin-1"))
                for rule, rx in compiled:
                    if rule["id"] not in hit_ids and any(rx.search(v) for v in views):
                        hit_ids[rule["id"]] = rule
                tail = data[-_OVERLAP:]
                stail = stripped[-_OVERLAP:]
    except OSError:
        return []
    return list(hit_ids.values())


def binary_fixture_globs(path: Path | None = None) -> list[str]:
    """Declared, reviewed locations of committed binary test fixtures (docx/xlsx/pdf/png...).

    A binary file that is NOT covered by these globs still downgrades the scan to NOT_VERIFIED.
    Matching files are listed under ``skippedAllowlisted`` (never silently dropped)."""
    source = path or (platform_root() / "security" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    globs = data.get("binary_fixture_globs") or []
    return [str(g) for g in globs if isinstance(g, str) and g.strip()]


def check_coverage(path: Path | None = None, rules: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Declared coverage of the governed supply-chain checks (``check_coverage`` in security/registry.yaml).

    DETECTED entries must reference existing rule ids; NOT_VERIFIED entries must state a reason. Anything a line
    scanner cannot decide is reported as NOT_VERIFIED rather than implied to be covered (no regex theatre)."""
    source = path or (platform_root() / "security" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    known = {r["id"] for r in (rules if rules is not None else (data.get("rules") or []))}
    out: list[dict[str, Any]] = []
    for item in data.get("check_coverage") or []:
        status = item.get("status")
        if status == "DETECTED":
            missing = [r for r in item.get("rules") or [] if r not in known]
            if not item.get("rules") or missing:
                raise ValueError(f"check_coverage {item.get('check')}: DETECTED needs existing rules (missing {missing})")
            out.append({"check": item["check"], "status": "DETECTED", "rules": list(item["rules"])})
        elif status == "NOT_VERIFIED":
            if not str(item.get("reason") or "").strip():
                raise ValueError(f"check_coverage {item.get('check')}: NOT_VERIFIED needs a reason")
            out.append({"check": item["check"], "status": "NOT_VERIFIED", "reason": str(item["reason"])})
        else:
            raise ValueError(f"check_coverage {item.get('check')}: invalid status {status!r}")
    return out


_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_STAGE_ALIAS = re.compile(r"(?i)^\s*FROM\s+.*?\s+AS\s+(\S+)")


def _fenced_lines(lines: list[str]) -> set[int]:
    """Indexes of lines inside fenced code blocks (``` or ~~~) of a Markdown file."""
    inside: set[int] = set()
    fence: str | None = None
    for index, line in enumerate(lines):
        match = _FENCE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker[0] * 3
            elif marker[0] * 3 == fence:
                fence = None
            continue
        if fence is not None:
            inside.add(index)
    return inside


def _rule_applies(rule: dict[str, Any], suffix: str, name: str) -> bool:
    extensions = {str(item).casefold() for item in rule.get("extensions", [])}
    filenames = [str(item) for item in rule.get("filenames", [])]
    if not extensions and not filenames:
        return True
    if suffix in extensions:
        return True
    return any(fnmatch.fnmatchcase(name.casefold(), pattern.casefold()) for pattern in filenames)


def _suppression_valid(match, rule_id: str, today: date) -> bool:
    if match.group(1).casefold() != rule_id.casefold():
        return False
    owner = match.group(3)
    if not _OWNER.fullmatch(owner) or owner.casefold() in _BAD_OWNERS:
        return False
    try:
        expires = date.fromisoformat(match.group(4))
    except ValueError:
        return False
    return today <= expires <= today + timedelta(days=MAX_SUPPRESSION_HORIZON_DAYS)


def _suppressed(lines: list[str], index: int, rule_id: str) -> bool:
    today = date.today()
    for candidate in (lines[index], lines[index - 1] if index > 0 else ""):
        if len(candidate) > MAX_SUPPRESSION_LINE or "shabi-security:" not in candidate.casefold():
            continue
        match = SUPPRESSION.search(candidate)
        if match and _suppression_valid(match, rule_id, today):
            return True
    return False


@lru_cache(maxsize=1)
def _finding_validator():
    from jsonschema.validators import validator_for
    schema = load_json_schema("security-finding.schema.json")
    cls = validator_for(schema)
    cls.check_schema(schema)
    return cls(schema)


def _finding(rule: dict[str, Any], relative: Path, index: int) -> dict[str, Any]:
    fingerprint = sha256(f"{rule['id']}:{relative.as_posix()}:{index + 1}".encode("utf-8")).hexdigest()
    finding = {"schemaVersion": 1, "ruleId": rule["id"], "severity": rule["severity"], "category": rule["category"], "path": relative.as_posix(), "line": index + 1, "fingerprint": fingerprint, "message": rule["message"], "remediation": rule["remediation"]}
    _finding_validator().validate(finding)
    return finding


def scan_limits(path: Path | None = None) -> dict[str, int]:
    """``limits`` block of security/registry.yaml (``max_findings_per_file_rule``)."""
    source = path or (platform_root() / "security" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    raw = (data.get("limits") or {}).get("max_findings_per_file_rule", DEFAULT_MAX_FINDINGS_PER_FILE_RULE)
    try:
        cap = int(raw)
    except (TypeError, ValueError):
        cap = DEFAULT_MAX_FINDINGS_PER_FILE_RULE
    return {"max_findings_per_file_rule": max(1, cap)}


def scan_path(root: Path, *, rules: list[dict[str, Any]] | None = None, max_file_bytes: int = 1_000_000,
              max_findings_per_file_rule: int | None = None) -> dict[str, Any]:
    """Scan regular in-root files without following symlinks or modifying data."""
    resolved_root = root.resolve()
    if not resolved_root.is_dir():
        raise ValueError(f"scan root is not a directory: {resolved_root}")
    # Windows: walk with an extended-length root (backslash backslash ? backslash) so paths over MAX_PATH are scanned, not reported unreadable.
    ext = bs2 + "?" + bs1
    io_root = Path(ext + str(resolved_root)) if os.name == "nt" and not str(resolved_root).startswith(bs2) else resolved_root
    active_rules = rules or load_rules()
    bin_rules = _binary_secret_rules(active_rules)
    fixture_globs = binary_fixture_globs()
    cap = max_findings_per_file_rule if max_findings_per_file_rule is not None else scan_limits()["max_findings_per_file_rule"]
    truncated: list[dict[str, Any]] = []
    allowlisted: list[dict[str, str]] = []
    findings: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    files_scanned = 0
    paths: list[Path] = []
    def walk_error(exc: OSError) -> None:
        filename = Path(exc.filename) if exc.filename else resolved_root
        try:
            relative = filename.relative_to(io_root).as_posix()
        except ValueError:
            relative = "<outside-root>"
        skipped.append({"path": relative, "reason": "directory_unreadable"})

    for directory, dir_names, file_names in os.walk(io_root, topdown=True, followlinks=False, onerror=walk_error):
        base = Path(directory)
        retained = []
        for name in sorted(dir_names):
            candidate = base / name
            relative = candidate.relative_to(io_root)
            if any(part in DEFAULT_IGNORES for part in relative.parts):
                continue
            try:
                reparse = bool(candidate.lstat().st_file_attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
            except (AttributeError, OSError):
                reparse = False
            if candidate.is_symlink() or reparse or getattr(candidate, "is_junction", lambda: False)():
                skipped.append({"path": relative.as_posix(), "reason": "link_or_reparse"})
                continue
            retained.append(name)
        dir_names[:] = retained
        paths.extend(base / name for name in sorted(file_names))
    for path in paths:
        relative = path.relative_to(io_root)
        if any(part in DEFAULT_IGNORES for part in relative.parts):
            continue
        try:
            reparse = bool(path.lstat().st_file_attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
        except (AttributeError, OSError):
            reparse = False
        if path.is_symlink() or reparse:
            skipped.append({"path": relative.as_posix(), "reason": "link_or_reparse"})
            continue
        if not path.is_file():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            skipped.append({"path": relative.as_posix(), "reason": "stat_error"})
            continue
        if size > max_file_bytes:
            rel_posix = relative.as_posix()
            if any(fnmatch.fnmatchcase(rel_posix, g) for g in fixture_globs) and _is_genuinely_binary(path):
                bhits = binary_secret_hits(path, bin_rules)
                if bhits:
                    findings.extend(_finding(r, relative, 0) for r in bhits)
                    continue
                allowlisted.append({"path": rel_posix, "reason": "declared_binary_fixture_oversize"})
            else:
                skipped.append({"path": rel_posix, "reason": "size_limit"})
            continue
        try:
            lines = _decode_text(path)
        except OSError:
            lines = None
        if lines is None:
            rel_posix = relative.as_posix()
            if any(fnmatch.fnmatchcase(rel_posix, g) for g in fixture_globs) and _is_genuinely_binary(path):
                bhits = binary_secret_hits(path, bin_rules)
                if bhits:
                    findings.extend(_finding(r, relative, 0) for r in bhits)
                    continue
                allowlisted.append({"path": rel_posix, "reason": "declared_binary_fixture"})
            else:
                skipped.append({"path": rel_posix, "reason": "non_text_or_unreadable"})
            continue
        if path.suffix.casefold() in BINARY_SUFFIXES:
            # text content under a binary suffix: the rules are chosen by extension and none applies, so it would be "scanned" without
            # being checked. Report it as incomplete instead of hiding it.
            skipped.append({"path": relative.as_posix(), "reason": "text_content_with_binary_suffix"})
            continue
        files_scanned += 1
        # NUL-stripped text loses the word boundaries the rules rely on (a\x00AKIA...\x00b becomes aAKIA...b): also apply the boundary-free key markers to the raw bytes
        # of any text file that contains NULs (round 18, third re-review).
        try:
            if bin_rules and b"\x00" in path.read_bytes():
                findings.extend(_finding(r, relative, 0) for r in binary_secret_hits(path, bin_rules))
        except OSError:
            pass
        suffix = path.suffix.casefold()
        markdown_scope = _fenced_lines(lines) if suffix in (".md", ".markdown") else None
        stage_aliases = {m.group(1).casefold() for m in map(_STAGE_ALIAS.match, lines) if m}
        for rule in active_rules:
            if not _rule_applies(rule, suffix, path.name):
                continue
            matcher = re.compile(rule["pattern"])
            count = 0
            if rule.get("multiline"):
                text = chr(10).join(lines)
                for hit in matcher.finditer(text):
                    index = text.count(chr(10), 0, hit.start())
                    if markdown_scope is not None and rule.get("category") != "secrets" and index not in markdown_scope:
                        continue
                    if _suppressed(lines, index, rule["id"]):
                        continue
                    if count >= cap:
                        truncated.append({"path": relative.as_posix(), "ruleId": rule["id"], "cap": cap})
                        break
                    count += 1
                    findings.append(_finding(rule, relative, index))
                continue
            for index, line in enumerate(lines):
                if markdown_scope is not None and rule.get("category") != "secrets" and index not in markdown_scope:
                    continue  # Markdown prose is not executable; only fenced snippets are scanned
                hit = matcher.search(line)
                if hit and rule.get("ignore_stage_aliases") and (hit.groupdict().get("img") or "").casefold() in stage_aliases:
                    continue  # FROM <earlier build stage>, not an external image
                if hit and not _suppressed(lines, index, rule["id"]):
                    if count >= cap:
                        truncated.append({"path": relative.as_posix(), "ruleId": rule["id"], "cap": cap})
                        break
                    count += 1
                    findings.append(_finding(rule, relative, index))
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda item: (order[item["severity"]], item["path"], item["line"], item["ruleId"]))
    status = "FAILED" if findings else ("NOT_VERIFIED" if skipped else "PASSED")
    coverage = check_coverage(rules=active_rules)
    # Unenforceable checks are listed, never silently dropped; they do not change ``status`` (scan of the tree itself).
    reasons = sorted({s["reason"] for s in skipped})
    return {"schemaVersion": 1, "root": str(resolved_root), "status": status, "incompleteReasons": reasons, "filesScanned": files_scanned, "findingCount": len(findings), "findings": findings, "skipped": skipped, "skippedAllowlisted": allowlisted, "checkCoverage": coverage, "notVerifiedChecks": [c for c in coverage if c["status"] == "NOT_VERIFIED"], "truncatedFindings": truncated}


# CLI exit-code contract. Each outcome has its own code so automation can tell them apart; 0 is returned only for a complete, clean scan.
EXIT_PASSED, EXIT_FINDINGS, EXIT_INCOMPLETE, EXIT_ERROR = 0, 1, 2, 3


def exit_code(result: dict[str, Any]) -> int:
    """PASSED -> 0; FAILED (findings) -> 1; NOT_VERIFIED (incomplete: unreadable/oversize/undeclared-binary files) -> 2; anything else -> 3.

    Findings take precedence over incompleteness, and an unknown status never passes."""
    status = result.get("status")
    if status == "PASSED" and not result.get("findings") and not result.get("skipped"):
        return EXIT_PASSED
    if status == "FAILED" or result.get("findings"):
        return EXIT_FINDINGS
    if status == "NOT_VERIFIED":
        return EXIT_INCOMPLETE
    return EXIT_ERROR


__all__ = ["EXIT_ERROR", "EXIT_FINDINGS", "EXIT_INCOMPLETE", "EXIT_PASSED", "check_coverage", "exit_code", "load_rules", "scan_limits", "scan_path"]
