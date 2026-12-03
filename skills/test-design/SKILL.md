# test-design

## Purpose
Test-design exists to convert a requirement or change into a proportionate, structured test matrix — positive, negative, boundary, and regression cases mapped explicitly back to requirements — so that test effort is neither wasted on trivial low-risk paths nor thin on the areas that actually matter. It is the planning layer that sits between risk-analysis (which says how much scrutiny is warranted) and the execution skills that actually run tests (api-testing, exploratory-testing, e2e-testing, boundary-testing, negative-testing, etc.). Without deliberate test design, coverage tends to cluster entirely around the happy path the author already tested manually while building the feature, leaving negative and boundary cases undiscovered until production.

## When to use
- A new feature, endpoint, or UI flow needs a test plan before or alongside implementation.
- A bug fix needs regression tests added so the same defect class can't silently reappear.
- Someone asks "what should we test for this" / "are we covering this well enough" / "build a test matrix."
- Risk-analysis has flagged a change as medium+ risk and test depth needs to be scaled up accordingly.
- Existing test coverage for an area is being audited or extended ahead of a release.

## When not to use
- Actually executing API calls against a running system to validate contract behavior — that's api-testing (this skill plans what to check; api-testing/integration-testing/e2e-testing do the checking).
- Unscripted, exploratory investigation without a predefined case list — that's exploratory-testing, a deliberately different (and complementary) methodology.
- Determining whether a change is risky enough to need extensive testing in the first place — that's risk-analysis's call, which this skill should consume as an input, not redecide.
- Assessing existing automated test coverage gaps across a codebase as a standalone audit — that's test-coverage-analysis, a broader-scope skill than designing tests for one change.

## Triggers
"test plan", "test cases", "test matrix", "what should we test", "coverage for this feature", "positive and negative tests", "boundary cases", "edge cases", "regression tests", "acceptance criteria to tests", "before we ship this", any request to review or produce QA plans for a feature/bugfix.

## Required context
- The requirement or change itself, stated concretely: acceptance criteria, the diff/PR, or the ticket description — vague requirements must be clarified or explicitly flagged as assumptions before a matrix is built on top of them.
- The risk tier of the change (from risk-analysis, if available) — this determines how deep the matrix needs to go; a low-risk cosmetic change and a payment-flow change do not deserve the same test investment.
- Existing test coverage in the area, so new tests fill actual gaps rather than duplicating what's already covered elsewhere.
- The system's actual input constraints (field types, min/max lengths, required/optional, valid enums) — read the validation code/schema rather than guessing boundaries.
- Known prior bugs/regressions in this area, since those defect classes deserve an explicit regression case each.

## Procedure
1. Extract every distinct requirement/acceptance criterion from the request; if any are vague or implicit, state them explicitly as assumptions before building cases on top of them (a test matrix built on a misunderstood requirement tests the wrong thing).
2. For each requirement, write at least one positive case: the intended, valid, expected-to-succeed scenario, using realistic representative data rather than trivial placeholder data.
3. For each requirement, derive negative cases: invalid input, missing required fields, wrong types, unauthorized access attempts, disallowed state transitions — anything that should be rejected, and specify the expected rejection behavior (specific error/status), not just "should fail."
4. For each input with a bound (length, numeric range, date range, collection size, rate limit), derive boundary cases: the minimum valid value, just below minimum (invalid), the maximum valid value, just above maximum (invalid), and zero/empty where applicable. Do not skip boundaries just because the "normal" middle-of-range case passes.
5. For each area with a known prior defect (from bug history, changelog, or explicit prior incident), add an explicit regression case reproducing the original failure condition, so a future change can't silently reintroduce it.
6. Consider state and sequencing: does order of operations matter (e.g., must item exist before it can be updated, must session be active before an action is allowed)? Add cases for out-of-order/invalid-state operations, not just isolated single calls.
7. Consider concurrency/idempotency cases where relevant (duplicate submission, simultaneous conflicting updates) if the underlying feature has any retry, race, or double-submit exposure — coordinate with backend-development/api-testing on mechanism.
8. Map every case back to the requirement or acceptance criterion it verifies — a matrix where a reviewer can't tell which requirement a case proves is not actually traceable.
9. Scale the total matrix depth to the risk tier: a low-risk cosmetic change may need only a handful of cases; a payment, auth, or data-migration change needs the full positive/negative/boundary/regression/concurrency spread and should be reviewed against risk-analysis's stated tier before being called sufficient.
10. Flag which cases are candidates for automation versus one-off manual/exploratory verification, and hand off execution to the appropriate skill (api-testing for API-level checks, e2e-testing for full user flows, exploratory-testing for anything not well captured by scripted cases).

## Decision rules
- If a requirement has no stated acceptance criterion, do not invent one silently and test against it as if given — state it as an assumption and flag it for confirmation.
- If an input field has a documented or coded boundary (e.g., max 255 chars, must be positive integer), always include the boundary and one-past-boundary cases — skipping these is the single most common test-design gap.
- If the change is risk-tier low (per risk-analysis) and purely cosmetic, a lightweight matrix (positive + a couple of obvious negatives) is proportionate; do not over-invest matrix depth where the blast radius is trivial.
- If the change is risk-tier medium/high (auth, payment, data integrity, multi-tenant), the matrix must include negative, boundary, and at least one concurrency/idempotency case, and should be reviewed rather than shipped on a partial matrix.
- If a bug is being fixed, always add the specific regression case for that bug before considering the fix's test plan complete — a fix without a regression test is unverified against recurrence.

## Validation
- Every stated acceptance criterion has at least one mapped test case, and every test case maps to a stated criterion or explicit rationale (no orphan cases with unclear purpose).
- Boundary values used in the matrix were derived from the actual coded/schema constraint, not guessed (e.g., confirm the real max-length value in code, don't assume "255" by convention).
- At least one negative case exists per input that has a validation rule, and its expected rejection is specific (status/error code), not just "should error."
- The matrix depth is proportionate to the stated or inferred risk tier — a reviewer should be able to see why a payment flow has ten cases and a label-text change has two.
- If regression history exists for this area, the matrix explicitly names the prior defect each regression case guards against.

## Failure modes and recovery
- **Matrix only covers the happy path**: built quickly during feature development, mirrors exactly what the author already manually clicked through. Recovery: explicitly run through steps 3-4 (negative, boundary) before considering the matrix complete — do not stop at the first passing case.
- **Boundaries guessed instead of read from code**: test uses "999999" as a large number when the actual schema limit is 1000, missing the real edge. Recovery: go back to the actual validation/schema definition and re-derive boundaries.
- **Test matrix disproportionate to risk** — either wildly over-built for a trivial change (wasted effort) or thin for a high-risk change (dangerous gap). Recovery: re-check against risk-analysis's tier and adjust depth explicitly, stating the reasoning.
- **No regression case added after a bug fix**: the same defect resurfaces in a later refactor because nothing guarded against it. Recovery: retroactively add the regression case referencing the original bug/incident.
- **Cases not mapped to requirements**: a large case list exists but no one can tell what it actually proves. Recovery: annotate each case with the requirement/criterion it verifies; remove or merge cases that don't map to anything.

## Evidence Requirements
- A written matrix listing each case with its category (positive/negative/boundary/regression/concurrency), input, expected result, and the requirement it maps to.
- For boundary cases, the actual source of the boundary value (file/line or schema reference), not an assumed number.
- For regression cases, a reference to the specific prior defect/incident being guarded against.
- An explicit statement of matrix depth versus risk tier, so a reviewer can judge proportionality rather than just trusting the count of cases.
- Never claim "comprehensive coverage" without the matrix actually being shown — coverage claims require the artifact, not just an assertion.

## Outputs
- A structured test matrix (table or list) with case id, category, input/setup, expected result, and requirement mapping.
- Explicit assumptions list for any ambiguous/missing acceptance criteria.
- A depth justification tied to risk tier.
- Handoff notes indicating which cases should be automated (and via which skill/tooling) versus exercised manually/exploratorily.

## Anti-patterns
- Building the matrix only from the happy-path scenarios the developer already manually verified — the exact set of things least likely to contain the real bug.
- Guessing boundary values instead of reading the actual validation/schema constraint — produces cases that don't actually probe the real edge.
- Applying the same matrix depth to every change regardless of risk — wastes effort on trivial changes and under-protects risky ones.
- Writing cases with vague expected results ("should work", "should fail") instead of specific, checkable outcomes (exact status code, exact error message, exact resulting state).
- Skipping a regression case when fixing a bug — leaves the exact defect class free to reappear silently in a future change.

## Examples
**Example 1 — Test matrix for a "change password" endpoint.** Positive: valid current password + valid new password meeting policy succeeds. Negative: wrong current password rejected with 401/specific error; new password not meeting policy (too short, no complexity) rejected with a field-specific error; missing required field rejected with 400. Boundary: new password exactly at minimum length succeeds; one character below minimum fails; new password at maximum allowed length succeeds; one character over fails. Regression: if a prior bug allowed reusing the current password as the "new" password, add an explicit case asserting that is now rejected. Concurrency: two simultaneous password-change requests for the same account — verify the second either fails cleanly against a stale session token or the first change's session is properly invalidated, not left in an inconsistent state.

**Example 2 — Test matrix for a MongoDB tenant-scoped export script (CSV of orders for a date range).** Positive: valid tenant + valid date range returns exactly the expected order count for a known tenant (cross-checked against a direct count query). Negative: nonexistent tenant id returns an explicit "no such tenant" result, not an empty-but-silently-wrong export; invalid date range (start after end) rejected before querying. Boundary: date range of exactly one day; date range spanning exactly the full available data window; empty result set (tenant exists but has zero orders in range) produces a correctly-headers-only CSV, not an error. Regression: if a prior bug caused another tenant's orders to leak into the export due to a missing tenant filter on a joined collection, add an explicit case verifying strict tenant isolation across all joined collections, not just the primary one.
