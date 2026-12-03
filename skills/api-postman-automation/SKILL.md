# api-postman-automation

## Purpose

Build and run reliable API automation using Postman collections/environments, Newman for CI execution, and
curl for quick ad-hoc checks, covering authentication, batch/rate-limited requests, dry-run-vs-execute safety,
and response/contract validation. This exists because API automation that "works once in the Postman GUI"
often fails silently in CI (missing environment variables, no retry on rate limits, no idempotency on reruns)
or leaks credentials into version control -- this skill enforces the habits that prevent both.

## When to use

- Building or maintaining a Postman collection/environment for an API (internal or third-party).
- Wiring Newman to run a Postman collection in CI (e.g. a GitHub Actions workflow) with pass/fail gating.
- Writing a CSV- or JSON-driven batch of API requests (e.g. bulk creates/updates) that needs rate-limiting,
  retry, and progress reporting.
- Debugging an API integration quickly with curl before committing to a full Postman collection.
- Reviewing an existing collection/script for credential leakage or unsafe destructive-by-default behavior.

## When not to use

- The task is testing the platform's own internal API surface for correctness/coverage as part of a QA
  effort -- use `api-testing` for the testing-strategy angle; use this skill for the tooling/automation-
  mechanics angle (Postman/Newman/curl craft) once the test cases are decided.
- The task is validating an external API's response schema/contract stability over time as a formal gate --
  use `contract-testing` for that discipline; this skill covers the request-execution tooling that contract
  tests might run through.
- No HTTP API is involved (e.g. this is a database export) -- use `mongo-data-pipeline` or the relevant
  reporting skill instead.
- The task is purely a one-off curl command with no reuse, batching, or CI intent -- just run it; invoking
  this full skill is unnecessary overhead for a single throwaway check.

## Triggers

- Mentions of "Postman", "Newman", "collection", "environment file", ".postman_environment", "pre-request
  script", or "collection runner".
- A request to automate a batch of API calls from a CSV/JSON list of inputs.
- A request to add API checks to a CI pipeline.
- A bug report about rate-limiting (429s), inconsistent retries, or an automation script re-sending duplicate
  requests on rerun.
- Any mention of bearer tokens, API keys, or auth headers in the context of scripting/automating requests.

## Required context

- The target API's authentication scheme (bearer token, API key header, OAuth2, basic auth) and where the
  credential is expected to come from at runtime (environment variable, Postman environment secret variable,
  CI secret) -- never assume it's fine to inline it "just for now."
- Whether the API has documented or observed rate limits, and what its rate-limit response looks like (status
  code, `Retry-After` header, custom error body) so backoff can be implemented correctly.
- Whether the operations being automated are idempotent by nature (GET, PUT-by-id) or not (POST-create), since
  that determines whether retries/reruns risk duplicate side effects.
- The existing CI setup (if any) so Newman is wired into the same pipeline convention as other checks, rather
  than introducing a parallel one-off mechanism.
- Sample real (or realistic sanitized) request/response payloads so validation checks assert against the
  actual contract, not a guessed shape.

## Procedure

1. **Design the Postman collection structure** with folders grouped by resource/flow, and use a Postman
   environment (not hardcoded values in requests) for base URL, auth token, and any per-environment variables
   (dev/staging/prod) -- store the environment file with secret-type variables marked as "secret" so Postman
   masks them and they aren't exported in plaintext by default.
2. **Wire authentication via environment variables**: set the bearer token/API key as an environment variable
   referenced as `{{authToken}}` in the collection's Authorization tab or headers, and source that variable's
   actual value from a CI secret or local `.env`/secret manager at runtime -- never commit a populated
   environment file containing a real token.
3. **Add response/contract validation as test scripts** on each request: assert status code, required
   response fields/types, and any business invariant (e.g. `id` in the response matches the `id` sent), so a
   silently-broken API response fails the run instead of passing green with no assertions.
4. **Handle batch/CSV-driven requests** using Postman's Collection Runner data-file feature (or Newman's
   `-d`/iteration-data flag) to drive one request template across many rows; keep the CSV/JSON data file free
   of real secrets/PII in version control if it will be committed.
5. **Implement rate-limiting and backoff**: if the API returns 429/`Retry-After`, respect it (via a
   pre-request delay or a scripted backoff loop in Newman/Node); if no explicit signal is given but limits are
   known, throttle proactively (e.g. a fixed delay between iterations) rather than firing max-concurrency
   requests and discovering the limit via failures.
6. **Build in a dry-run mode** for any batch that performs writes/deletes: a `--dry-run`-style flag/environment
   variable that logs what would be sent (method, URL, body) without actually executing the request, so a
   batch job can be reviewed before it mutates real data.
7. **Design for idempotency on reruns**: for non-idempotent operations (creates), include a client-generated
   idempotency key header if the API supports one, or check-before-create logic, so re-running a partially-
   failed batch doesn't create duplicates.
8. **Report progress during batch runs**: log per-iteration status (success/failure/skipped) and a running
   count, so a long batch is observable rather than silent until the final summary.
9. **Run via Newman in CI**: `newman run collection.json -e environment.json --reporters cli,junit
   --reporter-junit-export results.xml`, feeding secrets via CI environment variables mapped into the Postman
   environment at run time (e.g. `--env-var authToken=$API_TOKEN`), and fail the CI job on any test-script
   assertion failure.
10. **Use curl for quick ad-hoc verification** before or alongside Postman work (e.g. confirming an endpoint's
    shape or auth behavior), always passing the token via an environment variable
    (`curl -H "Authorization: Bearer $API_TOKEN" ...`), never typed literally into a shared terminal/script
    that might be logged or committed.

## Decision rules

- If a request needs a credential, it comes from an environment variable/CI secret/secret-typed Postman
  variable -- never a literal value in the collection JSON, a script, a CSV data file, or a code example.
- If an operation is not naturally idempotent and the batch might be rerun (due to partial failure), an
  idempotency mechanism (key header, or check-before-create) is required before running against production
  data.
- If the API signals rate limiting (429, `Retry-After`), the automation must honor it with backoff; if it
  doesn't signal but limits are documented/known, proactively throttle rather than relying on trial-and-error
  against production.
- If a batch performs writes or deletes, it must support a dry-run mode, and dry-run must be the safer default
  when the mode isn't explicitly specified for a new/unfamiliar script.
- Prefer Newman + CI for anything that must run repeatedly/automatically; reserve the Postman GUI runner for
  interactive development and curl for single-shot ad-hoc checks.

## Validation

- Run the collection via Newman locally with a test/staging environment and confirm all test-script assertions
  pass, then confirm the CI-wired run produces the same result.
- Trigger a simulated 429/rate-limit response (or point at a sandbox known to rate-limit) and confirm the
  backoff logic waits and retries rather than failing immediately or hammering the endpoint.
- Run a dry-run batch and confirm the logged "would send" output accurately reflects what an execute run would
  actually send (same method, URL, body shape).
- Deliberately rerun a batch that partially failed midway and confirm no duplicate resources are created for
  rows that already succeeded.
- Grep the collection JSON, environment file, CSV data files, and any committed logs for literal credential
  values before considering the work done.

## Failure modes and recovery

- **CI run fails with an auth error that doesn't reproduce locally**: the CI secret isn't mapped into the
  Postman environment variable Newman expects; check the `--env-var`/`-e` wiring and confirm the CI secret
  name matches what the collection references.
- **Batch job floods the API and gets rate-limited mid-run**: no throttling/backoff was implemented; add a
  delay between iterations and honor 429/`Retry-After` responses.
- **Rerunning a failed batch creates duplicate records**: the operation wasn't idempotent and no idempotency
  key/check-before-create logic existed; add one before rerunning against real data, and manually reconcile
  the duplicates already created.
- **A credential was committed to git in a collection or environment file**: treat this as a security incident
  -- rotate/revoke the credential immediately, then remove it from the file (and from git history if the repo
  policy requires it), and mark the variable as "secret" type going forward.
- **Newman run passes in CI but the API silently changed its response shape**: test scripts only checked
  status code, not response body/schema; add explicit field/type assertions so shape changes fail the run.

## Evidence Requirements

- The Newman CLI/JUnit run output (or CI job log) showing pass/fail per request with assertion details.
- A sample dry-run log output alongside the corresponding execute-mode result for the same input, showing they
  match in intent.
- Confirmation (grep result or explicit statement) that no credential literals exist in the collection,
  environment file, data files, or logs.
- Evidence of the rate-limit/backoff behavior triggering correctly under a simulated or real 429 response.

## Outputs

- A Postman collection and environment file (with secret-typed auth variables, no literal credentials) ready
  for both interactive use and Newman/CI execution.
- A CI job/step configuration running Newman against the collection with JUnit or equivalent machine-readable
  reporting.
- A batch-runner script/config supporting dry-run and execute modes, with progress reporting and
  retry/backoff built in.

## Anti-patterns

- Pasting a real bearer token or API key directly into a Postman request's Authorization header or a curl
  command that then gets committed, screenshotted, or logged.
- Shipping a batch script that only has an "execute" mode, forcing every dry run to be simulated mentally
  instead of actually observed.
- Retrying failed requests in a tight loop with no backoff, risking an accidental self-inflicted denial-of-
  service against the target API.
- Writing Postman tests that only check `pm.response.to.have.status(200)` with no assertions on response body
  content, giving false confidence that the contract is actually being validated.
- Re-running a non-idempotent batch against production without any duplicate-prevention mechanism "because it
  mostly worked last time."

## Examples

Newman CI invocation with secrets injected and JUnit reporting:

```bash
newman run api-collection.json \
  -e staging.postman_environment.json \
  --env-var "authToken=$API_TOKEN" \
  --reporters cli,junit \
  --reporter-junit-export newman-results.xml \
  --bail
```

curl ad-hoc check using an environment-sourced token (never a literal):

```bash
curl -sS -H "Authorization: Bearer $API_TOKEN" \
     -H "Content-Type: application/json" \
     "https://api.example.com/v1/orders/12345"
```

Dry-run vs execute pattern in a batch script (pseudocode):

```python
for row in csv_rows:
    request = build_request(row)
    if args.dry_run:
        log.info("[dry-run] would %s %s body=%s", request.method, request.url, request.body)
    else:
        response = send_with_retry(request, max_attempts=5)
        log.info("[%d/%d] %s -> %s", i, total, request.url, response.status_code)
```
