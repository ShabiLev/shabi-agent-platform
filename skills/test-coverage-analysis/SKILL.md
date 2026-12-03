# test-coverage-analysis

## Purpose
Test-coverage-analysis identifies which critical behaviors of a system are actually exercised by tests versus which are merely reported as "covered" by a line/branch coverage percentage. A high coverage number can hide untested error paths, untested boundary conditions, and untested integration points, while a lower but well-targeted coverage number can mean the things that matter most are genuinely protected. This skill exists to separate vanity coverage metrics from meaningful risk-reducing coverage, and to direct future test-writing effort where it will actually prevent incidents.

## When to use
- When a coverage report/percentage is presented as evidence of quality and needs scrutiny before being trusted.
- Before or after a significant refactor or new feature, to identify which critical paths lack any test protection.
- When prioritizing where to invest limited QA/test-writing time across a codebase or feature area.
- When investigating why a bug reached production despite "good" coverage numbers, to find the gap in what was actually tested.

## When not to use
- For designing the actual test cases for a specific feature — that is test-design's job; this skill identifies gaps and priorities, test-design fills them in.
- For diagnosing a specific failing or flaky test — see flaky-test-investigation or root-cause-analysis instead.
- For verifying a release is safe to ship — use release-gating, which may consume this skill's output as one input but is a broader checklist.
- For one-off exploratory bug hunting without a coverage angle — use exploratory-testing.

## Triggers
"coverage report", "code coverage percentage", "what's not tested", "test gaps", "coverage dropped", "is this well tested", "where should we add tests", "untested code paths", "coverage is 90% but we still get bugs".

## Required context
- Access to the actual test suite and, if available, a coverage tool report (line/branch/function coverage) broken down by file or module — a single aggregate percentage is not enough.
- Knowledge of which modules are business-critical, high-change-frequency, or have caused past incidents (billing, auth, data export, payment, permission checks) versus low-risk boilerplate (generated code, simple getters, static config).
- The recent bug/incident history for the area under review, if available, to check whether past bugs originated in areas that were "covered" on paper.
- Understanding of the test types already present (unit, integration, e2e) so gaps can be classified by the kind of test missing, not just raw percentage.

## Procedure
1. Pull the coverage report at the finest granularity available (per-file/per-function), not just the project-wide aggregate — an 85% overall figure can hide a 20%-covered critical module sitting next to a 100%-covered trivial one.
2. Classify code by risk: business-critical logic (money, auth, data integrity, external-facing APIs), error/exception handling paths, and boundary/edge-case branches are high priority; generated code, simple pass-through functions, and pure UI styling are low priority regardless of their coverage number.
3. For each high-risk area, check not just "is a line executed" but "is the actual behavior asserted" — a test that calls a function without asserting on its output or side effects inflates line coverage while proving nothing; read a sample of the actual test bodies, don't trust the tool's percentage alone.
4. Identify branches that coverage tools mark as partially covered (only the happy path taken) — these are usually the highest-value gaps, since the untested branch is often the error-handling or validation logic that matters most.
5. Cross-reference recent bugs/incidents against the coverage report: if a bug occurred in code that showed high coverage, that is a signal the tests exist but don't assert the right things — flag this specifically rather than just noting "coverage was high."
6. Produce a prioritized list of gaps ranked by risk (impact if broken × likelihood of being touched again), not by raw percentage delta, and recommend concrete test cases or test types to add for the top items.

## Decision rules
- If a module handles money, authentication, permissions, or irreversible data mutation and has partial or no branch coverage on its error paths, treat it as a high-priority gap regardless of the overall project coverage percentage.
- If coverage is high (>90%) but tests only assert "no exception thrown" or "function returned" without checking values, treat the coverage number as unreliable for that module and recommend rewriting assertions before adding more tests.
- If a past production bug traces to code that was already "covered," the fix is not just to add a regression test for that one bug — audit sibling code paths in the same module, since the same shallow-assertion pattern likely repeats there.
- If coverage tooling is unavailable, fall back to manual inspection: list the module's public functions/endpoints and check off which have any test referencing them, and explicitly flag this as a lower-confidence assessment than tool-measured coverage.
- If time/resources are limited, prioritize gaps in code that changes frequently (git history) over stable legacy code with no coverage, since untouched stable code is lower ongoing risk than actively-modified uncovered code.

## Validation
- Read actual test bodies for a sample of "covered" high-risk lines to confirm they contain real assertions on behavior, not just execution.
- Cross-check the coverage tool's per-branch report to confirm which conditional branches are genuinely exercised versus only the default path.
- Where possible, temporarily introduce a deliberate bug (mutation testing style) in a "covered" function and confirm the existing tests actually fail — if they don't, the coverage is nominal, not real.
- Confirm the prioritized gap list against incident/bug history to ensure the highest-risk items identified line up with where problems have actually occurred.

## Failure modes and recovery
- Coverage tool reports aggregate-only numbers with no per-file breakdown: recovery is to regenerate the report with per-file/per-branch granularity enabled, or manually map test files to source files if tooling doesn't support it.
- A module shows 100% line coverage entirely from tests that assert nothing meaningful ("smoke tests" that just call functions): recovery is to explicitly call this out as false confidence and recommend assertion-focused rewrites before counting it as covered.
- Stakeholders push back that "coverage is already high, why are we not shipping faster" when gaps are flagged: recovery is to present the specific untested high-risk branch with a concrete failure scenario (not an abstract percentage argument) to make the risk tangible.
- Time pressure leads to only checking coverage for new code, ignoring that a change to shared/legacy code silently exposed a gap in older, untouched logic: recovery is to always check coverage for anything touched by the current change, including code that "should already be tested."

## Evidence Requirements
Never accept a bare coverage percentage as proof of quality. Every coverage assessment must cite the specific report used (tool name, date/commit it was generated against), the per-file/per-branch breakdown for flagged areas, and direct excerpts of the actual test code being evaluated as either meaningful or shallow. A claim that "module X is well tested" must point to specific test file(s) and specific assertions, not just a percentage number.

## Outputs
- A prioritized gap list: module/function, current coverage state, risk classification, and a concrete recommendation (add test type X for scenario Y).
- Annotated examples of shallow/vanity-covered code with the specific missing assertion identified.
- A short summary distinguishing "reported coverage" from "assessed real coverage" for the areas reviewed, with the delta explained.
- Optionally, a small set of concrete test-case recommendations ready to hand to test-design for implementation.

## Anti-patterns
- Treating a single aggregate coverage percentage as a quality gate without ever looking at which lines are covered — this rewards padding tests around trivial code while leaving critical logic unprotected.
- Writing or accepting tests that execute code without asserting on outcomes purely to raise the coverage number — this actively harms the codebase by creating false confidence.
- Chasing 100% coverage on low-risk boilerplate (generated code, simple DTOs) while high-risk business logic sits at a lower percentage — effort should follow risk, not the path of least resistance to a bigger number.
- Ignoring branch/path coverage in favor of line coverage alone — a fully-covered line can still hide an untested conditional branch that only fires under specific, dangerous conditions.
- Recommending "just write more tests" without specifying which scenarios matter — vague coverage recommendations produce more of the same shallow tests.

## Examples
Example 1: A payment-processing module reports 96% line coverage. Reading the actual tests shows every test calls `processPayment()` with valid input and only asserts "no exception was thrown" — none check the returned transaction status, none exercise the declined-card, insufficient-funds, or timeout branches. These branches show as partially covered in the branch-coverage report. This is flagged as a high-priority gap: the module is nominally covered but the paths most likely to cause customer-facing incidents (failed payment handling) have zero real assertions, and specific test cases are recommended for each declined/error branch.

Example 2: A reporting export feature shows only 60% overall coverage, below the project's usual 80% target, triggering concern. Analysis shows the uncovered 40% is entirely a legacy CSV-formatting helper that hasn't changed in two years and has no related incident history, while the actively-changing date-filtering and row-count logic (which has caused two past data-accuracy bugs) is at 95% coverage with real value assertions. The recommendation is to leave the stable legacy helper as-is and instead add a couple of edge-case tests around date-boundary filtering, since that is where real risk remains despite the higher percentage.
