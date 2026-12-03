# ci-failure-investigation

## Purpose
CI-failure-investigation systematically diagnoses why a CI pipeline run is red, isolating the specific failing step and determining whether the cause is an infrastructure flake, a real code regression, or an environment mismatch (e.g., Windows vs Linux runners, path separators, line endings, case-sensitivity, missing environment variables/secrets). The goal is always to find and fix the root cause and re-validate with a clean pipeline run — never to bypass the check with `--no-verify`, skip flags, or force-merge.

## When to use
- A CI pipeline (build, lint, test, deploy stage) reports failure and the cause is not immediately obvious.
- A pipeline fails on CI but the equivalent command passes locally, and the discrepancy needs to be explained.
- Repeated pipeline failures across unrelated PRs suggest a systemic/infra issue rather than a single code defect.
- Before considering any bypass mechanism (skip check, force merge, disable a gate) — this skill should always be attempted first.

## When not to use
- A single specific test is intermittently red/green with no clear environment-wide pattern — that is more precisely flaky-test-investigation; use this skill first only to confirm it isn't a broader pipeline/infra issue, then hand off to flaky-test-investigation for the test-specific mechanism.
- The pipeline is green but the deployed artifact misbehaves in production — that is release-validation, which starts after CI has already passed.
- Designing new CI/CD pipeline structure, stages, or tooling — that is ci-cd-pipeline-engineering; this skill investigates an existing pipeline's failure, it doesn't redesign the pipeline.

## Triggers
"CI is red", "pipeline failed", "build failed on CI", "passes locally but fails in CI", "the check is failing", "runner error", "GitHub Actions failed", "Jenkins job failed", "why did the build break", "pipeline flake".

## Required context
- The actual CI log output for the failing run, not just the pass/fail badge — the specific failing step and its full error output.
- Whether the same command/test passes locally, and on what OS/environment locally versus what the CI runner uses.
- Recent changes: what commits/PRs are included in this run versus the last known-green run, so the diff under suspicion is bounded.
- Whether this failure is isolated to one run or reproduces across multiple runs/PRs (a pattern check across recent pipeline history).
- Any recent changes to the CI configuration itself (runner image version, dependency lockfile, secrets/env vars, cache configuration).

## Procedure
1. Read the actual failing step's log output end to end — identify the exact command that failed and the exact error message/exit code, not just "the tests failed." Many apparent test failures are actually earlier setup/build/dependency-install failures masquerading as test failures.
2. Bound the change: diff the failing run's commit against the last known-green run. If many unrelated commits are batched, try to identify which specific change is implicated (bisect if necessary) before theorizing about cause.
3. Attempt local reproduction using the same command CI runs (not an IDE's "run test" shortcut) and, if possible, the same OS/runner type. If it fails identically locally, this is very likely a real regression — proceed to root-cause-analysis of the code change itself.
4. If it fails on CI but passes locally, explicitly check for environment mismatches: OS differences (Windows vs Linux path separators `\` vs `/`, case-sensitive filesystems, line-ending CRLF vs LF), missing or differently-scoped environment variables/secrets, different installed tool/dependency versions (lockfile drift, cached vs fresh install), timezone/locale differences, or resource constraints (CI runner has less memory/CPU, causing timeouts).
5. Check whether this is a known infra flake: look at recent pipeline history for the same step failing intermittently across unrelated PRs/commits with no common code cause — this pattern (not a single failure) is what justifies calling it infrastructure flake rather than a regression.
6. Once root cause is identified, apply the real fix: correct the code regression, fix the path/OS-specific handling, add the missing CI secret/env var, or (for genuine infra flake) address the infra issue itself (retry policy for the specific unreliable network call, runner capacity) — never fix a real regression by adding a retry, and never dismiss a reproducible failure as "just infra" without evidence.
7. Re-run the full pipeline (not just the previously-failing step in isolation, unless the tooling can't do a full re-run cheaply) to confirm a clean pass before considering the investigation closed.

## Decision rules
- If the failure reproduces identically and deterministically both locally and on CI, treat it as a real regression — do not label it infra flake, and do not bypass the check.
- If the failure occurs only on CI and involves path handling, file casing, or line endings, and the codebase runs across Windows and Linux, suspect environment-specific path/OS handling before anything else — this is a common, specific class of "works locally, fails on CI" bug.
- If the same step fails intermittently with different, unrelated commits and no common code cause, and infra status/history supports it, it's reasonable to classify as infra flake — but this requires the pattern evidence, not a single inconvenient failure.
- If fixing the failure would require using `--no-verify`, disabling a check, or force-merging, stop — that is bypassing the gate, not investigating it; escalate instead if there is genuine reason to believe the check itself is broken, and fix the check.
- If a missing secret/env var is the cause, treat it as a configuration gap (see configuration-secrets-management) and confirm it is added through the proper secret-management mechanism, not hard-coded into the pipeline file.

## Validation
- Reproduce the exact failing command's output locally (or in an equivalent environment) and confirm the same error before and the absence of it after the fix.
- Re-run the complete CI pipeline after the fix and confirm a genuinely clean run (all steps green), not just the previously-red step in isolation, since a fix can introduce a new failure elsewhere.
- For OS/environment-mismatch causes, confirm the fix by testing on the actual differing platform (e.g., verify path handling in a Linux-like environment or CI runner directly) rather than reasoning about it abstractly.
- For infra-flake conclusions, validate against pipeline history data (frequency, correlation with unrelated changes) rather than a single anecdote.

## Failure modes and recovery
- The failing step's log is truncated or the real error is buried under verbose output: recovery is to fetch the full raw log (not just the UI summary) and search for the first error/exception, since later output is often cascading noise from the first failure.
- A "fix" is applied by adding a retry or increasing a timeout without understanding why the step actually failed: recovery is to revert that band-aid, identify the actual mechanism, and apply a targeted fix.
- Local reproduction is skipped because "it's probably just CI being flaky," and the change is merged with the check bypassed: recovery is to treat any bypass as provisional, immediately follow up with a real investigation, and revert if the same failure recurs post-merge.
- A Windows-authored change breaks Linux CI runners due to path separators or case-sensitive imports: recovery is to test path-handling code against the actual runner OS (or a matching container/VM locally) rather than assuming cross-platform behavior.

## Evidence Requirements
Never accept "I re-ran it and it passed" as proof of a fix without an identified root cause — that is indistinguishable from a coincidental pass. Evidence must include the actual failing log excerpt showing the specific error, the diff/commit implicated, the specific environment difference identified (if applicable) with a concrete example (e.g., `path.join` producing `\` vs `/`, an env var present locally but absent in the CI secrets config), and a link to the re-run pipeline showing a full clean pass after the fix. A claim of "fixed the CI failure" must reference the specific root cause, not just a green badge.

## Outputs
- A root-cause statement identifying the specific failing step, the exact error, and whether it was a regression, environment mismatch, or infra flake.
- The applied fix (code or CI-config diff) addressing that root cause.
- A link/reference to the re-run pipeline showing a full clean pass.
- If classified as infra flake, a note on the pattern evidence supporting that classification and any follow-up (e.g., report to infra owners) rather than a silent dismissal.

## Anti-patterns
- Using `--no-verify`, disabling the failing check, or force-merging to unblock a PR instead of fixing the underlying cause — this is explicitly prohibited by this skill's purpose and defeats the point of having the gate.
- Labeling any inconvenient failure "flaky" or "just CI" without pattern evidence — this is often just an unwillingness to investigate a real regression.
- Fixing a failure by adding a retry/sleep/timeout increase without understanding the mechanism — this frequently masks a real regression that will resurface later or in production.
- Debugging only from the CI UI summary without pulling the full raw log — critical error detail is often only in the untruncated log.
- Assuming code that works on the developer's OS will work identically on the CI runner's OS — Windows/Linux path, casing, and line-ending differences are a frequent, specific, and checkable cause that should be verified directly, not assumed away.

## Examples
Example 1: A pipeline fails at the "run integration tests" step with a file-not-found error, but the same tests pass on the developer's Windows machine. Reading the full log shows the test references a fixture path built with a hard-coded backslash (`data\fixture.json`). The CI runner is Linux, where backslash is a literal character, not a path separator. Root cause: OS-specific path handling. Fix: replace hard-coded separators with the language's path-join utility, and re-run the full pipeline on the Linux runner to confirm the fixture now resolves correctly.

Example 2: A pipeline's deploy step fails with an authentication error only on the `main` branch's protected pipeline, not on feature-branch runs. Investigation shows a required secret is scoped only to environments used by protected branches and was renamed in a recent CI config change without updating the deploy job's reference. This is a configuration gap, not an infra flake or code regression — the fix is to correct the secret reference name in the CI config and re-run, confirming the deploy step succeeds, and the resolution is documented instead of retried into passing.
