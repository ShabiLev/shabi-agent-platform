# negative-testing

## Purpose
Negative testing exists to prove that a system fails correctly, not just that it succeeds on good input. It deliberately feeds invalid, malformed, unauthorized, or otherwise unexpected input and checks for graceful, correct rejection — no crash, no silent data corruption, no security bypass, no misleading success response. It is a distinct discipline from functional testing precisely because most test effort naturally gravitates toward the happy path, leaving failure handling unexamined.

## When to use
Use this after happy-path/functional tests pass, when reviewing input validation logic, authentication/authorization boundaries, API contract enforcement, form validation, or file-upload handling, and before release-gating sign-off on any feature that accepts user or external input.

## When not to use
Do not use this for exact numeric/date/collection-size edges — quantity 0 vs -1 is boundary-testing territory; quantity "abc" or a script-injection payload is negative-testing territory. Do not use this for open-ended, hypothesis-free poking (exploratory-testing). Do not use this to verify two real systems interoperate correctly (integration-testing), though a negative case can and should be applied at an integration boundary as part of that skill's failure-mode step.

## Triggers
"what happens if a user sends bad data", "invalid input", "unauthorized access", "malformed request", "SQL injection", "what if this field is missing", a new input form or API endpoint, or any change to auth/permission logic.

## Required context
The input schema/contract (required fields, types, constraints), the authentication/authorization model for the endpoint, the expected error contract (status codes, error message shape), and knowledge of any existing sanitization/validation layer already in place.

## Procedure
1. Enumerate the full input surface: every field, header, query parameter, uploaded file, and auth token the feature accepts.
2. For each input, generate invalid classes: wrong type, malformed format (bad date/email/JSON), missing required field, unexpected extra fields, oversized payload, null vs. undefined, injection payloads (SQL/script/command), encoding attacks, wrong content-type.
3. For auth-bearing endpoints, test missing token, expired token, a token for the wrong tenant/role, a tampered token, and replay of a valid token after logout.
4. Send each invalid case individually so failures are attributable to a single cause.
5. Record the actual response: status code, error message, whether data was persisted, whether the system crashed, hung, or leaked a stack trace.
6. Check the datastore and logs after each negative case to confirm no partial write or corrupted record was created — not just that the API returned an error.
7. Check error responses for information leakage: stack traces, internal file paths, or another tenant's data.

## Decision rules
If invalid input returns a success status or is silently coerced into a "valid" value, treat it as a defect regardless of downstream behavior. If an error response leaks internal detail (stack trace, SQL, file paths), treat it as a defect even when the status code is correct. If a malformed request partially writes to the database before failing, treat it as critical — a clean rejection is always better than a partial write. If unauthorized or wrong-tenant access returns any real data instead of a 401/403/404, escalate it to security-review rather than logging it as a routine bug.

## Validation
Capture the literal response body and status code for each negative case, not a description of expected behavior. Pair every status-code check with a datastore check confirming no unintended row was created. Confirm the service is still healthy (no crash/hang) after running the full negative-case set.

## Failure modes and recovery
Asserting only "got a 400" without checking the response body or datastore state can miss a case where the status was correct but a corrupt row was still inserted — recover by always pairing the status check with a data-state check. Assuming an injection payload is "safe" merely because nothing crashed, without inspecting the actually stored value — recover by reading back the persisted value to confirm it was sanitized to the expected form, not just that no error surfaced.

## Evidence Requirements
Never accept "no exception was thrown" as proof of correct handling — check the actual response and stored state. Never accept "tests pass" from a suite that only exercises valid inputs. Require the literal error response (status plus body) and, for state-changing operations, a datastore query result showing no unintended row was created.

## Outputs
A negative-input test matrix (field × invalid class × expected vs. actual result), a list of confirmed defects with exact repro payloads, security-relevant findings flagged separately for security-review, and captured evidence artifacts (response bodies, DB query results).

## Anti-patterns
Testing only one "obviously wrong" value per field and calling the field covered. Assuming framework-level type coercion also covers business-logic validation. Treating any non-200 response as automatically "handled correctly" even when it leaks a stack trace. Skipping auth/tenant-isolation negative cases because "that's covered elsewhere." Stopping after the first bug found instead of completing the full input matrix, which misses compounding issues.

## Examples
An order-creation API expects quantity as a positive integer. Negative testing sends "abc", null, -5, an oversized integer, and a request missing the field entirely. Two of five are mishandled: null silently defaults to 1 and creates an order (should be rejected), and the oversized integer causes an unhandled overflow that returns a 500 with a full stack trace including the database connection string — both logged as defects, with the stack-trace leak escalated to security-review. In a second case, a tenant-scoped report endpoint is called with a valid token for Tenant A but a tenant_id query parameter for Tenant B; the endpoint returns Tenant B's data, confirming an authorization bypass, and is flagged as a high-severity finding.
