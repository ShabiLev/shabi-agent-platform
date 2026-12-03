"""Input bounding and conservative secret redaction for persisted runtime data."""

from __future__ import annotations

import math
import re
from typing import Any

MAX_DEPTH = 12
MAX_CONTAINER_ITEMS = 1_000
MAX_STRING_CHARS = 16_384
REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"authorization|cookie|password|passwd|secret|token|api[_-]?key|private[_-]?key",
    re.IGNORECASE,
)
_PROHIBITED_PERSISTENCE_KEY = re.compile(
    r"^(?:raw[_-]?)?(?:transcript|conversation|messages?|prompts?|tool[_-]?output|chat[_-]?history)$",
    re.IGNORECASE,
)
_SECRET_VALUE_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:sk|ghp|github_pat)-?[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
    re.compile(r"(?<!\w)(?:\+?\d{1,3}[ .()-])(?:\d[ .()-]?){6,}\d(?!\w)"),
    re.compile(r"(?i)\b(?:cookie|set-cookie)\s*:\s*[^\r\n]+"),
    re.compile(r"(?i)(?:api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^\s,'\"]{8,}"),
)


class UnsafePayloadError(ValueError):
    """Raised when runtime data is non-JSON, excessive, or otherwise unsafe."""


def sanitize_json(value: Any, *, _depth: int = 0) -> Any:
    """Return a JSON-safe redacted copy while enforcing deterministic bounds."""
    if _depth > MAX_DEPTH:
        raise UnsafePayloadError(f"payload nesting exceeds maximum depth {MAX_DEPTH}")
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise UnsafePayloadError("non-finite numbers are not valid runtime data")
        return value
    if isinstance(value, str):
        if len(value) > MAX_STRING_CHARS:
            raise UnsafePayloadError(f"string exceeds maximum length {MAX_STRING_CHARS}")
        redacted = value
        for pattern in _SECRET_VALUE_PATTERNS:
            redacted = pattern.sub(REDACTED, redacted)
        return redacted
    if isinstance(value, list):
        if len(value) > MAX_CONTAINER_ITEMS:
            raise UnsafePayloadError(f"list exceeds maximum items {MAX_CONTAINER_ITEMS}")
        return [sanitize_json(item, _depth=_depth + 1) for item in value]
    if isinstance(value, dict):
        if len(value) > MAX_CONTAINER_ITEMS:
            raise UnsafePayloadError(f"object exceeds maximum properties {MAX_CONTAINER_ITEMS}")
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise UnsafePayloadError("object keys must be non-empty strings")
            if len(key) > 256:
                raise UnsafePayloadError("object key exceeds maximum length 256")
            if _PROHIBITED_PERSISTENCE_KEY.fullmatch(key):
                raise UnsafePayloadError(f"raw conversational field is not allowed in persisted runtime data: {key}")
            result[key] = REDACTED if _SENSITIVE_KEY.search(key) else sanitize_json(item, _depth=_depth + 1)
        return result
    raise UnsafePayloadError(f"unsupported runtime value type: {type(value).__name__}")
