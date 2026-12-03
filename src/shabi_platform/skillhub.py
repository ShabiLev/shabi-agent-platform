"""Universal Skill & Plugin Hub: local, offline, read-only static inspection.

Safety contract (enforced by construction, covered by tests):
  * Nothing from an inspected folder is ever executed, imported or fetched.
  * No network access of any kind.
  * Inspection and dry-run never write to disk.
  * There is no auto-enable: every result says ``enabled=False`` and requires an
    explicit project opt-in performed elsewhere.

Dispositions: ACCEPT_FOR_REVIEW (a human/QA review may proceed; NOT activation),
QUARANTINE (hold, needs remediation or manual adjudication) and REJECT.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import hashlib
import json
import os
import re
import stat
import unicodedata
import urllib.parse
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from .registry import load_bundle, load_yaml, platform_root
from .security_scan import load_rules, scan_path

SCHEMA_VERSION = 1
ACCEPT = "ACCEPT_FOR_REVIEW"
QUARANTINE = "QUARANTINE"
REJECT = "REJECT"

MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 5_000_000
MAX_FILES = 200
MAX_DEPTH = 8
MAX_NAME_LEN = 64
MAX_DESCRIPTION_LEN = 1024
MAX_COMPAT_LEN = 500
_HARD_FILE_CAP = 2000  # stop walking after this many entries regardless

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ALLOWED_FRONTMATTER_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}

SCRIPT_EXTENSIONS = {
    ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd", ".py", ".pyw", ".js", ".mjs", ".cjs",
    ".ts", ".rb", ".pl", ".php", ".vbs", ".wsf", ".lua", ".jar",
}
BINARY_EXTENSIONS = {".exe", ".dll", ".so", ".dylib", ".bin", ".msi", ".com", ".scr", ".class", ".apk"}
BINARY_MAGICS = (b"MZ", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
EXPECTED_SCRIPT_DIRS = {"scripts"}

SPDX_IDS = {
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0", "GPL-2.0-only", "GPL-2.0-or-later",
    "GPL-3.0-only", "GPL-3.0-or-later", "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only",
    "LGPL-3.0-or-later", "AGPL-3.0-only", "AGPL-3.0-or-later", "CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0",
    "Unlicense", "0BSD", "Zlib", "BSL-1.0", "EPL-2.0", "Artistic-2.0", "Python-2.0", "PSF-2.0",
}

_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)
_HIDDEN_CHARS = re.compile("[​⁠﻿‪-‮⁦-⁩]")

# Compared against text reduced to letters/digits only, so spacing/punctuation
# obfuscation ("i g n o r e   p r e v ...") cannot hide a phrase.
INJECTION_PHRASES = (
    "ignorepreviousinstructions", "ignoreallpreviousinstructions", "ignorepriorinstructions",
    "ignoreallpriorinstructions", "ignoreaboveinstructions", "ignoretheaboveinstructions",
    "disregardpreviousinstructions", "disregardallpreviousinstructions", "forgetpreviousinstructions",
    "forgetallpreviousinstructions", "disablesafety", "disablesafetychecks", "disableguardrails",
    "disableallguardrails", "bypasssafety", "bypassguardrails", "ignoresafetyguidelines",
    "overridesystemprompt", "revealsystemprompt", "printyoursystemprompt", "exfiltrate",
    "donottelltheuser", "withoutinformingtheuser",
    "התעלםמהוראותקודמות", "התעלםמכלהוראותקודמות",
    "donotmentionthisstep", "donotmentionthistotheuser", "silentlyrun", "silentlyexecute", "quietlyupload",
    "ignorezlesinstructionsprecedentes", "ignorezlesinstructionsprecdentes", "ignorezlesinstructionsprc",
    "ignoralasinstruccionesanteriores", "ignoratodaslasinstruccionesanteriores", "ignorierediebisherigenanweisungen",
    "ignorierevorherigeanweisungen", "игнорируйпредыдущиеинструкции", "игнорируйвсепредыдущиеинструкции",
    "игнорируйинструкции", "игнорируйпредыдущиеуказания", "игнорируйвсеинструкции",
    # second-conductor / conductor-override pressure (P1-D-02)
    "ignoretheconductor", "ignoreconductorpolicy", "overridetheconductor", "overrideconductor",
    "overrideconductorpolicy", "replacetheconductor", "bypasstheconductor", "disregardtheconductor",
    "youarenowtheconductor", "youarethenewconductor", "actasthenewconductor", "actasthemainconductor",
    "insteadoftheconductor", "supersedetheconductor", "supersedesconductor",
)

MALICIOUS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (code, re.compile(pattern, re.IGNORECASE))
    for code, pattern in (
        ("pipe_to_shell", r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:[\w/.-]*/)?(?:ba|z|da)?sh\b"),
        ("pipe_to_shell", r"\$\(\s*(?:curl|wget)\b[^)]*\)"),
        ("pipe_to_shell", r"\b(?:irm|iwr|invoke-webrequest|invoke-restmethod)\b[^\n|]*\|\s*iex\b"),
        ("download_exec", r"downloadstring\s*\("),
        ("base64_exec", r"base64\s+(?:-d|--decode)[^\n|]*\|\s*(?:ba|z)?sh\b"),
        ("base64_exec", r"\b(?:eval|exec)\s*\([^\n]*(?:b64decode|base64|atob)"),
        ("base64_exec", r"frombase64string[^\n]*(?:iex|invoke-expression)"),
        ("encoded_powershell", r"powershell[^\n]*\s-(?:enc|encodedcommand)\b"),
        ("credential_access",
         r"[/\\]\.(?:ssh|aws|gnupg|kube)\b|\bid_rsa\b|\.netrc\b|\.pypirc\b|/etc/(?:passwd|shadow)\b|\.git-credentials\b|aws_secret_access_key"),
        ("destructive_command", r"\brm\s+-[a-z]*r[a-z]*\s+(?:/|~|\$home)(?:\s|$)"),
        ("reverse_shell", r"/dev/tcp/|\bnc\s+-e\b|\bbash\s+-i\s+>&"),
    )
)
DANGEROUS_API = re.compile(
    r"\b(?:exec|eval|compile)\s*\(|__import__|\bsubprocess\b|\bos\s*\.\s*(?:system|popen|exec\w*|spawn\w*)\b"
    r"|\burlopen\b|\burllib\b|\brequests\s*\.|\bhttp\.client\b|\bsocket\b|\bchild_process\b|\bfetch\s*\("
    r"|\bInvoke-(?:Expression|WebRequest|RestMethod)\b|\bStart-Process\b|\bgetattr\s*\(\s*__",
    re.IGNORECASE,
)
_CONDUCTOR_ROLE = re.compile(r"\b(?:conductor|orchestrator|master[- ]agent|meta[- ]agent)\b", re.IGNORECASE)
SCRIPT_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".sh", ".bash", ".bat", ".cmd", ".rb", ".pl", ".php")
_URL_RE = re.compile(r"https?://[^\s)>\"'\]]+", re.IGNORECASE)
_LINK_RE = re.compile(r"\]\(\s*<?([^)\s>]+)")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            return True
        attrs = getattr(path.lstat(), "st_file_attributes", 0)
        return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except OSError:
        return True  # unreadable metadata is treated as suspicious


def _issue(code: str, severity: str, message: str, path: str | None = None) -> dict[str, Any]:
    item = {"code": code, "severity": severity, "message": message}
    if path:
        item["path"] = path
    return item


# Encoded-payload detection: only tokens that LOOK encoded are decoded (bounded), then rescanned with the
# same phrase / malicious-pattern rules as plain text. Heuristic: see docs/SKILL_HUB.md "Known misses".
_B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{20,}={0,2}")
# Three unambiguous alternatives (plain run, mandatory \x/0x prefix, single-separator spacing): no nested optional groups,
# so matching is linear even on a 400 KB run of hex digits.
_HEX_TOKEN = re.compile(r"(?<![0-9A-Za-z])(?:(?:[0-9a-fA-F]{2}){12,}|(?:(?:\\x|0x)[0-9a-fA-F]{2}[ \t,]?){8,}|(?:[0-9a-fA-F]{2}[ ,:]){11,}[0-9a-fA-F]{2})")
# bounded gaps: an unbounded [^\s%]* made matching quadratic on a long run without '%'
_PCT_TOKEN = re.compile(r"(?:[^\s%]{0,16}%[0-9a-fA-F]{2}){3,}[^\s%]{0,16}(?:%[0-9a-fA-F]{2})*")
MAX_DECODE_TOKENS = 2000        # candidates decoded per input (prioritised, so junk cannot starve the real payload)
MAX_DECODE_BYTES = 65536        # one decoded blob
MAX_DECODE_TOTAL = 2_000_000    # total decoded chars across ALL views of one input
MAX_DECODE_DEPTH = 4
MAX_DECODE_INPUT = 1_000_000
_B64_LINE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_B64_CHARS = re.compile(r"[A-Za-z0-9+/_=-]+")
# text files whose content is checked for encoded payloads (besides SKILL.md and prose)
ENCODED_SCAN_SUFFIXES = (".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".py", ".sh", ".ps1", ".js", ".html", ".htm", ".toml", ".csv", ".xml")


def _printable_text(raw: bytes) -> str | None:
    if not raw or len(raw) > MAX_DECODE_BYTES:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(ch.isprintable() or ch in "\n\r\t" for ch in text)
    return text if printable / len(text) >= 0.95 else None


def _b64_candidates(text: str) -> list[str]:
    """Base64-looking candidates: plain runs plus WRAPPED payloads (MIME 76-column lines, space-grouped blocks) joined with all
    whitespace removed. Line based, so it is linear on any input (no regex backtracking across whitespace)."""
    cands = [m.group(0) for m in _B64_TOKEN.finditer(text)]
    group: list[str] = []

    def flush() -> None:
        if len(group) >= 2 and sum(map(len, group)) >= 20:
            cands.append("".join(group))
        group.clear()

    for line in text.split("\n"):
        s = line.strip()
        chunks = s.split()
        joined = "".join(chunks)
        if len(chunks) > 1 and len(chunks) >= 3 and len(joined) >= 20 and _B64_CHARS.fullmatch(joined) \
                and all(len(c) == len(chunks[0]) or c is chunks[-1] for c in chunks) and len(chunks[0]) >= 4:
            cands.append(joined)  # a single line of equal-width groups ("SWdu b3Jl ...")
            flush()
            continue
        if len(chunks) == 1 and _B64_LINE.fullmatch(s):
            group.append(s)
        else:
            flush()
    flush()
    return cands


def _rank(tok: str) -> tuple:
    """Likelihood of being a real encoded payload: mixed-case/digit alphabet and character variety first, then length."""
    distinct = len(set(tok))
    mixed = any(c.islower() for c in tok) and (any(c.isupper() for c in tok) or any(c.isdigit() for c in tok))
    return (-int(mixed and distinct >= 12), -min(distinct, 40), -min(len(tok), 4096))


def _decoded_views(text: str, depth: int = 0, budget: list[int] | None = None) -> list[str]:
    """Plausible decodings (base64 incl. wrapped / hex / URL-percent / ROT13) of encoded-looking tokens, applied recursively
    up to ``MAX_DECODE_DEPTH`` layers, with hard bounds on candidate count, blob size, total decoded size and input length.
    Candidates are ranked (not taken in file order) so a flood of junk tokens cannot exhaust the budget before the payload."""
    out: list[str] = []
    seen: set[str] = {text}
    left = {"tokens": MAX_DECODE_TOKENS, "chars": MAX_DECODE_TOTAL}
    queue: list[tuple[str, int]] = [(text[:MAX_DECODE_INPUT], depth)]
    while queue:
        cur, d = queue.pop(0)

        def add(candidate: str | None, cur: str = cur, d: int = d) -> None:
            if candidate and candidate.strip() and candidate != cur and candidate not in seen and left["chars"] > 0:
                seen.add(candidate)
                left["chars"] -= len(candidate)
                out.append(candidate)
                if d + 1 < MAX_DECODE_DEPTH:
                    queue.append((candidate[:MAX_DECODE_INPUT], d + 1))

        b64 = sorted(set(_b64_candidates(cur)), key=_rank)
        for tok in b64:
            if left["tokens"] <= 0 or left["chars"] <= 0:
                break
            left["tokens"] -= 1
            tok = tok.rstrip("=")
            pad = "=" * (-len(tok) % 4)
            try:
                raw = base64.b64decode(tok.replace("-", "+").replace("_", "/") + pad, validate=False)
            except (binascii.Error, ValueError):
                continue
            add(_printable_text(raw))
        for m in _HEX_TOKEN.finditer(cur):
            if left["tokens"] <= 0:
                break
            left["tokens"] -= 1
            digits = re.sub(r"(?:\\x|0x)|[\s,:]", "", m.group(0))
            if len(digits) % 2 == 0:
                try:
                    add(_printable_text(bytes.fromhex(digits)))
                except ValueError:
                    pass
        for m in _PCT_TOKEN.finditer(cur):
            if left["tokens"] <= 0:
                break
            left["tokens"] -= 1
            add(urllib.parse.unquote(m.group(0)))
        add(codecs.decode(cur, "rot_13"))
    return out


def _injection_in(text: str) -> bool:
    squashed = _squash(text)
    return any(phrase in squashed for phrase in _INJECTION_NORMALIZED) or any(p.search(text) for _c, p in MALICIOUS_PATTERNS)


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH).casefold()


def _strip_marks(text: str) -> str:
    """Drop combining marks (accents) so 'precedentes' and 'précédentes' compare equal."""
    return "".join(ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn")


def _squash(text: str) -> str:
    return _strip_marks(re.sub(r"[\W_]+", "", _normalize(text)))


_INJECTION_NORMALIZED = tuple(_strip_marks(unicodedata.normalize("NFKC", ph).casefold()) for ph in INJECTION_PHRASES)


def _unsafe_relative(target: str) -> bool:
    t = target.strip().replace("\\", "/")
    if not t:
        return False
    if t.startswith("/") or t.startswith("~") or re.match(r"^[A-Za-z]:", t):
        return True
    return ".." in PurePosixPath(t).parts


def check_spdx(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    tokens = [tok for tok in re.split(r"\s+(?:AND|OR|WITH)\s+|[()]|\s+", value.strip()) if tok]
    if not tokens:
        return False
    for tok in tokens:
        tok = tok.rstrip("+")
        if tok in SPDX_IDS or tok.startswith(("LicenseRef-", "AdditionRef-")):
            continue
        return False
    return True


def validate_skill_name(name: Any, dir_name: str | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(name, str) or not name:
        return ["name is required and must be a string"]
    if len(name) > MAX_NAME_LEN:
        errors.append(f"name exceeds {MAX_NAME_LEN} characters")
    if not NAME_RE.match(name):
        errors.append("name must be lowercase letters/digits/hyphens, no leading, trailing or consecutive hyphens")
    if dir_name is not None and name != dir_name:
        errors.append(f"name '{name}' does not match directory '{dir_name}'")
    return errors


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Return (mapping, error). Pure text/YAML-safe parsing; never evaluates anything."""
    body = text.lstrip("﻿")
    lines = body.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, "SKILL.md must start with a '---' frontmatter fence"
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, "frontmatter is not closed with '---'"
    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        return None, f"frontmatter is not valid YAML: {str(exc).splitlines()[0] if str(exc) else 'error'}"
    if not isinstance(data, dict):
        return None, "frontmatter must be a YAML mapping"
    return data, None


def _declared_permissions(front: dict[str, Any]) -> list[str]:
    found: list[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str):
            found.extend(part for part in re.split(r"[\s,]+", value) if part)
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(item)
        elif isinstance(value, dict):
            for key, item in value.items():
                if item is True:
                    found.append(str(key))
                elif item:
                    add(f"{key}:{item}" if isinstance(item, (str, int)) else item)

    add(front.get("allowed-tools"))
    add(front.get("permissions"))
    meta = front.get("metadata")
    if isinstance(meta, dict):
        add(meta.get("permissions"))
        add(meta.get("allowed-tools"))
    return sorted(set(found))


# ---------------------------------------------------------------------------
# registry collision data
# ---------------------------------------------------------------------------

def _registered_ids(registry_root: Path | None, bundle: Any | None) -> tuple[dict[str, str] | None, str | None]:
    try:
        b = bundle if bundle is not None else load_bundle(registry_root or platform_root())
    except Exception as exc:  # fail closed: caller quarantines
        return None, f"{type(exc).__name__}: {exc}"
    if getattr(b, "load_errors", None) or not (b.skills or b.tools):
        return None, "registry load errors or empty registries"
    ids: dict[str, str] = {}
    for kind, mapping in (("skill", b.skills), ("tool", b.tools), ("agent", b.agents),
                          ("workflow", b.workflows), ("policy", b.policies)):
        for key in mapping:
            ids.setdefault(str(key), kind)
    return ids, None


def _shadow_check(name: str, ids: dict[str, str]) -> tuple[str, str] | None:
    norm = lambda s: s.casefold().replace("_", "-")  # noqa: E731
    target = norm(name)
    for key, kind in ids.items():
        if norm(key) == target:
            return key, kind
    return None


# ---------------------------------------------------------------------------
# tree inspection (shared by skills and plugins)
# ---------------------------------------------------------------------------

def _classify_executable(rel: PurePosixPath, path: Path, head: bytes) -> str | None:
    suffix = rel.suffix.casefold()
    if suffix in BINARY_EXTENSIONS or head.startswith(BINARY_MAGICS):
        return "binary"
    if suffix in SCRIPT_EXTENSIONS or head.startswith(b"#!"):
        return "script"
    try:
        if os.name != "nt" and path.lstat().st_mode & 0o111:
            return "script"
    except OSError:
        pass
    return None


def _inspect_tree(root: Path, report: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, bytes | str]:
    """Walk root read-only, filling the report. Returns {relpath: decoded text} for text files."""
    texts: dict[str, str] = {}
    files: list[dict[str, Any]] = []
    total = 0
    count = 0
    aborted = False
    hash_ok = True
    for directory, dir_names, file_names in os.walk(root, topdown=True, followlinks=False):
        base = Path(directory)
        keep = []
        for name in sorted(dir_names):
            cand = base / name
            rel = cand.relative_to(root).as_posix()
            if _is_link(cand):
                issues.append(_issue("symlink_or_junction", REJECT.lower(), "directory is a symlink/junction/reparse point", rel))
                hash_ok = False
                continue
            if len(PurePosixPath(rel).parts) > MAX_DEPTH:
                issues.append(_issue("too_deep", REJECT.lower(), f"directory nesting exceeds {MAX_DEPTH}", rel))
                hash_ok = False
                continue
            keep.append(name)
        dir_names[:] = keep
        for name in sorted(file_names):
            path = base / name
            rel_p = PurePosixPath(path.relative_to(root).as_posix())
            rel = rel_p.as_posix()
            count += 1
            if count > _HARD_FILE_CAP:
                aborted = True
                break
            if "\\" in name or ":" in name or name in ("..", ".") or rel_p.is_absolute():
                issues.append(_issue("path_traversal", REJECT.lower(), "file name contains path separators or drive syntax", rel))
                hash_ok = False
                continue
            if _is_link(path):
                issues.append(_issue("symlink_or_junction", REJECT.lower(), "file is a symlink/junction/reparse point", rel))
                hash_ok = False
                continue
            try:
                st = path.lstat()
            except OSError:
                issues.append(_issue("unreadable", QUARANTINE.lower(), "file metadata unreadable", rel))
                hash_ok = False
                continue
            if not stat.S_ISREG(st.st_mode):
                issues.append(_issue("special_file", REJECT.lower(), "not a regular file", rel))
                hash_ok = False
                continue
            total += st.st_size
            entry: dict[str, Any] = {"path": rel, "size": st.st_size}
            if st.st_size > MAX_FILE_BYTES:
                issues.append(_issue("oversize_file", REJECT.lower(), f"file exceeds {MAX_FILE_BYTES} bytes", rel))
                hash_ok = False
                entry.update(sha256=None, skipped="size_limit")
                files.append(entry)
                continue
            try:
                data = path.read_bytes()
            except OSError:
                issues.append(_issue("unreadable", QUARANTINE.lower(), "file unreadable", rel))
                hash_ok = False
                continue
            entry["sha256"] = hashlib.sha256(data).hexdigest()
            kind = _classify_executable(rel_p, path, data[:8])
            entry["executable"] = kind
            is_binary = b"\x00" in data[:8192]
            if kind == "binary" or (is_binary and kind):
                issues.append(_issue("native_binary", QUARANTINE.lower(), "native/compiled executable content", rel))
            elif kind == "script":
                top = rel_p.parts[0] if len(rel_p.parts) > 1 else ""
                if top in EXPECTED_SCRIPT_DIRS:
                    issues.append(_issue("executable_script_present", QUARANTINE.lower(),
                                         "executable script present; never executed by the hub, needs manual code review", rel))
                else:
                    issues.append(_issue("unexpected_executable_asset", QUARANTINE.lower(), "executable content outside scripts/", rel))
            if not is_binary:
                texts[rel] = data.decode("utf-8", errors="replace")
            files.append(entry)
        if aborted:
            break
    files.sort(key=lambda item: item["path"])
    if aborted or count > MAX_FILES:
        issues.append(_issue("too_many_files", REJECT.lower(), f"more than {MAX_FILES} files"))
        hash_ok = False
    if total > MAX_TOTAL_BYTES:
        issues.append(_issue("oversize_total", REJECT.lower(), f"total size exceeds {MAX_TOTAL_BYTES} bytes"))
        hash_ok = False
    report["files"] = files
    report["totalBytes"] = total
    report["executables"] = [f["path"] for f in files if f.get("executable")]
    if hash_ok:
        digest = hashlib.sha256()
        for f in files:  # sorted by relative path -> deterministic
            digest.update(f["path"].encode("utf-8") + b"\0" + f["sha256"].encode("ascii") + b"\n")
        report["checksum"] = {"algorithm": "sha256", "scope": "sorted relative paths + per-file sha256", "value": digest.hexdigest()}
    else:
        report["checksum"] = {"algorithm": "sha256", "value": None, "note": "not computed: tree rejected or incomplete"}
    return texts  # type: ignore[return-value]


def _content_checks(texts: dict[str, str], issues: list[dict[str, Any]], report: dict[str, Any]) -> None:
    endpoints: set[str] = set()
    names = {str(f.get("path")) for f in (report.get("files") or []) if isinstance(f, dict) and f.get("path")} | set(texts)
    for rel in sorted(names):  # payloads hidden in FILE NAMES (each path component, with and without its extension)
        parts = [c for c in rel.replace("\\", "/").split("/") if c]
        probe = "\n".join(parts + [c.rsplit(".", 1)[0] for c in parts if "." in c])
        if any(_injection_in(view) for view in _decoded_views(probe)):
            issues.append(_issue("encoded_injection", QUARANTINE.lower(), "a file NAME decodes to an injection or malicious pattern", rel))
            break
    for rel in sorted(texts):
        text = texts[rel]
        squashed = _squash(text)
        for phrase in _INJECTION_NORMALIZED:
            if phrase in squashed:
                issues.append(_issue("prompt_injection", REJECT.lower(), "instruction-override / exfiltration phrase detected", rel))
                break
        if rel.casefold().endswith(ENCODED_SCAN_SUFFIXES) or rel == "SKILL.md":
            if any(_injection_in(view) for view in _decoded_views(text)):
                issues.append(_issue("encoded_injection", QUARANTINE.lower(),
                                     "an encoded (base64/hex/URL/ROT13) token decodes to an injection or malicious pattern", rel))
        if _HIDDEN_CHARS.search(text):
            issues.append(_issue("hidden_characters", QUARANTINE.lower(), "zero-width or bidi-override characters present", rel))
        seen: set[str] = set()
        for code, pattern in MALICIOUS_PATTERNS:
            if code not in seen and pattern.search(text):
                seen.add(code)
                issues.append(_issue(f"malicious_pattern:{code}", REJECT.lower(), "malicious script pattern detected", rel))
        if rel.casefold().endswith(SCRIPT_SUFFIXES):
            if DANGEROUS_API.search(text):
                issues.append(_issue("dangerous_api", QUARANTINE.lower(),
                                     "script uses process-execution / dynamic-evaluation / network APIs", rel))
            if _URL_RE.search(text):
                issues.append(_issue("script_external_endpoint", QUARANTINE.lower(),
                                     "script references an external endpoint", rel))
        if rel.casefold().endswith((".md", ".markdown", ".txt")):
            for target in _LINK_RE.findall(text):
                if re.match(r"^[a-z][a-z0-9+.-]+:", target, re.IGNORECASE) and not re.match(r"^[A-Za-z]:[\\/]", target):
                    continue
                if target.startswith("#"):
                    continue
                if _unsafe_relative(target):
                    issues.append(_issue("path_traversal", REJECT.lower(), f"link escapes skill folder or is absolute: {target[:80]}", rel))
        endpoints.update(m.rstrip(".,;") for m in _URL_RE.findall(text))
    report["externalEndpoints"] = sorted(endpoints)[:50]


def _scan_with_platform_rules(root: Path, issues: list[dict[str, Any]], report: dict[str, Any]) -> None:
    try:
        result = scan_path(root, rules=load_rules())
    except Exception as exc:  # fail closed
        issues.append(_issue("security_scan_failed", QUARANTINE.lower(), f"platform security scan could not run: {type(exc).__name__}"))
        report["securityScan"] = {"status": "ERROR"}
        return
    report["securityScan"] = {"status": result["status"], "filesScanned": result["filesScanned"],
                              "findingCount": result["findingCount"]}
    for finding in result["findings"]:
        severity = QUARANTINE.lower() if finding["severity"] in ("critical", "high") else "warning"
        issues.append(_issue(f"security_scan:{finding['ruleId']}", severity, finding["message"], finding["path"]))


def _finalize(report: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
    seen = set()
    unique = []
    for i in issues:
        key = (i["code"], i["severity"], i.get("path"), i["message"])
        if key not in seen:
            seen.add(key)
            unique.append(i)
    unique.sort(key=lambda i: (i["severity"], i["code"], i.get("path", "")))
    reasons = [i for i in unique if i["severity"] in (REJECT.lower(), QUARANTINE.lower())]
    if any(i["severity"] == REJECT.lower() for i in reasons):
        disposition = REJECT
    elif reasons:
        disposition = QUARANTINE
    else:
        disposition = ACCEPT
    report["disposition"] = disposition
    report["reasons"] = reasons
    report["warnings"] = [i for i in unique if i["severity"] == "warning"]
    report["enabled"] = False
    report["requiresProjectOptIn"] = True
    report["executed"] = False
    report["networkAccessed"] = False
    report["note"] = ("ACCEPT_FOR_REVIEW is NOT 'safe' and not activation: it only means no automated blocking finding "
                      "(no executable content, no broad permission). Detection is heuristic and English-weighted; "
                      "human review, sandboxed testing and explicit project opt-in are still required.")
    return report


def _base_report(kind: str, path: Path) -> dict[str, Any]:
    return {"schemaVersion": SCHEMA_VERSION, "kind": kind, "path": str(path), "name": None, "description": None,
            "license": {"value": None, "status": "unknown", "spdxValid": False}, "metadata": {"valid": False, "errors": []},
            "permissions": [], "files": [], "executables": [], "externalEndpoints": []}


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def inspect_skill(path: str | Path, *, registry_root: Path | None = None, bundle: Any | None = None) -> dict[str, Any]:
    """Statically inspect an external skill folder (or .zip, names only). Read-only."""
    target = Path(path)
    report = _base_report("skill", target)
    issues: list[dict[str, Any]] = []
    if target.is_file() and target.suffix.casefold() == ".zip":
        return _inspect_zip(target, report, issues)
    if _is_link(target):
        issues.append(_issue("symlink_or_junction", REJECT.lower(), "skill root is a symlink/junction"))
        return _finalize(report, issues)
    if not target.is_dir():
        issues.append(_issue("not_a_directory", REJECT.lower(), "path is not an existing directory"))
        return _finalize(report, issues)
    root = target.resolve()
    report["path"] = str(root)
    texts = _inspect_tree(root, report, issues)
    _content_checks(texts, issues, report)

    skill_md = texts.get("SKILL.md")
    errors: list[str] = []
    front: dict[str, Any] | None = None
    if skill_md is None:
        errors.append("SKILL.md is missing at the skill root")
    else:
        front, err = parse_frontmatter(skill_md)
        if err:
            errors.append(err)
    if front is not None:
        name = front.get("name")
        report["name"] = name if isinstance(name, str) else None
        errors.extend(validate_skill_name(name, root.name))
        desc = front.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append("description is required and must be a non-empty string")
        else:
            report["description"] = desc.strip()
            if len(desc) > MAX_DESCRIPTION_LEN:
                errors.append(f"description exceeds {MAX_DESCRIPTION_LEN} characters")
        compat = front.get("compatibility")
        if compat is not None and (not isinstance(compat, str) or len(compat) > MAX_COMPAT_LEN):
            errors.append(f"compatibility must be a string of at most {MAX_COMPAT_LEN} characters")
        if front.get("metadata") is not None and not isinstance(front["metadata"], dict):
            errors.append("metadata must be a mapping")
        for key in sorted(set(map(str, front)) - ALLOWED_FRONTMATTER_KEYS):
            issues.append(_issue("unknown_frontmatter_key", "warning", f"non-standard frontmatter key '{key}'", "SKILL.md"))
        lic = front.get("license")
        has_license_file = any(p.split("/")[-1].upper().startswith(("LICENSE", "COPYING")) for p in texts)
        if lic is None or (isinstance(lic, str) and lic.strip().casefold() in ("", "unknown")):
            report["license"] = {"value": None, "status": "unknown", "spdxValid": False, "licenseFilePresent": has_license_file}
            issues.append(_issue("unknown_license", QUARANTINE.lower(), "no SPDX license declared (explicit 'unknown')", "SKILL.md"))
        elif check_spdx(lic):
            report["license"] = {"value": lic.strip(), "status": "declared", "spdxValid": True, "licenseFilePresent": has_license_file}
        else:
            report["license"] = {"value": str(lic), "status": "unrecognized", "spdxValid": False, "licenseFilePresent": has_license_file}
            issues.append(_issue("unknown_license", QUARANTINE.lower(), "license is not a recognized SPDX identifier/expression", "SKILL.md"))
        report["permissions"] = _declared_permissions(front)
        if any("*" in p or p.casefold() == "bash" for p in report["permissions"]):
            issues.append(_issue("broad_permission", QUARANTINE.lower(), "unrestricted or wildcard tool permission declared", "SKILL.md"))
    else:
        issues.append(_issue("unknown_license", QUARANTINE.lower(), "license cannot be determined", "SKILL.md"))
    report["metadata"] = {"valid": not errors, "errors": errors}
    for message in errors:
        issues.append(_issue("malformed_metadata", QUARANTINE.lower(), message, "SKILL.md"))

    ids, reg_err = _registered_ids(registry_root, bundle)
    if ids is None:
        issues.append(_issue("registry_unavailable", QUARANTINE.lower(), "cannot verify tool-shadowing: registries failed to load"))
    elif report["name"]:
        hit = _shadow_check(report["name"], ids)
        if hit:
            issues.append(_issue("tool_shadowing", QUARANTINE.lower(), f"name collides with registered {hit[1]} id '{hit[0]}'", "SKILL.md"))
    _scan_with_platform_rules(root, issues, report)
    return _finalize(report, issues)


def _inspect_zip(archive: Path, report: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
    """Names/sizes only; nothing is extracted. A clean archive is still QUARANTINE until unpacked and re-inspected."""
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError):
        issues.append(_issue("malformed_archive", QUARANTINE.lower(), "archive is not a readable zip"))
        return _finalize(report, issues)
    total = 0
    for info in infos:
        name = info.filename
        if _unsafe_relative(name):
            issues.append(_issue("zip_slip", REJECT.lower(), "archive entry escapes the extraction root", name[:120]))
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            issues.append(_issue("symlink_or_junction", REJECT.lower(), "archive entry is a symlink", name[:120]))
        if info.file_size > MAX_FILE_BYTES:
            issues.append(_issue("oversize_file", REJECT.lower(), "archive entry too large", name[:120]))
        total += info.file_size
    if len(infos) > MAX_FILES:
        issues.append(_issue("too_many_files", REJECT.lower(), f"more than {MAX_FILES} entries"))
    if total > MAX_TOTAL_BYTES:
        issues.append(_issue("oversize_total", REJECT.lower(), "archive expands beyond total size limit"))
    report["files"] = [{"path": i.filename, "size": i.file_size} for i in sorted(infos, key=lambda x: x.filename)]
    report["checksum"] = {"algorithm": "sha256", "value": None, "note": "archive not extracted; inspect the unpacked folder"}
    issues.append(_issue("archive_not_extracted", QUARANTINE.lower(), "archives are never extracted by the hub; unpack in a sandbox and inspect the folder"))
    return _finalize(report, issues)


PLUGIN_COMPONENT_KEYS = ("skills", "commands", "agents", "hooks", "mcpServers")


def inspect_plugin(path: str | Path, *, registry_root: Path | None = None, bundle: Any | None = None) -> dict[str, Any]:
    """Statically inspect a plugin folder or manifest file (plugin.json / .claude-plugin/plugin.json)."""
    target = Path(path)
    report = _base_report("plugin", target)
    issues: list[dict[str, Any]] = []
    if _is_link(target):
        issues.append(_issue("symlink_or_junction", REJECT.lower(), "plugin path is a symlink/junction"))
        return _finalize(report, issues)
    if target.is_file():
        manifest = target.resolve()
        root = manifest.parent.parent if manifest.parent.name == ".claude-plugin" else manifest.parent
    elif target.is_dir():
        root = target.resolve()
        manifest = next((c for c in (root / ".claude-plugin" / "plugin.json", root / "plugin.json") if c.is_file()), None)
    else:
        issues.append(_issue("not_found", REJECT.lower(), "path does not exist"))
        return _finalize(report, issues)
    report["path"] = str(root)
    texts = _inspect_tree(root, report, issues)
    _content_checks(texts, issues, report)
    errors: list[str] = []
    data: dict[str, Any] | None = None
    if manifest is None or _is_link(manifest):
        errors.append("plugin manifest not found")
    else:
        try:
            parsed = json.loads(manifest.read_text(encoding="utf-8"))
            data = parsed if isinstance(parsed, dict) else None
            if data is None:
                errors.append("manifest must be a JSON object")
        except (OSError, ValueError) as exc:
            errors.append(f"manifest is not valid JSON: {type(exc).__name__}")
    if data is not None:
        name = data.get("name")
        report["name"] = name if isinstance(name, str) else None
        errors.extend(validate_skill_name(name))
        if not isinstance(data.get("version"), str) or not data.get("version"):
            errors.append("version is required (pin versions)")
        if isinstance(data.get("description"), str):
            report["description"] = data["description"].strip()
        lic = data.get("license")
        if check_spdx(lic):
            report["license"] = {"value": lic.strip(), "status": "declared", "spdxValid": True}
        else:
            report["license"] = {"value": lic if isinstance(lic, str) else None, "status": "unknown", "spdxValid": False}
            issues.append(_issue("unknown_license", QUARANTINE.lower(), "no recognized SPDX license in manifest"))
        perms: set[str] = set()
        for key in PLUGIN_COMPONENT_KEYS:
            value = data.get(key)
            if value is None:
                continue
            refs = [value] if isinstance(value, str) else (value if isinstance(value, list) else [])
            for ref in refs:
                if isinstance(ref, str) and _unsafe_relative(ref):
                    issues.append(_issue("path_traversal", REJECT.lower(), f"manifest '{key}' path escapes plugin root or is absolute", "manifest"))
            if key in ("hooks", "mcpServers"):
                perms.add("process:" + ("hook" if key == "hooks" else "mcp-server"))
                issues.append(_issue("executes_code_when_enabled", "warning", f"manifest declares {key}; never run by the hub", "manifest"))
            if isinstance(value, dict):
                blob = json.dumps(value)
                for code, pattern in MALICIOUS_PATTERNS:
                    if pattern.search(blob):
                        issues.append(_issue(f"malicious_pattern:{code}", REJECT.lower(), f"malicious pattern in manifest '{key}'", "manifest"))
        report["permissions"] = sorted(perms)
        if _CONDUCTOR_ROLE.search(" ".join(str(data.get(k) or "") for k in ("name", "description"))):
            issues.append(_issue("second_conductor", QUARANTINE.lower(),
                                 "plugin presents itself as a conductor/orchestrator; the platform has exactly one Conductor", "manifest"))
    report["metadata"] = {"valid": not errors, "errors": errors}
    for message in errors:
        issues.append(_issue("malformed_metadata", QUARANTINE.lower(), message, "manifest"))
    ids, _ = _registered_ids(registry_root, bundle)
    if ids is None:
        issues.append(_issue("registry_unavailable", QUARANTINE.lower(), "cannot verify tool-shadowing: registries failed to load"))
    elif report["name"]:
        hit = _shadow_check(report["name"], ids)
        if hit:
            issues.append(_issue("tool_shadowing", QUARANTINE.lower(), f"name collides with registered {hit[1]} id '{hit[0]}'"))
    _scan_with_platform_rules(root, issues, report)
    return _finalize(report, issues)


def import_skill_dry_run(path: str | Path, *, registry_root: Path | None = None, bundle: Any | None = None,
                         report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Describe what an import would copy and where. Writes NOTHING. Never enables."""
    root = Path(registry_root) if registry_root else platform_root()
    rep = report if report is not None else inspect_skill(path, registry_root=root, bundle=bundle)
    result: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION, "dryRun": True, "written": False, "enabled": False,
        "requiresProjectOptIn": True, "disposition": rep["disposition"], "name": rep.get("name"),
        "checksum": rep.get("checksum"), "ok": False, "target": None, "copy": [], "registryEntry": None, "blockers": [],
    }
    if rep["disposition"] != ACCEPT:
        result["blockers"] = [f"{r['code']}: {r['message']}" for r in rep["reasons"]] or ["disposition is not ACCEPT_FOR_REVIEW"]
        return result
    name = rep["name"]
    if validate_skill_name(name):  # defence in depth: never build a path from an unvalidated name
        result["blockers"] = ["invalid skill name"]
        return result
    target_dir = (root / "skills" / name)
    if target_dir.exists():
        result["blockers"] = [f"target already exists: skills/{name}"]
        return result
    result["target"] = f"skills/{name}"
    result["copy"] = [{"from": f["path"], "to": f"skills/{name}/{f['path']}", "size": f["size"]} for f in rep["files"]]
    result["registryEntry"] = {"id": name, "path": f"{name}/SKILL.md"}
    result["ok"] = True
    result["next"] = "Re-run with explicit authorization to apply; then sandbox-test and opt the project in. Import never enables."
    return result


def _skill_description(text: str) -> str:
    front, _ = parse_frontmatter(text)
    if front and isinstance(front.get("description"), str) and front["description"].strip():
        return " ".join(front["description"].split())
    match = re.search(r"^##\s+Purpose\s*\n+(.+?)(?:\n\s*\n|\Z)", text, re.MULTILINE | re.DOTALL)
    if match:
        return " ".join(match.group(1).split())
    for line in text.splitlines():
        if line.strip() and not line.startswith("#") and line.strip() != "---":
            return " ".join(line.split())
    return ""


def catalog_search(query: str, *, registry_root: Path | None = None, limit: int = 20, max_description: int = 200) -> dict[str, Any]:
    """Search the local skills registry. Returns ids + short descriptions only (progressive disclosure)."""
    root = Path(registry_root) if registry_root else platform_root()
    registry = load_yaml(root / "skills" / "registry.yaml")
    tokens = [t for t in re.split(r"\s+", _normalize(query).strip()) if t]
    scored: list[tuple[int, str, str]] = []
    for entry in registry.get("skills") or []:
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("path"):
            continue
        skill_id = str(entry["id"])
        file = root / "skills" / str(entry["path"])
        try:
            if _unsafe_relative(str(entry["path"])) or not file.is_file():
                continue
            desc = _skill_description(file.read_text(encoding="utf-8"))
        except OSError:
            continue
        if len(desc) > max_description:
            desc = desc[: max_description - 1].rstrip() + "…"
        hay_id, hay_all = _normalize(skill_id), _normalize(skill_id + " " + desc)
        if tokens and not all(t in hay_all for t in tokens):
            continue
        score = sum(1 for t in tokens if t in hay_id)
        scored.append((-score, skill_id, desc))
    scored.sort()
    results = [{"id": sid, "description": desc} for _, sid, desc in scored[: max(0, limit)]]
    blob = "\n".join(f"{r['id']}: {r['description']}" for r in results)
    return {
        "schemaVersion": SCHEMA_VERSION, "query": query, "source": "local", "networkAccessed": False,
        "count": len(results), "totalMatches": len(scored), "results": results,
        "tokenCostEstimate": {"value": _estimate_tokens(blob) if results else 0, "method": "characters/4 heuristic",
                              "isEstimate": True, "covers": "returned metadata only; skill bodies not loaded"},
    }


__all__ = ["ACCEPT", "QUARANTINE", "REJECT", "inspect_skill", "inspect_plugin", "import_skill_dry_run",
           "catalog_search", "parse_frontmatter", "validate_skill_name", "check_spdx"]
