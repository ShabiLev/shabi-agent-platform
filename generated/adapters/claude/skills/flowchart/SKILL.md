---
name: flowchart
description: Express decisions and ordered transitions as an unambiguous flowchart.
---

# /flowchart

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Present the following content as a flowchart with explicit start/end nodes, decisions, branches, evidence checkpoints, and failure paths. Content: the result of a composed execution command, when present. Subject: the subject supplied with this invocation. Output: the output format requested by the user.

Invocation syntax: `/flowchart <subject> [--format image|diagram|markdown]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `visual-prompt`
- Agents: `image-expert`
- Skills: `visual-quality-review`
- Tools: `none`
- Workflow: `none`

## Guardrails

- Do not invent technical internals or verified facts; label conceptual content as conceptual.
