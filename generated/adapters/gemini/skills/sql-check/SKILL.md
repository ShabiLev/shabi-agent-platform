---
name: sql-check
description: Review T-SQL correctness, dates, joins, duplicates, nulls, aggregation,
  safety, and performance.
---

# /sql-check

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Review the T-SQL in the subject supplied with this invocation. Check correctness, half-open date ranges, data types, JOIN cardinality and duplication, NULL presentation, aggregation denominators, divide-by-zero, injection risk, index use, and Metabase compatibility when relevant. Preserve native types until presentation. Return corrected code plus evidence and the output format requested by the user; do not execute writes without explicit authorization.

Invocation syntax: `/sql-check <query-or-subject> [--tenant value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `data-command`
- Agents: `sql, dba, senior-qa`
- Skills: `sql-server-reporting, database-change-review, data-integrity-testing`
- Tools: `sqlcmd`
- Workflow: `database-change`

## Guardrails

- Never guess relationships
- execute destructive production changes
- or expose credentials or production data.
