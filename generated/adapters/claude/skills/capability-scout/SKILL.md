---
name: capability-scout
description: Scout external capabilities for a need, as a read-only proposal that
  never installs or enables anything.
---

# /capability-scout

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as an AI/agent capability. Define objective, inputs, outputs, boundaries, invocation, capability composition, tools, permissions, evidence, evaluation, failure behavior, security, cost and maintainability. Reuse the central registries and output the output format requested by the user; do not hard-code routing or claim unsupported native behavior.

Invocation syntax: `/capability-scout <subject> [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `agent-command`
- Agents: `knowledge-architect, security`
- Skills: `security-review`
- Tools: `none`
- Workflow: `external-capability-scout`

## Guardrails

- Do not create parallel capability systems or grant hidden destructive authority.
