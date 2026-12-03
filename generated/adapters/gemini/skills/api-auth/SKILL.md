---
name: api-auth
description: Verify API authentication and authorization boundaries without credential
  exposure.
---

# /api-auth

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as an API task. Trace request and response, authentication and authorization, required and optional fields, status and error contracts, malformed and partial inputs, idempotency, retry and timeout behavior, rate limits, privacy, and backward compatibility. Produce the output format requested by the user with verified evidence and explicit gaps.

Invocation syntax: `/api-auth <API-or-request> [--env value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `security, api-test-automation-engineer`
- Skills: `security-review, api-testing`
- Tools: `curl`
- Workflow: `security-review`

## Guardrails

- Use only authorized targets and never expose credentials
- tokens
- or private payloads.
