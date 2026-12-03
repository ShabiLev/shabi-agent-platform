# Workflow Definition Standard

Every Workflow lives at `workflows/<id>.yaml`, registered by id in
`workflows/registry.yaml`, validated against `schemas/workflow.schema.json`
(`additionalProperties: false`).

## Fields

| Field | Required | Notes |
|---|---|---|
| `id` | yes | must match filename and registry entry |
| `version` | yes | integer |
| `description` | yes | one real sentence, >=10 chars |
| `triggers` | no | when this workflow is selected |
| `preconditions` | no | what must be true before starting |
| `agents` | no | ids from `agents/registry.yaml` only |
| `skills` | no | ids from `skills/registry.yaml` only |
| `tools` | no | ids from `tools/registry.yaml` only |
| `steps` | yes | ordered, non-empty list of step names |
| `parallelizable_steps` | no | groups of step names that may run concurrently |
| `gates` | yes | quality/release/security gates this workflow enforces |
| `failure_handling` | no | what happens when a step fails |
| `retry_policy` | no | short description |
| `evidence` | yes | concrete evidence types this workflow must produce |
| `outputs` | no | concrete deliverables |
| `definition_of_done` | yes | concrete, checkable completion criteria |

## The 18 workflows introduced by v0.2.0

The registry now holds more (`shabi workflows` is authoritative); these are the v0.2.0 set.

`feature`, `bug-fix`, `database-change`, `incident`, `release` (pre-existing, expanded)
plus `mobile-feature`, `data-export-reconciliation`, `golden-data-drift`,
`ci-failure-recovery`, `dependency-upgrade`, `agent-system-change`, `documentation-kt`,
`autonomous-project-execution`, `image-restoration`, `performance-investigation`,
`deployment-verification`, `security-review`, `api-contract-change` (new in v0.2.0).

## Key invariants

- `release` never simulates or trusts FlowProof -- FlowProof stays an independent
  external gate (`flowproof:independent_release_gate`).
- `ci-failure-recovery` and `release` never bypass hooks or required checks
  (`--no-verify`, force-push) to get to green.
- `database-change` and `data-export-reconciliation` require a backup/rollback plan and
  a preview step before any destructive operation.
- `autonomous-project-execution` documents explicit hard-stop conditions (destructive
  ops, force-push, skipping required review/CI, genuinely ambiguous irreversible
  decisions) where it must pause instead of proceeding.

## Adding a new Workflow

Write `workflows/<id>.yaml`, add `<id>` to `workflows/registry.yaml`, reference it from
`conductor/routing-rules.yaml` via `set_workflow` on the relevant rule(s), then run
`shabi audit` and `pytest`.
