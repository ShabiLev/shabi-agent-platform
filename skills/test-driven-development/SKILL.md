# Test-Driven Development

## Purpose
Drive a code change with a failing test first, then the smallest change that passes, then a safe cleanup. Produces evidence that the test failed for the right reason before the fix existed.

## When to use
- Implementing new behavior or a bug fix where the behavior can be expressed as an automated test.
- A requirement set with acceptance criteria exists and needs executable checks.
- A reviewer asks for proof that a test actually guards the change.

## When not to use
- Exploratory spikes whose code will be thrown away; use exploratory-testing and write tests when the approach is chosen.
- Pure configuration or documentation changes with nothing executable to assert.
- Refactoring with no behavior change and existing coverage; use safe-refactoring.

## Procedure
1. Pick one acceptance criterion and write the smallest test that expresses it using the project's existing test framework and conventions.
2. Run the test and confirm it FAILS, then read the failure message and confirm it fails for the intended reason (missing behavior), not a typo or import error. Keep the failing output as RED evidence.
3. Write the minimum production change that makes the test pass; do not add behavior no test demands.
4. Run the new test and the surrounding suite; keep the passing output as GREEN evidence.
5. Refactor only while all tests are green; re-run after each cleanup step.
6. Add a negative or boundary test for the same criterion before moving to the next criterion.
7. Repeat per criterion; commit message or change notes list which tests cover which requirement ID.

## Validation
- The new test fails before the production change and passes after it, with both outputs captured.
- A temporary revert of the production change makes the test fail again (mutation sanity check) for at least the key assertion.
- No pre-existing test was weakened, skipped or deleted to get to green.

## Evidence Requirements
- RED output (command, exit code, failing assertion text) and GREEN output (command, exit code, counts).
- Diff showing the test and production change together.
- Statement of which tests could not be run and why; absence of a run is not a pass.

## Outputs
- Failing-then-passing test pair with captured outputs.
- Minimal production change.
- Requirement-to-test mapping.

## Anti-patterns
- Writing the test after the code and calling it TDD; there is no RED evidence.
- Asserting on implementation details so the test breaks on every refactor.
- Making a failing test pass by weakening the assertion or mocking away the behavior under test.
