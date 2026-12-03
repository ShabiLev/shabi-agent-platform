# ADR: v0.4.0 architecture (verified agent runtime and governance)

Status: accepted for v0.4.0 (IMPLEMENTED_NOT_VERIFIED until an independent review). Requirement: P1-B-05.

## Context

v0.3.0 was a registry-driven conductor: a task is classified, composed into agents, skills, tools and a workflow, and ends in
evidence and gates. v0.4.0 has to add real execution, third-party tool governance, a skill hub, domain packs, an artifact engine,
observability and a readiness story without turning the platform into several systems. The existing principles are fixed
(see `docs/ARCHITECTURE.md`, "Architecture invariants"): registries are the runtime, project behavior lives in `.shabi/project.yaml`,
capabilities stay central, evidence is mandatory, FlowProof stays independent, and implementation and approval stay separate.

## Decision

Extend the existing central platform; do not fork it and do not add a parallel one.

* New capabilities are registered data (agents, skills, tools, workflows, policies, commands, packs). Generic runtime mechanisms live in
  `src/shabi_platform/`; a vendor tool is added or removed through registry YAML only, never through vendor-specific Python branches.
* Third-party code and content are governed by trust tiers, pinned versions, fingerprints and a broker (`governance.py`); anything
  unverified is labelled `NOT_VERIFIED` and never routed by default.
* Execution is real but conservative: `shabi run` is PLAN_ONLY or NOT_CONNECTED without a provider; `EXECUTED_VERIFIED` needs an
  operator-trusted tree (`execution/`). Isolation backends are interfaces until a container engine exists (blocked: B1).
* Completion claims are bound to evidence and an independent reviewer; the release gate reads recorded verdicts and never computes one.
* Release progress is tracked in one machine-readable backlog (`docs/release/v0.4.0/backlog.yaml`). The traceability matrix, the
  BLOCKED_EXTERNAL index and the gap matrix (`GAP_MATRIX.yaml`) are generated from it and checked for drift by tests.

## Alternatives considered

| Option | Why not |
|---|---|
| A second platform or per-harness runtime | Duplicates registries and governance; two sources of truth for what an agent may do. |
| Vendor integrations coded into routing | Violates "registries are the runtime"; every new tool would need a Python change and review. |
| Adopt an upstream conductor or skill suite wholesale | Creates a second conductor and imports conflicting rules; upstream skills are inspected, quarantined and extended instead. |
| Rewrite around a framework | Large, unverifiable change that would break existing CLI behavior and user data. |
| Trust self-reported agent output as completion | Cannot be told apart from fabricated evidence; completion requires resolvable, content-addressed evidence. |

## Consequences

* Statuses are honest: most requirements are `IMPLEMENTED_NOT_VERIFIED` until an independent review round, and several are
  `BLOCKED_EXTERNAL` on prerequisites outside this repository (container engine, live sessions, credentials, owner decisions,
  independent review, hosted CI). See `docs/release/v0.4.0/BLOCKED_EXTERNAL.md`.
* More configuration surface (YAML registries, schemas, policies) to keep consistent; `shabi audit`, `shabi validate` and the docs
  consistency tests are the guard.
* Optional external tools stay candidates: disclosed, disabled and not routed by default, so a missing pilot never weakens a mandatory outcome.
* The gap matrix (`docs/release/v0.4.0/GAP_MATRIX.yaml`) is the machine-readable list of what is still open.
