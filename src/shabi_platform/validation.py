"""Schema validation and cross-reference validation over a loaded RegistryBundle.

This is the enforcement layer: invalid configuration must fail loudly and
specifically, never be silently ignored.
"""
from __future__ import annotations
import re
from jsonschema import validate as jsonschema_validate
from jsonschema.exceptions import ValidationError

from .registry import RegistryBundle
from .schemas import (
    load_agent_schema,
    load_workflow_schema,
    load_command_schema,
    load_command_project_schema,
    validate_skill_markdown,
    validate_policy_markdown,
    load_json_schema,
)

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?\Z")  # x.y.z, optionally with a PEP 440 pre-release suffix (0.4.0rc1 = tag v0.4.0-preview.1)


def _jsonschema_errors(label: str, instance: dict, schema: dict) -> list[str]:
    try:
        jsonschema_validate(instance=instance, schema=schema)
    except ValidationError as exc:
        path = ".".join(str(p) for p in exc.absolute_path) or "<root>"
        return [f"{label}: {path}: {exc.message}"]
    return []


def validate_bundle(bundle: RegistryBundle) -> list[str]:
    errors: list[str] = list(bundle.load_errors)

    agent_schema = load_agent_schema()
    workflow_schema = load_workflow_schema()
    command_schema = load_command_schema()
    command_project_schema = load_command_project_schema()
    tool_schema = load_json_schema("tool.schema.json")

    for tool_id, tool_def in bundle.tools.items():
        if tool_def.get("id") != tool_id:
            errors.append(f"tools.{tool_id}: tool yaml id '{tool_def.get('id')}' does not match registered id '{tool_id}'")
        errors += _jsonschema_errors(f"tools.{tool_id}", tool_def, tool_schema)
        gov = tool_def.get("governance")
        if not isinstance(gov, dict):
            errors.append(f"tools.{tool_id}: missing governance block (unclassified tools fail closed)")
        else:
            from .governance import tool_fingerprint, core_accepted_risk_errors
            errors += core_accepted_risk_errors(tool_id, gov)
            if gov.get("verification_status") == "VERIFIED":
                if not gov.get("fingerprint"):
                    errors.append(f"tools.{tool_id}: VERIFIED tool has no fingerprint")
                elif gov["fingerprint"] != tool_fingerprint(tool_def):
                    errors.append(f"tools.{tool_id}: fingerprint drift: definition changed after verification (re-verify)")
                if not gov.get("tested_version"):
                    errors.append(f"tools.{tool_id}: VERIFIED tool has no tested_version")
            if gov.get("trust_tier") in ("VERIFIED", "PILOT") and gov.get("verification_status") != "VERIFIED":
                errors.append(f"tools.{tool_id}: tier {gov.get('trust_tier')} requires verification_status VERIFIED")
            shadowed = sorted(set(gov.get("advertised_tools") or []) & (set(bundle.tools) - {tool_id}))
            if shadowed:
                errors.append(f"tools.{tool_id}: advertised tool names shadow registered tool ids {shadowed}")
            if (gov.get("license") or {}).get("restriction") == "noncommercial" and gov.get("trust_tier") != "BLOCKED":
                errors.append(f"tools.{tool_id}: noncommercial license requires trust_tier BLOCKED")

    if bundle.lifecycle_hooks:
        hook_schema = load_json_schema("hook-rule.schema.json")
        valid_events = set(bundle.lifecycle_hooks.get("events") or [])
        for rule in bundle.lifecycle_hooks.get("rules") or []:
            label = f"hooks.{rule.get('id', '<unnamed>')}"
            errors += _jsonschema_errors(label, rule, hook_schema)
            if rule.get("event") not in valid_events:
                errors.append(f"{label}: references unknown event '{rule.get('event')}'")

    if bundle.runtime:
        errors += _jsonschema_errors("runtime.registry", bundle.runtime, load_json_schema("runtime-definition.schema.json"))

    event_types = set(bundle.runtime.get("event_types") or [])
    handlers = set((bundle.runtime.get("handlers") or {}).keys())
    for hook_id, hook in (bundle.runtime.get("hooks") or {}).items():
        unknown_events = sorted(set(hook.get("event_types") or []) - event_types)
        if unknown_events:
            errors.append(f"runtime.hooks.{hook_id}: unknown event types {unknown_events}")
        if hook.get("handler") not in handlers:
            errors.append(f"runtime.hooks.{hook_id}: unknown handler '{hook.get('handler')}'")

    if bundle.learning:
        confidence = bundle.learning.get("confidence") or {}
        promotion = bundle.learning.get("promotion") or {}
        required_confidence = {
            "minimum_independent_sources", "evidence_count_weight", "source_diversity_weight",
            "trust_weight", "conflict_penalty", "maximum",
        }
        missing_confidence = sorted(required_confidence - set(confidence))
        if missing_confidence:
            errors.append(f"learning.registry: missing confidence fields {missing_confidence}")
        if not isinstance(confidence.get("minimum_independent_sources"), int) or confidence.get("minimum_independent_sources", 0) < 2:
            errors.append("learning.registry: minimum_independent_sources must be an integer >= 2")
        for field in required_confidence - {"minimum_independent_sources"}:
            value = confidence.get(field)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
                errors.append(f"learning.registry: {field} must be a number between 0 and 1")
        for field in ("required_reviews", "required_gates"):
            if not isinstance(promotion.get(field), list) or not promotion.get(field):
                errors.append(f"learning.registry: promotion.{field} must be a non-empty list")
        if promotion.get("automatic_activation") is not False:
            errors.append("learning.registry: automatic_activation must be false")
        if promotion.get("approval_authority") != "ed25519-enrolled-public-key":
            errors.append("learning.registry: unsupported approval_authority")
        if not isinstance(promotion.get("approval_public_key"), str) or not promotion.get("approval_public_key"):
            errors.append("learning.registry: approval_public_key must be enrolled")

    adapter_schema = load_json_schema("harness-adapter.schema.json")
    for adapter_id, adapter in (bundle.adapters.get("adapters") or {}).items():
        errors += _jsonschema_errors(f"adapters.{adapter_id}", adapter, adapter_schema)
        unknown_events = sorted(set((adapter.get("event_mappings") or {}).values()) - event_types)
        if unknown_events:
            errors.append(f"adapters.{adapter_id}: maps unknown runtime event types {unknown_events}")

    eval_schema = load_json_schema("eval-definition.schema.json")
    run_schema = load_json_schema("eval-run.schema.json")
    eval_ids: set[tuple[str, int]] = set()
    for definition in bundle.evals.get("definitions") or []:
        label = f"evals.{definition.get('id', '<unnamed>')}"
        errors += _jsonschema_errors(label, definition, eval_schema)
        raw_version = definition.get("version")
        key = (str(definition.get("id")), raw_version if isinstance(raw_version, int) else -1)
        if key in eval_ids:
            errors.append(f"{label}: duplicate id/version")
        eval_ids.add(key)
        target = definition.get("target") or {}
        target_kind, target_id = target.get("kind"), target.get("id")
        target_collections = {
            "agent": bundle.agents, "skill": bundle.skills,
            "workflow": bundle.workflows, "command": bundle.commands,
        }
        if target_kind in target_collections and target_id not in target_collections[target_kind]:
            errors.append(f"{label}: references unknown {target_kind} '{target_id}'")
    for baseline in bundle.eval_baselines.get("baselines") or []:
        errors += _jsonschema_errors(f"eval-baselines.{baseline.get('runId', '<unnamed>')}", baseline, run_schema)
        baseline_version = baseline.get("definitionVersion")
        if (str(baseline.get("definitionId")), baseline_version if isinstance(baseline_version, int) else -1) not in eval_ids:
            errors.append(f"eval-baselines.{baseline.get('runId')}: references unknown eval definition/version")

    check_ids: set[str] = set()
    for check in bundle.verification.get("checks") or []:
        check_id = check.get("id")
        if not check_id or check_id in check_ids:
            errors.append(f"verification.registry: missing or duplicate check id '{check_id}'")
        check_ids.add(check_id)
        variants = [check.get("argv"), *((check.get("argvByPlatform") or {}).values())]
        if not any(isinstance(argv, list) and argv for argv in variants):
            errors.append(f"verification.{check_id}: must define a non-empty argv")
        for argv in (value for value in variants if value is not None):
            if not isinstance(argv, list) or not argv or not all(isinstance(item, str) and item and "\x00" not in item for item in argv):
                errors.append(f"verification.{check_id}: argv must be a non-empty string array")
        if check.get("pathExists") is not None and not isinstance(check.get("pathExists"), str):
            errors.append(f"verification.{check_id}: pathExists must be a string")

    rule_ids: set[str] = set()
    for rule in bundle.security_rules.get("rules") or []:
        rule_id = rule.get("id")
        if not rule_id or rule_id in rule_ids:
            errors.append(f"security.registry: missing or duplicate rule id '{rule_id}'")
        rule_ids.add(rule_id)
        required = {"severity", "category", "pattern", "message", "remediation"}
        missing = sorted(required - set(rule))
        if missing:
            errors.append(f"security.{rule_id}: missing required fields {missing}")
        if rule.get("severity") not in {"critical", "high", "medium", "low"}:
            errors.append(f"security.{rule_id}: invalid severity")
        if "extensions" in rule and (not isinstance(rule.get("extensions"), list) or not all(isinstance(item, str) for item in rule.get("extensions", []))):
            errors.append(f"security.{rule_id}: extensions must be a string array")
        try:
            re.compile(str(rule.get("pattern", "")))
        except re.error as exc:
            errors.append(f"security.{rule_id}: invalid regex: {exc}")

    seen_agent_versions: dict[str, int] = {}
    for agent_id, resource in bundle.agents.items():
        if resource.data.get("id") != agent_id:
            errors.append(f"agents.{agent_id}: agent.yaml id '{resource.data.get('id')}' does not match registered id '{agent_id}'")
        errors += _jsonschema_errors(f"agents.{agent_id}", resource.data, agent_schema)
        if not resource.readme_text.strip() or len(resource.readme_text.strip()) < 200:
            errors.append(f"agents.{agent_id}: README.md is missing or skeleton-like (must document mission, when selected/not selected, expertise, collaboration)")
        seen_agent_versions[agent_id] = resource.data.get("version")

        for skill_id in resource.data.get("skills") or []:
            if skill_id not in bundle.skills:
                errors.append(f"agents.{agent_id}: references unknown skill '{skill_id}'")
        tools_block = resource.data.get("tools") or {}
        for tool_id in (tools_block.get("required") or []) + (tools_block.get("optional") or []):
            if tool_id not in bundle.tools:
                errors.append(f"agents.{agent_id}: references unknown tool '{tool_id}'")
        for policy_id in resource.data.get("policies") or []:
            if policy_id not in bundle.policies:
                errors.append(f"agents.{agent_id}: references unknown policy '{policy_id}'")

    for skill_id, resource in bundle.skills.items():
        errors += validate_skill_markdown(skill_id, resource.text)

    for policy_id, resource in bundle.policies.items():
        errors += validate_policy_markdown(policy_id, resource.text)

    for workflow_id, resource in bundle.workflows.items():
        if resource.data.get("id") != workflow_id:
            errors.append(f"workflows.{workflow_id}: workflow yaml id '{resource.data.get('id')}' does not match registered id '{workflow_id}'")
        errors += _jsonschema_errors(f"workflows.{workflow_id}", resource.data, workflow_schema)
        for agent_id in resource.data.get("agents") or []:
            if agent_id not in bundle.agents:
                errors.append(f"workflows.{workflow_id}: references unknown agent '{agent_id}'")
        for skill_id in resource.data.get("skills") or []:
            if skill_id not in bundle.skills:
                errors.append(f"workflows.{workflow_id}: references unknown skill '{skill_id}'")
        for tool_id in resource.data.get("tools") or []:
            if tool_id not in bundle.tools:
                errors.append(f"workflows.{workflow_id}: references unknown tool '{tool_id}'")

    for command_id, resource in bundle.commands.items():
        errors += _jsonschema_errors(f"commands.{command_id}", resource.data, command_schema)
        refs = resource.data.get("capabilities") or {}
        for agent_id in refs.get("agents") or []:
            if agent_id not in bundle.agents:
                errors.append(f"commands.{command_id}: references unknown agent '{agent_id}'")
        for skill_id in refs.get("skills") or []:
            if skill_id not in bundle.skills:
                errors.append(f"commands.{command_id}: references unknown skill '{skill_id}'")
        for tool_id in refs.get("tools") or []:
            if tool_id not in bundle.tools:
                errors.append(f"commands.{command_id}: references unknown tool '{tool_id}'")
        workflow_id = refs.get("workflow")
        if workflow_id and workflow_id not in bundle.workflows:
            errors.append(f"commands.{command_id}: references unknown workflow '{workflow_id}'")
        for related_id in resource.data.get("related_commands") or []:
            if related_id not in bundle.commands:
                errors.append(f"commands.{command_id}: references unknown related command '{related_id}'")

    for profile_id, resource in bundle.command_projects.items():
        if resource.data.get("id") != profile_id:
            errors.append(
                f"commands.projects.{profile_id}: id '{resource.data.get('id')}' "
                f"does not match registered id '{profile_id}'"
            )
        errors += _jsonschema_errors(
            f"commands.projects.{profile_id}", resource.data, command_project_schema
        )

    rules = bundle.routing_rules.get("rules") or []
    defaults = bundle.routing_rules.get("defaults") or {}
    for agent_id in defaults.get("agents") or []:
        if agent_id not in bundle.agents:
            errors.append(f"routing-rules.defaults: references unknown agent '{agent_id}'")
    for skill_id in defaults.get("skills") or []:
        if skill_id not in bundle.skills:
            errors.append(f"routing-rules.defaults: references unknown skill '{skill_id}'")

    seen_rule_ids: set[str] = set()
    for rule in rules:
        rule_id = rule.get("id", "<unnamed>")
        if rule_id in seen_rule_ids:
            errors.append(f"routing-rules: duplicate rule id '{rule_id}'")
        seen_rule_ids.add(rule_id)
        for agent_id in rule.get("add_agents") or []:
            if agent_id not in bundle.agents:
                errors.append(f"routing-rules.{rule_id}: references unknown agent '{agent_id}'")
        for skill_id in rule.get("add_skills") or []:
            if skill_id not in bundle.skills:
                errors.append(f"routing-rules.{rule_id}: references unknown skill '{skill_id}'")
        for tool_id in (rule.get("add_tools") or []) + (rule.get("add_tools_if_enabled") or []):
            if tool_id not in bundle.tools:
                errors.append(f"routing-rules.{rule_id}: references unknown tool '{tool_id}'")
        required_tools = rule.get("requires_enabled_tools") or []
        if not isinstance(required_tools, list) or not all(isinstance(t, str) for t in required_tools):
            errors.append(f"routing-rules.{rule_id}: requires_enabled_tools must be a list of tool ids")
        else:
            for tool_id in required_tools:
                if tool_id not in bundle.tools:
                    errors.append(f"routing-rules.{rule_id}: requires_enabled_tools references unknown tool '{tool_id}'")
        if "report_as_matched" in rule and not isinstance(rule["report_as_matched"], bool):
            errors.append(f"routing-rules.{rule_id}: report_as_matched must be a boolean")
        workflow_id = rule.get("set_workflow")
        if workflow_id and workflow_id not in bundle.workflows:
            errors.append(f"routing-rules.{rule_id}: references unknown workflow '{workflow_id}'")

    for label, ids in [("agents", bundle.agents), ("skills", bundle.skills), ("workflows", bundle.workflows), ("policies", bundle.policies), ("commands", bundle.commands)]:
        for item_id, resource in ids.items():
            version = getattr(resource, "data", None)
            if isinstance(version, dict):
                v = version.get("version")
                if v is not None and not isinstance(v, int):
                    errors.append(f"{label}.{item_id}: version must be an integer, got {v!r}")

    platform_version = (bundle.platform_config or {}).get("version")
    if platform_version and not SEMVER_RE.match(str(platform_version)):
        errors.append(f"config.platform: version '{platform_version}' is not a valid semantic version")

    return errors
