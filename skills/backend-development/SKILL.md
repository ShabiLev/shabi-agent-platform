# backend-development

## Purpose
Backend-development exists to implement service/API logic that is correct not only on the happy path but under concurrency, partial failure, and adversarial input — the properties that separate a demo from a production service. It covers architecture of endpoints/services, input validation, authentication/authorization enforcement, transactional integrity, idempotency, retry-safety, structured error handling, and the minimal observability hooks needed to diagnose failures later. It exists as a distinct skill from frontend-development because the backend is the actual trust and data-integrity boundary of the system — validation and authorization here are load-bearing in a way client-side checks never are.

## When to use
- Building or modifying an API endpoint, service method, background job, or data-access layer.
- Adding or changing authentication/authorization logic, request validation, or error-handling behavior on a server.
- Implementing anything that writes to a datastore, especially where concurrent writes, retries, or partial failure could cause duplicate or inconsistent data.
- Adding integration points to external services (payment providers, email/SMS senders, third-party APIs) where retries and idempotency matter.
- Instrumenting a service with logging/metrics/tracing hooks needed to diagnose production issues later.

## When not to use
- Pure UI/component work with no server-side logic change — that's frontend-development.
- Writing the test matrix for the new endpoint — that's test-design (though basic self-verification during build is still expected here); deep contract/schema validation of an existing API is api-testing.
- Database schema change review/approval as a governance step — that's database-change-review, even though this skill is the one writing the migration.
- Broad security posture audit unrelated to the specific feature being built — security-review owns that depth; this skill is responsible for building with sound security practices from the start.
- Infra/CI pipeline changes with no application code change — that's ci-cd-pipeline-engineering.

## Triggers
"add an endpoint", "new API", "backend logic", "service layer", "database write", "transaction", "idempotent", "retry", "webhook", "background job", "queue", "auth check", "authorization", "validation", "500 error", "race condition", "duplicate records", requests naming specific backend frameworks/runtimes, requests involving payment/billing/external side-effecting integrations.

## Required context
- The existing service architecture and conventions (framework, layering — controller/service/repository or equivalent, error-handling convention, existing middleware for auth/logging).
- The data model actually in the database (read the schema/migrations, not just an ORM model that might be stale) for anything touching persistence.
- Who/what calls this endpoint/service (internal frontend, external partner, another internal service, a cron/scheduler) — this determines the trust level of input and the required auth model.
- Existing auth/authorization mechanism in the codebase (session, JWT, API key, RBAC) so new endpoints enforce it consistently rather than inventing a parallel check.
- Whether this operation needs to be idempotent (can it be retried safely by a client or by infrastructure — e.g., load balancer, queue redelivery) and what the current idempotency story (if any) already is elsewhere in the codebase.

## Procedure
1. Define the endpoint/service's exact contract before writing implementation: input shape, output shape (success and every error case), status codes, and who is authorized to call it. Write this down even briefly — implementation without a stated contract drifts.
2. Validate all input at the trust boundary (the point where external data enters the system) — type, required fields, format, range, and any business-rule constraints — and reject invalid input with a specific, actionable error rather than letting it propagate and fail deeper in the stack with a confusing error.
3. Enforce authentication and authorization explicitly for the endpoint, using the codebase's existing mechanism; never rely on the frontend's client-side checks or on "no one else knows this URL" as a security boundary.
4. For anything that writes to a datastore: identify the transactional boundary — which writes must succeed or fail together — and wrap them in an actual transaction rather than issuing sequential writes that could partially fail and leave inconsistent state.
5. For any operation that could be retried (client timeout-and-retry, queue redelivery, load-balancer retry), design for idempotency: use a natural unique key, an idempotency token/header, or an upsert pattern so a retried request does not create duplicate records or double-apply an effect (e.g., double-charging, double-sending an email).
6. Design retry/backoff behavior explicitly for calls to external services: distinguish retryable failures (timeouts, 5xx, rate limits) from non-retryable ones (4xx validation errors), and use bounded retries with backoff rather than unbounded loops or naive immediate retries that can amplify an outage.
7. Handle errors with a structured, consistent shape (error code/type, human-readable message, and enough context to act on it) and map internal exceptions to appropriate HTTP status codes — never leak stack traces or internal implementation details to external callers.
8. Add the minimal observability needed to diagnose this code path in production later: a log line at entry with correlation/request id, a log line on failure with enough context to reproduce, and a metric/counter if this path is important enough to alert on (coordinate with observability-engineering for anything beyond basic logging).
9. Consider concurrency explicitly for anything involving shared state or counters (e.g., inventory decrement, rate limiting, sequence generation) — use database-level constraints/locks or atomic operations rather than read-then-write patterns that race under concurrent load.
10. Self-verify before declaring done: actually exercise the endpoint (via curl/Postman-level manual call or an existing test harness) for the success path, at least one validation-failure path, and the auth-rejection path — not just read the code and assume it's correct.

## Decision rules
- If the same logical operation could be triggered twice for the same input (client retry, queue redelivery, user double-click reaching the server), it must be idempotent; if implementing full idempotency is infeasible immediately, at minimum make it detectable (e.g., a unique constraint that surfaces a clear conflict) rather than silently duplicating.
- If a write touches more than one table/collection and partial completion would leave inconsistent state, use a transaction; if the datastore doesn't support multi-document/table transactions (e.g., some NoSQL setups), design a compensating-action or saga-style recovery path instead of ignoring the gap.
- If input originates from outside the current trust boundary (external client, another team's service, user-supplied), validate it fully server-side regardless of what the caller claims to have already validated.
- If a failure is retryable (network blip, timeout, 5xx from a dependency), retry with bounded backoff; if it's a client error (bad input, unauthorized), fail fast without retrying — retrying a 400 just wastes resources and delays the correct error surfacing to the caller.
- If an endpoint's authorization model is ambiguous (e.g., "should a regular user see other tenants' data"), default to the more restrictive interpretation and confirm explicitly rather than defaulting open.

## Validation
- Every input validation rule was actually exercised with an invalid value and confirmed to produce the intended rejection, not just read in code.
- The authorization check was tested by attempting the call as an unauthorized/wrong-role principal and confirming rejection, not assumed from the presence of a decorator/middleware.
- For anything wrapped in a transaction, confirm the rollback path actually works (e.g., force a failure partway through in a test/dry-run and confirm no partial write persists).
- For anything meant to be idempotent, actually send the same request twice and confirm no duplicate side effect occurred.
- Error responses were checked to confirm they don't leak internal details (stack traces, internal file paths, raw database errors) to external callers.

## Failure modes and recovery
- **Validation only on the frontend, none server-side**: a direct API call or replay bypasses all checks. Recovery: add server-side validation regardless of what the frontend does; treat frontend validation as UX-only.
- **Read-then-write race condition** (e.g., check stock quantity, then decrement in a separate step): concurrent requests both pass the check and both decrement, causing overselling. Recovery: replace with an atomic conditional update (e.g., `UPDATE ... WHERE quantity >= N`) or a database-level constraint, and add a test that fires concurrent requests to confirm the fix.
- **Non-idempotent payment/email/notification endpoint retried by infrastructure**: user gets double-charged or double-emailed after a client timeout that actually succeeded server-side. Recovery: add an idempotency key keyed to the logical operation, and audit for any existing occurrences of the same gap elsewhere in the codebase.
- **Unbounded retry loop against a failing external dependency**: amplifies an outage into a self-inflicted denial-of-service on your own service or the dependency. Recovery: add bounded retries with exponential backoff and a circuit-breaker/give-up path that surfaces a clear error instead of hanging.
- **Generic 500 with a raw stack trace returned to the client**: leaks internals and gives callers/attackers no actionable information. Recovery: introduce a structured error-handling layer that maps internal exceptions to a stable external error shape, and log the raw detail server-side only.

## Evidence Requirements
- Confirmation (via an actual call, not just code reading) that the happy path returns the expected shape and status code.
- Confirmation of at least one triggered validation failure and one triggered auth-rejection, with the actual response observed.
- For transactional writes, confirmation the rollback path was exercised or at least explicitly reasoned through against the actual datastore's transaction semantics.
- For idempotency claims, confirmation the same request was actually sent twice and the resulting state checked for duplication.
- Never state "this should handle concurrent requests correctly" without either a concurrency test or a specific atomic-operation mechanism named and verified in the actual query/code.

## Outputs
- Working endpoint/service code with explicit input validation, authorization enforcement, and structured error handling.
- Transactional or compensating-action handling for any multi-step write.
- An idempotency mechanism (or an explicit, flagged gap) for any retryable operation.
- Minimal logging/observability hooks at entry and on failure for the new code path.
- A short note of what was manually verified (success/validation-failure/auth-rejection paths) before declaring the work done.

## Anti-patterns
- Trusting client-side validation as sufficient and skipping server-side enforcement — the backend is the real trust boundary, not the browser.
- Read-then-write patterns for anything with concurrent access (stock counts, rate limits, sequence numbers) instead of atomic database operations — races under real load even if it looks fine in single-user testing.
- Making external-service calls retryable without checking whether the operation is idempotent — turns a transient network blip into a duplicate charge or duplicate email.
- Returning raw internal errors/stack traces to external callers — leaks implementation details and gives no actionable guidance.
- Adding a new authorization pattern per-endpoint instead of reusing the codebase's existing auth middleware/mechanism — fragments the security model and creates gaps.

## Examples
**Example 1 — Adding a "create order" endpoint that also decrements inventory and charges a payment provider.** Contract: input includes tenant, customer, items, payment token; output is order id and status. Validation: item quantities positive integers, items exist and belong to the tenant, payment token present. Authorization: caller must be authenticated as that tenant's customer or an internal service acting on their behalf. Transaction: order creation and inventory decrement must happen atomically — use a single database transaction with a conditional decrement (`WHERE quantity >= requested`) to prevent overselling under concurrent orders. Idempotency: accept an idempotency key from the client so a network-timeout-triggered retry doesn't create a second order or double-charge; check the key against existing orders before processing. External call: payment charge is retryable only for network-level failures, not for a declined-card 4xx-equivalent response; use bounded retry with backoff on the former only. Observability: log order id, tenant, and outcome at completion, and log full context on any failure branch.

**Example 2 — Adding a webhook receiver for an external service (e.g., a payment provider's payment-confirmed callback).** This is a classic idempotency and validation hotspot: the same webhook can be redelivered multiple times by the provider. Validate the webhook signature/authenticity first (never trust an unauthenticated POST claiming to be the provider). Then check whether this event id has already been processed (store processed event ids or use the event id as a natural idempotency key) before applying the side effect (marking an order paid, sending a confirmation) — if already processed, return success without reapplying the effect. Wrap the "mark paid + trigger downstream effects" step in a transaction so a crash mid-processing doesn't leave the order half-updated. Log every received event id and its processing outcome for later reconciliation.
