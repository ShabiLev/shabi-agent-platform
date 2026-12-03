---
name: xray
description: Reveal internal systems through a technically plausible X-ray-style view.
---

# /xray

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Create a detailed X-ray-style visualization of the subject supplied with this invocation. Make the enclosure semi-transparent, expose and label major internal subsystems, preserve plausible spatial relationships, and distinguish verified structure from conceptual inference. the result of a composed execution command, when present Output: the output format requested by the user.

Invocation syntax: `/xray <subject> [--format image|diagram]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `visual-prompt`
- Agents: `image-expert`
- Skills: `visual-quality-review`
- Tools: `none`
- Workflow: `none`

## Guardrails

- Do not invent technical internals or verified facts; label conceptual content as conceptual.
