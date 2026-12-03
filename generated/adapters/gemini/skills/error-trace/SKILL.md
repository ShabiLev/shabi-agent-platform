---
name: error-trace
description: Trace an error from surface symptom through call paths and state transitions.
---

# /error-trace

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Investigate the subject supplied with this invocation. Reproduce or establish evidence, build a timeline, trace affected layers and callers, test evidence for and against each hypothesis, identify the most likely verified cause, define the smallest fix and regression tests, and produce the output format requested by the user.

Invocation syntax: `/error-trace <symptom> [--env value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `incident-root-cause-investigator, senior-qa`
- Skills: `root-cause-analysis, test-evidence-collection`
- Tools: `none`
- Workflow: `bug-fix`

## Guardrails

- Never state an unverified hypothesis as the root cause or hide a symptom with suppression.
