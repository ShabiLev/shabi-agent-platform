---
name: release-notes
description: Write stakeholder-visible release notes grounded in the actual diff and
  evidence.
---

# /release-notes

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Inspect the actual repository for the subject supplied with this invocation. Verify repository identity, branch, status, instructions, architecture, dependencies, tests and CI before conclusions. Preserve unrelated user changes. Produce the output format requested by the user with evidence, risks and exact next actions; never fabricate Git or CI state.

Invocation syntax: `/release-notes <subject> [--repo path] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `documentation-command`
- Agents: `technical-documentation, release-manager`
- Skills: `documentation-accuracy-review, release-validation`
- Tools: `github`
- Workflow: `release`

## Guardrails

- Never force-push
- merge to main
- discard user changes
- or commit secrets.
