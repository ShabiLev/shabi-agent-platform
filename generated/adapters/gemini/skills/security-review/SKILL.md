---
name: security-review
description: Review authorized scope for security regressions, exposure, and missing
  controls.
---

# /security-review

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Apply the named QA method to the subject supplied with this invocation. Establish scope and acceptance criteria, cover happy, negative, boundary, integration and regression risks as applicable, identify evidence and traceability, and produce the output format requested by the user. Never claim an unexecuted test passed.

Invocation syntax: `/security-review <subject> [--platform value] [--scope value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `security, senior-qa`
- Skills: `security-review`
- Tools: `codeql`
- Workflow: `security-review`

## Guardrails

- Separate planned
- executed
- passed
- failed
- blocked
- and not-run checks.
