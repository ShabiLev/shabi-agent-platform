---
name: codebase-benchmark
description: Plan the offline codebase-intelligence benchmark (`shabi benchmark`);
  live certification is never claimed.
---

# /codebase-benchmark

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as an AI/agent capability. Define objective, inputs, outputs, boundaries, invocation, capability composition, tools, permissions, evidence, evaluation, failure behavior, security, cost and maintainability. Reuse the central registries and output the output format requested by the user; do not hard-code routing or claim unsupported native behavior.

Invocation syntax: `/codebase-benchmark <subject> [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `agent-command`
- Agents: `performance-observability, senior-qa`
- Skills: `observability-engineering`
- Tools: `none`
- Workflow: `performance-investigation`

## Guardrails

- Do not create parallel capability systems or grant hidden destructive authority.
