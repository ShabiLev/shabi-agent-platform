# release-validation

## Purpose
Release-validation confirms that the artifact actually running in production behaves correctly, after deployment has already happened. A green CI pipeline and a passed release-gating checklist only prove that the code was believed to be ready before it shipped; they say nothing about whether the deployment itself succeeded, whether the right build/version reached the right environment, or whether the runtime environment (config, secrets, DNS, certificates, feature flags, DB migrations) behaves as expected once real traffic hits it. This skill exists to close that gap by treating "deployed" and "working" as two separate claims that each need independent proof.

## When to use
- Immediately after a deploy/release to any environment (staging promotion, production rollout, hotfix push, mobile store release going live).
- When someone reports "it's live but something feels off" and you need a structured way to confirm or rule that out.
- After infrastructure changes that ship alongside code (new env vars, migrations, config toggles, CDN/cache changes) where the deploy mechanics themselves are a risk.
- Before formally closing a release ticket or notifying stakeholders that a release is complete.

## When not to use
- Before code is merged or before a release candidate is built — that is release-gating's job (pre-release readiness: tests, checklist, sign-off). Do not conflate the two: release-gating asks "should we ship this," release-validation asks "did shipping this actually work."
- For deep functional test design of new features — use test-design or e2e-testing instead; this skill assumes the feature was already tested pre-release and focuses narrowly on deployment correctness.
- For diagnosing why a CI pipeline itself failed to build/test — that is ci-failure-investigation.
- For routine synthetic monitoring dashboards that already run continuously — this skill is for the deliberate, human-triggered check immediately around a release event, not steady-state observability (see observability-engineering).

## Triggers
"just deployed", "went live", "release to production", "post-deploy check", "smoke test prod", "verify the release", "rollout finished", "hotfix is out", "confirm it's working in prod", "did the migration run", "store release is live".

## Required context
- The exact version/build identifier, commit SHA, or artifact hash that was deployed, and to which environment(s).
- The deployment method and its expected signal of success (deploy tool output, rollout status, app store release state).
- A short list of critical user-facing paths or health checks for this system (login, key API endpoints, key screens, scheduled jobs) — if this list does not exist yet, build a minimal one before validating.
- Access (or a plan to get access) to production or the target environment: URLs, credentials/roles, monitoring dashboards, log access.
- Any environment-specific config expected to differ from staging (feature flags, throttles, third-party keys) that could mask or cause a false pass/fail.

## Procedure
1. Confirm deployment identity first: verify the version/commit actually running in the target environment matches what was intended to ship (check a version/health endpoint, build metadata, or deployment tool's "current revision" — do not assume the deploy succeeded just because the pipeline reported success).
2. Run a smoke pass over the critical paths list: for each, perform the real action against the real environment (not a mock) and observe the actual response — a login, a key API call with a real request, a critical screen load, a scheduled job's last-run timestamp.
3. Check anything that only exists in the deployed environment and cannot be verified pre-release: DB migrations actually applied, new env vars/secrets present and non-empty, external integrations reachable (payment gateway, SMS/notification provider, third-party API), certificate/DNS validity.
4. Compare error rates, latency, and key business metrics immediately before vs. after the release window using existing dashboards/logs — a silent regression often shows up as an uptick in 5xx rates or a metric drop before anyone files a bug.
5. If this is a staged/canary rollout, validate the canary slice before it expands — do not wait until 100% traffic to look.
6. Record the result (pass/fail per check) with timestamps and links, and decide: confirm release complete, or trigger rollback/hotfix per the project's incident process.

## Decision rules
- If the deployed version identifier does not match the intended release, treat this as a failed release regardless of any other check passing — stop and investigate the deployment mechanism, do not proceed to functional checks.
- If a critical path fails but a non-critical one passes, prioritize rollback/mitigation over further validation of unaffected areas; do not spend time re-testing the parts that already work while a critical path is broken.
- If error-rate/latency dashboards show a clear post-deploy spike but manual smoke checks look fine, trust the metrics and dig deeper (edge cases, specific user segments, specific regions) rather than declaring success from a handful of manual checks.
- If validation cannot be completed because of missing access (no prod credentials, no monitoring access), report that as a blocked validation, not as a pass — never mark a release "validated" on the basis of "I couldn't check but it's probably fine."
- If this is a mobile store release, remember store rollout can be staged/delayed by the platform — verify actual store-side release status, not just that the build was submitted.

## Validation
- Direct observation of the running system: real HTTP requests/responses, real screen interaction, real query results — not assumptions or "should work" reasoning.
- Version/build identifier check via a health/version endpoint, deployment tool status, or artifact metadata, cross-referenced against the intended commit/tag.
- Before/after comparison of monitoring metrics (error rate, latency, throughput) spanning the deploy window.
- Confirmation of any DB migration or config change via a direct query or config dump in the target environment, not by re-reading the migration script.
- For mobile/store releases, confirmation from the store console (rollout percentage, release status) rather than only from the CI/CD pipeline that submitted it.

## Failure modes and recovery
- Deploy tool reports success but the old version is still serving traffic (bad cache, stuck load balancer, wrong environment targeted): recovery is to force-verify the version endpoint from multiple nodes/regions and, if stale, re-trigger the deploy or invalidate the cache/LB before doing any further checks.
- A migration ran in CI against a test DB but was never run against production: recovery is to check migration history directly in the production DB and run the pending migration through the proper change-management process, not manually patch data.
- Smoke checks pass in the primary region but fail in a secondary region/CDN edge: recovery is to explicitly test from multiple regions/edges rather than trusting a single successful check, since asymmetric infrastructure is a common cause of "works for me, broken for others."
- A critical path relies on a third-party service that is down or rate-limiting only under production credentials/traffic: recovery is to check the third-party's own status and confirm production-specific credentials/quotas separately from the code path itself.

## Evidence Requirements
Never accept "it looks fine" or "I checked and it's working" as proof. Every claim of a validated release must be backed by artifacts a reviewer can independently inspect: the exact commands/requests run and their raw output, screenshots of the actual production screen (not staging), the version/build identifier retrieved from the live system, links to the specific monitoring dashboard view and time range examined, and the actual query result confirming a migration or config change. A verbal "smoke test passed" with no attached evidence should be treated as unverified and re-checked before the release is signed off.

## Outputs
- A release-validation report listing each critical path checked, pass/fail, timestamp, and evidence link/screenshot.
- Confirmed deployed version/commit identifier matched against intended release.
- A before/after metrics snapshot (error rate, latency) for the deploy window.
- A go/no-go recommendation: confirmed healthy, or a flagged issue with severity and recommended action (rollback, hotfix, monitor).
- If issues are found, a linked incident or bug ticket with the evidence attached.

## Anti-patterns
- Treating "the pipeline was green" as equivalent to "the release works in production" — CI success only proves the pre-deploy state, not the live one.
- Only checking the happy path that the deploying engineer personally cares about, and skipping the critical-path list because "nothing should have changed there" — regressions frequently appear in unrelated areas due to shared config or infra.
- Validating against staging instead of the actual production environment because prod access is inconvenient — this produces false confidence and defeats the purpose of the skill.
- Declaring success immediately after deploy without waiting long enough for metrics/logs to reflect real traffic, especially for canary or staged rollouts.
- Skipping validation under time pressure and promising to "check later" — post-release issues are cheapest to catch in the first minutes after rollout, not hours later after user reports pile up.

## Examples
Example 1: A backend API service is deployed via a CI/CD pipeline that reports success. Release-validation checks the `/version` endpoint on the live load balancer and finds it still returns the previous commit SHA on two of four nodes — the rolling deploy stalled. This is reported as a failed release, the deploy is re-triggered, and only after all four nodes report the new SHA is the smoke-check phase run against the critical endpoints (auth, checkout, key report generation), each with request/response evidence attached.

Example 2: A mobile app release is submitted to the store and CI shows the build succeeded. Release-validation checks the store console directly and finds the rollout is staged at 10% and won't reach the validating device for hours; the tester instead installs the build from the store's internal testing track, confirms the app launches, TTS and microphone permissions still prompt correctly, and Bluetooth pairing still works, and attaches screenshots plus the store console's rollout percentage as evidence before marking the release validated at the current stage.
