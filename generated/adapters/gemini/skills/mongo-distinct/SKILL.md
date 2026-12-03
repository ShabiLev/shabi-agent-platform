---
name: mongo-distinct
description: Inspect distinct values with type, missing-field, cardinality, and tenant
  context.
---

# /mongo-distinct

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Analyze the subject supplied with this invocation as a database task. Verify data types and relationships, preserve typed filtering and sorting, assess correctness, null/missing behavior, duplication, tenancy, performance and safe execution. Provide validation queries and the output format requested by the user; do not fabricate results.

Invocation syntax: `/mongo-distinct <query-or-subject> [--tenant value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `data-command`
- Agents: `mongodb, data-quality-reconciliation`
- Skills: `mongodb-reporting, data-integrity-testing`
- Tools: `mongosh`
- Workflow: `database-change`

## Guardrails

- Never guess relationships
- execute destructive production changes
- or expose credentials or production data.
