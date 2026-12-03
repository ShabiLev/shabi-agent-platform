# Dependency Management Policy

## Rules
- Before upgrading a dependency, check its changelog/release notes for breaking changes relevant to this codebase.
- Run the full test suite before and after a dependency change to isolate regressions introduced by the upgrade.
- Have a rollback plan (pinned previous version, lockfile diff) before applying an upgrade.
- Never silently downgrade or remove a dependency as a side effect of another change -- call it out explicitly.
- Never bypass or weaken a failing test suite to force an upgrade through.

## Rationale
Dependency changes are a common source of regressions that are easy to introduce and hard to trace after the fact. Changelog review plus before/after test runs catch most breakage before it ships.

## Exceptions
- Patch-level security fixes may be fast-tracked with a lighter changelog review, but the before/after test run and rollback plan still apply.
- If the test suite is already failing before the upgrade for unrelated reasons, document that baseline explicitly rather than treating post-upgrade failures as pre-existing without verification.
