"""Generic loading of platform registries and the resource files they reference.

Nothing in this module knows about any specific Agent, Skill, Tool or Workflow id.
It only knows the *shape* of a registry file and how to load whatever resources
that registry lists. Adding a new capability to the platform means editing YAML,
never this file.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import yaml


# Platform data directories/files that the runtime reads. In a source checkout they live at the
# repository root; in a built wheel ``setup.py`` copies exactly these into ``shabi_platform/_data``.
PLATFORM_DATA_DIRS = (
    "adapters", "agents", "benchmarks", "commands", "conductor", "config", "evals", "examples",
    "hooks", "integrations", "learning", "local-home-template", "packs", "policies", "runtime",
    "schemas", "scripts", "security", "skills", "templates", "tools", "verification", "workflows",
)
PLATFORM_DATA_FILES = ("VERSION",)


def _is_source_checkout(candidate: Path) -> bool:
    return (candidate / "pyproject.toml").is_file() and (candidate / "VERSION").is_file()         and (candidate / "config").is_dir() and (candidate / "src" / "shabi_platform").is_dir()


def platform_root_mode() -> str:
    """``source`` (editable install / checkout) or ``installed`` (data shipped inside the package)."""
    return "source" if _is_source_checkout(Path(__file__).resolve().parents[2]) else "installed"


def platform_root() -> Path:
    """Directory holding the platform registries/config/schemas.

    Source checkout: the repository root. Installed wheel: ``shabi_platform/_data`` (see ``setup.py``).
    Resolution never depends on the current directory or on user-controlled environment variables."""
    source = Path(__file__).resolve().parents[2]
    if _is_source_checkout(source):
        return source
    packaged = Path(__file__).resolve().parent / "_data"
    if (packaged / "VERSION").is_file():
        return packaged
    raise FileNotFoundError(
        "Shabi platform data not found: neither a source checkout nor packaged data "
        f"({packaged}) is available. Reinstall the package.")


def load_yaml(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Missing required registry/resource file: {path}")
    text = path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping at the top level")
    return data


@dataclass
class AgentResource:
    id: str
    dir: Path
    yaml_path: Path
    readme_path: Path
    data: dict
    readme_text: str


@dataclass
class SkillResource:
    id: str
    path: Path
    text: str


@dataclass
class WorkflowResource:
    id: str
    path: Path
    data: dict


@dataclass
class PolicyResource:
    id: str
    path: Path
    text: str


@dataclass
class CommandResource:
    id: str
    path: Path
    data: dict


@dataclass
class CommandProjectResource:
    id: str
    path: Path
    data: dict


@dataclass
class RegistryBundle:
    root: Path
    platform_config: dict
    agents: dict[str, AgentResource]
    skills: dict[str, SkillResource]
    tools: dict
    workflows: dict[str, WorkflowResource]
    policies: dict[str, PolicyResource]
    commands: dict[str, CommandResource]
    command_projects: dict[str, CommandProjectResource]
    routing_rules: dict
    task_taxonomy: dict
    risk_rules: dict
    runtime: dict = field(default_factory=dict)
    learning: dict = field(default_factory=dict)
    evals: dict = field(default_factory=dict)
    eval_baselines: dict = field(default_factory=dict)
    verification: dict = field(default_factory=dict)
    security_rules: dict = field(default_factory=dict)
    adapters: dict = field(default_factory=dict)
    lifecycle_hooks: dict = field(default_factory=dict)
    load_errors: list[str] = field(default_factory=list)


def _safe(errors: list[str], label: str, fn):
    try:
        return fn()
    except (FileNotFoundError, ValueError) as exc:
        errors.append(f"{label}: {exc}")
        return None


def load_agents(root: Path, errors: list[str]) -> dict[str, AgentResource]:
    registry_path = root / "agents" / "registry.yaml"
    registry = _safe(errors, "agents.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    ids = registry.get("agents") or []
    out: dict[str, AgentResource] = {}
    for agent_id in ids:
        agent_dir = root / "agents" / agent_id
        yaml_path = agent_dir / "agent.yaml"
        readme_path = agent_dir / "README.md"

        def _load(agent_id=agent_id, agent_dir=agent_dir, yaml_path=yaml_path, readme_path=readme_path):
            if not yaml_path.exists():
                raise FileNotFoundError(f"agent '{agent_id}' registered but {yaml_path} does not exist")
            data = load_yaml(yaml_path)
            readme_text = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""
            return AgentResource(agent_id, agent_dir, yaml_path, readme_path, data, readme_text)

        resource = _safe(errors, f"agents.{agent_id}", _load)
        if resource is not None:
            out[agent_id] = resource
    return out


def load_skills(root: Path, errors: list[str]) -> dict[str, SkillResource]:
    registry_path = root / "skills" / "registry.yaml"
    registry = _safe(errors, "skills.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    entries = registry.get("skills") or []
    out: dict[str, SkillResource] = {}
    for entry in entries:
        skill_id = entry.get("id") if isinstance(entry, dict) else None
        rel_path = entry.get("path") if isinstance(entry, dict) else None
        if not skill_id or not rel_path:
            errors.append(f"skills.registry: malformed entry {entry!r}")
            continue

        def _load(skill_id=skill_id, rel_path=rel_path):
            path = root / "skills" / rel_path
            if not path.exists():
                raise FileNotFoundError(f"skill '{skill_id}' registered but {path} does not exist")
            return SkillResource(skill_id, path, path.read_text(encoding="utf-8"))

        resource = _safe(errors, f"skills.{skill_id}", _load)
        if resource is not None:
            out[skill_id] = resource
    return out


def load_tools(root: Path, errors: list[str]) -> dict:
    registry_path = root / "tools" / "registry.yaml"
    registry = _safe(errors, "tools.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    ids = registry.get("tools") or []
    out: dict[str, dict] = {}
    for tool_id in ids:
        path = root / "tools" / f"{tool_id}.yaml"

        def _load(tool_id=tool_id, path=path):
            if not path.exists():
                raise FileNotFoundError(f"tool '{tool_id}' registered but {path} does not exist")
            return load_yaml(path)

        resource = _safe(errors, f"tools.{tool_id}", _load)
        if resource is not None:
            out[tool_id] = resource
    return out


def load_workflows(root: Path, errors: list[str]) -> dict[str, WorkflowResource]:
    registry_path = root / "workflows" / "registry.yaml"
    registry = _safe(errors, "workflows.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    ids = registry.get("workflows") or []
    out: dict[str, WorkflowResource] = {}
    for workflow_id in ids:
        path = root / "workflows" / f"{workflow_id}.yaml"

        def _load(workflow_id=workflow_id, path=path):
            if not path.exists():
                raise FileNotFoundError(f"workflow '{workflow_id}' registered but {path} does not exist")
            return WorkflowResource(workflow_id, path, load_yaml(path))

        resource = _safe(errors, f"workflows.{workflow_id}", _load)
        if resource is not None:
            out[workflow_id] = resource
    return out


def load_policies(root: Path, errors: list[str]) -> dict[str, PolicyResource]:
    registry_path = root / "policies" / "registry.yaml"
    registry = _safe(errors, "policies.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    entries = registry.get("policies") or []
    out: dict[str, PolicyResource] = {}
    for entry in entries:
        policy_id = entry.get("id") if isinstance(entry, dict) else None
        rel_path = entry.get("path") if isinstance(entry, dict) else None
        if not policy_id or not rel_path:
            errors.append(f"policies.registry: malformed entry {entry!r}")
            continue

        def _load(policy_id=policy_id, rel_path=rel_path):
            path = root / "policies" / rel_path
            if not path.exists():
                raise FileNotFoundError(f"policy '{policy_id}' registered but {path} does not exist")
            return PolicyResource(policy_id, path, path.read_text(encoding="utf-8"))

        resource = _safe(errors, f"policies.{policy_id}", _load)
        if resource is not None:
            out[policy_id] = resource
    return out


def load_commands(root: Path, errors: list[str]) -> dict[str, CommandResource]:
    """Load command category files from the canonical command registry.

    The registry is optional for synthetic/legacy fixture roots so the capability
    loader stays backward compatible. In the platform repository it is present and
    validated as part of the normal audit.
    """
    registry_path = root / "commands" / "registry.yaml"
    if not registry_path.exists():
        return {}
    registry = _safe(errors, "commands.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    out: dict[str, CommandResource] = {}
    aliases: dict[str, str] = {}
    for rel_path in registry.get("categories") or []:
        path = root / "commands" / rel_path
        category_data = _safe(errors, f"commands.{rel_path}", lambda path=path: load_yaml(path))
        if category_data is None:
            continue
        for data in category_data.get("commands") or []:
            command_id = data.get("name") if isinstance(data, dict) else None
            if not command_id:
                errors.append(f"commands.{rel_path}: malformed command entry {data!r}")
                continue
            if command_id in out:
                errors.append(f"commands.registry: duplicate command name '{command_id}'")
                continue
            if str(data.get("syntax", "")).startswith("/command"):
                data["syntax"] = data["syntax"].replace("/command", f"/{command_id}", 1)
            out[command_id] = CommandResource(command_id, path, data)
            for token in [command_id, *(data.get("aliases") or [])]:
                previous = aliases.get(token)
                if previous and previous != command_id:
                    errors.append(
                        f"commands.registry: token '{token}' is shared by commands "
                        f"'{previous}' and '{command_id}'"
                    )
                aliases[token] = command_id
    return out


def load_command_projects(root: Path, errors: list[str]) -> dict[str, CommandProjectResource]:
    registry_path = root / "commands" / "projects" / "registry.yaml"
    if not registry_path.exists():
        return {}
    registry = _safe(errors, "commands.projects.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    out: dict[str, CommandProjectResource] = {}
    aliases: dict[str, str] = {}
    for rel_path in registry.get("profiles") or []:
        path = registry_path.parent / rel_path
        data = _safe(errors, f"commands.projects.{rel_path}", lambda path=path: load_yaml(path))
        if data is None:
            continue
        profile_id = data.get("id")
        if not profile_id:
            errors.append(f"commands.projects.{rel_path}: profile is missing id")
            continue
        if profile_id in out:
            errors.append(f"commands.projects.registry: duplicate profile id '{profile_id}'")
            continue
        out[profile_id] = CommandProjectResource(profile_id, path, data)
        for token in [profile_id, *(data.get("aliases") or [])]:
            normalized = token.lower()
            previous = aliases.get(normalized)
            if previous and previous != profile_id:
                errors.append(
                    f"commands.projects.registry: alias '{token}' is shared by profiles "
                    f"'{previous}' and '{profile_id}'"
                )
            aliases[normalized] = profile_id
    return out


def load_lifecycle_hooks(root: Path, errors: list[str]) -> dict:
    """Load the Lifecycle Hooks Engine's rule set: a registry.yaml listing
    category files, each contributing rules, mirroring load_commands'
    category-file aggregation."""
    registry_path = root / "hooks" / "registry.yaml"
    if not registry_path.exists():
        return {}
    registry = _safe(errors, "hooks.registry", lambda: load_yaml(registry_path))
    if registry is None:
        return {}
    rules: list[dict] = []
    seen_ids: set[str] = set()
    for rel_path in registry.get("categories") or []:
        path = root / "hooks" / rel_path
        category_data = _safe(errors, f"hooks.{rel_path}", lambda path=path: load_yaml(path))
        if category_data is None:
            continue
        for rule in category_data.get("rules") or []:
            rule_id = rule.get("id") if isinstance(rule, dict) else None
            if not rule_id:
                errors.append(f"hooks.{rel_path}: malformed rule entry {rule!r}")
                continue
            if rule_id in seen_ids:
                errors.append(f"hooks.registry: duplicate rule id '{rule_id}'")
                continue
            seen_ids.add(rule_id)
            rules.append(rule)
    return {
        "events": registry.get("events") or [],
        "default_action": registry.get("default_action", "ALLOW"),
        "rules": rules,
    }


def load_bundle(root: Path | None = None) -> RegistryBundle:
    """Load every registry and the resources it references, from a given root.

    ``root`` defaults to the platform root but can point at any directory that
    mirrors the same layout (agents/, skills/, tools/, workflows/, policies/,
    conductor/, config/) -- this is what lets tests prove the runtime is
    genuinely config-driven, by pointing it at a synthetic fixture tree.
    """
    root = root or platform_root()
    errors: list[str] = []
    platform_config = _safe(errors, "config.platform", lambda: load_yaml(root / "config" / "platform.yaml")) or {}
    agents = load_agents(root, errors)
    skills = load_skills(root, errors)
    tools = load_tools(root, errors)
    workflows = load_workflows(root, errors)
    policies = load_policies(root, errors)
    commands = load_commands(root, errors)
    command_projects = load_command_projects(root, errors)
    routing_rules = _safe(errors, "conductor.routing-rules", lambda: load_yaml(root / "conductor" / "routing-rules.yaml")) or {}
    task_taxonomy = _safe(errors, "conductor.task-taxonomy", lambda: load_yaml(root / "conductor" / "task-taxonomy.yaml")) or {}
    risk_rules = _safe(errors, "conductor.risk-rules", lambda: load_yaml(root / "conductor" / "risk-rules.yaml")) or {}
    def optional(relative: str, label: str) -> dict:
        path = root / relative
        return (_safe(errors, label, lambda: load_yaml(path)) or {}) if path.exists() else {}

    runtime = optional("runtime/registry.yaml", "runtime.registry")
    learning = optional("learning/registry.yaml", "learning.registry")
    evals = optional("evals/registry.yaml", "evals.registry")
    eval_baselines = optional("evals/baselines/registry.yaml", "evals.baselines.registry")
    verification = optional("verification/registry.yaml", "verification.registry")
    security_rules = optional("security/registry.yaml", "security.registry")
    adapters = optional("adapters/registry.yaml", "adapters.registry")
    lifecycle_hooks = load_lifecycle_hooks(root, errors)
    return RegistryBundle(
        root=root,
        platform_config=platform_config,
        agents=agents,
        skills=skills,
        tools=tools,
        workflows=workflows,
        policies=policies,
        commands=commands,
        command_projects=command_projects,
        routing_rules=routing_rules,
        task_taxonomy=task_taxonomy,
        risk_rules=risk_rules,
        runtime=runtime,
        learning=learning,
        evals=evals,
        eval_baselines=eval_baselines,
        verification=verification,
        security_rules=security_rules,
        adapters=adapters,
        lifecycle_hooks=lifecycle_hooks,
        load_errors=errors,
    )
