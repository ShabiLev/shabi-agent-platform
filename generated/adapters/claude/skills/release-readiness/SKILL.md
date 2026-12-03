---
name: release-readiness
description: Evaluate release readiness against scope, evidence, risks, rollback,
  and monitoring.
---

# /release-readiness

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Assess release readiness for the subject supplied with this invocation. Verify version, scope, changelog, exact test evidence, independent review, security, CI, migration/rollback, monitoring and post-release checks. Return PASS, FAIL, BLOCKED, or NOT VERIFIED per gate in the output format requested by the user; never infer green status.

Invocation syntax: `/release-readiness <subject> [--platform value] [--scope value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `release-manager, senior-qa, security`
- Skills: `release-gating, release-validation, security-review`
- Tools: `github`
- Workflow: `release`

## Guardrails

- Separate planned
- executed
- passed
- failed
- blocked
- and not-run checks.
