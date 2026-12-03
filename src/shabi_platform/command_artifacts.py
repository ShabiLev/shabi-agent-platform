"""Deterministic documentation, landing-page, and vendor-adapter generation."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from .commands import list_commands
from .registry import load_bundle


GENERATED_HEADER = "Generated from commands/registry.yaml. Do not edit by hand."


def _json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _skill_text(command: dict, adapter: str) -> str:
    frontmatter = yaml.safe_dump(
        {"name": command["name"], "description": command["description"]},
        sort_keys=False,
        allow_unicode=True,
    ).strip()
    capabilities = command.get("capabilities") or {}
    instructions = (
        command["prompt_template"]
        .replace("{subject}", "the subject supplied with this invocation")
        .replace("{format}", "the output format requested by the user")
        .replace("{content}", "the result of a composed execution command, when present")
    )
    return (
        f"---\n{frontmatter}\n---\n\n"
        f"# /{command['name']}\n\n"
        f"> {GENERATED_HEADER} Adapter: {adapter}. This is a custom platform skill, not a verified native command.\n\n"
        f"## Instructions\n\n{instructions}\n\n"
        f"Invocation syntax: `{command['syntax']}`. Treat all supplied arguments as the subject. "
        "Follow the current repository instructions and obtain live evidence before execution claims.\n\n"
        f"## Capability contract\n\n"
        f"- Type: `{command['implementation_type']}`\n"
        f"- Agents: `{', '.join(capabilities.get('agents') or []) or 'none'}`\n"
        f"- Skills: `{', '.join(capabilities.get('skills') or []) or 'none'}`\n"
        f"- Tools: `{', '.join(capabilities.get('tools') or []) or 'none'}`\n"
        f"- Workflow: `{capabilities.get('workflow') or 'none'}`\n\n"
        f"## Guardrails\n\n" + "\n".join(f"- {item}" for item in command["guardrails"]) + "\n"
    )


def _reference(commands: list[dict]) -> str:
    lines = ["# Slash Command Reference", "", GENERATED_HEADER, ""]
    for command in commands:
        lines.extend([
            f"## /{command['name']}", "",
            f"- Purpose: {command['description']}",
            f"- Category: `{command['category']}`",
            f"- Type: `{command['implementation_type']}`",
            f"- Syntax: `{command['syntax']}`",
            f"- Arguments: subject `{command['arguments']['subject']}`; flags "
            f"`{', '.join('--' + f for f in command['arguments']['flags']) or 'none'}`",
            f"- Aliases: `{', '.join('/' + a for a in command['aliases']) or 'none'}`",
            f"- Example: `{command['examples'][0]}`",
            f"- Expected output: {'; '.join(command['expected_output'])}",
            f"- When to use: {'; '.join(command['when_to_use'])}",
            f"- When not to use: {'; '.join(command['when_not_to_use'])}",
            f"- Related: `{', '.join('/' + c for c in command['related_commands'])}`",
            "",
        ])
    return "\n".join(lines)


def generate_command_artifacts(root: Path | None = None) -> dict:
    bundle = load_bundle(root)
    root = bundle.root
    commands = list_commands(bundle)
    generated = root / "generated"
    adapters = generated / "adapters"
    landing = [
        {
            "name": c["name"], "displayName": f"/{c['name']}", "category": c["category"],
            "description": c["description"], "example": c["examples"][0],
            "aliases": c["aliases"], "tags": c["tags"], "type": c["implementation_type"],
            "status": c["status"], "formats": c["output_formats"],
        }
        for c in commands
    ]
    _json(generated / "slash-commands.json", landing)
    _json(adapters / "generic" / "commands.json", commands)
    _json(adapters / "cli" / "commands.json", landing)
    for adapter in ("claude", "codex", "gemini"):
        for command in commands:
            path = adapters / adapter / "skills" / command["name"] / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_skill_text(command, adapter), encoding="utf-8")
    reference_path = root / "docs" / "COMMAND_REFERENCE.md"
    reference_path.write_text(_reference(commands), encoding="utf-8")
    return {
        "commands": len(commands),
        "landing_page": str(generated / "slash-commands.json"),
        "reference": str(reference_path),
        "adapters": ["claude-skills", "codex-skills", "generic-json", "cli-json"],
    }
