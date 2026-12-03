"""Registry-addressable runtime event handler."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .models import RuntimeEvent
from .service import RuntimeStateService
from ..registry import load_bundle


def record_event(
    event: RuntimeEvent | Mapping[str, Any],
    *,
    state_root: Path | str,
    repo_path: Path | str,
    namespace: str | None = None,
) -> dict[str, Any]:
    """Persist one event for the registry handler without executing its payload.

    Storage and repository roots stay explicit so capability configuration cannot
    silently write to a process-dependent home or current working directory.
    """
    if isinstance(event, RuntimeEvent):
        runtime_event = event
    elif isinstance(event, Mapping):
        permitted = {
            "schema_version",
            "event_id",
            "event_type",
            "session_id",
            "project_namespace",
            "timestamp",
            "payload",
            "metadata",
            "project_adapter", "task_id", "harness", "source", "evidence_refs", "status",
        }
        unknown = set(event) - permitted
        if unknown:
            raise ValueError(f"unknown runtime event fields: {', '.join(sorted(unknown))}")
        runtime_event = RuntimeEvent(**dict(event))
    else:
        raise TypeError("event must be a RuntimeEvent or mapping")
    allowed = set(load_bundle().runtime.get("event_types") or [])
    if runtime_event.event_type not in allowed:
        raise ValueError(f"unregistered runtime event type: {runtime_event.event_type}")
    service = RuntimeStateService(state_root, repo_path, namespace=namespace)
    document, duplicate = service.ingest_event(runtime_event)
    return {"event": document, "duplicate": duplicate}
