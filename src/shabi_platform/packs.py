"""Professional Domain Packs: registry-driven loading, validation, selection and dry-run.

Packs are composition manifests (``packs/<id>.yaml``) that reference existing agents,
skills, workflows and tools. Nothing here knows any specific pack id; adding a pack
means adding a YAML file. Dry-runs are plans only and never claim execution.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from .registry import platform_root


def _root(root: Path | None) -> Path:
    return Path(root) if root is not None else platform_root()


def _load_raw(root: Path) -> list[tuple[Path, Any]]:
    pack_dir = root / "packs"
    if not pack_dir.is_dir():
        return []
    out: list[tuple[Path, Any]] = []
    for path in sorted(pack_dir.glob("*.yaml")):
        try:
            out.append((path, yaml.safe_load(path.read_text(encoding="utf-8"))))
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
    return out


def load_packs(root: Path | None = None) -> dict[str, dict]:
    """Return {pack_id: manifest} for every packs/*.yaml (sorted, deterministic)."""
    packs: dict[str, dict] = {}
    for path, data in _load_raw(_root(root)):
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ValueError(f"{path}: pack manifest must be a mapping with a string 'id'")
        if data["id"] in packs:
            raise ValueError(f"duplicate pack id: {data['id']}")
        packs[data["id"]] = data
    return packs


def _registry_ids(root: Path) -> dict[str, set[str]]:
    def load(rel: str) -> dict:
        p = root / rel
        return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}

    agents = {a if isinstance(a, str) else a.get("id") for a in load("agents/registry.yaml").get("agents", [])}
    skills = {s if isinstance(s, str) else s.get("id") for s in load("skills/registry.yaml").get("skills", [])}
    workflows = {w if isinstance(w, str) else w.get("id") for w in load("workflows/registry.yaml").get("workflows", [])}
    tools = {t if isinstance(t, str) else t.get("id") for t in load("tools/registry.yaml").get("tools", [])}
    return {"agents": agents, "skills": skills, "workflows": workflows, "tools": tools}


def _find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for dep in sorted(graph.get(node, [])):
            if dep not in graph:
                continue
            if state.get(dep) == 1:
                return stack[stack.index(dep):] + [dep]
            if state.get(dep, 0) == 0:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for n in sorted(graph):
        if state.get(n, 0) == 0:
            found = visit(n)
            if found:
                return found
    return None


def validate_pack_set(packs: dict[str, dict], refs: dict[str, set[str]], schema: dict) -> list[str]:
    """Pure validation of an in-memory pack set against registry id sets. Returns error strings."""
    errors: list[str] = []
    validator = Draft202012Validator(schema)
    for pid in sorted(packs):
        m = packs[pid]
        for err in sorted(validator.iter_errors(m), key=lambda e: list(e.absolute_path)):
            loc = "/".join(str(p) for p in err.absolute_path) or "<root>"
            errors.append(f"pack {pid}: schema error at {loc}: {err.message}")
        if not isinstance(m, dict):
            continue
        for kind in ("agents", "skills", "workflows"):
            for ref in m.get(kind) or []:
                if ref not in refs[kind]:
                    errors.append(f"pack {pid}: unknown {kind[:-1]} reference '{ref}'")
        for tool in m.get("optional_tools") or []:
            if tool not in refs["tools"]:
                errors.append(f"pack {pid}: unknown tool reference '{tool}'")
        rep = m.get("representative_workflow")
        if isinstance(rep, dict) and "workflow" in rep and rep["workflow"] not in refs["workflows"]:
            errors.append(f"pack {pid}: representative_workflow '{rep['workflow']}' is not an existing workflow")
        if isinstance(rep, dict) and "workflow" in rep and rep["workflow"] not in (m.get("workflows") or []):
            errors.append(f"pack {pid}: representative_workflow '{rep['workflow']}' must be listed in workflows")
        src = m.get("source_evidence")
        if isinstance(src, dict) and src.get("verified") is False and src.get("license") != "unknown":
            errors.append(f"pack {pid}: unverified source must declare license 'unknown'")
        if m.get("maturity") == "TESTED" and not isinstance(m.get("representative_workflow"), dict):
            errors.append(f"pack {pid}: TESTED maturity requires a representative workflow")
        if m.get("maturity") == "TESTED":
            if m.get("gaps"):
                errors.append(f"pack {pid}: TESTED maturity requires empty gaps")
            ev = m.get("evidence")
            if not isinstance(ev, list) or not ev:
                errors.append(f"pack {pid}: TESTED maturity requires a recorded 'evidence' list of an independent review")
        for dep in m.get("dependencies") or []:
            if dep == pid:
                errors.append(f"pack {pid}: depends on itself")
            elif dep not in packs:
                errors.append(f"pack {pid}: unknown dependency '{dep}'")
    graph = {p: [d for d in (m.get("dependencies") or []) if isinstance(m, dict)] for p, m in packs.items() if isinstance(m, dict)}
    cycle = _find_cycle(graph)
    if cycle:
        errors.append("dependency cycle: " + " -> ".join(cycle))
    # Independence: removing any single pack must not leave another pack with a broken hard dependency.
    for removed in sorted(packs):
        for pid in sorted(packs):
            if pid != removed and removed in (packs[pid].get("dependencies") or []):
                errors.append(f"independence: removing pack '{removed}' breaks pack '{pid}' (hard dependency)")
    return errors


def validate_packs(root: Path | None = None) -> list[str]:
    """Validate all packs under ``root``. Returns a list of error strings (empty means valid)."""
    r = _root(root)
    schema = json.loads((r / "schemas" / "pack.schema.json").read_text(encoding="utf-8"))
    errors: list[str] = []
    packs: dict[str, dict] = {}
    for path, data in _load_raw(r):
        if not isinstance(data, dict):
            errors.append(f"{path.name}: manifest must be a mapping")
            continue
        pid = data.get("id")
        if pid != path.stem:
            errors.append(f"{path.name}: id '{pid}' does not match filename")
        if pid in packs:
            errors.append(f"duplicate pack id: {pid}")
            continue
        packs[str(pid)] = data
    errors.extend(validate_pack_set(packs, _registry_ids(r), schema))
    for kind, reg in (("skills", "skills"), ("agents", "agents"), ("workflows", "workflows")):  # one implementation per underlying id
        errors.extend(_duplicate_registry_ids(r, kind, reg))
    return errors


def _duplicate_registry_ids(root: Path, kind: str, key: str) -> list[str]:
    p = root / kind / "registry.yaml"
    if not p.exists():
        return []
    entries = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get(key, [])
    ids = [e if isinstance(e, str) else (e or {}).get("id") for e in entries]
    seen: set = set()
    return [f"{kind} registry: duplicate id '{i}' (a capability referenced by two packs must resolve to ONE registry entry)"
            for i in ids if i in seen or seen.add(i)]


def dependency_closure(pack_id: str, packs: dict[str, dict]) -> list[str]:
    """``pack_id`` plus ONLY its declared (transitive) dependencies, dependencies first. Nothing else is pulled in."""
    if pack_id not in packs:
        raise KeyError(f"unknown pack: {pack_id}")
    order: list[str] = []

    def visit(pid: str, trail: tuple[str, ...]) -> None:
        if pid in trail:
            raise ValueError("dependency cycle: " + " -> ".join(trail + (pid,)))
        if pid in order:
            return
        for dep in packs[pid].get("dependencies") or []:
            if dep not in packs:
                raise KeyError(f"pack {pid}: unknown dependency '{dep}'")
            visit(dep, trail + (pid,))
        order.append(pid)

    visit(pack_id, ())
    return order


def load_pack(pack_id: str, root: Path | None = None) -> dict[str, Any]:
    """Load one pack for use: its manifest plus the manifests of its declared dependencies only."""
    packs = load_packs(root)
    closure = dependency_closure(pack_id, packs)
    return {"pack": packs[pack_id], "loaded": closure, "dependencies": [packs[p] for p in closure if p != pack_id]}


def remove_pack(pack_id: str, packs: dict[str, dict], refs: dict[str, set[str]], schema: dict) -> dict[str, Any]:
    """Pure removal of one pack from an in-memory set. Reports whether every remaining pack is still valid (a pack that
    HARD-depends on the removed one is reported, never silently left broken). Nothing is written to disk."""
    if pack_id not in packs:
        raise KeyError(f"unknown pack: {pack_id}")
    remaining = {k: v for k, v in packs.items() if k != pack_id}
    errors = [e for e in validate_pack_set(remaining, refs, schema)]
    return {"removed": pack_id, "remaining": sorted(remaining), "valid": not errors, "errors": errors}


def select_packs(task_tags: list[str], root: Path | None = None) -> list[str]:
    """Return pack ids whose trigger tags intersect ``task_tags``, best match first, ties by id."""
    wanted = {t.strip().lower() for t in task_tags if isinstance(t, str)}
    scored = []
    for pid, m in load_packs(root).items():
        overlap = len(wanted & {t.lower() for t in m.get("triggers", {}).get("tags", [])})
        if overlap:
            scored.append((-overlap, pid))
    return [pid for _, pid in sorted(scored)]


def pack_dry_run(pack_id: str, root: Path | None = None) -> dict[str, Any]:
    """Deterministic plan for a pack. Never executes anything and says so explicitly."""
    r = _root(root)
    packs = load_packs(r)
    if pack_id not in packs:
        raise KeyError(f"unknown pack: {pack_id}")
    m = packs[pack_id]
    rep = m["representative_workflow"]
    if "workflow" in rep:
        wf_path = r / "workflows" / f"{rep['workflow']}.yaml"
        wf = yaml.safe_load(wf_path.read_text(encoding="utf-8")) or {}
        source = f"workflow:{rep['workflow']}"
        steps = [str(s) for s in wf.get("steps", [])]
    else:
        source = "pack-declared dry-run plan"
        steps = [str(s) for s in rep["plan"]]
    return {
        "pack_id": pack_id,
        "version": m["version"],
        "maturity": m["maturity"],
        "mode": "dry_run",
        "executed": False,
        "plan_source": source,
        "steps": steps,
        "agents": list(m["agents"]),
        "skills": list(m["skills"]),
        "workflows": list(m["workflows"]),
        "gaps": list(m["gaps"]),
        "permissions": dict(m["permissions"]),
        "statement": "This is a plan only. No agent, tool or workflow was executed and no result is claimed.",
    }
