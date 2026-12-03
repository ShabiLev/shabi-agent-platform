---
name: api-load
description: Design controlled API load scenarios with thresholds and observability
  evidence.
---

# /api-load

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as an API task. Trace request and response, authentication and authorization, required and optional fields, status and error contracts, malformed and partial inputs, idempotency, retry and timeout behavior, rate limits, privacy, and backward compatibility. Produce the output format requested by the user with verified evidence and explicit gaps.

Invocation syntax: `/api-load <API-or-request> [--env value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `performance-observability, api-test-automation-engineer`
- Skills: `performance-reliability-engineering, api-testing`
- Tools: `none`
- Workflow: `performance-investigation`

## Guardrails

- Use only authorized targets and never expose credentials
- tokens
- or private payloads.
