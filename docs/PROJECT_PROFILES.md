# Project Profiles

`examples/<name>/.shabi/project.yaml` models the capability requirements of a real class
of project this platform supports, without any confidential data. Ten profiles ship in
v0.2.0:

| Profile | Represents |
|---|---|
| `flowproof` | Web/AI QA platform with FlowProof as an independent release gate |
| `mongo-reporting` | MongoDB-backed reporting/export backend |
| `ai-academy` | Agent/team/mission/skill/knowledge/learning-path system |
| `android-message-reader` | Android notification-reader app (TTS, Bluetooth, Hebrew/English) |
| `sql-metabase-reporting` | SQL Server KPI reporting with Metabase dashboards, Hebrew RTL email |
| `golden-data-drift` | MongoDB baseline/drift-detection project |
| `api-batch-runner` | Postman/Newman-driven batch API automation |
| `web-automation` | Playwright-driven browser automation/testing |
| `mobile-automation` | Appium/ADB-driven mobile test automation |
| `agent-platform-self` | This repository dogfooding its own capability system |

Every profile is schema-valid against `schemas/project.schema.json` and produces a
sensible plan via `shabi plan` (enforced by `tests/test_project_profiles.py`).

## Agent/Skill merge rationale

To avoid agent-count inflation, several suggested specialist roles were merged into a
single cohesive agent where the same practitioner genuinely owns both concerns:

- `sql` now covers SQL Server **and** Metabase reporting (one practitioner, one skill
  `metabase-reporting` added alongside `sql-server-reporting`).
- `data-quality-reconciliation` covers both data-quality/reconciliation accounting and
  golden-data drift detection.
- `api-test-automation-engineer` covers API contract testing, Postman/Newman batch
  automation, and general test-automation architecture.
- `voice-bluetooth-integration` covers both TTS/STT and Bluetooth integration, since a
  Message-Reader-class app needs both together.
- `performance-observability` covers both performance engineering and observability.
- Dependency-upgrade, configuration/secrets, and technical-debt review became **skills**
  (`dependency-upgrade`, `configuration-secrets-management`, `technical-debt-review`)
  used by existing agents (`security`, `devops`, `backend`) rather than new standalone
  agents, since they are responsibilities within those agents' existing scope, not a
  distinct practitioner.

This keeps the catalog at 27 agents (vs. the ~35+ a literal one-role-per-line-item
reading of the brief would produce) while still covering every capability area.

## Adding a new profile

Copy `templates/project.yaml`, fill in the fields per `schemas/project.schema.json`, and
add it to `EXAMPLE_NAMES` in `tests/test_project_profiles.py`.

## Project adapter schema v3

`.shabi/project.yaml` is validated by `schemas/project.schema.json` (`shabi validate`). `schemaVersion` 1, 2 and 3 all
validate; v3 is current. Required: `schemaVersion`, `project`, `platform`.

| Field | Type / values | Purpose |
|---|---|---|
| `schemaVersion` | 1, 2 or 3 | Adapter schema; migrate with `shabi migrate` |
| `project` | `name`, `type[]`, `description` | Identity |
| `repository` | `url`, `localPath`, `defaultBranch` | Optional repository facts |
| `platform.version` | string | Pin to the platform `VERSION` (`shabi validate` reports a mismatch) |
| `languages`, `directionality` | `code`, `ui`, `documentation`; `rtl`, `ltr` | Language and RTL/LTR needs (for example Hebrew UI) |
| `technology`, `environments` | free-form maps | Stack hints used by the classifier |
| `capabilities`, `tools`, `quality`, `release` | maps of flags / `required` / `optional` | What is enabled and which gates apply |
| `verification.enabledChecks` | ids from `verification/registry.yaml` | Trusted argv checks; never put commands here |
| `security`, `observability`, `artifacts`, `flowproof` | free-form maps | Optional areas; `flowproof.enabled` turns on the independent gate |
| `data.classification` | `PUBLIC`, `PRIVATE_PERSONAL`, `INTERNAL`, `CONFIDENTIAL`, `PRODUCTION_SENSITIVE`, `SECRET` | Data boundary; default `CONFIDENTIAL` (fail closed) |
| `data.external_egress` | boolean | Whether data may leave the machine; default false |
| `data.tenancy`, `data.reconciliation` | string / boolean | Domain facts |
| `tool_policy` | `profile` (`corporate`/`private`), `allowed_trust_tiers`, `allow_external_egress`, `allow_write`, `max_immediate_tools` (1-12), `denied_tools`, `write_tools` | Constrains the tool broker; no unknown keys |
| `context.compression` | `mode` (`off`/`lossless`/`lossy_low_risk`), `force_disabled`, `extra_bypass_classes` | Context compression policy; default off |
| `model_routing` | `allowed_providers`, `max_data_classification`, `allow_web_cookie_provider`, `allow_unknown_provider`, `allow_cross_provider_fallback`, `provider_kinds` | Which model providers may see which data |
| `project_conventions`, `known_risks`, `owners` | lists / maps | Project rules, risks and owners |

Plan output derived from `tool_policy`: `plan.tools_read_only` lists tools the broker selected as `ALLOW_READ_ONLY` because the task or project
withholds write power (`tool_policy.allow_write` is only the project-wide upper bound; each write-capable tool needs its own entry in
`tool_policy.write_tools`, and an absent `write_tools` list grants no write tool). Such tools are never added to `plan.tools`; their withheld
capabilities are in `plan.tool_permissions`.

`model_routing` also accepts the facts the model policy records and fails closed on (spec 15): `provider_facts` (per provider `region`,
`retention`, `training_use`, optional `models.<id>.context_window/capabilities`), `allowed_regions`, `allowed_retention`,
`allowed_training_use`, `allowed_models` and `cost_budget`. Under the corporate profile an unknown region, retention or training/data-use
policy is a DENY; the decision record lists every input and each check's result.

Classification is not plan-controlled: the egress gate uses the committed `.shabi/project.yaml`, and a plan can only
raise it ([`EXECUTION_RUNTIME.md`](EXECUTION_RUNTIME.md)). Start from [`../templates/project.yaml`](../templates/project.yaml)
or let `shabi init` write a conservative manifest.

### Migration v1/v2 to v3

`shabi migrate` is a dry run; `shabi migrate --apply` backs up the current file byte-exactly (never overwriting an
earlier backup), swaps in the migrated text atomically and records a journal; `shabi migrate --rollback` restores the exact
bytes. Defaults are conservative: `data.classification` normalized or defaulted to `CONFIDENTIAL`, `data.external_egress: false`,
`tool_policy` corporate with no egress or write, `context.compression.mode: off`, `model_routing` with no allowed providers. Unknown
keys and existing values are preserved. YAML comments are not preserved in the migrated file (the backup keeps them). A
`platform.version` pin is left as written. See [`MIGRATION_AND_ROLLBACK.md`](MIGRATION_AND_ROLLBACK.md).

## Execution profile classification and override rules

`shabi plan` classifies every task into an execution profile (FAST, STANDARD, DEEP, CRITICAL; the order, gates and keywords live in
`config/execution-profiles.yaml`, evaluated by `src/shabi_platform/profiles.py`). The rules, in order:

1. **Risk signals raise the profile.** A risk keyword or tag (billing, payments, production, PII, migration, destructive, security, ...)
   implies at least its configured profile; the strictest signal wins.
2. **Unknown risk fails safe.** Empty, ambiguous or non-English text with no recognised trivial keyword is never FAST.
3. **FAST is narrow.** Only short, exclusively trivial, reversible work (for example a typo) is FAST. A risk or blocker keyword anywhere in the
   text, even hyphenated, punctuated or split by zero-width characters, defeats FAST; so do words that mix scripts (Latin plus Cyrillic
   confusables) and bidi override/isolate controls that make displayed text differ from stored text.
4. **Project policy sets a floor.** `min_profile` and the data classification can only raise the profile.
5. **A requested profile may raise, never lower.** A request below what risk or project policy implies is ignored and recorded under
   `override_rejected`; an unknown requested profile is ignored and recorded.
6. **No universal brainstorming gate.** Trivial work stays FAST with no independent-review gate.

`tests/test_profiles.py` carries ambiguous, hyphenated, mixed-script, bidi and non-English adversarial classification cases.
