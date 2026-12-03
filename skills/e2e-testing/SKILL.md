# e2e-testing

## Purpose
End-to-end testing exists to validate a complete, realistic user journey through the whole system — UI (or the real client-facing entry point) through backend logic through the database and back — simulating exactly what an actual user does from start to finish. It catches issues that only appear when every layer is exercised together in sequence, which individually-passing unit and integration tests cannot reveal.

## When to use
Use this before release-gating a user-facing feature or workflow, when validating a multi-step business process (signup, configure, place an order, receive confirmation, see it reflected in reports), when the individual pieces are tested but the full journey has never been walked end to end, and as input to release-validation sign-off on critical paths.

## When not to use
Do not use this for a single component or integration point in isolation — that is integration-testing. Do not use this to exhaustively enumerate input edge cases — that is boundary-testing/negative-testing; e2e-testing uses realistic representative data for the journey, not edge values, though an edge case can be embedded in a scenario if it sits on the real critical path. Do not use this as a substitute for browser-verification when the need is specifically capturing real browser console/network evidence for a UI-only change with no meaningful backend journey; in practice e2e-testing often uses browser-verification's techniques as its UI-driving mechanism.

## Triggers
"does the whole flow work", "user journey", "from signup to X", "walk through the feature as a real user would", multi-step workflow changes, before release for a critical business path, or "does data entered in the UI actually end up correct in the report/DB."

## Required context
A defined critical user journey as a sequence of real user actions, test account/tenant credentials for a realistic environment, access to inspect backend/DB state after each step (not just the UI's confirmation message), and knowledge of what "correct" looks like at each layer — UI display, API response, DB record, downstream report.

## Procedure
1. Define the exact journey as a sequence of real user actions from entry point to final observable outcome.
2. Execute each step the way a user would — via the UI if user-facing, or via the actual client-facing API if headless — not by calling internal service methods directly.
3. After each meaningful step, verify state at the layer(s) that matter: does the UI show the expected result, does the underlying DB record reflect it correctly, does a downstream consumer eventually reflect it.
4. Never stop at "the UI showed a success message" — independently query the database or downstream system to confirm the success message wasn't a lie.
5. Include at least one realistic failure or retry point in the journey if the real feature has one, to confirm it is handled and not just the happy path.
6. Run the full journey in a realistic environment (staging with production-like data volume/config), since some e2e issues appear only with realistic data such as existing duplicate records or larger pagination.
7. Capture evidence at each step (screenshot, log, DB query result) so the journey is independently reproducible afterward.

## Decision rules
If the UI reports success but the corresponding DB write cannot be independently confirmed, treat the journey as failed or unverified, not passed. If a step depends on an async process (email, background job, webhook), wait for and verify actual completion rather than assuming it happened because no error was shown. If the journey crosses multiple systems' ownership boundaries, require evidence from each system's own source of truth, not just the initiating system's confirmation. If the journey was only ever tested against empty/fresh test data, treat it as unverified for realistic conditions and state that gap explicitly.

## Validation
Produce a step-by-step evidence trail: a screenshot or captured response at each user action, followed immediately by an independent DB query or downstream-system check confirming the expected state, for every step where data changes hands between layers.

## Failure modes and recovery
Considering the journey "passed" because the final screen showed success, without checking that the underlying record actually exists correctly — recover by always adding a DB/backend verification step right after any UI success indicator, and treating a mismatch as the real result. A journey tested only against a clean empty database that breaks in the real environment due to an unhandled duplicate/existing-record case — recover by re-running the journey against a copy of realistic data or a staging environment seeded to resemble production.

## Evidence Requirements
Never accept "the UI showed success" alone as proof — independently confirm the backend/DB state. Never accept "the happy path worked once" as proof the journey is reliable — re-run at least once, and include a realistic failure or edge point if one exists in the real feature. Never accept "no errors in the console" as proof the business outcome (an order, a payment, a report row) is actually correct — check the actual data.

## Outputs
A documented step-by-step journey script with expected vs. actual result per step, evidence artifacts per step (screenshots, DB query outputs, logs), a pass/fail verdict per journey with unverified/assumed steps explicitly called out, and defects tied to the specific step where they occurred.

## Anti-patterns
Treating a UI success toast as the end of verification instead of the start of a DB check. Testing only against a pristine empty environment that doesn't resemble production data shape. Skipping the async/background parts of a journey because they're inconvenient to wait for. Running the journey once and generalizing to "it always works." Substituting a bundle of isolated integration tests for a genuine sequential walk of the real journey — passing tests for each step don't guarantee the sequence as a whole works.

## Examples
A "place order and receive email confirmation" journey: the tester creates an order via the real UI, sees the on-screen success message, then independently queries the orders table to confirm the row exists with correct totals and status, checks the outbox/log for the confirmation email actually being queued and sent, and finally confirms the order appears in the nightly reporting export — catching a bug where the order saved correctly but the report export's join silently excluded it due to a null foreign key. In a second case, a notification-settings journey in an Android app is walked from the settings UI through to an actual triggered notification, confirming the new setting was both saved to local storage and actually altered runtime TTS behavior, not just that the settings screen displayed the new toggle state.
