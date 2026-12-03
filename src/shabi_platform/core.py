"""Backward-compatible facade over the registry-driven runtime.

Historically this module contained hard-coded routing logic. It now only
loads the project adapter and platform doctor checks directly, and delegates
capability loading / validation / classification / routing to the dedicated
modules (registry, schemas, validation, classify, routing, graph). No agent,
skill, tool or workflow id is referenced by name anywhere in this file.
"""
from __future__ import annotations
from pathlib import Path
import shutil

from jsonschema import validate as jsonschema_validate
from jsonschema import validators as jsonschema_validators
from jsonschema.exceptions import ValidationError

from .registry import platform_root, load_yaml, load_bundle, RegistryBundle
from .schemas import load_project_schema
from .validation import validate_bundle
from .classify import flatten_technology, enabled_map, classify_task
from .routing import build_plan as _route_build_plan
from .graph import build_capability_graph, CapabilityGraph
from .commands import resolve_command, find_commands, command_help, list_commands
from . import tool_runtime

__all__ = [
    "platform_root", "find_project_manifest", "load_yaml", "load_manifest",
    "load_schema", "validate_manifest", "command_exists", "doctor",
    "flatten_technology", "enabled_map", "classify_task", "build_plan",
    "load_bundle", "validate_bundle", "build_capability_graph", "audit",
    "RegistryBundle", "CapabilityGraph", "ManifestError", "manifest_schema_errors",
    "resolve_command", "find_commands", "command_help", "list_commands",
]


def find_project_manifest(start: Path | None = None) -> Path | None:
    cur = (start or Path.cwd()).resolve()
    for candidate in [cur, *cur.parents]:
        p = candidate / ".shabi" / "project.yaml"
        if p.exists():
            return p
    return None


def load_manifest(start: Path | None = None) -> tuple[Path, dict]:
    manifest = find_project_manifest(start)
    if not manifest:
        raise FileNotFoundError("No .shabi/project.yaml found in this directory or its parents.")
    return manifest, load_yaml(manifest)


def load_schema() -> dict:
    return load_project_schema()


def validate_manifest(data: dict) -> list[str]:
    errors: list[str] = []
    try:
        jsonschema_validate(instance=data, schema=load_project_schema())
    except ValidationError as exc:
        path = ".".join(str(x) for x in exc.absolute_path) or "<root>"
        errors.append(f"{path}: {exc.message}")
    pinned = (data.get("platform") or {}).get("version")
    local = (platform_root() / "VERSION").read_text(encoding="utf-8").strip()
    if pinned and pinned != local:
        errors.append(f"platform.version is pinned to {pinned}, but local platform is {local}")
    return errors


def command_exists(command: str) -> bool:
    return shutil.which(command) is not None


def doctor(bundle: RegistryBundle | None = None) -> list[dict]:
    """Registry-driven tool readiness overview: one row per registered tool,
    each independently inspected by the verified tool runtime. Adding a tool
    to ``tools/registry.yaml`` never requires touching this function."""
    bundle = bundle or load_bundle()
    project_data = None
    try:
        _, project_data = load_manifest()
    except FileNotFoundError:
        project_data = None

    enabled_tool_ids: set[str] = set()
    enabled_capability_tags: set[str] = set()
    if project_data is not None:
        enabled_tool_ids = set(enabled_map(project_data, "tools"))
        enabled_capability_tags = set(enabled_map(project_data, "capabilities"))

    rows = tool_runtime.status_report(bundle.tools, enabled_tool_ids, enabled_capability_tags)
    return [
        {
            "name": row["id"],
            "status": row["status"],
            "command": row["command"],
            "required": row["platform_required"],
        }
        for row in rows
    ]


class ManifestError(ValueError):
    """The project manifest failed schema validation; planning is refused."""


def manifest_schema_errors(data) -> list[str]:
    """Schema-only validation of a project manifest (v1/v2/v3 all pass through
    ``schemas/project.schema.json``). Unlike ``validate_manifest`` it does not
    compare ``platform.version`` pins, which are a release concern, not a safety one."""
    if not isinstance(data, dict):
        return ["<root>: manifest must be a mapping"]
    errors: list[str] = []
    validator_cls = jsonschema_validators.validator_for(load_project_schema())
    for exc in sorted(validator_cls(load_project_schema()).iter_errors(data), key=lambda e: list(map(str, e.absolute_path))):
        path = ".".join(str(x) for x in exc.absolute_path) or "<root>"
        errors.append(f"{path}: {exc.message}")
    return errors


def build_plan(task: str, project_data: dict, bundle: RegistryBundle | None = None) -> dict:
    """Plan entry point. The manifest is schema-validated BEFORE any routing or
    tool probing (inside ``routing.build_plan``); an invalid manifest raises
    ``ManifestError`` (fail closed)."""
    bundle = bundle or load_bundle()
    return _route_build_plan(task, project_data, bundle)


def audit(bundle: RegistryBundle | None = None) -> dict:
    bundle = bundle or load_bundle()
    errors = validate_bundle(bundle)
    from .packs import load_packs, validate_packs
    errors = errors + [f"pack: {e}" for e in validate_packs()]
    from .tokview_adapter import check as _tokview_check
    _tv = _tokview_check()  # isolated: an unreadable config is UNAVAILABLE and never breaks audit; a loosened one is refused
    if _tv["status"] == "REFUSED":
        errors = errors + [f"tokview: {e}" for e in _tv["problems"]]
    graph = build_capability_graph(bundle)
    return {
        "packs": len(load_packs()),
        "agents": len(bundle.agents),
        "skills": len(bundle.skills),
        "tools": len(bundle.tools),
        "workflows": len(bundle.workflows),
        "policies": len(bundle.policies),
        "commands": len(bundle.commands),
        "command_projects": len(bundle.command_projects),
        "routing_rules": len(bundle.routing_rules.get("rules") or []),
        "runtime_events": len(bundle.runtime.get("event_types") or []),
        "runtime_hooks": len(bundle.runtime.get("hooks") or {}),
        "evals": len(bundle.evals.get("definitions") or []),
        "verification_checks": len(bundle.verification.get("checks") or []),
        "security_rules": len(bundle.security_rules.get("rules") or []),
        "adapters": len(bundle.adapters.get("adapters") or {}),
        "lifecycle_hook_rules": len(bundle.lifecycle_hooks.get("rules") or []),
        "orphaned_skills": sorted(s for s in bundle.skills if not graph.agents_by_skill(s)),
        # Governed (non-CORE) tools are discovered through the Tool Broker, never
        # bound statically to agents (least capability), so only CORE tools can orphan.
        "orphaned_tools": sorted(
            t for t, d in bundle.tools.items()
            if not graph.agents_by_tool(t) and ((d.get("governance") or {}).get("trust_tier", "CORE") == "CORE")
        ),
        "errors": errors,
        "status": "PASS" if not errors else "FAIL",
    }
