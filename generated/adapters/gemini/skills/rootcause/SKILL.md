---
name: rootcause
description: Perform a structured root-cause investigation from symptom through verification.
---

# /rootcause

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Perform structured root-cause analysis for the subject supplied with this invocation. Cover: Symptom; Evidence; Reproduction; Timeline; Affected layers; Potential causes; Evidence for and against each; Most likely root cause; Verification method; Minimal fix; Regression risk; Required tests. Mark facts, observations, inferences, hypotheses, and recommendations distinctly. Output the output format requested by the user.

Invocation syntax: `/rootcause <symptom> [--env value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `incident-root-cause-investigator, senior-qa`
- Skills: `root-cause-analysis, test-evidence-collection`
- Tools: `none`
- Workflow: `bug-fix`

## Guardrails

- Never state an unverified hypothesis as the root cause or hide a symptom with suppression.
