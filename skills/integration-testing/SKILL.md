# integration-testing

## Purpose
Integration testing exists to verify that two or more real components actually interact correctly across a genuine boundary — real API-to-API calls, real database reads/writes, real message queues, real third-party integrations — catching contract mismatches and environment-specific issues that isolated unit tests cannot see, because unit tests typically mock the other side, and a mock can silently drift from what the real counterpart actually does.

## When to use
Use this after unit tests pass for each component individually, when two or more independently-developed or independently-deployed services must work together, when a change touches a contract boundary (API shape, DB schema, message format, third-party API version), or whenever "unit tests pass" needs to be upgraded to "it actually works with the real other side."

## When not to use
Do not use this for a single function or module in isolation — that is unit testing, outside this skill pack. Do not use this for full user-journey testing through a UI (e2e-testing sits above this, at the whole-system level). Do not use this for verifying a documented API schema's shape in isolation from a live counterpart — that narrower, potentially-static check is contract-testing; integration-testing specifically requires exercising the real, running counterpart, not just its documented contract.

## Triggers
"does this actually work with the real API/DB", "integration point", "service A calls service B", "does the mock match reality", a third-party API integration, a microservice boundary, a message-queue producer/consumer pairing, a database migration affecting a shared table, or "unit tests pass but does it work between systems."

## Required context
Which services/components are involved and their real (non-mocked) endpoints or connection strings for a test environment, the contract each side expects, test/staging credentials, the ability to inspect both sides' logs, and knowledge of any known drift between mocks used elsewhere and real behavior.

## Procedure
1. Identify every integration point in the change and confirm which were only ever unit-tested against mocks.
2. Connect to a real or realistic staging instance of each integrated component — do not substitute another mock for this step.
3. Exercise the actual call across the boundary with realistic data and confirm request/response shape matches what each side expects: field names, types, required vs. optional, status codes, error shapes.
4. Verify state changes are visible from the other side — if service A writes to a DB, confirm service B, which reads that DB, actually sees and correctly interprets the new data, not just that the write succeeded.
5. Test failure-mode integration too: what happens when the downstream service is slow, errors, or is unavailable, and whether the caller degrades gracefully.
6. Check both sides' logs for warnings, deprecation notices, or silent fallback behavior a simple pass/fail status would hide.
7. If a mock exists for the equivalent unit test, explicitly diff the mock's shape against the real captured response and flag any drift.

## Decision rules
If a component was only ever tested against a mock, treat its integration status as unverified until a real counterpart test runs, regardless of how green the unit tests are. If the real response includes fields the mock lacked, or omits fields the mock always provided, treat this as contract drift even if the consumer happens to still work today. If the two sides were built or deployed by different teams or at different times, actively rule out version/schema mismatch rather than assuming compatibility. If the integration point touches money, auth, or persistence, require real-environment verification rather than staging-with-fixtures-only.

## Validation
Capture the actual request/response payloads from the real integration run, a query or read-back from the consuming side confirming it correctly received and processed the data, and log excerpts from both sides tied to the same transaction or correlation ID.

## Failure modes and recovery
An "integration test" that still points at a mock server instead of the real service gives false confidence — recover by verifying the test target's host/connection string actually resolves to the real component before trusting results. An integration that works in a clean test environment but relies on a mock elsewhere in CI that has drifted from the real API's current version — recover by periodically re-validating mocks against a live contract snapshot and treating a past "it worked" result as stale after a reasonable interval for volatile third-party APIs.

## Evidence Requirements
Never accept "unit tests pass" as proof the integration works — unit tests isolate from the real counterpart by design. Never accept "the mock always returns success" as evidence of real service behavior. Require an actual captured transaction — request, response, and downstream read-back — against the real or realistic environment.

## Outputs
An integration-point inventory (component pairs, tested vs. mock-only), captured real request/response pairs per integration point, contract-drift findings comparing mock vs. real, read-back confirmation that the consuming side correctly processed real data, and notes on failure-mode behavior across the boundary.

## Anti-patterns
Calling a test "integration testing" when it still points at a mock or stub. Testing only the happy path across the boundary and skipping timeout/error/version-mismatch scenarios. Assuming a schema documented months ago still matches what the real service returns today. Verifying only that a write succeeded without confirming the reading side correctly consumes it. Running the integration test once and treating it as permanently valid for a frequently-changing third-party dependency.

## Examples
A new order-export module unit-tests cleanly against a mocked MongoDB client. Integration testing connects it to a real staging MongoDB instance with production-shaped data and discovers the mock never modeled a legacy field that is sometimes null in real documents, causing a real run to throw where the mocked run never could. In a second case, a service calls a third-party payment gateway's sandbox API; integration testing captures the actual sandbox response and finds the gateway now returns an additional `risk_score` field absent from the unit-test mock. The consuming code ignores unknown fields safely, so this is logged as a contract-drift note rather than a defect, with a recommendation to update the mock so future unit tests better reflect reality.
