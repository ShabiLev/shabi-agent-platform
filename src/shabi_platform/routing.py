"""Routing engine: turns a task + project adapter + registry bundle into an
execution plan, purely by applying conductor/routing-rules.yaml generically.

No agent id, skill id, tool id or workflow id is referenced by name in this
file. That is the property that makes the platform config-driven: registering
a new capability and adding a routing trigger is enough to change behavior.
"""
from __future__ import annotations
from .registry import RegistryBundle
from .classify import classify_task, classify_risk, enabled_map
from .governance import broker_select, governed_candidates
from .context_policy import plan_context_policy
from . import tool_runtime


DEFAULT_WORKFLOW = "feature"
DEFAULT_WORKFLOW_PRIORITY = 0


def build_plan(task: str, project_data: dict, bundle: RegistryBundle, *, validate: bool = True,
               index_claims: list | None = None, source_files: dict | None = None) -> dict:
    """Build the plan. The project manifest is schema-validated FIRST (fail closed,
    ``ManifestError``). ``validate=False`` exists ONLY for unit tests/benchmarks that
    feed minimal synthetic manifests (e.g. ``{}``); production callers must not use it."""
    if validate:
        from .core import ManifestError, manifest_schema_errors  # lazy: core imports this module
        errors = manifest_schema_errors(project_data)
        if errors:
            raise ManifestError("invalid project manifest: " + "; ".join(errors))
    task_tags = set(classify_task(task, project_data, bundle)["tags"])
    risk = classify_risk(task, task_tags, bundle)
    all_tags = task_tags | {f"risk:{risk['level']}"}

    defaults = bundle.routing_rules.get("defaults") or {}
    agents: set[str] = set(defaults.get("agents") or [])
    skills: set[str] = set(defaults.get("skills") or [])
    tools: set[str] = set()
    gates: set[str] = set(risk["gates"])
    # Unified classification: the execution profile (FAST..CRITICAL) comes from the same
    # classifier as `shabi profile`; its required gates are MERGED in (never replacing/weakening).
    from .profiles import classify_profile
    execution_profile = classify_profile(task, task_tags, project_data)
    gates |= set(execution_profile["required_gates"])

    enabled_tools = {k for k, v in (project_data.get("tools") or {}).items() if v is True}

    workflow = DEFAULT_WORKFLOW
    workflow_priority = DEFAULT_WORKFLOW_PRIORITY

    matched_rules: list[str] = []
    for rule in bundle.routing_rules.get("rules") or []:
        trigger_tags = set(rule.get("when_any") or [])
        if not (trigger_tags & task_tags):
            continue
        # Optional data-driven precondition: every listed tool must be enabled by
        # the project AND registered (replaces former vendor-specific Python branches).
        required = set(rule.get("requires_enabled_tools") or [])
        if required and not all(t in enabled_tools and bundle.tools.get(t) for t in required):
            continue
        if rule.get("report_as_matched", True):
            matched_rules.append(rule.get("id", "<unnamed>"))
        agents |= set(rule.get("add_agents") or [])
        skills |= set(rule.get("add_skills") or [])
        tools |= set(rule.get("add_tools") or [])
        tools |= enabled_tools & set(rule.get("add_tools_if_enabled") or [])
        gates |= set(rule.get("require_gates") or [])
        rule_workflow = rule.get("set_workflow")
        rule_priority = rule.get("workflow_priority", 0)
        if rule_workflow and rule_priority >= workflow_priority:
            workflow = rule_workflow
            workflow_priority = rule_priority

    gates |= set(enabled_map(project_data, "quality"))
    if "release" in task_tags:
        gates |= {f"release:{k}" for k in enabled_map(project_data, "release")}
        if (project_data.get("flowproof") or {}).get("enabled") is True:
            gates.add("flowproof:independent_release_gate")

    skills = {s for s in skills if s}
    tools = {t for t in tools if t}

    # Generic Tool Broker: candidates = rule-selected tools + governed tools
    # whose task_tags match. Denied tools are removed, extra providers deferred.
    broker_context = {"task_tags": task_tags, "write_required": False, "risk": risk["level"]}  # planning is read-only; writes need explicit later authorization
    candidates = tools | governed_candidates(bundle.tools, task_tags)
    rule_selected = sorted(tools)
    # Installed-version policy: the real version is read through tool_runtime's
    # gated runner (same execution gate as doctor/smoke), only for tools that
    # already passed static eligibility; undeterminable => DENY (fail closed).
    brokered = broker_select(bundle.tools, candidates, project_data, broker_context,
                             version_resolver=lambda t: tool_runtime.resolve_installed_version(t, enabled_tools))
    tools = set(brokered["selected"])
    by_tool = {d["tool"]: d for d in brokered["decisions"]}
    permissions = {}
    for tid in sorted(tools):
        d = by_tool[tid]
        permissions[tid] = {
            "decision": d["decision"],
            "mode": d.get("permission_mode", "read"),
            "exposed_capabilities": d.get("exposed_capabilities", []),
            "withheld_capabilities": d.get("withheld_capabilities", []),
        }
    read_only = sorted(t for t, v in permissions.items() if v["mode"] == "read_only")

    plan = {
        "task": task,
        "classification": sorted(task_tags),
        "risk": risk["level"],
        "execution_profile": execution_profile,
        # read-only investigation then edit, derived from the profile registry (see profiles.build_phases)
        "phases": execution_profile.get("phases", []),
        "matched_rules": sorted(matched_rules),
        "workflow": workflow,
        "agents": sorted(agents),
        "skills": sorted(skills),
        "tools": sorted(tools),
        "deferred_tools": brokered["deferred"],
        "denied_tools": brokered["denied"],
        "not_eligible_tools": brokered["not_eligible"],
        "tool_decisions": brokered["decisions"],
        # Planning is read-only: tools whose write powers were withheld are listed so
        # downstream consumers cannot assume write capability from presence in `tools`.
        "tools_read_only": read_only,
        "tool_permissions": permissions,
        "context_policy": plan_context_policy(task_tags, risk["level"], project_data, rule_selected, bundle,
                                            index_claims=index_claims, source_files=source_files),
        "gates": sorted(gates),
    }
    if plan["context_policy"]["source_verification"]["status"] == "BLOCKED":
        plan["gates"] = sorted(set(plan["gates"]) | {"source-verification:blocked"})
    # Deferred capability loading + plan-time budget check (estimates only; no runtime enforcement).
    from .observability.context_loading import build_context_loading
    plan["context_loading"] = build_context_loading(plan, bundle, project_data)
    if plan["context_loading"]["budget"]["status"] == "BLOCKED":
        plan["gates"] = sorted(set(plan["gates"]) | {"budget:blocked-needs-approval"})
    return plan
