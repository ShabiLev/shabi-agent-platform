# flaky-test-investigation

## Purpose
Flaky-test-investigation diagnoses tests that pass and fail inconsistently under the same code, distinguishing genuine test flakiness (timing, ordering, shared state, environment) from a real intermittent bug in the system under test that merely presents as "flaky." The instinctive responses to a flaky test — retry until green, mark it skipped, or delete it — each destroy information and can hide a real, user-facing intermittent defect. This skill exists to force a root-cause diagnosis before any of those shortcuts are taken.

## When to use
- A test fails intermittently in CI or locally with no code change between runs, and re-running it sometimes passes.
- A test suite has tests marked `@flaky`, `@skip`, `xfail`, or similar suppression annotations that need to be investigated rather than left in place indefinitely.
- Before deleting, skipping, or adding a blanket retry to any test that "sometimes fails."
- When flakiness correlates with specific conditions (only in CI, only when run in parallel, only after a certain other test, only at certain times of day).

## When not to use
- When a test fails consistently (100% reproducible) — that is a straightforward bug investigation, use root-cause-analysis instead; flakiness specifically means inconsistent pass/fail under identical inputs.
- When the whole CI pipeline is red across many unrelated tests, which usually points to an infrastructure or environment problem — start with ci-failure-investigation to scope whether this is one flaky test or a systemic pipeline issue.
- When a test never passed at all (a new test that's simply wrong or the feature is unimplemented) — that's a test-design or implementation defect, not flakiness.

## Triggers
"flaky test", "passes sometimes fails sometimes", "intermittent test failure", "test is unstable", "retrying until green", "failed on CI but passed locally", "@skip flaky", "non-deterministic test", "test order matters".

## Required context
- Run history for the test: how often it fails, over what time window, and whether failures cluster (e.g., always in CI, always after a specific other test, always under parallel execution).
- The actual failure output/stack trace from multiple failing runs, not just one — a single sample can be misleading.
- Whether the test suite runs in parallel or in a fixed/random order, and whether tests share any state (database, files, global variables, singletons, ports, clocks).
- Environment differences between where it passes and where it fails (OS, CI runner vs local machine, timezone, locale, available resources/CPU load).
- The test's dependencies on time, randomness, network calls, or external services.

## Procedure
1. Gather multiple failure instances (aim for at least 3-5) and compare their actual error messages/stack traces — if the failure differs each time (different assertion, different exception), that itself is a strong clue about the mechanism (race condition vs. hard-coded value vs. resource exhaustion).
2. Attempt local reproduction under the same conditions as the failing environment: same parallelism level, same test order, same OS/runner if possible. A flaky test that never reproduces locally under default (serial, isolated) execution but fails in CI points at parallelism or shared CI infra state.
3. Check for shared mutable state: global variables, static singletons, a shared test database/fixture not reset between tests, shared temp files/ports, or test execution order dependency (test B depends on side effects left by test A).
4. Check for timing assumptions: hard-coded sleeps/timeouts that are too short under load, reliance on wall-clock time or `Date.now()`/system clock without mocking, race conditions between an async operation and its assertion, or assumptions about network/DB call latency.
5. Check for environment-sensitive inputs: reliance on locale, timezone, filesystem case-sensitivity, available randomness/seed, or external service availability/rate limits that differ between local and CI.
6. Before concluding "it's just flaky," explicitly ask whether the underlying feature itself could have a genuine intermittent bug — e.g., a real race condition in production code, not just the test. If the failure pattern maps to a plausible real-world race (two requests hitting a resource concurrently), treat it as a product bug candidate and investigate the implementation, not just the test.
7. Once the mechanism is identified, fix the actual cause: deterministic waits instead of sleeps, proper test isolation/state reset, mocked clocks, removed order dependency — a passing rerun without an identified mechanism is not a fix.

## Decision rules
- If the failure only reproduces under parallel execution or a specific test order, the cause is very likely shared state or isolation — fix test isolation, do not add retries.
- If the failure involves a timing assertion (checking a value immediately after an async action) and fails more often under CI load than locally, treat it as a race condition in either the test's wait strategy or the underlying code — investigate both before assuming it's "just the test."
- If the same flaky pattern reproduces in a tight loop against production code directly (not through the test framework), stop treating it as test flakiness — this is a real intermittent bug and must be escalated as such, with the test correctly failing to catch it.
- If a test has been skipped/retried for more than a short, explicitly agreed grace period without a documented root cause, escalate it — an unexplained skip is masked risk, not resolved risk.
- If root cause cannot be identified after reasonable investigation, do not silently add a retry — document the investigation performed, the hypotheses ruled out, and mark it for follow-up with an owner and deadline, rather than leaving an unexplained suppression in the suite.

## Validation
- Reproduce the failure locally under matching conditions (parallelism, order, environment) enough times to observe both pass and fail outcomes, confirming the hypothesis about the mechanism.
- After applying a fix, run the test repeatedly (e.g., looped N times, or under the same parallel/order conditions that previously triggered failure) to confirm the failure no longer occurs — a single passing run after a fix is not sufficient validation for something inherently non-deterministic.
- If the suspected cause is shared state, prove it by deliberately running the suspected state-polluting test immediately before the flaky one and confirming the failure now reproduces reliably.
- If a real intermittent product bug is suspected, attempt to reproduce it directly against the running system (not just through the test) to confirm it is not a test-only artifact.

## Failure modes and recovery
- The team retries the CI job until it goes green without investigating: recovery is to treat "passed on retry" as inconclusive, pull the failure logs from the failed attempt, and run the investigation procedure before merging.
- A flaky test is skipped "temporarily" and stays skipped for months, silently losing coverage of whatever it protected: recovery is to audit all currently-skipped/flaky-marked tests periodically and require a root-cause note and owner for each, or restore/rewrite them.
- Investigation attributes flakiness to "CI is slow" without identifying a specific mechanism, and adds a longer timeout as the fix: recovery is to check whether the timeout increase actually addresses a real race/wait condition or is just masking it — if the same failure can still occur under heavier load, the fix is incomplete.
- A genuine intermittent production bug is misclassified as test flakiness and the test is deleted, removing the only signal of the bug: recovery is to restore the test, add tighter reproduction steps, and route the underlying issue through root-cause-analysis as a product defect.

## Evidence Requirements
Never accept "it passed when I reran it" as proof the issue is resolved or was never real. Evidence must include: the failure logs/stack traces from multiple actual failing runs, the specific mechanism identified (e.g., "test B leaves a row in table X that test A's count assertion depends on" — verified by demonstrating the dependency, not asserted), and repeated-run confirmation after the fix under the same conditions that previously triggered failure (parallelism, order, CI environment). A claim of "fixed the flaky test" without a specific named mechanism and reproduction/re-verification is not sufficient.

## Outputs
- A documented root-cause explanation of the flakiness mechanism (shared state, timing, order dependency, environment) with supporting evidence.
- The applied fix (code diff) addressing the actual mechanism, not a retry/skip/timeout-only band-aid unless that is explicitly justified and documented as such.
- Confirmation of stability after the fix (repeated run results under the previously-failing conditions).
- If a genuine intermittent product bug was uncovered, a separate bug report routed for proper investigation, distinct from the test-fix itself.

## Anti-patterns
- Adding automatic retries to a failing test as the default response without ever identifying why it fails — this hides both real bugs and real test defects and erodes trust in the suite's signal.
- Deleting a flaky test to "unblock CI" without understanding what it was protecting — this silently removes coverage and can hide a real regression risk going forward.
- Marking a test `@skip` indefinitely with no investigation note, owner, or deadline — this becomes permanent, invisible technical debt.
- Assuming flakiness is always environmental/test-only without ever checking whether the underlying feature has a genuine race condition — some of the most costly production incidents are first seen as "flaky tests" that were dismissed.
- Fixing flakiness by increasing a timeout/sleep duration without understanding the underlying race — this often just makes the failure rarer and harder to reproduce later, rather than eliminating it.

## Examples
Example 1: An integration test suite fails about 1 in 20 runs on CI with a "duplicate key" error on a shared test database row, but never fails locally. Investigation shows tests run in parallel on CI but serially locally, and two tests both create a record with the same fixed ID. Reproducing locally by forcing parallel execution reproduces the failure reliably. Fix: each test generates a unique ID/namespace for its fixtures instead of a hard-coded value, and tests are re-run 50 times in parallel to confirm zero failures before merging.

Example 2: A frontend test asserting a loading spinner disappears "flakes" occasionally in CI. Initial instinct is to bump the wait timeout. Deeper investigation using multiple failure logs shows the assertion sometimes fires before an async fetch resolves, and under a real production load test the same race exists in the actual UI (the spinner can be dismissed before data renders, showing a blank state to users). This is reclassified from "flaky test" to a genuine intermittent UI bug, routed as a product defect, and the test is rewritten to wait on the actual completion signal (not a fixed timeout) so it correctly fails until the underlying race is fixed.
