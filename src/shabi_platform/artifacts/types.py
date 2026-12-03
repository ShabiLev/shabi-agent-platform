"""Typed artifact model: kinds, formats, findings, validation report and result.

Statuses are deliberately conservative: ``PASS`` only when a real check ran and succeeded, ``NOT_VERIFIED``
when a check could not be performed (e.g. no layout renderer), ``NOT_AVAILABLE`` when an optional library is missing.
"""
from __future__ import annotations

import importlib
import importlib.metadata as md
import re
from dataclasses import dataclass, field
from typing import Any

PASS, FAIL, NOT_VERIFIED, NOT_AVAILABLE, NOT_CONNECTED = "PASS", "FAIL", "NOT_VERIFIED", "NOT_AVAILABLE", "NOT_CONNECTED"
ERROR, WARNING, INFO = "error", "warning", "info"

FORMATS = ("docx", "pdf", "xlsx", "pptx", "md", "html", "svg", "mmd")
KIND_FORMATS: dict[str, tuple[str, ...]] = {
    "document": ("docx", "pdf", "md", "html"),
    "report": ("docx", "pdf", "md", "html"),
    "qa-report": ("docx", "pdf", "md", "html"),
    "architecture-doc": ("docx", "pdf", "md", "html"),
    "requirements-doc": ("docx", "pdf", "md", "html"),
    "dashboard": ("html",),
    "spreadsheet": ("xlsx",),
    "presentation": ("pptx",),
    "diagram": ("svg", "mmd"),
    "mindmap": ("svg", "mmd"),
}
KINDS = tuple(KIND_FORMATS)
LANGUAGES = ("en", "he")
RTL_LANGS = {"he"}
# optional library import name -> pip distribution name
LIBS = {"docx": "python-docx", "openpyxl": "openpyxl", "xlsxwriter": "XlsxWriter", "pptx": "python-pptx", "reportlab": "reportlab",
        "pypdf": "pypdf", "PIL": "Pillow", "lxml": "lxml", "playwright": "playwright"}
FORMAT_LIBS = {"docx": ("docx", "lxml"), "xlsx": ("xlsxwriter", "openpyxl"), "pptx": ("pptx", "lxml"), "pdf": ("reportlab", "pypdf"),
               "html": (), "md": (), "svg": (), "mmd": ()}
VALIDATE_LIBS = {"docx": ("docx",), "xlsx": ("openpyxl",), "pptx": ("pptx",), "pdf": ("pypdf",), "html": (), "md": (), "svg": ("lxml",), "mmd": ()}

SAFE_ID = re.compile(r"^[a-z][a-z0-9-]{1,48}$")


class ArtifactError(ValueError):
    """Invalid input/spec/path. Never swallowed: the caller gets an honest failure."""


class NotAvailable(ArtifactError):
    """A capability needed for this request is unavailable (missing library/font); reported as NOT_AVAILABLE, never faked."""


class LibraryMissing(NotAvailable):
    """An optional pinned library is not installed (status NOT_AVAILABLE, not a crash)."""

    def __init__(self, lib: str):
        self.lib = lib
        super().__init__(f"NOT_AVAILABLE: optional library '{LIBS.get(lib, lib)}' is not installed (pip install -e '.[artifacts]')")


def lib_version(mod: str) -> str | None:
    try:
        importlib.import_module(mod)
    except Exception:
        return None
    try:
        return md.version(LIBS.get(mod, mod))
    except md.PackageNotFoundError:
        return "unknown"


def lib_status() -> dict[str, str | None]:
    return {m: lib_version(m) for m in LIBS}


def require(*mods: str) -> None:
    for m in mods:
        if lib_version(m) is None:
            raise LibraryMissing(m)


def missing_libs(fmt: str, *, validate: bool = False) -> list[str]:
    mods = (VALIDATE_LIBS if validate else FORMAT_LIBS).get(fmt, ())
    return [m for m in mods if lib_version(m) is None]


@dataclass
class Finding:
    code: str
    message: str
    severity: str = ERROR
    location: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = {"code": self.code, "severity": self.severity, "message": self.message}
        if self.location:
            d["location"] = self.location
        return d


@dataclass
class Check:
    name: str
    status: str
    findings: list[Finding] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "findings": [f.to_dict() for f in self.findings], "detail": self.detail}


@dataclass
class ValidationReport:
    format: str
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, findings: list[Finding] | None = None, *, status: str | None = None, **detail: Any) -> Check:
        findings = findings or []
        st = status or (FAIL if any(f.severity == ERROR for f in findings) else PASS)
        c = Check(name, st, findings, detail)
        self.checks.append(c)
        return c

    def not_verified(self, name: str, reason: str) -> Check:
        return self.add(name, [Finding("NOT_VERIFIED", reason, INFO)], status=NOT_VERIFIED, reason=reason)

    @property
    def findings(self) -> list[Finding]:
        return [f for c in self.checks for f in c.findings]

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == ERROR]

    @property
    def status(self) -> str:
        if any(c.status == FAIL for c in self.checks):
            return FAIL
        if any(c.status == NOT_AVAILABLE for c in self.checks):
            return NOT_AVAILABLE
        return PASS

    def check(self, name: str) -> Check | None:
        return next((c for c in self.checks if c.name == name), None)

    def codes(self) -> set[str]:
        return {f.code for f in self.findings}

    def to_dict(self) -> dict[str, Any]:
        return {"format": self.format, "status": self.status, "checks": [c.to_dict() for c in self.checks],
                "not_verified": [c.name for c in self.checks if c.status == NOT_VERIFIED]}


@dataclass
class ArtifactResult:
    status: str
    path: str | None
    format: str
    kind: str
    checksum: str | None
    size: int | None
    meta: dict[str, Any]
    validation: dict[str, Any] | None
    visual_validation: dict[str, Any]
    files: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == PASS

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "path": self.path, "format": self.format, "kind": self.kind, "checksum": self.checksum, "size": self.size,
                "meta": self.meta, "validation": self.validation, "visual_validation": self.visual_validation, "files": self.files, "message": self.message}


NO_VISUAL = {"status": NOT_VERIFIED, "reason": "no real render check was run; structural validation does not imply visual correctness"}


def has_hebrew(text: str) -> bool:
    return any("֐" <= ch <= "׿" for ch in text)


_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def clean_text(s: Any, limit: int = 100_000) -> str:
    """XML-safe text: control characters removed, length bounded."""
    t = _XML_BAD.sub("", str(s))
    return t[:limit]
