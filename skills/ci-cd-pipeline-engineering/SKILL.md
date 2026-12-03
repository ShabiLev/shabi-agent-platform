# ci-cd-pipeline-engineering

## Purpose
Design and maintain build-test-release pipelines (GitHub Actions or equivalent) that are fast, deterministic, and safe to depend on for release decisions. This covers caching strategy, matrix testing across operating systems and runners (explicitly including both Windows and Linux where the project targets both), branch protection and required-check configuration, artifact handling, environment/secret configuration in the pipeline itself, and deployment steps that can be rolled back. The goal is a pipeline whose green checkmark is actually trustworthy — if it says a change is safe to release, that claim has to hold.

## When to use
- Creating or modifying a GitHub Actions workflow (or other CI system) covering build, test, lint, or deploy stages.
- Adding a new OS/runner/language-version target to an existing test matrix, or debugging why one matrix leg fails while others pass.
- Configuring branch protection rules, required status checks, or merge-queue behavior.
- Designing or changing a deployment/release job, including artifact publishing, environment promotion, or rollback steps.
- Diagnosing slow CI runs and deciding what to cache or parallelize.

## When not to use
- Debugging a single already-configured CI run's failure with no pipeline design change involved — that's ci-failure-investigation, not this skill.
- Application-level test design (what tests to write) — that's test-design; this skill is about where and how tests execute, not which tests exist.
- One-off local script automation that never runs in CI.

## Triggers
- Prompts containing "GitHub Actions", "workflow", "CI pipeline", "build matrix", "required checks", "branch protection", "artifact", "deploy step", "release pipeline", or "runner".
- A request to add Windows and/or Linux coverage to CI, or to speed up a slow pipeline.
- A new deployment target or environment (staging, prod, multiple regions) needing pipeline support.
- Repeated CI flakiness traced to environment/runner differences rather than the code itself (cross-reference flaky-test-investigation for the diagnosis, this skill for the structural fix).

## Required context
- The current workflow file(s) as they exist today — read them before proposing changes; do not redesign a pipeline from a blank assumption.
- Which OS/runner combinations the project actually needs to support in production (do not add a Windows or Linux leg speculatively without a real target).
- What is currently a required status check for merge, and what branch protection rules exist, so changes don't silently weaken them.
- Any existing caching (dependency caches, build caches) and its cache-key strategy, to avoid duplicating or invalidating it incorrectly.
- The deployment target(s) and how rollback currently happens (or doesn't) for each.

## Procedure
1. Read the existing workflow(s) end to end before changing anything; map out current jobs, their trigger conditions, and their dependencies on each other.
2. For matrix changes, add the new OS/runner/version leg alongside existing ones rather than replacing them, and verify path/shell differences (e.g., PowerShell vs POSIX shell, path separators, line endings) are handled per-OS rather than assumed identical.
3. Add or tune caching keyed on lockfile hashes (or equivalent) so cache invalidates correctly when dependencies change, and verify a cache-miss run still succeeds (a pipeline that only works with a warm cache is broken).
4. Configure required status checks to match the jobs that must pass before merge; confirm branch protection actually references the current job names (renamed jobs silently stop being enforced if the protection rule isn't updated to match).
5. For deployment/release jobs, add explicit environment configuration (secrets scoped to the right environment, approval gates for production where required) and confirm the previous deployment artifact/version remains retrievable for rollback.
6. Add or verify artifact handling: build outputs are uploaded with clear, versioned names; test/coverage reports are published in a way a human can inspect without re-running the pipeline.
7. Run the pipeline (or its equivalent locally/dry-run) to confirm the change works before merging, rather than trusting the YAML to be correct by inspection alone.
8. Document any new required secrets/environment variables the pipeline now needs, per configuration-secrets-management conventions, so they don't end up hardcoded in the workflow file.

## Decision rules
- A required status check must correspond to a real, currently-passing job name — an outdated or renamed check silently protecting nothing is worse than no check at all, and must be fixed, not left.
- Matrix legs are added only for OS/runtime combinations the project actually ships to or supports; speculative matrix expansion adds cost and flake surface without payoff.
- Deployment jobs to production must have a rollback path defined before they're enabled; a one-way deploy step is not acceptable for a production environment.
- Secrets used by the pipeline are referenced from the CI system's secret store, never embedded literally in the workflow YAML, per configuration-secrets-management.
- If a caching change makes a run faster but introduces any risk of stale/incorrect cached artifacts being used, correctness wins over speed — invalidate more aggressively rather than risk silently stale builds.

## Validation
- The full matrix (including any newly added Windows/Linux legs) passes on a clean run with a cold cache, not just a warm one.
- Branch protection's required checks list is confirmed, by inspection of the repo settings or equivalent, to match the current job names in the workflow file.
- A deliberate rollback dry run (or documented rollback procedure) exists for any new/changed deployment step.
- Artifacts (build outputs, test reports, coverage) are inspectable from the CI run without needing to re-run anything locally.
- No secret value appears in workflow logs, even at verbose/debug logging levels.

## Failure modes and recovery
- A matrix leg fails only on one OS (commonly Windows): treat this as a real signal of an OS-specific bug (path handling, line endings, shell differences), not something to skip or mark `continue-on-error` to make CI green.
- Cache produces stale results (tests pass with cache but fail from clean): fix the cache key to properly reflect all invalidating inputs rather than disabling caching entirely as a blunt workaround, unless time pressure genuinely requires the temporary removal — and if so, say so explicitly and follow up.
- Required check silently stopped enforcing after a job rename: restore branch protection to reference the current job name immediately; treat any period where this went unnoticed as a gap worth flagging.
- A deployment step fails partway through with no rollback defined: this is treated as a design gap to fix as part of the same change, not just a one-time incident to patch around — pair with incident-response if it already caused a live outage.
- Pipeline becomes slow enough to block releases: profile which job/step actually dominates runtime before reaching for parallelization or caching changes; don't guess.

## Evidence Requirements
- A link to or log excerpt from a full green pipeline run on the changed workflow, including any newly added matrix legs, executed from a cold cache at least once.
- Confirmation (screenshot, settings export, or explicit statement of what was checked) that branch protection required-check names match current job names.
- The rollback procedure for any new/changed deployment job, stated explicitly, not left implicit.
- Any new environment variables/secrets the pipeline needs, listed explicitly, with confirmation they are sourced from the CI secret store rather than hardcoded.

## Outputs
- Updated workflow YAML with clear job names, correct trigger conditions, and matrix coverage matching actual support targets.
- A confirmed, current branch-protection configuration aligned to the workflow's job names.
- A documented rollback procedure for each deployment/release job.
- A short note on caching strategy and cache-key basis, so future changes don't accidentally invalidate or bypass it.

## Anti-patterns
- Adding `continue-on-error: true` to a failing matrix leg just to get a green pipeline, without investigating why that leg fails.
- Leaving branch protection pointing at a job name that no longer exists after a workflow rename/restructure.
- Hardcoding a secret value directly into a workflow YAML file "just for this one deploy."
- Shipping a production deploy job with no defined way to roll back if the new version misbehaves.
- Expanding the test matrix to OS/runtime combinations nobody actually deploys to, inflating CI time and flake surface for no real coverage benefit.

## Examples
- A project currently tests only on Linux runners is asked to add Windows coverage because the app also ships a Windows build. The matrix is expanded to include a `windows-latest` leg alongside the existing Linux one; a PowerShell-specific path-separator bug surfaces immediately on the new leg and is fixed rather than suppressed; branch protection is updated to require both legs.
- A workflow rename from `test` to `run-tests` silently breaks the branch protection rule still requiring a check literally named `test`; this is caught during a pipeline review and the required-check name is corrected to match.
- A production deploy job currently has no rollback step; before enabling auto-deploy on merge to main, a rollback job is added that redeploys the previous tagged artifact, and this is validated with a dry run before the auto-deploy is turned on.
