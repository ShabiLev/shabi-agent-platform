"""Durable, project-isolated runtime state primitives.

The runtime package is deliberately independent from CLI and capability routing.  It
records bounded evidence and resumable context; it never executes restored content.
"""

from .models import Checkpoint, RuntimeEvent
from .service import (
    CheckpointNotFoundError,
    ResumeResult,
    RuntimeStateService,
    StaleCheckpointError,
    derive_project_namespace,
)
from .store import CorruptStateError, StateStore, StateStoreError

__all__ = [
    "Checkpoint",
    "CheckpointNotFoundError",
    "CorruptStateError",
    "ResumeResult",
    "RuntimeEvent",
    "RuntimeStateService",
    "StaleCheckpointError",
    "StateStore",
    "StateStoreError",
    "derive_project_namespace",
]
