"""Versioned runtime event and checkpoint models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import re
from typing import Any
from uuid import uuid4

from .security import sanitize_json

SCHEMA_VERSION = 1
MAX_DOCUMENT_BYTES = 65_536
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*\Z")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def validate_timestamp(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamp must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return value


def validate_id(label: str, value: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{label} must match {_ID_RE.pattern}")
    return value


def _bounded(document: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"runtime document exceeds maximum size {MAX_DOCUMENT_BYTES} bytes")
    return document


@dataclass(frozen=True)
class RuntimeEvent:
    event_type: str
    session_id: str
    project_namespace: str
    payload: dict[str, Any]
    event_id: str = field(default_factory=lambda: uuid4().hex)
    timestamp: str = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)
    project_adapter: str = "unknown"
    task_id: str = "unspecified"
    harness: str = "generic"
    source: str = "runtime"
    evidence_refs: list[str] = field(default_factory=list)
    status: str = "RECORDED"
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"unsupported runtime event schema version: {self.schema_version}")
        validate_id("event_id", self.event_id)
        validate_id("session_id", self.session_id)
        validate_id("project_namespace", self.project_namespace)
        if not isinstance(self.event_type, str) or not _EVENT_TYPE_RE.fullmatch(self.event_type):
            raise ValueError("event_type must be a lowercase dotted, dashed, or underscored identifier")
        validate_timestamp(self.timestamp)
        if not isinstance(self.payload, dict) or not isinstance(self.metadata, dict):
            raise ValueError("payload and metadata must be objects")
        for label, value in (("project_adapter", self.project_adapter), ("task_id", self.task_id), ("harness", self.harness), ("source", self.source), ("status", self.status)):
            validate_id(label, value)
        if not isinstance(self.evidence_refs, list) or not all(isinstance(item, str) and item for item in self.evidence_refs):
            raise ValueError("evidence_refs must be a string array")
        data = asdict(self)
        data["payload"] = sanitize_json(self.payload)
        data["metadata"] = sanitize_json(self.metadata)
        return _bounded(data)


@dataclass(frozen=True)
class Checkpoint:
    session_id: str
    project_namespace: str
    context: dict[str, Any]
    git: dict[str, Any]
    checkpoint_id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=utc_now)
    label: str = ""
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"unsupported checkpoint schema version: {self.schema_version}")
        validate_id("checkpoint_id", self.checkpoint_id)
        validate_id("session_id", self.session_id)
        validate_id("project_namespace", self.project_namespace)
        validate_timestamp(self.created_at)
        if len(self.label) > 256:
            raise ValueError("checkpoint label exceeds maximum length 256")
        if not isinstance(self.context, dict) or not isinstance(self.git, dict):
            raise ValueError("context and git must be objects")
        data = asdict(self)
        data["context"] = sanitize_json(self.context)
        data["git"] = sanitize_json(self.git)
        return _bounded(data)
