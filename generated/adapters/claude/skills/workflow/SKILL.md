---
name: workflow
description: Design a gated multi-step workflow with failure handling and evidence
  contracts.
---

# /workflow

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as an AI/agent capability. Define objective, inputs, outputs, boundaries, invocation, capability composition, tools, permissions, evidence, evaluation, failure behavior, security, cost and maintainability. Reuse the central registries and output the output format requested by the user; do not hard-code routing or claim unsupported native behavior.

Invocation syntax: `/workflow <subject> [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `agent-command`
- Agents: `agent-system-architect, shabi-conductor, senior-qa`
- Skills: `agent-skill-authoring, task-decomposition, test-evidence-collection`
- Tools: `none`
- Workflow: `agent-system-change`

## Guardrails

- Do not create parallel capability systems or grant hidden destructive authority.
