"""Mission Control configuration, event schema and redaction (stdlib + existing platform helpers)."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from ..redaction import redact_text as _shared_redact_text, secret_key as _secret_key
from ..registry import load_yaml, platform_root

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}\Z")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


class McError(ValueError):
    """Invalid Mission Control input or configuration (loud, specific)."""


def valid_project_id(value: Any) -> bool:
    return (isinstance(value, str) and bool(ID_RE.fullmatch(value)) and value.split(".")[0] not in _WINDOWS_RESERVED
            and not value.endswith("."))


@lru_cache(maxsize=1)
def _load_default() -> dict:
    cfg = load_yaml(platform_root() / "config" / "mission-control.yaml")
    if not isinstance(cfg, dict) or cfg.get("schema_version") != 1:
        raise McError("config/mission-control.yaml: missing or unsupported schema_version")
    for section in ("server", "eventlog", "freshness", "capture", "otel_genai", "redaction"):
        if not isinstance(cfg.get(section), dict):
            raise McError(f"config/mission-control.yaml: missing section {section!r}")
    return cfg


def load_config(overrides: Mapping[str, Mapping[str, Any]] | None = None) -> dict:
    cfg = copy.deepcopy(_load_default())
    for section, vals in (overrides or {}).items():
        if section not in cfg or not isinstance(cfg[section], dict):
            raise McError(f"unknown config section {section!r}")
        cfg[section].update(vals)
    return cfg


@lru_cache(maxsize=1)
def event_schema() -> dict:
    path = platform_root() / "schemas" / "mc-event.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


def home_dir(explicit: str | os.PathLike | None = None) -> Path:
    """Per-user Mission Control home (``SHABI_MC_HOME`` or ``<state>/shabi/mission-control``)."""
    if explicit:
        return Path(explicit)
    env = os.environ.get("SHABI_MC_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "shabi" / "mission-control"


# ---------------------------------------------------------------- redaction

# Keys that merely CONTAIN a secret-ish word (token counts are numbers, not secrets).
SAFE_KEYS = frozenset({"tokens_input", "tokens_output", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"})


class McRedactor:
    """Secret redaction (the shared linear-time ``redaction`` module) + PII patterns + home-path masking + truncation."""

    def __init__(self, cfg: Mapping[str, Any]):
        self.max_string = int(cfg["eventlog"]["max_string_chars"]) - 20
        pats = cfg["redaction"]["pii_patterns"]
        self.email = re.compile(pats["email"])
        self.phone = re.compile(pats["phone"])
        self.ipv4 = re.compile(pats["ipv4"])
        self.home = re.compile(pats["home_path"])

    def _phone(self, m: "re.Match[str]") -> str:
        s = m.group(0)
        digits = sum(c.isdigit() for c in s)
        if digits < 9 or re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return s
        return "[REDACTED:phone]"

    def text(self, s: str) -> str:
        s = _shared_redact_text(s, keep_hashes=True)[0]  # sha256/commit ids are public identifiers in events
        if len(s) > self.max_string:  # truncate BEFORE the (config-supplied) PII regexes so they only ever see a bounded string
            s = s[: self.max_string] + "...[TRUNCATED]"
        s = self.email.sub("[REDACTED:email]", s)
        s = self.home.sub("~", s)
        s = self.ipv4.sub(lambda m: m.group(0) if m.group(0).startswith(("127.", "0.")) else "[REDACTED:ip]", s)
        return self.phone.sub(self._phone, s)

    def value(self, v: Any, _depth: int = 0) -> Any:
        if _depth > 8:
            return "[REDACTED]"
        if isinstance(v, str):
            return self.text(v)
        if isinstance(v, Mapping):
            out = {}
            for k, val in v.items():
                key = str(k)
                if key not in SAFE_KEYS and isinstance(val, str) and _secret_key(key):
                    out[key] = "[REDACTED]"
                else:
                    out[key] = self.value(val, _depth + 1)
            return out
        if isinstance(v, (list, tuple)):
            return [self.value(x, _depth + 1) for x in v]
        return v


def content_stub(value: Any) -> dict:
    blob = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    raw = blob.encode("utf-8", "replace")
    return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
