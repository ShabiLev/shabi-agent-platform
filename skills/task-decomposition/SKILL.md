# task-decomposition

## Purpose
Task decomposition turns a large, ambiguous request into a dependency-ordered set of small, independently verifiable steps. It exists as a reusable capability because most execution failures on complex work are not coding failures — they are planning failures: work started in the wrong order, scope silently expanded mid-flight, or "done" was never defined before work began. A good decomposition lets every downstream skill (risk-analysis, test-design, backend-development, etc.) operate on a scoped unit of work instead of an open-ended goal, and it gives the orchestrating agent or human a checkpoint after every step instead of only at the end.

## When to use
- The request spans multiple files, layers (frontend + backend + data), or systems, and there is no existing plan.
- The request is vague or compound ("add multi-tenant billing", "clean up the reporting pipeline") and needs to be turned into concrete deliverables before anyone can estimate risk or effort.
- Multiple people or agents will touch the same piece of work and need a shared, ordered breakdown to avoid collisions.
- The task has unclear or missing acceptance criteria and decomposition is needed to surface the open questions.
- A previous attempt at the task stalled or produced partial, inconsistent results because it was tackled as one monolithic change.

## When not to use
- The task is already a single, well-scoped change (e.g., "fix this null check", "rename this field") — decomposing it further is pure overhead.
- You are mid-execution on an already-agreed plan and just need to do the next step; re-decomposing wastes time and can cause drift from the agreed scope.
- The ambiguity is about risk or blast radius rather than sequencing — that is risk-analysis's job, not task-decomposition's. Use this skill to define *what* the steps are; use risk-analysis to decide *how carefully* to gate each one.
- The immediate need is to understand current library/framework behavior, not to plan work — that belongs to current-documentation.

## Triggers
"break this down", "plan this out", "where do I start", "this is a big feature", "multi-step", "epic", "migration", "refactor the whole X", "not sure how to sequence this", requests naming more than one subsystem (UI + API + DB), requests with no acceptance criteria stated, requests that read like a paragraph of goals rather than one action.

## Required context
- The original request in the user's own words, including any explicit constraints (deadline, environments, must-not-touch areas).
- The current state of the affected area: existing code structure, existing tests, existing docs, prior related work (git log/history if available).
- Any project adapter facts that bound scope: which environments exist (dev/stage/prod), which changes require review gates, ownership boundaries between teams/services.
- Known non-negotiables: compliance constraints, data sensitivity, backward-compatibility requirements.
- Definition of "done" if one exists already (ticket description, PRD, acceptance criteria); if it does not exist, decomposition must produce one.

## Procedure
1. Restate the goal in one sentence and identify the observable outcome that proves it is achieved (a user-visible behavior, a passing test, a metric). If you cannot state this in one sentence, the request is still two requests — split it before decomposing further.
2. Enumerate every subsystem/layer touched (UI, API, service logic, data model/migration, background jobs, config/secrets, docs, monitoring). For each, note whether it needs *new* work, *modification*, or is *unaffected*.
3. List candidate work items at a granularity where each item can be independently coded, reviewed, and verified in isolation (roughly: a single PR-sized change). Avoid both extremes — "implement the feature" (too coarse) and "add one import statement" (too fine).
4. Build the dependency graph between items: what must exist before another item can be built or tested (e.g., schema change before API change before UI change before e2e test). Identify the critical path.
5. Separate must-do from nice-to-have explicitly. A must-do item is one without which the stated outcome is false or unsafe to ship; a nice-to-have improves quality/DX but can slip to a follow-up without breaking the outcome. Label each item accordingly and get explicit confirmation on borderline items rather than assuming.
6. For each must-do item, define its own local acceptance check (a test, a manual verification step, a log line to observe) so completion isn't judged only at the very end.
7. Identify decision points that need a human or another skill before proceeding — e.g., "this touches auth, hand to security-review before merging", "schema change needs database-change-review". Flag these inline in the plan rather than silently deferring them.
8. Sequence the plan: critical path first, parallelizable items marked as such, risky/uncertain items front-loaded so failure is discovered early rather than after low-risk work is already done.
9. Present the plan with numbered steps, dependencies, and the acceptance check per step, and explicitly call out assumptions made to fill gaps in the original request.
10. Re-decompose only the remaining/blocked portion if execution reveals the plan was wrong — do not silently re-plan the whole thing from scratch, and do not quietly absorb new scope into an existing step without flagging it as scope growth.

## Decision rules
- If a work item cannot be tested or observed independently, merge it with the item that can, or split it differently — untestable steps are a decomposition smell.
- If two subsystems can be built in parallel with no shared interface risk, mark them parallel; if they share a data contract that might change, sequence them and freeze the contract first.
- If the user's request contains an implicit "and" ("add X and also clean up Y"), treat it as two tasks and ask whether both are in scope now, unless the second is trivial (<5 min) and clearly beneficial.
- If acceptance criteria are missing, do not guess silently — draft the criteria as part of the plan output and mark them "proposed, needs confirmation" rather than presenting them as given.
- If a step's risk classification is unclear (e.g., touches production data or auth), route it to risk-analysis before finalizing sequencing — do not assume low risk by default.
- If the task is small enough to finish in one sitting with one clear verification, skip formal decomposition and say so rather than manufacturing steps.
- Separate read-only investigation from editing. Emit investigation steps with `phase: investigate` and `read_only: true` (no write capability of any kind) and edit steps with `phase: edit` and declared `allowed_paths`; an edit step depends on the investigation that scopes it. The persisted-plan validator (`src/shabi_platform/plan_lifecycle.py`) rejects an investigate task that can write and an edit task without declared paths, and the routing output already carries the profile-derived `phases`.

## Validation
- Every must-do item has a stated, checkable acceptance criterion (not "looks right").
- The dependency graph has no cycles and no step depends on a later step.
- Re-reading the plan answers "what does done look like" without needing to reference the original ambiguous request.
- Each step is small enough that if it fails, the failure is attributable to that step alone, not entangled with three others.
- Nice-to-have items are visibly separated from must-do items, not mixed into one flat list.
- The plan was checked against the actual current code/repo state (via reading relevant files), not written purely from the request text.

## Failure modes and recovery
- **Scope creep mid-plan**: new requirements get added to an in-progress step instead of becoming a new step. Recovery: stop, add it as an explicit new item with its own acceptance check, re-sequence if it changes dependencies.
- **False granularity**: steps look separate but actually share hidden state (e.g., two "independent" API endpoints both depend on an unmigrated schema). Recovery: re-examine the dependency graph, insert the missing shared dependency as its own step.
- **Steps too coarse to verify**: "implement backend" as a single item, discovered only at review time to be unreviewable. Recovery: split retroactively along the sub-layer boundaries (data access, business logic, endpoint wiring) and re-baseline what's actually done.
- **Missing acceptance criteria discovered late**: work is "complete" per code but no one agrees what proves it. Recovery: pause implementation, get acceptance criteria confirmed, retrofit tests/checks against the now-clear definition.
- **Decomposition without reading the codebase**: plan invents subsystems that don't exist or misses ones that do. Recovery: re-derive the plan after actually reading the affected files/directories.

## Evidence Requirements
- A written breakdown listing each work item, its dependencies, its must-do/nice-to-have label, and its acceptance check.
- Explicit assumptions section listing anything inferred rather than confirmed.
- For any step claimed complete, a reference to the actual verification performed (test run output, file diff, manual check description) — never mark a step done on the basis that the code "should work."
- If scope changed during execution, a note showing the delta between the original plan and what was actually done, and why.

## Outputs
- A structured, numbered plan with dependency ordering and parallelizable steps marked.
- A must-do vs nice-to-have split.
- Per-step acceptance criteria.
- A list of open questions/assumptions requiring confirmation.
- Flags for steps that require handing off to another skill/gate (risk-analysis, security-review, database-change-review, etc.) before proceeding.

## Anti-patterns
- Writing one giant step ("implement the feature") — defeats the purpose; nothing can be independently verified or reviewed.
- Silently inventing acceptance criteria and presenting them as if the user specified them — hides assumptions and causes late rework.
- Sequencing by convenience (what's easiest to code first) instead of by actual dependency — causes rework when a later step invalidates an earlier one.
- Treating "nice-to-have" items as required by default — inflates scope and delays shipping the actual must-do outcome.
- Re-planning from scratch every time execution hits a snag instead of adjusting only the affected branch of the plan — wastes prior valid work and confuses stakeholders about what changed.

## Examples
**Example 1 — "Add multi-tenant support to the reporting export."** Restate goal: each tenant's MongoDB export must only contain that tenant's orders/customers/receipts, selectable via a tenant parameter. Subsystems touched: data access layer (tenant filter), CLI/entry script (tenant argument), output naming (per-tenant file/sheet), validation (row-count sanity check per tenant). Must-do: tenant filter correctly scopes every collection query; nice-to-have: parallel export of multiple tenants in one run. Dependency order: (1) confirm tenant field exists and is indexed on each collection, (2) add tenant filter to data access functions, (3) wire CLI argument through, (4) update output naming, (5) add row-count validation comparing filtered vs total count, (6) manual QA export for two known tenants and diff results. Flag: touches customer PII export — route to security-review before this ships to production use.

**Example 2 — "Improve the Android app's Bluetooth reliability."** This is compound and vague. Restate as: reduce dropped Bluetooth audio-route connections during active TTS playback. Decompose: (1) reproduce the drop condition and capture logs — this is actually a root-cause-analysis sub-task, not implementation yet, (2) once root cause is identified, scope the fix (retry logic vs. permission timing vs. audio-focus race), (3) implement fix as its own step, (4) mobile-qa-testing pass on physical device with Bluetooth headset, (5) regression check that wired/no-Bluetooth playback still works. Must-do: fix does not regress non-Bluetooth playback. Nice-to-have: user-facing reconnect toast. Flag: needs bluetooth-integration and android-development expertise for step 2-3, mobile-qa-testing for step 4.
