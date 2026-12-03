---
name: decision
description: Produce a decision record with options, evidence, tradeoffs, and consequences.
---

# /decision

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Create the requested project-management artifact for the subject supplied with this invocation. Use verified sources, show owners and dates only when known, distinguish completed/in-progress/blocked/not-started, expose dependencies and decision needs, and output the output format requested by the user.

Invocation syntax: `/decision <project-or-scope> [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `solution-architect, product`
- Skills: `solution-architecture-design, risk-analysis`
- Tools: `none`
- Workflow: `feature`

## Guardrails

- Do not invent progress
- commitments
- owners
- dates
- or delivery confidence.
