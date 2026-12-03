"""Deterministic fidelity checker for human or model rewrites (English and Hebrew).

This module is a VALIDATOR. It never rewrites text. Given a source text and a proposed
rewrite it verifies that the rewrite preserved the facts that must not change, and it
provides a safe fallback: on any violation ``check_rewrite(...).final_text`` is the
ORIGINAL source text, unchanged.

Checked (see ``skills/communication-editorial-quality/SKILL.md``):

* numbers (including separators, percentages, dates, times and versions)
* quoted strings (ASCII, curly, guillemet, low-9 and Hebrew gershayim quotes)
* citations (``[1]``, ``[Smith 2020]``, ``(Smith, 2020)``, DOI)
* technical identifiers (code spans, URLs, e-mail, paths, versions, snake_case,
  camelCase, ``name()`` calls)
* language and direction (a Hebrew source must stay Hebrew; RTL/bidi control marks kept)
* added unverifiable claims: numbers, quotations, citations or identifiers that are
  absent from the source, and new capitalised Latin proper nouns

Also checked (config/editorial.yaml): changed or dropped capitalised names (any position, minus function words), Hebrew
names introduced by a cue word (title, "company", ...), and hedge flips (may/might/could <-> will/must/always and the
Hebrew equivalents) in either direction.

Limits (deliberate, stated honestly): spelled-out numbers ("five"), Hebrew proper nouns that do not follow a listed cue
word, paraphrased factual changes and certainty changes expressed with words outside the configured lists cannot be
proven by token comparison. Sentence-initial capitalised words are only treated as renamed people when a source name
was lost. Hedging loss without a matching assertive gain is reported as a WARNING, never as proof of fidelity.
Passing this check does not mean the rewrite is correct, only that none of the mechanically checkable facts changed; a
human reviews the result. No promise is made about AI-text detection of any kind.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

# --------------------------------------------------------------------- patterns

BIDI_MARKS = "‎‏‪‫‬‭‮⁦⁧⁨⁩؜"

_CODE_SPAN = re.compile(r"`[^`\n]+`")
_URL = re.compile(r"https?://[^\s<>\"'־“”]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s]+")
_CITATION = re.compile(
    r"\[\d+(?:\s*[,–—-]\s*\d+)*\]"
    r"|\[[A-Za-z][^\[\]\n]{0,80}?\d{4}[a-z]?\]"
    r"|\((?:[A-Z][A-Za-z.\-' ]+?)(?:,| et al\.,?)? \d{4}[a-z]?\)"
)
_QUOTE_PATTERNS = (
    re.compile(r"\"[^\"\n]+\""),
    re.compile("“[^”\n]+”"),
    re.compile("«[^»\n]+»"),
    re.compile("„[^”“\n]+[”“]"),
    re.compile("״[^״\n]+״"),
)
_PATH = re.compile(
    r"(?<![\w/])(?:[A-Za-z]:\\[^\s\"'<>|]+|(?:\.{1,2}/|~/|/)?[\w.\-]+(?:/[\w.\-]+)+/?)"
)
_VERSION = re.compile(r"\bv?\d+\.\d+(?:\.\d+)+(?:[-+][\w.]+)?\b")
_CALL = re.compile(r"\b[A-Za-z_][\w.]*\(\)")
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
_CAMEL = re.compile(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b")
_UPPER_SNAKE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
_NUMBER = re.compile(r"\d+(?:[.,:/\-]\d+)*%?")
_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
_HEBREW = re.compile(r"[֐-׿]")
_LATIN = re.compile(r"[A-Za-z]")
_HEDGES = (
    "may", "might", "could", "approximately", "about", "around", "roughly", "probably",
    "possibly", "perhaps", "likely",
    "אולי",  # אולי
    "ייתכן",  # ייתכן
    "כמעט",  # כמעט
    "בערך",  # בערך
)
_SENTENCE_END = ".!?:;\n…׃"

CATEGORIES = ("code", "url", "email", "doi", "citation", "quote", "path", "version", "call", "identifier", "number")


@dataclass
class Violation:
    code: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "detail": self.detail}


@dataclass
class EditorialResult:
    ok: bool
    fallback_used: bool
    final_text: str
    violations: list[Violation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source_language: str = "none"
    rewrite_language: str = "none"
    source_tokens: dict[str, list[str]] = field(default_factory=dict)
    rewrite_tokens: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "fallback_used": self.fallback_used,
            "final_text": self.final_text,
            "violations": [v.to_dict() for v in self.violations],
            "warnings": list(self.warnings),
            "source_language": self.source_language,
            "rewrite_language": self.rewrite_language,
            "source_tokens": self.source_tokens,
            "rewrite_tokens": self.rewrite_tokens,
            "note": "validator only; the text was not rewritten by this module and nothing here claims AI-detection bypass",
        }


# --------------------------------------------------------------------- extraction

def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for a, b in spans:
        for i in range(a, b):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _take(pattern: re.Pattern[str], text: str, strip: str = "") -> tuple[list[str], str]:
    found: list[str] = []
    spans: list[tuple[int, int]] = []
    for m in pattern.finditer(text):
        tok = m.group(0)
        end = m.end()
        if strip:
            stripped = tok.rstrip(strip)
            end -= len(tok) - len(stripped)
            tok = stripped
        if not tok:
            continue
        found.append(tok)
        spans.append((m.start(), end))
    return found, _mask(text, spans)


def extract_protected(text: str) -> dict[str, list[str]]:
    """Return protected tokens by category (each list in order of appearance).

    Extraction order masks earlier categories so a token is counted once (a number inside
    a quotation or URL is not also reported as a number)."""
    if not isinstance(text, str):
        raise TypeError("text must be str")
    out: dict[str, list[str]] = {c: [] for c in CATEGORIES}
    rest = text
    out["code"], rest = _take(_CODE_SPAN, rest)
    out["url"], rest = _take(_URL, rest, strip=".,;:!?)]}")
    out["email"], rest = _take(_EMAIL, rest, strip=".,;:")
    out["doi"], rest = _take(_DOI, rest, strip=".,;:)")
    out["citation"], rest = _take(_CITATION, rest)
    quotes: list[str] = []
    for pat in _QUOTE_PATTERNS:
        got, rest = _take(pat, rest)
        quotes.extend(got)
    out["quote"] = quotes
    out["path"], rest = _take(_PATH, rest, strip=".,;:")
    out["version"], rest = _take(_VERSION, rest)
    out["call"], rest = _take(_CALL, rest)
    ident: list[str] = []
    for pat in (_UPPER_SNAKE, _SNAKE, _CAMEL):
        got, rest = _take(pat, rest)
        ident.extend(got)
    out["identifier"] = ident
    out["number"], _ = _take(_NUMBER, rest, strip=".,:/-")
    return out


def dominant_language(text: str) -> str:
    """'he' when Hebrew letters outnumber Latin letters, 'en' when Latin letters are at least as
    many (and exist), else 'none'."""
    h = len(_HEBREW.findall(text))
    la = len(_LATIN.findall(text))
    if h == 0 and la == 0:
        return "none"
    return "he" if h > la else "en"


def hebrew_ratio(text: str) -> float:
    h = len(_HEBREW.findall(text))
    la = len(_LATIN.findall(text))
    return h / (h + la) if (h + la) else 0.0


def _paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]


def _sentence_initial_positions(text: str) -> set[int]:
    pos: set[int] = set()
    at_start = True
    for m in re.finditer(r"\S+", text):
        if at_start:
            pos.add(m.start())
        at_start = m.group(0)[-1] in _SENTENCE_END or "\n" in text[max(0, m.start() - 1):m.start()]
    # words right after a newline also start a sentence
    for m in re.finditer(r"\n\s*(\S)", text):
        pos.add(m.start(1))
    return pos


def _proper_nouns(text: str, masked: str) -> set[str]:
    """Capitalised Latin words that are not sentence-initial (case-insensitive set of lowercase forms)."""
    initial = _sentence_initial_positions(masked)
    nouns: set[str] = set()
    for m in _LATIN_WORD.finditer(masked):
        w = m.group(0)
        if len(w) < 2 or not w[0].isupper() or w.isupper():
            continue
        if m.start() in initial:
            continue
        nouns.add(w.lower().strip("'-"))
    return nouns


def _all_masked(text: str) -> str:
    """Text with every protected span blanked out (what remains is ordinary prose)."""
    rest = text
    for pat, strip in ((_CODE_SPAN, ""), (_URL, ".,;:!?)]}"), (_EMAIL, ".,;:"), (_DOI, ".,;:)"), (_CITATION, "")):
        _, rest = _take(pat, rest, strip=strip)
    for pat in _QUOTE_PATTERNS:
        _, rest = _take(pat, rest)
    for pat, strip in ((_PATH, ".,;:"), (_VERSION, ""), (_CALL, ""), (_UPPER_SNAKE, ""), (_SNAKE, ""), (_CAMEL, "")):
        _, rest = _take(pat, rest, strip=strip)
    return rest


def _lower_words(text: str) -> set[str]:
    return {w.lower().strip("'-") for w in _LATIN_WORD.findall(text)}


def _hedge_count(text: str) -> int:
    low = text.lower()
    n = 0
    for h in _HEDGES:
        if h.isascii():
            n += len(re.findall(rf"\b{re.escape(h)}\b", low))
        else:
            n += low.count(h)
    return n


_CONFIG_CACHE: dict[str, Any] = {}


def load_editorial_config() -> dict[str, Any]:
    """Load config/editorial.yaml (hedge lists, name cues). Invalid or missing config fails loudly."""
    if not _CONFIG_CACHE:
        import yaml
        from .registry import platform_root

        path = platform_root() / "config" / "editorial.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        try:
            for kind in ("weak", "strong"):
                for lang in ("en", "he"):
                    if not data["hedges"][kind][lang]:
                        raise KeyError(f"{kind}.{lang}")
            for key in ("hebrew_cues", "hebrew_prefixes", "function_words"):
                if not isinstance(data["names"][key], list) or not all(isinstance(x, str) for x in data["names"][key]):
                    raise KeyError(f"{key} must be a list of strings (quote YAML booleans such as on/no)")
            for kind in ("weak", "strong"):
                for lang in ("en", "he"):
                    if not all(isinstance(x, str) for x in data["hedges"][kind][lang]):
                        raise KeyError(f"hedges.{kind}.{lang} must be strings")
        except (KeyError, TypeError) as exc:
            raise ValueError(f"{path}: invalid editorial config ({exc})") from exc
        _CONFIG_CACHE["data"] = data
    return _CONFIG_CACHE["data"]


def _count_words(text: str, words: list[str]) -> int:
    low = text.lower()
    n = 0
    for w in words:
        w = str(w).lower()
        pat = rf"(?<![\w]){re.escape(w)}(?![\w])"
        n += len(re.findall(pat, low))
    return n


def _certainty_counts(text: str, cfg: dict[str, Any]) -> tuple[int, int]:
    weak = [w for lang in ("en", "he") for w in cfg["hedges"]["weak"][lang]]
    strong = [w for lang in ("en", "he") for w in cfg["hedges"]["strong"][lang]]
    return _count_words(text, weak), _count_words(text, strong)


_HEB_WORD = re.compile(r"[֐-׿\"'״׳]+")


def _hebrew_forms(tok: str, prefixes: list[str]) -> set[str]:
    out = {tok}
    if len(tok) > 2 and tok[0] in prefixes:
        out.add(tok[1:])
    return out


def _hebrew_name_candidates(text: str, cfg: dict[str, Any]) -> list[str]:
    """Hebrew tokens following a cue word (title, 'company', ...), e.g. 'מר דוד' gives 'דוד'."""
    cues = {c.replace("״", '"').replace("׳", "'") for c in cfg["names"]["hebrew_cues"]}
    toks = [t.replace("״", '"').replace("׳", "'") for t in _HEB_WORD.findall(text)]
    prefixes = list(cfg["names"]["hebrew_prefixes"])
    out: list[str] = []
    for i, tok in enumerate(toks[:-1]):
        if tok in cues or any(f in cues for f in _hebrew_forms(tok, prefixes)):
            nxt = toks[i + 1]
            if nxt not in cues:
                out.append(nxt)
    return out


def _capitalised_names(masked: str, cfg: dict[str, Any]) -> set[str]:
    func = {w.lower() for w in cfg["names"]["function_words"]}
    out: set[str] = set()
    for m in _LATIN_WORD.finditer(masked):
        w = m.group(0)
        if len(w) < 2 or not w[0].isupper() or w.isupper():
            continue
        lw = w.lower().strip("'-")
        if lw not in func:
            out.add(lw)
    return out


def _name_and_certainty_violations(source: str, rewrite: str) -> list[Violation]:
    cfg = load_editorial_config()
    out: list[Violation] = []
    # certainty: hedge <-> assertion flips in either direction
    sw, ss = _certainty_counts(source, cfg)
    rw, rs = _certainty_counts(rewrite, cfg)
    if sw > rw and rs > ss:
        out.append(Violation("hedge_flipped_to_certain", f"hedging words {sw}->{rw} while assertive words {ss}->{rs}: certainty increased"))
    if ss > rs and rw > sw:
        out.append(Violation("assertion_flipped_to_hedged", f"assertive words {ss}->{rs} while hedging words {sw}->{rw}: certainty decreased"))
    # a dropped hedge ("may land" -> "lands") raises certainty even when no assertive word is added
    if sw > rw and not out:
        out.append(Violation("hedge_dropped", f"hedging words {sw}->{rw}: a hedge was removed, which raises the certainty of a claim"))
    # English capitalised names, any position: missing or newly introduced
    s_masked, r_masked = _all_masked(source), _all_masked(rewrite)
    s_names, r_names = _capitalised_names(s_masked, cfg), _capitalised_names(r_masked, cfg)
    s_words, r_words = _lower_words(source), _lower_words(rewrite)
    lost = sorted(s_names - r_words)
    for n in lost:
        out.append(Violation("proper_name_missing_or_altered", f"capitalised name from the source not preserved: {n!r}"))
    if lost:  # a name was lost: a new sentence-initial capitalised word is then likely its replacement (a renamed person)
        for n in sorted(r_names - s_words):
            if n not in _proper_nouns(rewrite, r_masked):  # non-initial new names are already reported as added_proper_noun
                out.append(Violation("added_proper_noun", f"capitalised name not present in source: {n!r}"))
    # Hebrew names (cue-based)
    prefixes = list(cfg["names"]["hebrew_prefixes"])
    s_h = _hebrew_name_candidates(source, cfg)
    r_h = _hebrew_name_candidates(rewrite, cfg)
    r_all = {f for t in _HEB_WORD.findall(rewrite) for f in _hebrew_forms(t, prefixes)}
    s_all = {f for t in _HEB_WORD.findall(source) for f in _hebrew_forms(t, prefixes)}
    for n in sorted(set(s_h)):
        if not (_hebrew_forms(n, prefixes) & r_all):
            out.append(Violation("hebrew_name_missing_or_altered", f"Hebrew name from the source not preserved: {n!r}"))
    for n in sorted(set(r_h)):
        if not (_hebrew_forms(n, prefixes) & s_all):
            out.append(Violation("added_hebrew_name", f"Hebrew name not present in source (unverifiable): {n!r}"))
    return out


# --------------------------------------------------------------------- the check

_LABEL = {
    "code": "code span", "url": "URL", "email": "e-mail address", "doi": "DOI", "citation": "citation",
    "quote": "quoted string", "path": "file path", "version": "version", "call": "function call",
    "identifier": "identifier", "number": "number",
}


STYLES = ("concise", "formal")
_CONTRACTION = re.compile(r"\b[A-Za-z]+(?:n't|'re|'ve|'ll|'d|'m)\b", re.IGNORECASE)


def _style_violations(source: str, rewrite: str, style: str) -> list[Violation]:
    """Optional style constraints, checked mechanically (this module never rewrites). A style violation falls back to
    the original like any other violation; fidelity checks always apply first and in full."""
    out: list[Violation] = []
    if style == "concise":
        n_src, n_rw = len(source.split()), len(rewrite.split())
        if n_rw > n_src:
            out.append(Violation("style_not_concise", f"concise style: rewrite has {n_rw} words, source {n_src}"))
    elif style == "formal":
        added = Counter(m.lower() for m in _CONTRACTION.findall(rewrite)) - Counter(m.lower() for m in _CONTRACTION.findall(source))
        for tok in sorted(added.elements()):
            out.append(Violation("style_not_formal", f"formal style: contraction introduced: {tok!r}"))
    return out


def check_rewrite(source: str, rewrite: Any, *, max_ratio_shift: float = 0.35, style: str | None = None) -> EditorialResult:
    """Validate ``rewrite`` against ``source``. Never raises for bad rewrite input; the safe
    fallback (original text) is returned on any violation. ``style`` (optional: ``concise`` or ``formal``) adds a
    style constraint on top of, never instead of, the fidelity checks."""
    if not isinstance(source, str):
        raise TypeError("source must be str")
    if style is not None and style not in STYLES:
        raise ValueError(f"unknown style {style!r}; expected one of {STYLES}")
    s_tokens = extract_protected(source)
    violations: list[Violation] = []
    warnings: list[str] = []

    if not isinstance(rewrite, str) or not rewrite.strip():
        violations.append(Violation("empty_rewrite", "rewrite is empty or not text"))
        return EditorialResult(False, True, source, violations, warnings, dominant_language(source), "none",
                               s_tokens, {})

    r_tokens = extract_protected(rewrite)

    for cat in CATEGORIES:
        s_c, r_c = Counter(s_tokens[cat]), Counter(r_tokens[cat])
        missing = s_c - r_c
        added = r_c - s_c
        for tok in sorted(missing.elements()):
            violations.append(Violation(f"{cat}_missing_or_altered", f"{_LABEL[cat]} not preserved: {tok!r}"))
        for tok in sorted(added.elements()):
            code = "added_" + cat
            violations.append(Violation(code, f"{_LABEL[cat]} not present in source (unverifiable): {tok!r}"))

    s_lang, r_lang = dominant_language(source), dominant_language(rewrite)
    if s_lang != "none" and r_lang != s_lang:
        violations.append(Violation("language_changed", f"source language {s_lang!r}, rewrite language {r_lang!r}"))
    if abs(hebrew_ratio(source) - hebrew_ratio(rewrite)) > max_ratio_shift:
        violations.append(Violation(
            "script_ratio_shift",
            f"Hebrew letter share moved from {hebrew_ratio(source):.2f} to {hebrew_ratio(rewrite):.2f}"))
    s_par, r_par = _paragraphs(source), _paragraphs(rewrite)
    if len(s_par) == len(r_par):
        for i, (a, b) in enumerate(zip(s_par, r_par), 1):
            la, lb = dominant_language(a), dominant_language(b)
            if la != "none" and lb != la:
                violations.append(Violation("paragraph_language_changed", f"paragraph {i}: {la!r} became {lb!r}"))
    s_marks, r_marks = Counter(c for c in source if c in BIDI_MARKS), Counter(c for c in rewrite if c in BIDI_MARKS)
    for mark, n in sorted((s_marks - r_marks).items()):
        violations.append(Violation("rtl_marker_lost", f"bidi control U+{ord(mark):04X} lost ({n}x)"))

    s_nouns = _proper_nouns(source, _all_masked(source)) | _lower_words(source)
    for noun in sorted(_proper_nouns(rewrite, _all_masked(rewrite)) - s_nouns):
        violations.append(Violation("added_proper_noun", f"capitalised name not present in source: {noun!r}"))

    seen = {(v.code, v.detail) for v in violations}
    for v in _name_and_certainty_violations(source, rewrite):
        if (v.code, v.detail) not in seen:
            violations.append(v)

    if style:
        violations.extend(_style_violations(source, rewrite, style))

    if _hedge_count(source) > 0 and _hedge_count(rewrite) == 0:
        warnings.append("source contains hedging words but the rewrite has none; check that certainty was not changed")

    ok = not violations
    return EditorialResult(ok, not ok, rewrite if ok else source, violations, warnings, s_lang, r_lang,
                           s_tokens, r_tokens)


def safe_edit(source: str, rewrite: Any, *, style: str | None = None) -> str:
    """Return ``rewrite`` only when it passes the fidelity check, otherwise the original source."""
    return check_rewrite(source, rewrite, style=style).final_text
