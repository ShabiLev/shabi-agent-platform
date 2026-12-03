# Safe Refactoring

## Purpose
Change the structure of code without changing its behavior, in small reversible steps protected by tests. Keeps refactoring separate from feature work so a regression can be bisected.

## When to use
- Code is hard to change or duplicated and a behavior-preserving restructure is requested.
- A feature needs a preparatory restructure before it can be added cleanly.
- Technical-debt-review identified a specific hotspot to fix.

## When not to use
- The change alters behavior; use test-driven-development and the feature or bug-fix workflow.
- No tests exist and none can be added; first add characterization tests, or escalate the risk.
- Cross-service redesign; use solution-architecture-design.

## Procedure
1. State the behavior that must stay identical and the public surface (functions, endpoints, schemas, file formats) that must not change.
2. Check existing coverage on the target area; if thin, write characterization tests that pin current behavior, including odd edge cases, before touching code.
3. Run the suite and record the baseline result; if it is already red, stop and report instead of refactoring.
4. Apply one named refactoring step at a time (rename, extract, inline, move); run tests after each step; commit or checkpoint each green step separately.
5. Never mix a refactor step with a behavior or formatting-wide change in the same commit.
6. Compare public surface before and after (signatures, exported names, schema, CLI output) and list any difference as a defect.
7. Re-run the full relevant suite and report the delta in files, lines and test counts.

## Validation
- All tests that passed before still pass; the same number of tests ran.
- Public interfaces are unchanged or the difference is intentional and called out.
- Each step is independently revertable.

## Evidence Requirements
- Baseline and final test outputs with counts.
- Diff summary per step.
- Public-surface comparison result.

## Outputs
- Refactoring plan with ordered steps.
- Green checkpoints.
- Before/after surface comparison.

## Anti-patterns
- Refactoring and feature work in one change; regressions become unbisectable.
- Deleting or loosening a failing test to continue.
- Large rewrite justified as a refactor; if steps cannot be small, treat it as a redesign.
