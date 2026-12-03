---
name: commands
description: List all registered commands grouped by category and implementation type.
---

# /commands

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Use the canonical slash-command registry to answer: the subject supplied with this invocation. Return only verified command metadata in the output format requested by the user.

Invocation syntax: `/commandss [category]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `custom-prompt`
- Agents: `shabi-conductor`
- Skills: `task-decomposition`
- Tools: `none`
- Workflow: `none`

## Guardrails

- Never label a custom command as native or recommend an unregistered command.
