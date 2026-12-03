"""Read-only capability catalog for Mission Control (``GET /api/v1/catalog``).

Lists registered skills, agents, workflows and packs (canonical registries) plus skill-hub entries (names, versions,
status, license, quarantine/approval state). Strictly read-only: the hub state file is parsed directly (the hub store
is NOT instantiated because that creates directories), nothing is executed, imported or enabled, and no network is
used. All strings are length-capped; the UI renders them with ``textContent`` only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..registry import load_bundle, platform_root

MAX_ITEMS = 2000
_TEXT = 300


def _s(v: Any, limit: int = _TEXT) -> str | None:
    if v is None:
        return None
    return str(v)[:limit]


def _hub_state_path(hub_state_dir: str | os.PathLike | None) -> Path | None:
    if hub_state_dir is not None:
        return Path(hub_state_dir) / "state.json"
    try:
        from ..skillhub_store import default_hub_dir
        return default_hub_dir() / "state.json"
    except Exception:
        return None


def hub_entries(hub_state_dir: str | os.PathLike | None = None) -> dict[str, Any]:
    path = _hub_state_path(hub_state_dir)
    if path is None or not path.is_file() or path.is_symlink():
        return {"status": "EMPTY", "entries": [], "note": "no skill-hub state found (nothing imported yet)"}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        skills = state["skills"]
        if not isinstance(skills, dict):
            raise ValueError("skills must be a mapping")
    except (OSError, ValueError, KeyError):
        return {"status": "UNAVAILABLE", "entries": [], "note": "hub state is unreadable; nothing is shown rather than guessed"}
    out: list[dict[str, Any]] = []
    for sid, rec in sorted(skills.items()):
        versions = rec.get("versions") if isinstance(rec, dict) else None
        for ver, v in sorted((versions or {}).items()):
            if len(out) >= MAX_ITEMS or not isinstance(v, dict):
                break
            lic = v.get("license") if isinstance(v.get("license"), dict) else {}
            status = v.get("status")
            out.append({"kind": "hub-skill", "id": _s(sid, 128), "version": _s(ver, 64), "status": _s(status, 40),
                        "license": _s(lic.get("value")) or "unknown", "risk": _s(v.get("risk"), 40),
                        "current": rec.get("current") == ver, "quarantined": status == "QUARANTINED", "approved": status == "APPROVED",
                        "description": _s(v.get("description"))})
    return {"status": "OK", "entries": out}


def build_catalog(root: str | os.PathLike | None = None, hub_state_dir: str | os.PathLike | None = None, bundle: Any | None = None) -> dict[str, Any]:
    base = Path(root) if root else platform_root()
    b = bundle if bundle is not None else load_bundle(base)
    from ..skillhub import _skill_description
    skills = [{"kind": "skill", "id": _s(k, 128), "version": None, "status": "REGISTERED", "license": "platform repository license",
               "description": _s(_skill_description(getattr(r, "text", "") or ""))} for k, r in sorted(b.skills.items())][:MAX_ITEMS]
    agents = [{"kind": "agent", "id": _s(k, 128), "version": _s(a.data.get("version"), 40), "status": "REGISTERED",
               "license": "platform repository license", "description": _s(a.data.get("description"))}
              for k, a in sorted(b.agents.items())][:MAX_ITEMS]
    workflows = [{"kind": "workflow", "id": _s(k, 128), "version": _s(w.data.get("version"), 40), "status": "REGISTERED",
                  "license": "platform repository license", "description": _s(w.data.get("description"))}
                 for k, w in sorted(b.workflows.items())][:MAX_ITEMS]
    packs: list[dict[str, Any]] = []
    try:
        from ..packs import load_packs
        packs = [{"kind": "pack", "id": _s(k, 128), "version": _s(p.get("version"), 40), "status": _s(p.get("maturity") or "REGISTERED", 40),
                  "license": "platform repository license", "description": _s(p.get("summary"))}
                 for k, p in sorted(load_packs(base).items())][:MAX_ITEMS]
    except Exception:
        packs = []
    hub = hub_entries(hub_state_dir)
    return {"read_only": True, "executed": False, "networkAccessed": False,
            "counts": {"skills": len(skills), "agents": len(agents), "workflows": len(workflows), "packs": len(packs),
                       "hub": len(hub["entries"])},
            "skills": skills, "agents": agents, "workflows": workflows, "packs": packs,
            "hub": {"status": hub["status"], "entries": hub["entries"], "note": hub.get("note")},
            "note": "Registered capabilities are canonical. Hub entries are NOT active until approved and enabled per project; "
                    "quarantined or unapproved entries are shown for review only."}
