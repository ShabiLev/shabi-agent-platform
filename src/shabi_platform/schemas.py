"""JSON schema loading and skill-markdown structural validation."""
from __future__ import annotations
from pathlib import Path
import json
from .registry import platform_root

REQUIRED_SKILL_SECTIONS = [
    "Purpose",
    "When to use",
    "When not to use",
    "Procedure",
    "Validation",
    "Evidence Requirements",
    "Outputs",
    "Anti-patterns",
]

MIN_SKILL_SECTION_CHARS = 40


def load_json_schema(name: str) -> dict:
    path = platform_root() / "schemas" / name
    if not path.exists():
        raise FileNotFoundError(f"Missing schema file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_agent_schema() -> dict:
    return load_json_schema("agent.schema.json")


def load_workflow_schema() -> dict:
    return load_json_schema("workflow.schema.json")


def load_project_schema() -> dict:
    return load_json_schema("project.schema.json")


def load_command_schema() -> dict:
    return load_json_schema("command.schema.json")


def load_command_project_schema() -> dict:
    return load_json_schema("command-project.schema.json")


def _split_sections(text: str) -> dict[str, str]:
    """Split a markdown document into {heading_text: body_text} by ## headings."""
    sections: dict[str, str] = {}
    current = None
    buffer: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current = line[3:].strip()
            buffer = []
        else:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections


def validate_skill_markdown(skill_id: str, text: str) -> list[str]:
    """Return explicit errors if a SKILL.md is missing required sections or is
    skeleton-like (present but empty/one-line placeholder sections)."""
    errors: list[str] = []
    if len(text.strip()) < 200:
        errors.append(f"skill '{skill_id}': SKILL.md is too short to be a real playbook ({len(text.strip())} chars)")
        return errors
    sections = _split_sections(text)
    for required in REQUIRED_SKILL_SECTIONS:
        matches = [body for heading, body in sections.items() if heading.lower() == required.lower()]
        if not matches:
            errors.append(f"skill '{skill_id}': missing required section '## {required}'")
            continue
        if len(matches[0]) < MIN_SKILL_SECTION_CHARS:
            errors.append(f"skill '{skill_id}': section '## {required}' is skeleton-like (too short to be actionable)")
    return errors


def validate_policy_markdown(policy_id: str, text: str) -> list[str]:
    errors: list[str] = []
    if len(text.strip()) < 80:
        errors.append(f"policy '{policy_id}': content is too short to be an actionable policy ({len(text.strip())} chars)")
    return errors
