# Quality Policy

## Rules
- Verify the requested outcome actually happened -- not just that the implementation exists in code.
- Tests must be proportional to risk: trivial changes need light checks, high-impact changes need thorough ones.
- Independent QA is required for substantial functional changes -- the author's own read-through does not count.
- Negative and boundary testing are first-class requirements, not optional extras: test invalid input, empty state, limits, and failure paths.
- Browser verification is mandatory when it is enabled and relevant to the change (UI, frontend behavior, rendered output).
- Passing unit tests alone are never sufficient proof of a user-facing outcome.

## Rationale
Code that compiles and unit tests that pass only prove the code does what the author thinks it does -- not that it satisfies what the user actually asked for. Real verification closes that gap.

## Exceptions
- Pure refactors with an unchanged, already-covered test suite may rely on existing tests rather than requiring new independent QA, but this must be stated explicitly.
- If browser verification is unavailable in the environment, say so and flag it as an open risk rather than skipping the requirement silently.
