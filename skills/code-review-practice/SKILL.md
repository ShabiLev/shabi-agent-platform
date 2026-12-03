# Code Review Practice

## Purpose
Review a diff for correctness, risk, test adequacy and maintainability with evidence-backed findings. The reviewer is independent of the author and never approves on the author's claim alone.

## When to use
- A change is ready for review and an independent reviewer is required by the workflow or risk level.
- A reviewer needs a consistent checklist and a way to rate finding severity.
- A previous review round produced fixes that must be re-verified.

## When not to use
- The reviewer would be the author of the change; independence is required, so escalate to another reviewer.
- Security-specific review of a design; use security-review or threat-modeling.
- Test execution only; use the senior-qa test skills.

## Procedure
1. Read the stated intent (ticket, requirement IDs) first, then the full diff, not only the summary.
2. Check correctness: edge cases, error paths, off-by-one, null and empty input, concurrency, resource cleanup, and behavior on invalid configuration.
3. Check tests: does each changed behavior have a test, would the test fail without the change, and are negative cases covered.
4. Check risk: data loss, permissions, secrets, logging of sensitive data, backwards compatibility, migration and rollback.
5. Run or inspect the tests yourself where possible; do not rely on a CI badge or the author's statement.
6. Write each finding with severity (blocker, major, minor, nit), the file and line, the failure scenario, and a suggested direction; separate facts from opinions.
7. Re-review the fix for every blocker and major finding and record the verdict per finding.

## Validation
- Every blocker and major finding is resolved or explicitly accepted by a named owner.
- The reviewer identity differs from the author identity.
- Findings cite concrete evidence (line, output) rather than impressions.

## Evidence Requirements
- Review notes with finding list, severities, and resolution status.
- Commands the reviewer ran and their outputs.
- Reviewer and author identities.

## Outputs
- Review verdict (approve, request changes, block).
- Findings with evidence.
- Re-review confirmation.

## Anti-patterns
- Approving because tests are green in CI without reading the diff.
- Style-only reviews that miss behavior and risk.
- Vague findings with no scenario; they cannot be verified as fixed.
