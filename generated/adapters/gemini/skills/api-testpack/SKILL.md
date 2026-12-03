---
name: api-testpack
description: Build a reusable API test pack spanning contract, negative, auth, and
  reliability checks.
---

# /api-testpack

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Apply the named QA method to the subject supplied with this invocation. Establish scope and acceptance criteria, cover happy, negative, boundary, integration and regression risks as applicable, identify evidence and traceability, and produce the output format requested by the user. Never claim an unexecuted test passed.

Invocation syntax: `/api-testpack <subject> [--platform value] [--scope value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `api-test-automation-engineer, senior-qa`
- Skills: `api-testing, contract-testing, negative-testing, api-postman-automation`
- Tools: `postman, newman`
- Workflow: `api-contract-change`

## Guardrails

- Separate planned
- executed
- passed
- failed
- blocked
- and not-run checks.
