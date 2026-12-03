---
name: cross-section
description: Slice through a subject at a defined plane to explain layered structure.
---

# /cross-section

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Transform the subject supplied with this invocation into the requested visual style. Preserve factual relationships, label important elements, state uncertainty, and produce the output format requested by the user. If composed, present this content: the result of a composed execution command, when present

Invocation syntax: `/cross-section <subject> [--format image|diagram|markdown]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `visual-prompt`
- Agents: `image-expert`
- Skills: `visual-quality-review`
- Tools: `none`
- Workflow: `none`

## Guardrails

- Do not invent technical internals or verified facts; label conceptual content as conceptual.
