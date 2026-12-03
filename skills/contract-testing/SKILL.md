# contract-testing

## Purpose
Contract-testing validates that an API or service honors its declared contract — request/response schema shape and types, status codes, required/optional fields, error formats, and backward compatibility across versions — so that consumers and providers can evolve independently without breaking each other. Unlike end-to-end testing, which validates a full user journey through a live system, contract testing focuses narrowly on the boundary interface itself: does this response actually match what was promised, and would a previously-working consumer still work against this new provider version.

## When to use
- Before or after changing an API's request/response shape, adding/removing fields, or changing status-code behavior, to confirm existing consumers won't break.
- When two teams or services (or a frontend and backend, or a mobile app and its backend) need to evolve independently and need a shared, checkable definition of the interface between them.
- When onboarding or auditing a third-party integration to confirm its actual behavior matches its documented API.
- When a bug is reported as "the API changed and broke us" and you need to pinpoint exactly which part of the contract diverged.

## When not to use
- For full user-journey verification across multiple services/screens — that is e2e-testing; contract-testing checks the boundary interface in isolation, not the whole flow.
- For general functional API behavior testing (business logic correctness beyond the schema/status-code contract) — that is api-testing; contract-testing is specifically about the shape and compatibility promise, not every business rule.
- For validating that underlying data is correct (row counts, duplicates, reconciliation) — that is data-integrity-testing; contract-testing only checks that the response shape/schema is correct, not that the values are semantically right.
- For load/performance characteristics of an API — that is performance-smoke or performance-reliability-engineering.

## Triggers
"API contract", "schema validation", "breaking change to the API", "consumer broke after we deployed", "backward compatibility", "OpenAPI/Swagger spec", "response shape changed", "status code changed", "versioning the API", "does this response match the docs".

## Required context
- The declared contract itself: an OpenAPI/Swagger spec, a JSON schema, a protobuf/GraphQL schema, or, at minimum, existing documented request/response examples — if none exists, the first step is to derive one from current provider behavior before it can be validated against.
- Identification of all known consumers of the endpoint/service (internal services, frontend, mobile app, third parties) and which contract version each currently depends on.
- The specific change under review (new field, removed field, changed type, changed status code, changed error format) and its intended scope (additive/backward-compatible vs. breaking).
- Access to run real requests against the provider (or a contract-test tool/mock) for both the current and previous contract versions if compatibility across versions is in question.

## Procedure
1. Establish or locate the source-of-truth contract (schema/spec) for the endpoint in question. If none exists, generate one from the current actual provider responses and treat it as the baseline to diff future changes against.
2. For the change under review, enumerate exactly what differs from the baseline contract: fields added, fields removed, field types changed, required-ness changed, status codes added/removed/changed, error response shape changed, pagination/ordering behavior changed.
3. Classify each difference as additive/backward-compatible (new optional field, new optional endpoint, widened accepted input) versus breaking (removed field a consumer reads, changed a field's type, narrowed accepted input, changed a status code a consumer branches on, changed error shape a consumer parses).
4. Run real requests against the provider for representative valid and invalid inputs and assert the actual response against the schema: correct types, correct required fields present, correct status code for each scenario (success, validation error, auth failure, not-found, server error).
5. If consumer-side contract tests exist (e.g., consumer-driven contracts, recorded consumer expectations), run them against the new provider version before deployment — this is the most direct way to know if a specific real consumer would break, rather than reasoning abstractly about compatibility.
6. For versioned APIs, verify old contract versions still behave as previously documented if they're still supported (no accidental regression to a version consumers still depend on), and confirm deprecation/sunset behavior (if any) matches what was communicated.
7. Document any breaking change found, and route it through the project's change-management process (versioning, consumer notification, migration window) rather than shipping it silently.

## Decision rules
- If a change removes a field, changes a field's type, or changes a status code that any known consumer currently reads/branches on, classify it as breaking — do not ship without a version bump, deprecation window, or consumer coordination, regardless of how "small" the change seems.
- If a change only adds a new optional field or a new endpoint and does not alter existing field behavior, it can generally be treated as additive/backward-compatible — but still verify existing consumers' contract tests still pass, since some consumers use strict schema validation that rejects unknown fields.
- If no consumer inventory exists (unknown who calls this API), treat any non-trivial change as higher risk than usual and err toward versioning/backward-compatible design until consumers can be identified.
- If the actual provider behavior diverges from its documented contract even without a recent change (e.g., docs say a field is required but the provider omits it under some condition), treat this as a pre-existing contract bug to fix or document, not something to silently work around in each consumer.
- If a third-party API's real behavior differs from its published docs, do not assume the docs are right — validate against actual observed responses and treat the real behavior as the operative contract for your integration, while flagging the discrepancy.

## Validation
- Direct request/response capture against the real provider (or an accurate mock/sandbox) for each contract scenario, checked against the schema field-by-field, not just "got a 200."
- Run of consumer-side contract tests (if they exist) against the changed provider version, with a concrete pass/fail result per consumer.
- Diff of the contract/schema before vs. after the change, reviewed explicitly for removed fields, type changes, and status-code changes.
- For backward-compatibility claims, an actual request made using the old contract shape/version against the new provider, confirming it still succeeds as before.

## Failure modes and recovery
- A field is renamed instead of added-alongside-deprecated, silently breaking any consumer reading the old field name: recovery is to add the new field alongside the old one (both present), deprecate the old one on a timeline, and only remove it once consumer migration is confirmed.
- A validation error's HTTP status code changes (e.g., from 400 to 422) without notice, breaking consumers that branch on status code: recovery is to revert to the original status code or introduce the change behind a version, and explicitly test consumer status-code handling.
- No contract/schema exists at all, so "the contract" is really just whatever the provider currently happens to do, making regressions invisible: recovery is to generate a baseline schema from current real responses before making further changes, so future diffs have something concrete to compare against.
- A third-party integration's real behavior quietly changes (their side, no notice) and breaks the integration: recovery is to add contract assertions in the integration's own test suite that run against the real third-party sandbox/endpoint periodically, so drift is caught proactively rather than via a production incident.

## Evidence Requirements
Never accept "the API still works" as proof of contract compliance. Evidence must include the actual request and response payloads captured for each tested scenario (success, error, edge case), each response validated field-by-field against the schema with the validation result shown (not just "looked fine"), the specific status code observed for each scenario, and, for backward-compatibility claims, a request made using the old/previous contract shape with its actual response. If consumer-driven contract tests exist, their pass/fail output for the specific provider version under test must be included.

## Outputs
- A contract diff document: what changed (fields, types, status codes), and whether each change is classified additive or breaking.
- Schema/response validation results for representative success, validation-error, auth-error, and not-found scenarios.
- Consumer-impact assessment: which known consumers are affected by any breaking change, and the proposed compatibility path (versioning, deprecation window, migration notice).
- If a baseline contract/schema did not previously exist, the newly derived schema as a deliverable for future diffing.

## Anti-patterns
- Shipping a field rename, type change, or status-code change without versioning or consumer notice because "it's a small change" — small schema changes are exactly what silently breaks consumers.
- Validating only that a response returns 200 OK without checking the actual response body against the schema — a 200 with a malformed or incomplete body still breaks strict consumers.
- Trusting third-party API documentation over the third party's actual observed behavior — docs drift from reality; validate against real responses.
- Treating contract testing as a one-time check at initial integration and never re-running it after either side changes — contracts drift over time and need re-validation on change, not just at onboarding.
- Assuming "additive" changes are always safe without checking whether any consumer's strict schema validation rejects unknown fields — some consumers fail closed on unrecognized fields even when the provider intends the change as backward-compatible.

## Examples
Example 1: A backend team changes a `GET /orders/{id}` endpoint's `status` field from a string enum to an object with `code` and `label`. This is classified as breaking since existing consumers read `status` as a string and would now get an unexpected type. The contract-testing procedure confirms this by running the mobile app's actual parsing logic (or its recorded contract test) against the new response and observing it fail to parse `status`. The recommendation: introduce a new field `statusDetail` alongside the still-present original `status` string, and deprecate `status` on a communicated timeline instead of changing it in place.

Example 2: An internal service integrates with a third-party payment provider whose docs state a `declined` response always returns HTTP 402 with a `reason` field. Contract testing sends real test-mode declined-card requests and observes the provider actually returns 200 with `"success": false` and no `reason` field in certain currencies. This is documented as a discrepancy between published docs and real behavior; the integration's contract test suite is updated to assert against the real observed behavior (with the currency-specific case captured), and the discrepancy is flagged to avoid future consumers relying on the documented-but-incorrect 402/`reason` behavior.
