---
name: repo-health
description: Assess repository build, tests, CI, security hygiene, docs, and maintainability.
---

# /repo-health

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Inspect the actual repository for the subject supplied with this invocation. Verify repository identity, branch, status, instructions, architecture, dependencies, tests and CI before conclusions. Preserve unrelated user changes. Produce the output format requested by the user with evidence, risks and exact next actions; never fabricate Git or CI state.

Invocation syntax: `/repo-health <subject> [--repo path] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `repo-command`
- Agents: `solution-architect, senior-qa`
- Skills: `solution-architecture-design, technical-debt-review`
- Tools: `github`
- Workflow: `feature`

## Guardrails

- Never force-push
- merge to main
- discard user changes
- or commit secrets.
