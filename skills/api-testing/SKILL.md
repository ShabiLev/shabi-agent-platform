# api-testing

## Purpose
Api-testing exists to validate that an API actually behaves the way its contract says it does — correct status codes, correct response schema, correct error payloads on failure, correct auth enforcement, and correct behavior under retried/duplicate requests — by actually calling it, not by reading the implementation and assuming it matches. It is the execution counterpart to test-design's planning: test-design says what should be checked, api-testing performs the checks at the HTTP/contract level (curl/Postman-level manual calls are appropriate here; deep automated collection tooling belongs to the separate api-postman-automation skill).

## When to use
- A new or changed API endpoint needs its contract verified: status codes, response shape, headers, error format.
- Validating auth/authorization enforcement on an endpoint (does it actually reject unauthenticated/unauthorized calls, not just in code review but in an actual call).
- Checking idempotency/retry behavior of an endpoint by actually sending duplicate requests and inspecting the resulting state.
- Verifying integration points between services at the API boundary (one service's client against another's actual running API), as opposed to full user-journey testing.
- Confirming a bug fix at the API level by reproducing the original failing request and the now-passing one.

## When not to use
- Full user-journey validation through a UI that happens to call APIs underneath — that's e2e-testing.
- Formal, versioned contract/schema compatibility checks between producer and consumer over time — that's contract-testing, a more structured, longer-lived discipline than one-off request validation.
- Building reusable, maintained Postman/Newman collections and CI-integrated API test suites — that's api-postman-automation; this skill covers the manual/ad hoc validation methodology, not the tooling automation layer.
- Deciding what to test in the first place — that's test-design; this skill executes against an existing or freshly-designed matrix.
- Multi-service, multi-step workflow validation spanning several APIs in sequence to prove a business process — that's integration-testing.

## Triggers
"test this endpoint", "curl it", "check the API response", "verify the status code", "does this return the right error", "check auth on this route", "hit the API with", "Postman", "call the API and check", "verify the payload shape", "does this endpoint handle bad input correctly", any request to manually validate a specific request/response pair.

## Required context
- The endpoint's contract: method, path, required headers (auth, content-type), request schema, expected response schema per status code — from actual API docs/OpenAPI spec/source code, not assumption.
- A way to actually call the endpoint (base URL for the target environment, valid auth credentials/tokens for at least one authorized role, and ideally one unauthorized/wrong-role credential to test rejection).
- Known error conditions the endpoint is supposed to handle (validation rules, rate limits, conflict conditions) so negative cases can be constructed precisely rather than by trial and error.
- Whether the environment being tested is safe to write to (dev/staging) or requires read-only/dry-run caution (production) — coordinate with risk-analysis before issuing any state-changing call against production.

## Procedure
1. Confirm the endpoint's documented contract before calling it: method, path, required/optional parameters, auth requirement, and the expected response shape for success and for each documented error condition.
2. Issue the baseline positive call with valid, realistic data and valid auth; verify the actual status code matches what's documented/expected (not just "some 2xx"), and validate the response body against the expected schema field-by-field, not just eyeballing that it "looks like JSON."
3. Verify headers relevant to the contract: content-type, pagination headers, rate-limit headers, caching headers, and any custom headers the contract specifies.
4. Test authentication enforcement explicitly: call with no auth token and confirm the specific expected rejection (typically 401), and call with a valid-but-wrong-role/wrong-tenant token and confirm authorization rejection (typically 403) rather than assuming these are handled because "there's a decorator in the code."
5. Test negative/validation paths from the test-design matrix: missing required fields, wrong types, out-of-range values, malformed payloads (invalid JSON, wrong content-type) — confirm each produces the specific documented error status and a response body that identifies the actual problem, not a generic 500.
6. Test boundary values at the API level: minimum/maximum accepted values for any bounded field, empty collections, and pagination edges (first page, last page, page beyond available data).
7. Test idempotency/duplicate-request behavior where relevant: send the same request (same idempotency key if the API supports one, or the same natural payload) twice and confirm the resulting state has no unintended duplication, and that the second response is either identical to the first or a well-defined conflict response.
8. Test conflict/race conditions where feasible: e.g., two near-simultaneous requests attempting to modify the same resource — confirm the API's documented conflict-handling behavior (optimistic locking error, last-write-wins, or rejection) actually occurs rather than silent data corruption.
9. Check error-response consistency across the endpoint's failure modes: same structure/shape for all documented error types (error code, message, correlation id if applicable), not a different ad hoc shape per failure path.
10. Record every request actually sent and every response actually received (or a faithful summary) as the evidence artifact — a verification claim without the actual request/response pair is not verification.

## Decision rules
- If auth enforcement cannot be confirmed by an actual unauthenticated/wrong-role call in this environment, do not claim it was verified — state explicitly that only code-level review was possible and flag the gap.
- If the target environment is production, do not send state-changing (write/delete) test calls without explicit confirmation this is safe or without using a designated safe test tenant/record — default to read-only verification or a staging environment instead.
- If the response schema is undocumented, derive the expected schema from the actual source code/type definitions first (or use current-documentation if it's a third-party API) rather than testing against a guessed shape.
- If a negative case returns a 500 instead of an expected 4xx, treat this as a defect to report, not as "the negative case passed because it failed" — an unhandled-exception response is itself a bug.
- If idempotency behavior is undefined by the contract but the operation has real-world duplicate-risk (payment, email, order creation), flag the gap explicitly rather than assuming duplicate calls are handled safely.

## Validation
- Every claimed-tested status code was actually observed in a real response, not inferred from the code.
- The response body for both success and at least one error case was checked against the expected schema field-by-field (types, required fields present, no unexpected leakage of internal fields).
- Auth rejection was demonstrated with an actual unauthenticated and, where feasible, wrong-role call — not assumed from middleware presence in code.
- Idempotency claims are backed by an actual duplicate call and inspection of resulting state (e.g., row count unchanged, no duplicate record).
- Any defect found (wrong status code, leaking internal error detail, missing validation) is reported as a specific, reproducible request/response pair, not a vague impression.

## Failure modes and recovery
- **Only the happy path was actually called; negative/auth cases were "reasoned about" from code instead of executed**: gives false confidence since code review often misses runtime reality (misconfigured middleware order, environment-specific auth bypass). Recovery: go back and actually issue the missing calls before reporting completion.
- **Response schema not actually validated field-by-field, just visually skimmed**: a subtly wrong field name or type passes unnoticed. Recovery: diff the actual response against the documented/expected schema explicitly, field by field.
- **State-changing test call issued against production without a safe test record/tenant**: creates real data pollution or triggers real side effects (real email sent, real charge attempted). Recovery: immediately assess actual impact via risk-analysis, clean up/reverse if possible, and use a designated test tenant or staging environment going forward.
- **Idempotency assumed rather than tested for a payment/notification endpoint**: a retry-related duplicate charge/email is discovered only in production. Recovery: add an explicit duplicate-request test to the matrix and verify actual current behavior before further changes.
- **Error-shape inconsistency missed because only one error case was tested**: different failure paths return incompatible shapes, breaking client error-handling. Recovery: test at least one case per distinct failure category and compare shapes explicitly.

## Evidence Requirements
- The actual request sent (method, path, headers, body) and the actual response received (status, headers, body) for each case claimed as tested — not a paraphrase of expected behavior.
- Explicit confirmation of which cases were executed via a live call versus reasoned from source code, with the gap flagged if a live call wasn't possible.
- For schema validation, the specific fields checked and confirmation they matched (or the specific mismatch found).
- For idempotency/concurrency claims, the actual resulting state (e.g., record count before and after the duplicate call).
- Defects found must include the exact reproducing request, not a general description ("sometimes returns wrong data").

## Outputs
- A record of each request/response pair tested, organized by case category (matching test-design's matrix categories where one exists).
- A list of confirmed-passing behaviors and a separate list of defects found, each with a reproducing request.
- Explicit notes on any case that could not be executed live (e.g., production write-safety concerns) and why.
- Recommendations for cases needing follow-up in api-postman-automation (if this should become a maintained regression suite) or contract-testing (if producer/consumer schema compatibility needs formal tracking).

## Anti-patterns
- Declaring an endpoint "tested" after only calling it once with valid data — the negative, boundary, and auth paths are where real defects live.
- Testing against production with state-changing calls and no designated safe test tenant/record — pollutes real data or triggers real side effects.
- Eyeballing a JSON response instead of checking it field-by-field against the documented/expected schema — subtle shape mismatches slip through.
- Assuming auth/authorization works because middleware exists in the code, without an actual unauthenticated or wrong-role call to confirm it at runtime.
- Reporting "looks correct" without including the actual request and response used — unverifiable and not reproducible by anyone reviewing later.

## Examples
**Example 1 — Validating a new `POST /orders` endpoint.** Positive: valid tenant/customer/items with valid auth token returns 201 with an order id and matches the documented response schema. Auth: same call with no `Authorization` header returns 401 with the documented error shape; same call with a token belonging to a different tenant returns 403, confirming tenant isolation is enforced at the API layer, not just in the UI. Negative: omit required `items` field, expect 400 with a field-specific error message naming `items`. Boundary: submit an item quantity of 0 (expect rejection per business rule) and the documented maximum quantity plus one (expect rejection). Idempotency: resend the exact same request with the same idempotency header/key and confirm the second response returns the same order id rather than creating a second order — verified by checking the actual order count in the datastore before and after.

**Example 2 — Validating a Datadog-style webhook receiver endpoint used for monitor alerts.** Positive: send a well-formed alert payload matching the documented schema and confirm 200 plus the expected downstream effect (e.g., a log entry or forwarded notification) actually occurred. Negative: send a payload with a missing required `alert_id` field and confirm a 400 with a specific error rather than a 500; send a payload with an invalid signature/auth token (if the webhook is authenticated) and confirm rejection. Idempotency: resend the identical alert payload (simulating the sender's at-least-once delivery guarantee) and confirm the receiver does not duplicate the downstream effect (e.g., does not send a duplicate notification) — checked by inspecting the actual count of downstream effects triggered, not just the HTTP response code.
