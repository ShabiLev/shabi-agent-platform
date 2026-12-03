# dependency-upgrade

## Purpose
Govern how a dependency, package, library, SDK, or runtime version is upgraded so the change is safe, reversible, and evidence-backed rather than assumed. This skill exists because dependency bumps are one of the most common sources of silent regressions: a minor-looking version change can carry breaking API changes, transitive dependency conflicts, changed defaults, or removed behavior that only surfaces in production. The goal is to treat every upgrade as a change that must be justified, tested before and after, staged into production, and reversible within minutes if it misbehaves. This is not about blocking upgrades — stale, vulnerable dependencies are their own risk — it is about doing them deliberately.

## When to use
- A package.json, requirements.txt, pom.xml, build.gradle, *.csproj, Gemfile, go.mod, or lockfile change bumps a dependency's major, minor, or patch version.
- A security advisory (CVE, GitHub Dependabot alert, `npm audit`, `pip-audit`) requires an urgent version bump.
- A framework, runtime (Node, Python, JVM, .NET, Android Gradle Plugin), or SDK upgrade is requested to unlock a new feature or drop end-of-life support.
- Someone proposes "just bump it to latest" without having read the changelog or run the test suite.
- A previous upgrade attempt was rolled back and needs a safer retry.

## When not to use
- No version number, lockfile, or manifest is actually changing — this is not a general code-quality or refactor skill.
- The change is adding a brand-new dependency for the first time (that is a design/architecture decision — pair with solution-architecture-design and security-review instead of treating it as an "upgrade").
- The task is patching application code unrelated to any third-party package version.

## Triggers
- Prompts containing "upgrade", "update dependency", "bump version", "latest version", "Dependabot", "renovate", "CVE", "security patch", "breaking change", or a specific package name plus a version number.
- A CI failure that first appeared right after a lockfile diff.
- A request to modernize a stack ("move to Java 21", "upgrade to Android Gradle Plugin 8", "React 18 migration").

## Required context
- The exact current version and the exact target version (not "latest" — pin it).
- The dependency's changelog, release notes, or migration guide for every version between current and target (use the current-documentation skill to fetch these live rather than relying on training-data memory, since package behavior changes constantly).
- The full existing test suite and its current pass/fail baseline before touching anything.
- Where this dependency is used in the codebase (direct API calls, config it drives, transitive dependents) so breaking-change notes can be matched against real usage.
- The project's rollback mechanism: lockfile history, container image tags, deployment revision history, or feature-flag gating.

## Procedure
1. Record the baseline: run the full test suite (unit, integration, and any smoke/e2e checks available) on the current version and capture pass/fail counts and timings before making any change.
2. Fetch and read the changelog/release notes/migration guide for every intermediate version, not just the target, via current-documentation — do not upgrade based on memory of what a library "used to" do.
3. Classify the upgrade: patch (bug fixes, low risk), minor (new features, usually additive), or major (explicit breaking-change risk) — treat major bumps as requiring the full procedure below even under time pressure.
4. Apply the version bump in isolation (its own branch/commit), update the lockfile, and re-resolve transitive dependencies; check for conflicting peer/transitive version requirements.
5. Re-run the full test suite plus any code paths flagged as affected by the changelog; add or update tests for behavior the changelog says changed, if coverage is missing.
6. Compare before/after results line by line — new failures, new warnings, changed timing, and changed output are all signal, not noise.
7. Stage the rollout: land it behind a flag, on a canary/staging environment, or on a lower-risk service first, with a defined observation window before wider rollout.
8. Define and write down the rollback plan (revert commit hash, previous lockfile, previous container tag) before the change ships, not after something breaks.

## Decision rules
- If any previously-passing test now fails, the default action is to stop and investigate — never edit or delete the failing test to force the upgrade through; the test is reporting real signal until proven otherwise.
- If the changelog documents a breaking change that touches code actually present in this repo, that code must be updated and covered by a test before the upgrade is considered done, not left as a follow-up.
- If the target version's release is less than a few weeks old with no changelog available yet, prefer the previous stable release unless there is a specific security reason to move to the newest one.
- Security-driven upgrades (CVE fixes) take priority over feature-driven ones and may justify a smaller staging window, but never justify skipping the test run.
- If the upgrade cannot be isolated from unrelated changes in the same commit, split it out — dependency bumps should be reviewable and revertible on their own.

## Validation
- Full test suite passes at the same or better rate than the recorded baseline; any reduction in pass rate is a blocker, not a footnote.
- Lockfile is regenerated (not hand-edited) and committed, so the resolved dependency tree is reproducible.
- The application starts, builds, and (where applicable) passes a smoke/manual check in a staging-like environment on the new version.
- No new deprecation warnings or errors appear in logs that were absent on the baseline run.
- The rollback path has been confirmed to exist (e.g., previous lockfile/tag is still retrievable) before the upgrade is called complete.

## Failure modes and recovery
- Test suite fails after the bump: do not silently mark tests as skipped/xfail to "unblock" the upgrade; diagnose whether the failure is a real breaking change (fix the code) or a flaky/environmental issue (use flaky-test-investigation) before proceeding.
- Transitive dependency conflict (peer dependency errors, version resolution deadlock): document the conflict, check if an intermediate version resolves it, and avoid forcing resolution with overrides/resolutions fields unless the implications are understood and recorded.
- Behavior changed silently (no test caught it, but manual/staging check shows different output): treat this as a test-coverage gap — add the missing test, then decide whether to proceed or roll back.
- Production issue discovered post-rollout: execute the pre-defined rollback immediately (revert the version/lockfile), then investigate root cause with root-cause-analysis before re-attempting.
- Vulnerable/urgent CVE upgrade conflicts with a major breaking change: escalate rather than choosing silently between "stay vulnerable" and "ship a breaking change" — this is a judgment call for a human owner.

## Evidence Requirements
- Before/after test suite output (pass/fail counts, names of any newly failing tests) captured verbatim, not summarized from memory.
- A link to or quoted excerpt from the changelog/migration guide actually consulted, with the specific breaking-change entries relevant to this codebase called out.
- The exact old and new version strings and the lockfile diff.
- Confirmation of the staged-rollout mechanism used (flag name, canary environment, percentage rollout) and the observation window applied.
- The rollback command/procedure, stated explicitly, not assumed to be "obvious."

## Outputs
- A version-bump change (manifest + lockfile) isolated from unrelated edits, with a clear commit message stating old version, new version, and why.
- A written summary of breaking changes found, which ones affect this codebase, and how each was addressed.
- Before/after test evidence attached to the change (PR description, commit message, or accompanying notes).
- A documented rollback plan and, where relevant, a staged-rollout plan with success criteria for moving to full rollout.

## Anti-patterns
- Bumping to "latest" without reading any changelog because "it's probably fine."
- Deleting, skipping, or loosening a failing test's assertions solely to make an upgrade PR go green.
- Upgrading a major version and a feature/refactor in the same commit, making it impossible to revert one without the other.
- Shipping straight to 100% production traffic with no canary/staging window "to save time."
- Treating a security-patch upgrade as an excuse to also silently upgrade unrelated dependencies in the same change.

## Examples
- A Node service needs `axios` bumped from 0.27 to 1.x for a CVE fix. The changelog shows a breaking change to default error handling on non-2xx responses; grep finds three call sites relying on the old behavior; those are updated and covered by new tests; full suite run before and after; rollout is staged via canary for 24 hours before full deploy; rollback is "redeploy previous container tag."
- An Android app upgrades Android Gradle Plugin from 7.x to 8.x. current-documentation is used to pull the official migration guide; namespace declaration changes are applied; the full instrumented test suite and a manual smoke run on a physical device are both required before merge, per android-development and mobile-qa-testing conventions.
- A request to "just bump everything in package.json to latest" is declined as stated; instead each dependency is evaluated individually against its changelog, and only the CVE-driven ones are prioritized for this cycle, with the rest logged for a future planned upgrade.
