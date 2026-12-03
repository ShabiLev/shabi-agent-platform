"""Harness-native worktree adapter seam (spec D4: "do not duplicate a harness's native worktree mechanism when a safe
adapter suffices").

Per-adapter capability is DATA: ``adapters/registry.yaml`` -> ``<adapter>.native_worktree`` = {status, evidence, note}.
No harness name appears in this module. Selection rule:

* ``VERIFIED`` status AND a non-empty ``evidence`` reference  -> strategy ``native`` (the harness creates/owns the
  worktree; Shabi only records ownership and still enforces its own conflict/ownership policy),
* anything else (``NOT_VERIFIED``, ``UNSUPPORTED``, missing/malformed declaration, unknown adapter) -> strategy
  ``shabi`` (``worktrees.WorktreeManager``). A claim without evidence is never trusted.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..registry import platform_root
from .hook_dispatcher import load_adapters

NATIVE = "native"
SHABI = "shabi"
STATUSES = ("VERIFIED", "NOT_VERIFIED", "UNSUPPORTED")
MANAGER = "shabi_platform.engineering.worktrees.WorktreeManager"


def native_capability(adapter: str, root: Path | str | None = None) -> dict[str, Any]:
    """Declared native-worktree capability of one adapter (``NOT_DECLARED`` when the registry says nothing)."""
    try:
        spec = load_adapters(root).get(adapter)
    except Exception as exc:  # unreadable registry must not silently enable native mode
        return {"adapter": adapter, "status": "NOT_DECLARED", "evidence": None, "note": f"adapter registry unavailable: {type(exc).__name__}"}
    decl = (spec or {}).get("native_worktree") if isinstance(spec, dict) else None
    if not isinstance(decl, dict) or decl.get("status") not in STATUSES:
        return {"adapter": adapter, "status": "NOT_DECLARED", "evidence": None,
                "note": "adapter declares no (valid) native_worktree capability" if spec is not None else "unknown adapter"}
    return {"adapter": adapter, "status": decl["status"], "evidence": decl.get("evidence") or None, "note": decl.get("note", "")}


def select_strategy(adapter: str, root: Path | str | None = None) -> dict[str, Any]:
    cap = native_capability(adapter, root)
    if cap["status"] == "VERIFIED" and isinstance(cap["evidence"], str) and cap["evidence"].strip():
        return {"strategy": NATIVE, "adapter": adapter, "capability": cap,
                "reason": "adapter reports VERIFIED native worktree support with evidence",
                "manager": None, "shabi_still_enforces": ["ownership recording", "conflict serialization", "no recursive deletion"]}
    why = ("VERIFIED status without an evidence reference is not trusted" if cap["status"] == "VERIFIED"
           else f"native worktree support is {cap['status']}")
    return {"strategy": SHABI, "adapter": adapter, "capability": cap, "reason": why + "; using the Shabi worktree manager",
            "manager": MANAGER}
