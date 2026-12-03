---
name: mongo-audit
description: Audit multi-tenant MongoDB structure, provenance, quality, and query
  safety.
---

# /mongo-audit

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as a database task. Verify data types and relationships, preserve typed filtering and sorting, assess correctness, null/missing behavior, duplication, tenancy, performance and safe execution. Provide validation queries and the output format requested by the user; do not fabricate results.

Invocation syntax: `/mongo-audit <query-or-subject> [--tenant value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `data-command`
- Agents: `mongodb, data-quality-reconciliation, senior-qa`
- Skills: `mongodb-reporting, data-integrity-testing, mongo-data-pipeline`
- Tools: `mongosh`
- Workflow: `data-export-reconciliation`

## Guardrails

- Never guess relationships
- execute destructive production changes
- or expose credentials or production data.
