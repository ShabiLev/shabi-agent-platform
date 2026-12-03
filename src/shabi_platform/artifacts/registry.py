"""Renderer registry (config/artifacts.yaml ``renderers``): load, validate, select. Registries are the runtime (AGENTS.md rule 11)."""
from __future__ import annotations

import importlib
import re
from typing import Any, Callable

from .types import FORMATS, KIND_FORMATS, ArtifactError, lib_version

_ID = re.compile(r"^[a-z][a-z0-9_-]{0,40}$")
_FN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MOD = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
REQUIRED = ("id", "formats", "kinds", "module", "function", "enabled", "required_libs", "license")


def validate_registry(cfg: dict[str, Any]) -> list[str]:
    """Return a list of specific problems (empty = valid). Invalid configuration fails loudly, never silently."""
    problems: list[str] = []
    entries = cfg.get("renderers")
    prefixes = cfg.get("renderer_module_prefixes") or []
    if not isinstance(entries, list) or not entries:
        return ["renderers: must be a non-empty list"]
    if not isinstance(prefixes, list) or not all(isinstance(p, str) and p for p in prefixes):
        problems.append("renderer_module_prefixes: must be a list of non-empty strings")
        prefixes = []
    seen: set[str] = set()
    for i, e in enumerate(entries):
        where = f"renderers[{i}]"
        if not isinstance(e, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        rid = e.get("id")
        where = f"renderers[{rid if isinstance(rid, str) else i}]"
        for k in REQUIRED:
            if k not in e:
                problems.append(f"{where}: missing '{k}'")
        if isinstance(rid, str):
            if not _ID.match(rid):
                problems.append(f"{where}: invalid id")
            if rid in seen:
                problems.append(f"{where}: duplicate id")
            seen.add(rid)
        if not isinstance(e.get("enabled"), bool):
            problems.append(f"{where}: enabled must be true/false")
        for k, known in (("formats", FORMATS), ("kinds", KIND_FORMATS)):
            v = e.get(k)
            if not (isinstance(v, list) and v and all(isinstance(x, str) for x in v)):
                problems.append(f"{where}: {k} must be a non-empty list of strings")
            else:
                bad = [x for x in v if x not in known]
                if bad:
                    problems.append(f"{where}: unknown {k} {bad}")
        rl = e.get("required_libs")
        if not (isinstance(rl, list) and all(isinstance(x, str) for x in rl)):
            problems.append(f"{where}: required_libs must be a list of strings")
        if not (isinstance(e.get("license"), str) and e["license"].strip()):
            problems.append(f"{where}: license note is required")
        mod, fn = e.get("module"), e.get("function")
        if not (isinstance(mod, str) and _MOD.match(mod)) or not (isinstance(fn, str) and _FN.match(fn)):
            problems.append(f"{where}: module/function must be dotted/identifier names")
        elif not any(mod.startswith(p) for p in prefixes):
            problems.append(f"{where}: module {mod!r} is outside renderer_module_prefixes {prefixes}")
    return problems


def select_renderer(cfg: dict[str, Any], kind: str, fmt: str) -> dict[str, Any] | None:
    """First ENABLED entry matching kind+format, or None (caller reports NOT_AVAILABLE). Invalid registry raises."""
    problems = validate_registry(cfg)
    if problems:
        raise ArtifactError("invalid renderer registry in config/artifacts.yaml: " + "; ".join(problems))
    for e in cfg["renderers"]:
        if e["enabled"] and fmt in e["formats"] and kind in e["kinds"]:
            return e
    return None


def missing_required_libs(entry: dict[str, Any]) -> list[str]:
    return [m for m in entry["required_libs"] if lib_version(m) is None]


def load_renderer(entry: dict[str, Any]) -> Callable[..., Any]:
    mod = importlib.import_module(entry["module"])
    fn = getattr(mod, entry["function"], None)
    if not callable(fn):
        raise ArtifactError(f"renderer {entry['id']}: {entry['module']}:{entry['function']} is not callable")
    return fn


def render(entry: dict[str, Any], norm: dict, cfg: dict, created) -> tuple[bytes, dict[str, Any], list[tuple[str, bytes]]]:
    out = load_renderer(entry)(norm, cfg, created)
    info: dict[str, Any] = {}
    comp: list[tuple[str, bytes]] = []
    if isinstance(out, tuple):
        data = out[0]
        if len(out) > 1:
            info = out[1] or {}
        if len(out) > 2:
            comp = list(out[2] or [])
    else:
        data = out
    if not isinstance(data, (bytes, bytearray)):
        raise ArtifactError(f"renderer {entry['id']} did not return bytes")
    return bytes(data), info, comp
