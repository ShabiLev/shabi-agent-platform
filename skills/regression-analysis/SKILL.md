# regression-analysis

## Purpose
Regression analysis exists to answer one question before anything ships: what previously-working behavior is put at risk by this specific change, and how much of it needs to be re-verified. It replaces the reflex of "re-run everything" or "re-run nothing" with a deliberate, diff-driven, blast-radius-scoped regression suite. The goal is not to prove the new feature works (that is functional testing) but to prove the rest of the system still behaves the way it did before the change landed.

## When to use
Use this whenever a diff or PR touches shared code, shared schema/config, or a module with multiple callers, and before any release-gating or release-validation sign-off. Use it for hotfixes to production code, refactors of shared utilities, and dependency bumps that touch many call sites. It is the right tool whenever the question is "did this change break something that used to work," as distinct from "does the new thing work."

## When not to use
Do not use this as a catalog of input techniques — negative-testing (invalid input) and boundary-testing (edge values) are input-design techniques that may run *inside* a regression suite, but they are not what this skill is for. Do not use this in place of exploratory-testing when the goal is open-ended discovery of a brand-new feature with no prior behavior to protect. Do not treat this as the full release gate — release-validation combines this with several other skills.

## Triggers
"did this break anything else", "regression risk", "blast radius", "what could this change affect", a PR touching a shared/core module, a hotfix to production code, a refactor of a shared utility or shared DB schema/column, a dependency upgrade touching many callers.

## Required context
The actual diff (not just a PR description), a call graph or ability to grep for symbol usages across the repo, an inventory of existing automated test coverage for the affected area, recent incident history for the touched code, and current feature-flag/config state that might change which code path executes.

## Procedure
1. Read every changed file in the diff directly — do not rely on a summary of the PR.
2. Classify each change: pure addition (low blast radius) vs. modification of shared logic/schema/config (high blast radius) vs. deletion/rename (breaks callers outright).
3. For each changed symbol (function, endpoint, schema field, query), trace direct and transitive callers/consumers with full-text search, not just IDE "find references," which can miss dynamic or reflective calls.
4. Cross-reference the blast-radius list against existing test coverage to find which affected paths have zero tests.
5. For coverage gaps, execute targeted checks on the previously-working behavior itself, not just the new behavior sharing that code path.
6. Prioritize by risk: shared auth/permissions/money/data-integrity code outranks cosmetic UI paths.
7. Run the regression subset scoped to the blast radius plus a smoke pass of core flows; fall back to a full-suite run only when the blast radius genuinely cannot be scoped with confidence.
8. Capture before/after behavior for at least one representative case per affected consumer.

## Decision rules
If the blast radius touches shared auth/session/permission code, expand scope to authorization regression regardless of the ticket's stated scope. If a shared DB schema/column changes, check every query or report referencing that table before signing off. If an affected path has zero test coverage, treat it as unverified and say so — do not silently count it as passing. If blast radius cannot be determined (dynamic dispatch, config-driven behavior, reflection), escalate to a full-suite run instead of guessing.

## Validation
Produce an enumerated diff-vs-callers trace, actual before/after execution output (command logs, screenshots, or query results) for each item in the regression subset, and explicit confirmation — with real run output — that previously-passing tests still pass, not an assumption that they should.

## Failure modes and recovery
Scoping the suite too narrowly and missing an indirect consumer reached only through dynamic dispatch: recover by re-deriving blast radius with a repo-wide text search for the symbol name, then testing the missed consumers. Mistaking "no test failures" for "no regression" when the affected path has no coverage at all: recover by explicitly flagging untested affected paths as unverified rather than reporting them as passing.

## Evidence Requirements
Never accept "tests pass" as proof of no regression when blast-radius analysis shows untested affected paths — flag those explicitly. Never accept "CI is green" as regression proof unless CI is confirmed to cover the specific consumer paths identified. Require actual command output, log excerpts, or before/after query results for the top-priority affected paths — a verbal assurance is not evidence.

## Outputs
A blast-radius list (changed symbol → affected modules/consumers), the regression test subset with inclusion rationale, before/after evidence per item, an explicit list of untested/unverifiable affected paths, and a pass/fail regression verdict with residual risk called out.

## Anti-patterns
Running the entire test suite instead of doing blast-radius analysis first — full-suite-green still doesn't prove untested paths are fine. Testing only the new/changed behavior while ignoring old behavior sharing the same code path. Trusting a PR author's "low risk" label without independently tracing callers. Treating a green CI pipeline as proof when CI's coverage of the affected area is unknown. Skipping regression analysis on "small" schema/config changes, which are frequently the highest blast radius.

## Examples
A PR renames a field in a shared MongoDB document schema used by four report exports. A grep for the old field name across the repo finds six usages, not the four the author mentioned; two report scripts silently default to null instead of erroring. Regression analysis catches this before release by running each of the six consumers against a staging dataset and diffing output row counts before and after. In a second case, a change to a shared date-window helper used across several SQL Server reporting stored procedures is regression-tested by tracing every SP calling the helper and verifying month-boundary and timezone-sensitive reports produce identical KPI numbers before and after on a fixed historical date range, catching an off-by-one-day shift that would otherwise have shipped silently.
