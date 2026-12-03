---
name: api-doc
description: Document an API contract, authentication, examples, errors, and compatibility
  guarantees.
---

# /api-doc

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Create the requested documentation for the subject supplied with this invocation. Inspect current sources and commands, distinguish current behavior from plans, include prerequisites, verification and troubleshooting where relevant, remove stale claims, and output the output format requested by the user.

Invocation syntax: `/api-doc <subject> [--format document]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `documentation-command`
- Agents: `technical-documentation, backend`
- Skills: `documentation-accuracy-review, contract-testing`
- Tools: `none`
- Workflow: `api-contract-change`

## Guardrails

- Do not invent architecture
- commands
- API behavior
- versions
- status
- or test evidence.
