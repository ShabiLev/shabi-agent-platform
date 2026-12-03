---
name: adr
description: Record an architecture decision with context, options, outcome, and consequences.
---

# /adr

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Create the requested documentation for the subject supplied with this invocation. Inspect current sources and commands, distinguish current behavior from plans, include prerequisites, verification and troubleshooting where relevant, remove stale claims, and output the output format requested by the user.

Invocation syntax: `/adr <subject> [--format document]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `documentation-command`
- Agents: `solution-architect, technical-documentation`
- Skills: `solution-architecture-design, documentation-accuracy-review`
- Tools: `none`
- Workflow: `documentation-kt`

## Guardrails

- Do not invent architecture
- commands
- API behavior
- versions
- status
- or test evidence.
