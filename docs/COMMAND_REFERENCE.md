# Slash Command Reference

Generated from commands/registry.yaml. Do not edit by hand.

## /agent

- Purpose: Select the appropriate agent design, review, or execution capability.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/agent <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/agent investigate release risk`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/agent-design, /agent-review, /workflow`

## /agent-design

- Purpose: Design a bounded agent as a composition of existing skills, tools, and policies.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/agent-design <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/agent-design incident evidence reviewer`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/agent-review, /tool-map, /workflow`

## /agent-review

- Purpose: Review an agent contract for overlap, authority, evidence, safety, and testability.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/agent-review <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/agent-review senior-qa`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/agent-design, /context-audit, /security-review`

## /automation

- Purpose: Design safe idempotent automation with retries, observability, and human gates.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/automation <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/automation nightly API regression`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/workflow, /tool-map, /risk`

## /capability-scout

- Purpose: Scout external capabilities for a need, as a read-only proposal that never installs or enables anything.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/capability-scout <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/capability-scout code navigation tool`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/tool-intake, /tool-explain, /tool-map`

## /codebase-benchmark

- Purpose: Plan the offline codebase-intelligence benchmark (`shabi benchmark`); live certification is never claimed.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/codebase-benchmark <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/codebase-benchmark repository navigation`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/token-report, /repo-map, /tool-audit`

## /context-audit

- Purpose: Audit context sources for relevance, staleness, contradictions, leakage, and overload.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/context-audit <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/context-audit project instructions`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/memory-check, /prompt-review, /repo-map`

## /memory-check

- Purpose: Review memory use for provenance, staleness, conflicts, scope, and privacy.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/memory-check <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/memory-check release history`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/context-audit, /security-review, /status`

## /prompt

- Purpose: Create a clear bounded prompt with inputs, outputs, constraints, and evaluation criteria.
- Category: `ai-agent`
- Type: `custom-prompt`
- Syntax: `/prompt <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/prompt SQL query reviewer`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/prompt-review, /prompt-optimize, /agent-design`

## /prompt-optimize

- Purpose: Improve a prompt while preserving intent and adding measurable success criteria.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/prompt-optimize <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/prompt-optimize API test prompt`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/prompt-review, /prompt, /agent-design`

## /prompt-review

- Purpose: Review a prompt for ambiguity, unsupported claims, safety, context, and evaluability.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/prompt-review <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/prompt-review root cause prompt`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/prompt, /prompt-optimize, /context-audit`

## /token-report

- Purpose: Report token usage by source (native, estimate, or UNAVAILABLE) from the ledger (`shabi token-report`).
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/token-report <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/token-report last session`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/codebase-benchmark, /context-audit, /tool-audit`

## /tool-audit

- Purpose: Audit registered tools for governance state, verification freshness, and policy blocks (`shabi tools-status`, `shabi doctor`).
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/tool-audit <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/tool-audit all governed tools`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/tool-intake, /tool-explain, /tool-map`

## /tool-explain

- Purpose: Explain why a tool is selected, deferred, or denied for a task and which governance state applies (`shabi broker`).
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/tool-explain <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/tool-explain release workflow`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/tool-map, /tool-audit, /tool-intake`

## /tool-intake

- Purpose: Run the external-tool intake report (`shabi intake`) for a candidate tool - license, pinning, permissions, telemetry, isolation need, disposition.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/tool-intake <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/tool-intake candidate MCP server`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/tool-audit, /tool-explain, /capability-scout`

## /tool-map

- Purpose: Map task needs to registered tools, permissions, availability, and fallbacks.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/tool-map <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/tool-map release workflow`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/agent-design, /workflow, /env-check`

## /workflow

- Purpose: Design a gated multi-step workflow with failure handling and evidence contracts.
- Category: `ai-agent`
- Type: `agent-command`
- Syntax: `/workflow <subject> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/workflow release validation`
- Expected output: A registry-compatible capability design or review with evaluation and operational evidence requirements.
- When to use: When agents; skills; prompts; tools; context; memory; or automation need structured design or review.
- When not to use: When a conventional deterministic implementation fully satisfies the requirement.
- Related: `/automation, /agent-design, /flowchart`

## /api

- Purpose: Select the appropriate API inspection, test, or debugging workflow.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api orders service`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-inspect, /api-test, /api-debug`

## /api-auth

- Purpose: Verify API authentication and authorization boundaries without credential exposure.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-auth <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-auth admin endpoints`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/security-review, /api-negative, /api-inspect`

## /api-contract

- Purpose: Validate request and response schemas, compatibility, and consumer impact.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-contract <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-contract customer API v2`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-inspect, /api-test, /api-negative`

## /api-debug

- Purpose: Trace API failures across client, network, gateway, service, and dependency layers.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-debug <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-debug intermittent 502`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/rootcause, /log-analysis, /api-inspect`

## /api-inspect

- Purpose: Map an API surface, contract, consumers, authentication, and failure behavior.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-inspect <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-inspect orders endpoint`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-contract, /api-auth, /api-test`

## /api-load

- Purpose: Design controlled API load scenarios with thresholds and observability evidence.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-load <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-load transaction service`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/performance-test, /api-test, /api-debug`

## /api-negative

- Purpose: Generate malformed, unauthorized, boundary, and partial-response API scenarios.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-negative <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-negative payment endpoint`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-test, /api-auth, /api-contract`

## /api-test

- Purpose: Design or execute API tests with traceable assertions and evidence.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/api-test <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-test create-order endpoint`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-testpack, /api-negative, /api-contract`

## /curl-explain

- Purpose: Explain a curl request, its safety implications, payload, and expected contract.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/curl-explain <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/curl-explain curl request to orders API`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-inspect, /postman-convert, /sql-explain`

## /postman-convert

- Purpose: Convert API evidence into a maintainable Postman collection and automation plan.
- Category: `api`
- Type: `workflow-command`
- Syntax: `/postman-convert <API-or-request> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/postman-convert OpenAPI orders.yaml`
- Expected output: An evidence-based API analysis or test artifact covering contract; negative; security; and reliability risks.
- When to use: When API contracts; authentication; reliability; errors; or automation require analysis.
- When not to use: When no endpoint; contract; payload; trace; or reachable authorized target is available.
- Related: `/api-testpack, /api-contract, /curl-explain`

## /mongo

- Purpose: Select the appropriate MongoDB analysis or query workflow.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo inspect tenant data`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-query, /mongo-schema, /mongo-audit`

## /mongo-aggregate

- Purpose: Design or review an aggregation pipeline with early selective matching.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-aggregate <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-aggregate payments by tenant`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-query, /mongo-performance, /mongo-schema`

## /mongo-audit

- Purpose: Audit multi-tenant MongoDB structure, provenance, quality, and query safety.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-audit <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-audit all tenant collections`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-schema, /mongo-performance, /mongo-index`

## /mongo-count

- Purpose: Define exact MongoDB count semantics and validate filters and duplicate risks.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-count <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-count active EVSEs`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-distinct, /mongo-query, /sql-compare`

## /mongo-distinct

- Purpose: Inspect distinct values with type, missing-field, cardinality, and tenant context.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-distinct <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-distinct park-actions type`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-count, /mongo-schema, /mongo-query`

## /mongo-export

- Purpose: Design a bounded privacy-safe MongoDB export with reconciliation evidence.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-export <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-export tenant transactions --format table`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-query, /sql-compare, /test-data`

## /mongo-index

- Purpose: Recommend MongoDB indexes from verified query patterns and selectivity evidence.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-index <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-index transactions query`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-performance, /mongo-query, /mongo-audit`

## /mongo-performance

- Purpose: Assess query shape, cardinality, scan bounds, projections, and explain evidence.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-performance <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-performance park-actions aggregation`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-index, /mongo-query, /performance-test`

## /mongo-query

- Purpose: Create or review a typed, selective MongoDB query with safe projection.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-query <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-query recent park actions --tenant demo`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-aggregate, /mongo-index, /mongo-performance`

## /mongo-schema

- Purpose: Inspect observed BSON field shapes, optionality, and type variation.
- Category: `database`
- Type: `data-command`
- Syntax: `/mongo-schema <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mongo-schema park-actions`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/mongo-audit, /mongo-distinct, /mongo-query`

## /sql

- Purpose: Select the appropriate SQL Server query, report, or validation workflow.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql monthly revenue report`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-check, /sql-report, /sql-validation`

## /sql-check

- Purpose: Review T-SQL correctness, dates, joins, duplicates, nulls, aggregation, safety, and performance.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-check <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-check monthly KPI query`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-fix, /sql-explain, /sql-validation`

## /sql-compare

- Purpose: Reconcile SQL datasets with defined keys, tolerances, duplicates, and mismatch evidence.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-compare <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-compare Mongo export and SQL table`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-validation, /mongo-export, /mongo-audit`

## /sql-explain

- Purpose: Explain T-SQL logic, cardinality, filters, calculations, and operational risks.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-explain <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-explain stored procedure output`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-check, /sql-report, /curl-explain`

## /sql-fix

- Purpose: Produce the smallest safe T-SQL correction after evidence establishes a defect.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-fix <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-fix duplicate totals query`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-check, /sql-validation, /rootcause`

## /sql-metabase

- Purpose: Produce Metabase-compatible T-SQL with safe parameters and Unicode presentation.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-metabase <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-metabase Hebrew KPI report`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-report, /sql-check, /dashboard`

## /sql-optimize

- Purpose: Tune T-SQL using plans, cardinality, sargability, indexes, and measured evidence.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-optimize <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-optimize slow tenant report`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-check, /sql-validation, /performance-test`

## /sql-report

- Purpose: Build a business-correct SQL Server report with explicit metric semantics.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-report <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-report vehicle activity`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-metabase, /sql-validation, /sql-check`

## /sql-validation

- Purpose: Create read-only validation queries that prove scope, counts, totals, and edge behavior.
- Category: `database`
- Type: `data-command`
- Syntax: `/sql-validation <query-or-subject> [--tenant value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --tenant, --env, --from, --to, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sql-validation migration results`
- Expected output: A safe query or review with assumptions; validation evidence; performance risks; and rollback guidance where relevant.
- When to use: When querying; reviewing; reporting; reconciling; or tuning MongoDB or SQL Server data.
- When not to use: When database schema and source relationships have not been inspected and cannot be provided.
- Related: `/sql-check, /sql-compare, /testcases`

## /bisect

- Purpose: Isolate the change that introduced a regression using safe Git bisection evidence.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/bisect <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/bisect login regression`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/reproduce, /regression, /commit`

## /config-check

- Purpose: Compare effective configuration across layers and identify unsafe or missing values.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/config-check <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/config-check staging API`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/env-check, /dependency-check, /secret-scan`

## /debug

- Purpose: Select and execute the appropriate evidence-driven debugging path.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/debug <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/debug intermittent payment failure`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/rootcause, /error-trace, /reproduce`

## /dependency-check

- Purpose: Determine whether dependency versions, compatibility, or advisories explain a failure.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/dependency-check <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/dependency-check Android build failure`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/dependency-audit, /config-check, /env-check`

## /env-check

- Purpose: Validate runtime prerequisites and environment drift without exposing secrets.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/env-check <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/env-check CI Windows runner`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/config-check, /dependency-check, /repo-health`

## /error-trace

- Purpose: Trace an error from surface symptom through call paths and state transitions.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/error-trace <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/error-trace NullReference in payment worker`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/log-analysis, /debug, /repo-xray`

## /log-analysis

- Purpose: Correlate structured logs into a timeline while protecting sensitive data.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/log-analysis <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/log-analysis checkout timeout`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/error-trace, /rootcause, /timeline`

## /reproduce

- Purpose: Build the smallest deterministic reproduction with prerequisites and evidence capture.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/reproduce <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/reproduce duplicate notification prompt`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/debug, /bughunt, /regression`

## /rootcause

- Purpose: Perform a structured root-cause investigation from symptom through verification.
- Category: `debugging`
- Type: `workflow-command`
- Syntax: `/rootcause <symptom> [--env value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `/root-cause, /rca`
- Example: `/rootcause intermittent payment failure`
- Expected output: A reproducible evidence trail; ranked hypotheses; root-cause assessment; fix direction; and regression risks.
- When to use: When behavior is failing; intermittent; unexplained; or environment-dependent.
- When not to use: When no symptom or investigation target has been identified.
- Related: `/debug, /log-analysis, /reproduce`

## /adr

- Purpose: Record an architecture decision with context, options, outcome, and consequences.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/adr <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/adr canonical YAML command registry`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/decision, /architecture-doc, /risk`

## /api-doc

- Purpose: Document an API contract, authentication, examples, errors, and compatibility guarantees.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/api-doc <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/api-doc orders API`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/api-contract, /user-guide, /troubleshooting`

## /architecture-doc

- Purpose: Document system boundaries, components, data flow, decisions, and quality attributes.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/architecture-doc <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/architecture-doc command resolution pipeline`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/repo-map, /adr, /flowchart`

## /doc

- Purpose: Select and create the appropriate evidence-grounded documentation artifact.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/doc <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/doc slash command platform`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/readme, /user-guide, /troubleshooting`

## /kt

- Purpose: Prepare a focused knowledge-transfer session with prerequisites and verification.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/kt <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/kt Mongo reporting workflow`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/kt-doc, /runbook, /studyguide`

## /kt-doc

- Purpose: Produce a comprehensive handover document covering technical and operational reality.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/kt-doc <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/kt-doc Example-Web-App`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/kt, /architecture-doc, /runbook`

## /readme

- Purpose: Create or update a README with purpose, setup, usage, validation, and support boundaries.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/readme <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/readme command platform`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/user-guide, /architecture-doc, /troubleshooting`

## /runbook

- Purpose: Create an operational runbook with detection, diagnosis, recovery, rollback, and escalation.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/runbook <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/runbook API outage`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/sop, /troubleshooting, /log-analysis`

## /sop

- Purpose: Write a controlled standard operating procedure with roles, steps, checks, and exceptions.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/sop <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/sop production data export`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/runbook, /decision, /release-readiness`

## /troubleshooting

- Purpose: Create symptom-to-evidence troubleshooting guidance with safe recovery steps.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/troubleshooting <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/troubleshooting command validation`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/runbook, /debug, /readme`

## /user-guide

- Purpose: Write task-oriented user guidance matching actual product behavior and limitations.
- Category: `documentation`
- Type: `documentation-command`
- Syntax: `/user-guide <subject> [--format document]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/user-guide command CLI`
- Expected output: A maintainable documentation artifact with verified commands; scope; limitations; and ownership context.
- When to use: When architecture; operations; onboarding; release; API; or user documentation is needed.
- When not to use: When behavior has not been inspected and cannot be documented truthfully.
- Related: `/readme, /troubleshooting, /accessibility`

## /actionitems

- Purpose: Extract concrete actions with owner, due date, dependency, and evidence gaps.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/actionitems <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `/action-items`
- Example: `/actionitems sprint review notes`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/backlog, /priority, /blockers`

## /backlog

- Purpose: Structure work into outcome-focused items with acceptance and dependency context.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/backlog <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/backlog agent platform commands`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/priority, /roadmap, /actionitems`

## /blockers

- Purpose: Identify current blockers, evidence, dependency owners, and unblock conditions.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/blockers <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/blockers release v2.4.0`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/status, /actionitems, /priority`

## /decision

- Purpose: Produce a decision record with options, evidence, tradeoffs, and consequences.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/decision <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/decision choose command adapter format`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/adr, /risk, /architecture-doc`

## /priority

- Purpose: Rank work using explicit value, urgency, risk, dependency, and effort criteria.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/priority <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/priority defect backlog`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/backlog, /risk, /roadmap`

## /project-status

- Purpose: Build a project status report covering progress, quality, risks, and decisions.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/project-status <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/project-status Example-Web-App`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/status, /roadmap, /risk`

## /retro

- Purpose: Facilitate a blameless retrospective with themes, evidence, and bounded actions.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/retro <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/retro sprint 17`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/sprint-review, /actionitems, /stickynotes`

## /risk

- Purpose: Create a risk register with likelihood, impact, evidence, mitigation, and owner gaps.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/risk <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/risk mobile release`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/riskbased, /blockers, /decision`

## /roadmap

- Purpose: Sequence outcomes by dependency, value, risk, and readiness without false dates.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/roadmap <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/roadmap agent platform`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/backlog, /priority, /project-status`

## /sprint-review

- Purpose: Summarize sprint outcomes, evidence, carry-over, quality, and stakeholder decisions.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/sprint-review <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/sprint-review sprint 17`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/retro, /status, /actionitems`

## /status

- Purpose: Summarize the current verified state of a defined scope.
- Category: `project-management`
- Type: `workflow-command`
- Syntax: `/status <project-or-scope> [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --from, --to, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/status current release`
- Expected output: A decision-ready artifact with current state; evidence; ownership gaps; risks; and next actions.
- When to use: When planning; prioritization; status; risks; decisions; or team follow-up needs structure.
- When not to use: When source status; scope; or stakeholder context is unavailable.
- Related: `/project-status, /blockers, /actionitems`

## /acceptance

- Purpose: Derive testable acceptance criteria and identify ambiguous business rules.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/acceptance <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/acceptance loyalty redemption`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/testcases, /testplan, /decision`

## /accessibility

- Purpose: Assess semantic, keyboard, focus, contrast, and assistive-technology behavior.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/accessibility <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `/a11y`
- Example: `/accessibility checkout form`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/ui-review, /mobile-check, /responsive`

## /api-testpack

- Purpose: Build a reusable API test pack spanning contract, negative, auth, and reliability checks.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/api-testpack <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `/api-test-pack`
- Example: `/api-testpack orders API`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/api-test, /api-contract, /api-negative`

## /browser-matrix

- Purpose: Define browser and viewport coverage from user, risk, and support evidence.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/browser-matrix <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/browser-matrix customer portal`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/compatibility, /responsive, /mobile-check`

## /bughunt

- Purpose: Investigate a flow systematically for reproducible defects and adjacent risks.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/bughunt <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `/bug-hunt`
- Example: `/bughunt login flow`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/rootcause, /exploratory, /reproduce`

## /compatibility

- Purpose: Plan compatibility validation across supported platforms, versions, and devices.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/compatibility <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/compatibility Android 12-16`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/browser-matrix, /mobile-test, /responsive`

## /coverage

- Purpose: Map requirements and risks to existing tests and expose meaningful gaps.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/coverage <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/coverage checkout service`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/testplan, /regression, /riskbased`

## /defect-analysis

- Purpose: Analyze defect patterns, impact, escape points, and prevention opportunities.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/defect-analysis <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/defect-analysis payment defects Q2`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/rootcause, /bughunt, /coverage`

## /exploratory

- Purpose: Design time-boxed exploratory charters with risks, heuristics, and evidence.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/exploratory <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/exploratory new tenant onboarding`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/bughunt, /riskbased, /coverage`

## /mobile-test

- Purpose: Design mobile validation across lifecycle, permissions, devices, and interruptions.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/mobile-test <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/mobile-test notification reader`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/mobile-check, /compatibility, /regression`

## /performance-test

- Purpose: Design measurable load, latency, throughput, endurance, and recovery tests.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/performance-test <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/performance-test transaction API`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/api-load, /mongo-performance, /sql-optimize`

## /qa

- Purpose: Select and apply the appropriate QA strategy for a product or change.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/qa <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/qa checkout feature`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/testplan, /riskbased, /coverage`

## /regression

- Purpose: Define and assess regression coverage around a proposed or completed change.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/regression <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/regression authentication changes`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/smoke, /coverage, /testplan`

## /release-readiness

- Purpose: Evaluate release readiness against scope, evidence, risks, rollback, and monitoring.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/release-readiness <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/release-readiness v2.4.0`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/pr-ready, /ci-check, /release-notes`

## /riskbased

- Purpose: Prioritize testing by likelihood, impact, detectability, and change exposure.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/riskbased <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `/risk-based`
- Example: `/riskbased release v2.4.0`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/risk, /testplan, /coverage`

## /sanity

- Purpose: Define a narrow confirmation suite for a specific fix or changed area.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/sanity <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/sanity payment retry fix`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/smoke, /regression, /acceptance`

## /security-review

- Purpose: Review authorized scope for security regressions, exposure, and missing controls.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/security-review <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/security-review authentication change`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/secret-scan, /dependency-audit, /api-auth`

## /smoke

- Purpose: Build a minimal high-signal smoke suite for critical system viability.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/smoke <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/smoke production deployment`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/sanity, /regression, /release-readiness`

## /test-data

- Purpose: Design privacy-safe deterministic test data for positive and negative scenarios.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/test-data <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `none`
- Example: `/test-data multi-tenant billing`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/testcases, /api-negative, /sql-validation`

## /testcases

- Purpose: Design traceable test cases with preconditions, data, steps, and outcomes.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/testcases <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `/test-cases`
- Example: `/testcases refund workflow`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/testplan, /test-data, /acceptance`

## /testplan

- Purpose: Create a scoped risk-based test plan with entry and exit criteria.
- Category: `qa`
- Type: `workflow-command`
- Syntax: `/testplan <subject> [--platform value] [--scope value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output, --priority`
- Aliases: `/test-plan`
- Example: `/testplan checkout --platform mobile --priority critical`
- Expected output: A risk-prioritized QA artifact with coverage; evidence requirements; and explicit gaps.
- When to use: When test design; verification; quality risk; or release evidence is required.
- When not to use: When the request is only for implementation with no QA deliverable.
- Related: `/testcases, /riskbased, /coverage`

## /changelog

- Purpose: Update a changelog from verified behavior and release scope.
- Category: `repository`
- Type: `documentation-command`
- Syntax: `/changelog <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/changelog version 0.3.0`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/release-notes, /release-readiness, /commit`

## /ci-check

- Purpose: Inspect exact-commit CI checks and distinguish passed, failed, pending, and absent gates.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/ci-check <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/ci-check PR 42`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/ci-fix, /pr-ready, /release-readiness`

## /ci-fix

- Purpose: Diagnose a failing CI check and implement the smallest evidence-based correction.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/ci-fix <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/ci-fix failing Windows tests`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/ci-check, /rootcause, /env-check`

## /commit

- Purpose: Prepare an intentional scoped commit after diff, test, and secret review.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/commit <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/commit slash command registry`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/pr-ready, /secret-scan, /changelog`

## /dependency-audit

- Purpose: Inventory dependencies and assess currency, compatibility, provenance, and security risk.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/dependency-audit <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/dependency-audit --repo .`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/dependency-check, /secret-scan, /repo-health`

## /gitignore-check

- Purpose: Verify sensitive, generated, local, and environment-specific artifacts are ignored.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/gitignore-check <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/gitignore-check --repo .`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/secret-scan, /repo-cleanup, /repo-health`

## /pr-ready

- Purpose: Determine whether a branch is ready for PR review using exact-head evidence.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/pr-ready <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/pr-ready current branch`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/pr-review, /ci-check, /commit`

## /pr-review

- Purpose: Review a pull request for correctness, security, regressions, and evidence gaps.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/pr-review <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/pr-review PR 42`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/pr-ready, /ci-check, /security-review`

## /release-notes

- Purpose: Write stakeholder-visible release notes grounded in the actual diff and evidence.
- Category: `repository`
- Type: `documentation-command`
- Syntax: `/release-notes <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/release-notes v0.3.0`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/changelog, /release-readiness, /pr-ready`

## /repo

- Purpose: Orient to a repository and select the appropriate repository workflow.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/repo <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/repo --repo .`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/repo-health, /repo-map, /repo-xray`

## /repo-cleanup

- Purpose: Identify safe cleanup candidates without deleting or changing files implicitly.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/repo-cleanup <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/repo-cleanup generated artifacts`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/repo-health, /gitignore-check, /dependency-audit`

## /repo-health

- Purpose: Assess repository build, tests, CI, security hygiene, docs, and maintainability.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/repo-health <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/repo-health --repo .`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/dependency-audit, /gitignore-check, /ci-check`

## /repo-map

- Purpose: Map modules, entry points, dependencies, data flow, tests, and build pipeline.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/repo-map <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/repo-map --repo .`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/repo-xray, /architecture-doc, /tool-map`

## /repo-xray

- Purpose: Produce a deep architectural overview with risks, debt, and missing documentation.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/repo-xray <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/repo-xray Example-Web-App`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/repo-map, /architecture-doc, /dependency-audit`

## /secret-scan

- Purpose: Scan authorized repository content for likely secrets without printing secret values.
- Category: `repository`
- Type: `repo-command`
- Syntax: `/secret-scan <subject> [--repo path] [--format report]`
- Arguments: subject `optional`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/secret-scan --repo .`
- Expected output: A repository-grounded report or safe Git artifact with traceable evidence and explicit limitations.
- When to use: When repository architecture; Git state; PR quality; CI; dependencies; or release artifacts need analysis.
- When not to use: When the repository is unavailable and its state cannot be verified.
- Related: `/gitignore-check, /dependency-audit, /security-review`

## /commands

- Purpose: List all registered commands grouped by category and implementation type.
- Category: `system`
- Type: `custom-prompt`
- Syntax: `/commandss [category]`
- Arguments: subject `optional`; flags `--format`
- Aliases: `none`
- Example: `/commands qa`
- Expected output: Accurate registry-derived command metadata or ranked discovery suggestions.
- When to use: When a user needs command discovery; listing; syntax; or related-command guidance.
- When not to use: When the intended command and its required inputs are already clear.
- Related: `/help, /find-command`

## /find-command

- Purpose: Rank registered commands that best match a natural-language intent.
- Category: `system`
- Type: `custom-prompt`
- Syntax: `/find-command <intent>`
- Arguments: subject `required`; flags `--format`
- Aliases: `none`
- Example: `/find-command investigate API issue`
- Expected output: Accurate registry-derived command metadata or ranked discovery suggestions.
- When to use: When a user needs command discovery; listing; syntax; or related-command guidance.
- When not to use: When the intended command and its required inputs are already clear.
- Related: `/help, /commands`

## /help

- Purpose: Show purpose, syntax, arguments, examples, output, and related commands.
- Category: `system`
- Type: `custom-prompt`
- Syntax: `/help [command]`
- Arguments: subject `optional`; flags `--format`
- Aliases: `none`
- Example: `/help rootcause`
- Expected output: Accurate registry-derived command metadata or ranked discovery suggestions.
- When to use: When a user needs command discovery; listing; syntax; or related-command guidance.
- When not to use: When the intended command and its required inputs are already clear.
- Related: `/commands, /find-command`

## /dashboard-review

- Purpose: Review dashboard hierarchy, metric semantics, filters, states, and actionability.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/dashboard-review <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/dashboard-review operations dashboard`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/dashboard, /table-review, /ui-review`

## /design-review

- Purpose: Assess hierarchy, consistency, clarity, interaction affordances, and product fit.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/design-review <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/design-review onboarding flow`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/ui-review, /dashboard-review, /table-review`

## /mobile-check

- Purpose: Verify the entire interface across phone, tablet, and desktop interaction surfaces.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/mobile-check <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/mobile-check customer portal`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/responsive, /browser-matrix, /accessibility`

## /navigation-review

- Purpose: Validate information architecture, route predictability, back behavior, and focus order.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/navigation-review <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/navigation-review admin portal`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/ui-review, /responsive, /repo-map`

## /responsive

- Purpose: Validate layout and interaction behavior across representative viewport boundaries.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/responsive <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/responsive admin dashboard`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/mobile-check, /browser-matrix, /navigation-review`

## /table-review

- Purpose: Review data tables for semantics, density, sorting, filtering, states, and responsiveness.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/table-review <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/table-review tenant transactions`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/dashboard-review, /mobile-check, /sql-report`

## /ui-review

- Purpose: Perform a full rendered UI and usability review of a defined flow.
- Category: `ui-ux`
- Type: `workflow-command`
- Syntax: `/ui-review <interface-or-flow> [--platform value] [--format report]`
- Arguments: subject `required`; flags `--project, --repo, --env, --platform, --format, --depth, --scope, --output`
- Aliases: `none`
- Example: `/ui-review tenant dashboard`
- Expected output: A severity-ranked UI/UX report with reproduction evidence; impact; and focused recommendations.
- When to use: When a web or mobile interface requires rendered UX and interaction validation.
- When not to use: When no renderable interface or representative evidence is available.
- Related: `/design-review, /accessibility, /responsive`

## /3d-render

- Purpose: Specify a polished three-dimensional render with controlled materials and lighting.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/3d-render <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/render-3d`
- Example: `/3d-render desk lamp`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/isometric, /cutaway, /explodedview`

## /annotated

- Purpose: Add concise callouts that explain important elements and relationships.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/annotated <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/annotated architecture diagram`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/labelled, /zoomed-detail, /infographic`

## /assembly-view

- Purpose: Explain how components fit together in an ordered assembly representation.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/assembly-view <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/assembly-view wall plug`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/explodedview, /disassembly, /parts-list`

## /blueprint

- Purpose: Render a dimension-aware blueprint-style technical concept.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/blueprint <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/blueprint router`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/technical-drawing, /schematic, /wireframe`

## /cheatsheet

- Purpose: Compress repeatable knowledge into a scannable one-page reference.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/cheatsheet <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/cheat-sheet`
- Example: `/cheatsheet mongosh aggregation`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/studyguide, /flashcards, /infographic`

## /comparison

- Purpose: Compare alternatives side by side using the same dimensions and visual scale.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/comparison <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/comparison MongoDB and SQL models`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/infographic, /dashboard, /table-review`

## /cross-section

- Purpose: Slice through a subject at a defined plane to explain layered structure.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/cross-section <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/section-view`
- Example: `/cross-section network cable`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/cutaway, /technical-drawing, /annotated`

## /cutaway

- Purpose: Remove selected exterior sections to expose important internal regions.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/cutaway <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/cutaway electric motor`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/cross-section, /xray, /transparent`

## /dashboard

- Purpose: Organize status, metrics, risks, and actions into a dashboard specification.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/dashboard <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/dashboard /project-status Example-Web-App`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/infographic, /project-status, /dashboard-review`

## /disassembly

- Purpose: Present a safe ordered disassembly sequence with dependencies and cautions.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/disassembly <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/disassembly wall charger`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/assembly-view, /explodedview, /flowchart`

## /explodedview

- Purpose: Separate components along assembly axes while retaining assembly relationships.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/explodedview <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/exploded-view, /explodeview, /explode`
- Example: `/explodedview usb connector`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/assembly-view, /disassembly, /parts-list`

## /flashcards

- Purpose: Convert knowledge into atomic question-and-answer study cards.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/flashcards <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/flashcards SQL joins`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/quizme, /studyguide, /questionpredictor`

## /flowchart

- Purpose: Express decisions and ordered transitions as an unambiguous flowchart.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/flowchart <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/flowchart /rootcause payment failure`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/timeline, /mindmap, /schematic`

## /ghost-view

- Purpose: Fade contextual layers to emphasize hidden components or relationships.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/ghost-view <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/ghost`
- Example: `/ghost-view server cabinet`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/transparent, /xray, /annotated`

## /handwritten

- Purpose: Render concise content in a legible handwritten-note visual style.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/handwritten <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/handwritten release checklist`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/stickynotes, /cheatsheet, /studyguide`

## /infographic

- Purpose: Turn evidence into a concise hierarchy of facts, metrics, and visuals.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/infographic <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/infographic release quality results`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/poster, /dashboard, /annotated`

## /isometric

- Purpose: Show a subject in a clear isometric projection with consistent geometry.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/isometric <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/isometric warehouse`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/3d-render, /blueprint, /annotated`

## /labelled

- Purpose: Add unambiguous labels with collision-free leader lines and a legend.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/labelled <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/labeled`
- Example: `/labelled EVSE components`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/annotated, /parts-list, /infographic`

## /mindmap

- Purpose: Organize a subject into a bounded hierarchy of concepts and relationships.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/mindmap <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/mindmap agent platform`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/flowchart, /stickynotes, /architecture-doc`

## /parts-list

- Purpose: Present components as a numbered visual bill of materials.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/parts-list <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/bom-view`
- Example: `/parts-list usb connector`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/explodedview, /assembly-view, /labelled`

## /poster

- Purpose: Create a single-page visual with a strong message and supporting hierarchy.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/poster <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/poster secure release checklist`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/infographic, /cheatsheet, /annotated`

## /questionpredictor

- Purpose: Predict likely assessment questions from supplied evidence and objectives.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/questionpredictor <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/question-predictor`
- Example: `/questionpredictor release management`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/quizme, /flashcards, /studyguide`

## /quizme

- Purpose: Generate an adaptive quiz and withhold answers until the user responds.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/quizme <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/quiz`
- Example: `/quizme API testing`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/flashcards, /studyguide, /questionpredictor`

## /schematic

- Purpose: Represent functional connections using clear technical schematic conventions.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/schematic <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/schematic payment service`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/flowchart, /blueprint, /technical-drawing`

## /stickynotes

- Purpose: Group concise observations and actions as categorized sticky notes.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/stickynotes <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/sticky-notes`
- Example: `/stickynotes /retro sprint 17`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/retro, /mindmap, /actionitems`

## /studyguide

- Purpose: Build an evidence-grounded study path with concepts, practice, and checks.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/studyguide <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/study-guide`
- Example: `/studyguide MongoDB indexes`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/flashcards, /quizme, /cheatsheet`

## /technical-drawing

- Purpose: Produce an orthographic or detail-oriented technical drawing specification.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/technical-drawing <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/tech-drawing`
- Example: `/technical-drawing EVSE enclosure`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/blueprint, /cross-section, /annotated`

## /timeline

- Purpose: Arrange events chronologically and distinguish facts from inferred timing.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/timeline <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/timeline production incident`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/flowchart, /rootcause, /infographic`

## /transparent

- Purpose: Show a subject through a transparent outer shell while preserving its exterior form.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/transparent <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/transparent battery pack`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/xray, /ghost-view, /cutaway`

## /wireframe

- Purpose: Create a low-fidelity interface structure focused on hierarchy and interaction.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/wireframe <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `none`
- Example: `/wireframe tenant dashboard`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/dashboard, /ui-review, /navigation-review`

## /xray

- Purpose: Reveal internal systems through a technically plausible X-ray-style view.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/xray <subject> [--format image|diagram]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/x-ray`
- Example: `/xray electric motor`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/transparent, /cutaway, /explodedview`

## /zoomed-detail

- Purpose: Magnify a critical region and connect it clearly to the parent context.
- Category: `visualization`
- Type: `visual-prompt`
- Syntax: `/zoomed-detail <subject> [--format image|diagram|markdown]`
- Arguments: subject `required`; flags `--format, --output, --depth, --project`
- Aliases: `/detail-view`
- Example: `/zoomed-detail connector latch`
- Expected output: A precise visual-generation prompt or diagram specification with labels and layout guidance.
- When to use: When spatial; structural; sequential; or comparative relationships benefit from a visual form.
- When not to use: When a short factual answer or executable workflow is the actual requirement.
- Related: `/annotated, /cross-section, /labelled`
