# Evidence Policy

## Rules
- Every claim of "done", "fixed", or "working" must be backed by concrete evidence.
- Valid evidence includes: automated test results, browser screenshots, console/network checks, database query validation (before/after), CI run results, security scan/finding output, and release metadata (version, changelog, tag).
- Evidence must be attached or referenced at the point the claim is made, not promised for later.
- If evidence cannot be produced, say so explicitly and state what is missing.

## Rationale
Unverified confidence is indistinguishable from a guess. Evidence is what lets a reviewer, a teammate, or a future incident responder trust a change without re-deriving it themselves.

## Exceptions
- Never accept "looks good", "should work", "probably fixed", or similar unverified language as a substitute for evidence.
- Read-only investigation or planning steps do not require evidence, but any resulting code/config/data change does before it is called complete.
- If evidence is genuinely unavailable (e.g., no test environment), the response must flag the gap as a risk, not omit it.
