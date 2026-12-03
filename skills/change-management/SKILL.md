# change-management

## Purpose

This skill exists to make sure a change is scoped, communicated, and reversible *before* it lands — not discovered to be risky after it's already deployed. It covers scoping the blast radius of a change, communicating its impact to the people who need to know, planning how to roll it back if it goes wrong, and deciding whether it needs a staged rollout rather than an all-at-once flip. Where `release-gating` checks whether a release is ready to ship right now, change-management is upstream of that: it shapes *how* the change is designed and sequenced so that gating even has good options to check against.

## When to use

- Before making any change with a blast radius bigger than the immediate file being edited: shared components, database schema, public APIs, permissions/config, or anything touching multiple consumers.
- When a change cannot be trivially reverted (data migrations, irreversible deletes, third-party integrations with side effects) and a rollback plan needs to exist up front.
- When a change affects other teams, other services, or end users in a way that needs advance communication (breaking API change, deprecation, downtime).
- When deciding whether a change should roll out to everyone at once or in stages (feature flag, canary, percentage rollout, phased tenant rollout).

## When not to use

- Do not use this to perform the pre-release checklist itself (tests, changelog, sign-offs) — that's `release-gating`, which consumes this skill's rollback/staging plan as an input.
- Do not use this for reviewing SQL/schema safety mechanics in depth — that's `database-change-review`; use change-management for the broader "who is affected and how do we communicate/roll back" framing around a DB change.
- Do not use this for scoping a large task into subtasks for implementation planning — that's `task-decomposition`.
- Do not use this for identifying what could go wrong technically in a specific change — that's `risk-analysis`, which this skill draws on as an input to the rollback plan.

## Triggers

Keywords and situations: "this affects other teams", "breaking change", "who do we need to tell", "how do we roll this back", "feature flag rollout", "staged rollout", "canary", "deprecation notice", "migration plan", "blast radius", "downstream consumers", "config change across environments", "irreversible", "point of no return".

## Required context

- The full list of consumers/dependents of what's being changed (other services, other teams, public API clients, end users, downstream reports) — not just the immediate caller in the codebase.
- Whether the change is reversible, and if not, what the actual recovery path is (restore from backup, compensating change, manual data fix).
- The environments the change will pass through (dev/staging/prod, or per-tenant environments) and whether a staged/canary path is available in this project's infrastructure.
- Who the stakeholders are for communication purposes (other engineers, ops, support, customers) and what channel/lead time they need.

## Procedure

1. **Scope the blast radius.** List every consumer of the thing being changed: internal callers, other services, public API clients, scheduled jobs, reports, other tenants. A change that looks local (one function signature) may have a wide blast radius (every caller across the codebase, or every external integration using that endpoint).
2. **Classify reversibility.** Is this change trivially revertable (a code deploy rollback) or does it have side effects that persist even after code is reverted (data written, emails sent, external API calls made, schema altered)? Irreversible or hard-to-reverse changes need a rollback plan written *before* the change ships, not improvised after.
3. **Write the rollback plan concretely.** Not "we'll revert the commit" — specify: what state needs to be restored (data, config, schema), how long that takes, whether it can be done without data loss, and who is authorized to trigger it.
4. **Decide on staged vs. all-at-once rollout.** For anything with meaningful blast radius or uncertainty, prefer a staged path: feature flag off by default, canary to a small percentage or single tenant, monitor, then expand. Reserve all-at-once for genuinely low-risk, easily-revertible changes.
5. **Plan the communication.** Identify who needs to know before the change ships (breaking API consumers, ops on-call, support team expecting user questions) versus who only needs to know after (general changelog readership). Match lead time to impact — a breaking API change needs advance notice with a migration window, not a same-day heads-up.
6. **Define the monitoring signal for staged rollout.** What specific metric or behavior will confirm the staged step is safe to expand (error rate, specific log pattern, a manual smoke check) — a staged rollout without a defined go/no-go signal is just a slower all-at-once rollout with extra steps.
7. **Confirm the point of no return, if any.** Some changes have a step past which rollback is no longer possible (e.g., a destructive migration that drops a column after backfill). Identify that step explicitly and make sure everyone agrees it's acceptable before crossing it.
8. **Hand off to `release-gating`** with the rollback plan and staging plan as concrete inputs to that skill's checklist, rather than leaving them implicit.

## Decision rules

- If the change touches a shared component, public API, database schema, or config used by more than one consumer, then a blast-radius scoping step is mandatory before proceeding, even if the code diff itself looks small.
- If a change cannot be cleanly reverted by rolling back code alone (data mutation, external side effects, irreversible deletion), then a written rollback plan is required before the change ships — "we'll figure it out if it breaks" is not an acceptable plan.
- If the blast radius includes external consumers (other teams' services, public API clients, customers), then advance communication with adequate lead time is required, not a same-day notice — the lead time should scale with how hard the change is for them to react to.
- If uncertainty about production behavior is high (new code path, first time touching this system, unfamiliar failure modes), then prefer a staged rollout with a defined monitoring signal over an all-at-once deploy, even if the change is technically revertible.
- If a change has a genuine point of no return, then that step must be called out explicitly and confirmed acceptable in advance — it should never be crossed as a side effect of an otherwise-routine deploy step.

## Validation

- Actually search the codebase/infra for callers/consumers of the changed interface rather than relying on memory of who uses it — an unexpected caller is a common way blast-radius scoping fails.
- Confirm the rollback plan by asking "if this fails five minutes after deploy, what specifically do we do, and how long does it take" — if the answer is vague, the plan isn't done yet.
- Confirm the staged-rollout monitoring signal is something that can actually be observed with current tooling (a real dashboard/log query), not a hypothetical metric that doesn't exist yet.
- Confirm the communication actually reached the intended audience through a real channel (message sent, doc updated, ticket linked) rather than assuming "someone will mention it."

## Failure modes and recovery

- **Blast radius under-scoped because only in-repo callers were checked.** Recovery: also check external API consumers, scheduled jobs, and downstream reports/exports that may depend on the changed behavior without appearing as a code-level caller.
- **Rollback plan assumes code revert alone is sufficient, but data was already mutated.** Recovery: identify persisted side effects (writes, sent messages, external calls) up front and plan a compensating action for each, not just a code rollback.
- **Staged rollout has no defined success signal, so it silently proceeds to 100% on a timer regardless of health.** Recovery: gate each rollout stage on an explicit, checked signal, not just elapsed time.
- **Communication sent too late for external consumers to react (e.g., breaking API change announced the day it ships).** Recovery: scale lead time to the consumer's realistic reaction time, and if that lead time has already passed, delay the change rather than shipping without adequate notice.

## Evidence Requirements

Never accept "should be fine, nothing else uses this" as blast-radius scoping. Required evidence: (1) an actual list of consumers found via search/grep or infra inspection, not a memory-based guess, (2) explicit reversibility classification with the specific recovery steps if not trivially revertible, (3) the actual rollout mechanism used (flag name, canary percentage, tenant list) and its monitoring signal, (4) confirmation of who was notified, when, and through what channel for any externally-visible change.

## Outputs

- A blast-radius map: what/who is affected, with evidence of how that list was derived.
- A written rollback plan: trigger condition, concrete recovery steps, estimated time, who is authorized.
- A rollout plan: staged vs. all-at-once, with stages, percentages/targets, and the specific go/no-go signal per stage.
- A communication plan: audience list, message, channel, and lead time, with confirmation of delivery.

## Anti-patterns

- Writing "we can always roll back" without checking whether the change has non-code side effects that survive a code rollback.
- Scoping blast radius from memory ("I don't think anyone else uses this") instead of actually searching for consumers.
- Rolling out a change to 100% of users/tenants immediately because staging it "felt like overkill," for a change with real uncertainty.
- Announcing a breaking change the same day it ships, leaving consumers no time to adapt.
- Treating a staged rollout as complete once time has passed, without ever checking the defined health signal.

## Examples

**Example 1 — changing a shared API response field.** A field `status` changes from a string enum to an object with more detail. Blast-radius scoping finds two internal services and one external partner integration consuming this endpoint. Decision: this is a breaking change for the external partner; plan is to add the new field alongside the old one (non-breaking), notify the partner of the new field's availability, and only remove the old field in a later, separately-communicated release once the partner confirms migration — not a same-release swap.

**Example 2 — irreversible data cleanup migration.** A migration permanently deletes soft-deleted records older than two years to reduce table size. This is irreversible past execution. Plan: take a verified backup/export of the exact rows to be deleted before running, run in a transaction with a dry-run count check first, and get explicit sign-off on the point-of-no-return step (the actual delete) separately from the earlier discovery/backup steps, per `database-change-review` mechanics for the technical side.
