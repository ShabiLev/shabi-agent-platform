"""Vendor-neutral slash-command parsing, discovery, composition, and resolution."""
from __future__ import annotations

from dataclasses import dataclass
import re
import shlex

from .registry import RegistryBundle, load_bundle


COMMAND_TOKEN = re.compile(r"^/[a-z0-9]+(?:-[a-z0-9]+)*\Z")
WORD_TOKEN = re.compile(r"[a-z0-9][a-z0-9-]+")
PRESENTATION_TYPES = {"visual-prompt", "custom-prompt"}


@dataclass(frozen=True)
class ParsedInvocation:
    command_names: tuple[str, ...]
    subject: str
    options: dict[str, str]


def _command_index(bundle: RegistryBundle) -> dict[str, str]:
    index: dict[str, str] = {}
    for command_id, resource in bundle.commands.items():
        index[command_id] = command_id
        for alias in resource.data.get("aliases") or []:
            index[alias] = command_id
    return index


def _parse_tokens(tokens: list[str]) -> ParsedInvocation:
    if not tokens or not COMMAND_TOKEN.fullmatch(tokens[0]):
        raise ValueError("Invocation must start with a lowercase slash command, for example /rootcause")

    commands: list[str] = []
    subject: list[str] = []
    options: dict[str, str] = {}
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.startswith("/"):
            if subject or options:
                raise ValueError("Composed commands must be adjacent and appear before the subject")
            if not COMMAND_TOKEN.fullmatch(token):
                raise ValueError(f"Invalid command token '{token}'")
            commands.append(token[1:])
            if len(commands) > 2:
                raise ValueError("At most two commands may be composed")
        elif token.startswith("--"):
            key = token[2:]
            if not key or "=" in key:
                raise ValueError("Use flags as --name value")
            if key in options:
                raise ValueError(f"Flag '--{key}' was provided more than once")
            index += 1
            if index >= len(tokens) or tokens[index].startswith("--") or tokens[index].startswith("/"):
                raise ValueError(f"Flag '--{key}' requires a value")
            options[key] = tokens[index]
        else:
            subject.append(token)
        index += 1
    return ParsedInvocation(tuple(commands), " ".join(subject).strip(), options)


def parse_invocation(text: str) -> ParsedInvocation:
    try:
        lexer = shlex.shlex(text, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        lexer.escape = ""
        tokens = list(lexer)
    except ValueError as exc:
        raise ValueError(f"Invalid command quoting: {exc}") from exc
    return _parse_tokens(tokens)


def _load_project_profiles(bundle: RegistryBundle) -> dict[str, dict]:
    profiles: dict[str, dict] = {}
    for resource in bundle.command_projects.values():
        data = resource.data
        profiles[data["id"].lower()] = data
        for alias in data.get("aliases") or []:
            profiles[alias.lower()] = data
    return profiles


def list_commands(bundle: RegistryBundle | None = None, category: str | None = None) -> list[dict]:
    bundle = bundle or load_bundle()
    rows = [resource.data for resource in bundle.commands.values()]
    if category:
        rows = [row for row in rows if row["category"].lower() == category.lower()]
    return sorted(rows, key=lambda row: (row["category"], row["name"]))


def command_help(name: str, bundle: RegistryBundle | None = None) -> dict:
    bundle = bundle or load_bundle()
    key = name.removeprefix("/").lower()
    command_id = _command_index(bundle).get(key)
    if command_id is None:
        raise ValueError(f"Unknown command '/{key}'. Run 'shabi commands' to list available commands.")
    data = bundle.commands[command_id].data
    return {
        "command": f"/{data['name']}",
        "purpose": data["description"],
        "category": data["category"],
        "type": data["implementation_type"],
        "syntax": data["syntax"],
        "arguments": data["arguments"],
        "aliases": [f"/{alias}" for alias in data.get("aliases") or []],
        "examples": data["examples"],
        "expected_output": data["expected_output"],
        "when_to_use": data["when_to_use"],
        "when_not_to_use": data["when_not_to_use"],
        "related_commands": [f"/{item}" for item in data["related_commands"]],
    }


def find_commands(query: str, bundle: RegistryBundle | None = None, limit: int = 5) -> list[dict]:
    bundle = bundle or load_bundle()
    terms = set(WORD_TOKEN.findall(query.lower()))
    scored: list[tuple[int, str, dict]] = []
    for command_id, resource in bundle.commands.items():
        data = resource.data
        searchable = " ".join([
            command_id,
            data["category"],
            data["description"],
            *(data.get("aliases") or []),
            *(data.get("tags") or []),
            *(data.get("when_to_use") or []),
        ]).lower()
        score = sum(3 if term in command_id else 1 for term in terms if term in searchable)
        if score:
            scored.append((score, command_id, data))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        {"command": f"/{data['name']}", "description": data["description"], "category": data["category"]}
        for _, _, data in scored[:limit]
    ]


def _render(template: str, *, subject: str, content: str, output_format: str) -> str:
    return template.replace("{subject}", subject).replace("{content}", content).replace("{format}", output_format)


def resolve_command(
    invocation: str | list[str],
    project_data: dict | None = None,
    bundle: RegistryBundle | None = None,
) -> dict:
    bundle = bundle or load_bundle()
    parsed = _parse_tokens(list(invocation)) if isinstance(invocation, list) else parse_invocation(invocation)
    index = _command_index(bundle)
    try:
        ids = [index[name] for name in parsed.command_names]
    except KeyError as exc:
        raise ValueError(f"Unknown command '/{exc.args[0]}'. Run 'shabi commands' to list available commands.") from exc
    commands = [bundle.commands[command_id].data for command_id in ids]

    presentation = None
    execution = commands[0]
    if len(commands) == 2:
        if commands[0]["implementation_type"] not in PRESENTATION_TYPES:
            raise ValueError("Composition requires a visual/custom presentation command first")
        if commands[1]["implementation_type"] in PRESENTATION_TYPES:
            raise ValueError("The second command in a composition must perform analysis or execution")
        presentation, execution = commands

    arguments = execution["arguments"]
    subject_rule = arguments.get("subject", "required")
    if subject_rule == "required" and not parsed.subject:
        raise ValueError(f"/{execution['name']} requires a subject. Syntax: {execution['syntax']}")
    allowed_flags = set(arguments.get("flags") or [])
    unknown_flags = sorted(set(parsed.options) - allowed_flags)
    if unknown_flags:
        formatted = ", ".join(f"--{flag}" for flag in unknown_flags)
        raise ValueError(f"Unsupported flag(s) for /{execution['name']}: {formatted}")

    compatible_formats = list(execution["output_formats"])
    if presentation:
        compatible_formats = [item for item in compatible_formats if item in presentation["output_formats"]]
        if not compatible_formats:
            raise ValueError(
                f"/{presentation['name']} and /{execution['name']} have no compatible output format"
            )
    output_format = parsed.options.get("format", compatible_formats[0])
    if output_format not in compatible_formats:
        raise ValueError(
            f"Unsupported format '{output_format}' for this invocation; "
            f"choose one of: {', '.join(compatible_formats)}"
        )
    prompt = _render(
        execution["prompt_template"], subject=parsed.subject, content="", output_format=output_format
    ).strip()
    if presentation:
        prompt = _render(
            presentation["prompt_template"],
            subject=parsed.subject,
            content=prompt,
            output_format=output_format,
        ).strip()

    profile = None
    project_name = parsed.options.get("project")
    if not project_name and project_data:
        project_name = ((project_data.get("project") or {}).get("name") or "").lower()
    if project_name:
        profiles = _load_project_profiles(bundle)
        profile = profiles.get(project_name.lower())
        if profile:
            prompt += "\n\nProject profile requirements:\n- " + "\n- ".join(profile["rules"])

    refs = execution.get("capabilities") or {}
    presentation_refs = (presentation or {}).get("capabilities") or {}
    return {
        "invocation": " ".join(invocation) if isinstance(invocation, list) else invocation,
        "command": execution["name"],
        "presentation_command": presentation["name"] if presentation else None,
        "implementation_type": execution["implementation_type"],
        "subject": parsed.subject,
        "options": parsed.options,
        "output_format": output_format,
        "prompt": prompt,
        "capabilities": {
            "agents": sorted(set(refs.get("agents") or []) | set(presentation_refs.get("agents") or [])),
            "skills": sorted(set(refs.get("skills") or []) | set(presentation_refs.get("skills") or [])),
            "tools": sorted(set(refs.get("tools") or []) | set(presentation_refs.get("tools") or [])),
            "workflow": refs.get("workflow"),
        },
        "project_profile": profile["id"] if profile else None,
        "guardrails": execution["guardrails"],
        "expected_output": execution["expected_output"],
    }
