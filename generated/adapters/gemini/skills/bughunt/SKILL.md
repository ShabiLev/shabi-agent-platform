---
name: bughunt
description: Investigate a flow systematically for reproducible defects and adjacent
  risks.
---

# /bughunt

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Apply the named QA method to the subject supplied with this invocation. Establish scope and acceptance criteria, cover happy, negative, boundary, integration and regression risks as applicable, identify evidence and traceability, and produce the output format requested by the user. Never claim an unexecuted test passed.

Invocation syntax: `/bughunt <subject> [--platform value] [--scope value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `senior-qa`
- Skills: `exploratory-testing, negative-testing, boundary-testing`
- Tools: `none`
- Workflow: `bug-fix`

## Guardrails

- Separate planned
- executed
- passed
- failed
- blocked
- and not-run checks.
