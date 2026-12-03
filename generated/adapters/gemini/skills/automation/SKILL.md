---
name: automation
description: Design safe idempotent automation with retries, observability, and human
  gates.
---

# /automation

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as an AI/agent capability. Define objective, inputs, outputs, boundaries, invocation, capability composition, tools, permissions, evidence, evaluation, failure behavior, security, cost and maintainability. Reuse the central registries and output the output format requested by the user; do not hard-code routing or claim unsupported native behavior.

Invocation syntax: `/automation <subject> [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `agent-command`
- Agents: `agent-system-architect, devops`
- Skills: `task-decomposition, autonomous-execution-governance`
- Tools: `none`
- Workflow: `autonomous-project-execution`

## Guardrails

- Do not create parallel capability systems or grant hidden destructive authority.
