# Release Policy

## Rules
A release candidate is not complete until all applicable gates pass:
- Version bump and changelog/release notes are accurate and present.
- Automated tests pass.
- Independent QA has signed off on substantial changes.
- Browser verification has run when enabled and relevant.
- Security review has run when enabled and relevant.
- FlowProof has run when enabled.
- Git state is intentional (correct branch, scoped commits, no stray changes).
- PR and CI validation are complete.
- Post-release verification confirms the release behaves as expected in its target environment.

## Rationale
Each gate catches a different failure mode -- skipping any one of them reintroduces the exact risk it exists to remove. A release is only as safe as its weakest checked gate.

## Exceptions
- FlowProof is an independent, external release gate. This platform never simulates, mocks, or overrides a FlowProof result -- if FlowProof is enabled, its actual output is required, not a stand-in.
- A gate may be marked not-applicable only when it genuinely does not apply (e.g., no UI change means no browser verification), never to save time.
- Any skipped or failed gate must be surfaced explicitly before calling a release ready.
