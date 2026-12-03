# Agent Definition Standard

Every Agent lives at `agents/<id>/` with two files: `agent.yaml` (machine-readable
contract, validated against `schemas/agent.schema.json`) and `README.md` (human-readable
documentation). Both are required, registered in `agents/registry.yaml`, and enforced by
`shabi audit` / `pytest`.

## agent.yaml fields

`schemas/agent.schema.json` sets `additionalProperties: false` -- only these keys are
allowed:

| Field | Required | Notes |
|---|---|---|
| `id` | yes | lowercase, hyphenated, must match the directory name and the registry entry |
| `name` | yes | display name |
| `version` | yes | integer, bumped on meaningful contract changes |
| `description` | yes | one-line summary |
| `mission` | yes | short paragraph on purpose |
| `triggers` | no | when this agent is selected |
| `non_triggers` | no | when it must NOT be selected (avoids overlap with siblings) |
| `responsibilities` | yes | what it owns |
| `required_context` | no | what must be known before starting |
| `required_capabilities` | no | platform capabilities it depends on |
| `skills` | yes | ids from `skills/registry.yaml` only |
| `tools` | yes | `{required: [...], optional: [...]}`, ids from `tools/registry.yaml` only |
| `policies` | yes | ids from `policies/registry.yaml` only |
| `inputs` / `outputs` | no | concrete artifacts in/out |
| `decision_authority` | no | one of `implementation`, `review`, `verification`, `release-authority`, `planning` |
| `handoff_rules` | no | which other agent id to hand off to, and when |
| `collaboration_rules` | no | how it works alongside siblings |
| `verification` | no | how its own output gets checked |
| `evidence_requirements` | no | what evidence a completion claim needs |
| `failure_behavior` | no | what it does when it cannot proceed |
| `escalation_conditions` | no | when it must stop and ask instead of proceeding |
| `anti_patterns` | no | specific things this agent must not do |
| `definition_of_done` | yes | concrete, checkable completion criteria |

## decision_authority guidance

- `verification` agents (e.g. `senior-qa`, `mobile-qa`, `data-quality-reconciliation`,
  `incident-root-cause-investigator`) must never simply trust an implementer's or CI's
  claim of success -- they independently verify the requested outcome.
- `release-authority` agents (e.g. `release-manager`, `autonomous-project-executor`) are
  the only ones that actually merge/tag a release, and only after every other gate passed.
- `planning` agents (e.g. `shabi-conductor`, `solution-architect`, `agent-system-architect`,
  `knowledge-architect`, `product`) decide scope/approach before implementation starts.

## README.md requirements

Must be real documentation (not "see agent.yaml"), with these `##` sections: Mission,
When this agent is selected, When it is NOT selected, Expertise, Responsibilities, Inputs,
Outputs, Tool usage, Collaboration & handoffs, Quality expectations, Examples.
`shabi audit` rejects a README under ~200 characters as skeleton-like.

## Adding a new Agent

See `docs/CONTRIBUTING_CAPABILITIES.md` for the full process. In short: write
`agents/<id>/agent.yaml` + `README.md`, add `<id>` to `agents/registry.yaml`, add a
trigger to `conductor/routing-rules.yaml` if it should be routed automatically, then run
`shabi audit` and `pytest`.
