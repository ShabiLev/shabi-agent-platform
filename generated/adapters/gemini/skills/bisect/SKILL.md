---
name: bisect
description: Isolate the change that introduced a regression using safe Git bisection
  evidence.
---

# /bisect

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Investigate the subject supplied with this invocation. Reproduce or establish evidence, build a timeline, trace affected layers and callers, test evidence for and against each hypothesis, identify the most likely verified cause, define the smallest fix and regression tests, and produce the output format requested by the user.

Invocation syntax: `/bisect <symptom> [--env value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `incident-root-cause-investigator`
- Skills: `root-cause-analysis, regression-analysis`
- Tools: `github`
- Workflow: `bug-fix`

## Guardrails

- Never state an unverified hypothesis as the root cause or hide a symptom with suppression.
