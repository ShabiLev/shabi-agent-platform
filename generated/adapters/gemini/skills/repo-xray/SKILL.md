---
name: repo-xray
description: Produce a deep architectural overview with risks, debt, and missing documentation.
---

# /repo-xray

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Inspect the repository for the subject supplied with this invocation and report: purpose; main modules; entry points; architecture; dependencies; data flow; test structure; build pipeline; CI/CD; risks; technical debt; missing documentation; recommended improvements. Cite file evidence and distinguish verified facts from inference. Output the output format requested by the user.

Invocation syntax: `/repo-xray <subject> [--repo path] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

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
