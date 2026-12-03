# test-evidence-collection

## Purpose
Test-evidence-collection defines what counts as valid, independently verifiable proof that a piece of work was completed and behaves as claimed, and how to package that proof so a reviewer can check it without re-doing the work from scratch. Completion claims without evidence ("I tested it, it works", "the tests pass") are unverifiable and, in an environment where the same rule "never claim success without verification" governs all work, must never be the basis for closing a task. This skill exists to make evidence collection and packaging a deliberate, repeatable step of finishing any testable piece of work.

## When to use
- Before marking any task, ticket, or PR as done when the definition of done includes "tested" or "verified."
- When a completion claim needs to be handed to a reviewer, stakeholder, or another agent/person who was not present for the work and cannot see the raw session.
- When assembling a release, incident, or security-review package that needs to withstand independent scrutiny.
- Whenever a statement like "it works," "tests pass," "verified in prod," or "confirmed fixed" is about to be made — pause and check whether the backing evidence actually exists and is attached.

## When not to use
- For designing what to test in the first place — that's test-design, api-testing, e2e-testing, etc.; this skill is about proving the result of testing already performed, not deciding what to test.
- For the specific post-deploy production check itself — release-validation defines what to check; this skill defines how to prove that check was actually done and package the result.
- For deep forensic analysis of a specific failure — root-cause-analysis and ci-failure-investigation own that; this skill is about evidencing outcomes, not diagnosing causes.

## Triggers
"how do I prove this works", "attach evidence", "show your work", "reviewer needs proof", "test results", "screenshot as proof", "CI run link", "verification package", "this claims to be fixed", "did you actually test it".

## Required context
- The specific claim being made (what was changed, what behavior is claimed to now work or be verified) so the evidence can be matched to the claim precisely, not generically.
- Access to the actual system/environment where the behavior was exercised (so real output, not simulated/assumed output, can be captured).
- Knowledge of what evidence types are meaningful for this kind of claim (a UI change needs a screenshot; an API change needs request/response logs; a data change needs before/after query results; a security fix needs a specific negative-test result showing the exploit no longer works).
- The audience for the evidence — a reviewer who will independently check it should get artifacts they can open and inspect themselves, not just a narrative description.

## Procedure
1. Identify the precise claim first ("endpoint X now returns 404 for unauthorized users" is checkable; "auth is fixed" is not) — vague claims cannot be evidenced, so sharpen the claim before collecting proof.
2. Choose evidence types that directly demonstrate the claim: automated test run output/logs and a link to the CI run for functional claims; screenshots or screen recordings for UI/visual claims; raw request/response payloads and status codes for API/contract claims; a before/after query result set (with row counts) for data-integrity claims; a reproduction-then-fix pair for bug fixes (show the bug reproduced before the fix, and the same steps passing after).
3. Capture evidence directly from the real execution, not reconstructed afterward from memory — run the command, take the screenshot, save the log at the time of verification, so the artifact is a primary record, not a paraphrase.
4. Include enough surrounding context in each artifact for independent verification: full command invoked (not just its output), timestamp, environment/branch/commit it was run against, and, for logs, enough lines before/after the relevant line to show it isn't cherry-picked.
5. Package the evidence alongside the claim in the deliverable (ticket, PR description, release notes) as attached files or direct links, not as a description of what the evidence would show — "see attached screenshot" beats "the UI looked correct."
6. When a claim can't be evidenced (e.g., no access to production to confirm, no way to reproduce an intermittent issue), state that explicitly as an open verification gap rather than substituting a confident-sounding but unproven statement.

## Decision rules
- If a completion claim has no attached artifact a reviewer can independently open (log, screenshot, link, query output), treat the claim as unverified regardless of how confidently it's stated — words are not evidence.
- If the available evidence only weakly supports the claim (e.g., a screenshot of a form but no proof the underlying data was actually saved), gather the stronger evidence (a subsequent query/API check confirming persistence) rather than accepting the weaker artifact as sufficient.
- If evidence collection would require access that isn't available (e.g., no production credentials), report the gap explicitly and either escalate for access or narrow the claim to what could actually be verified (e.g., "verified in staging; production verification pending access").
- If a claim concerns something previously broken, prefer before/after pairs (reproduce broken state, then show fixed state under identical steps) over a single "now it works" screenshot, since a single after-only screenshot cannot rule out the possibility the scenario was never actually broken or never actually retested.
- If time is short, prioritize evidence for the highest-risk claims (security, data integrity, money) over low-risk cosmetic claims — not all claims warrant equally heavy evidence packages.

## Validation
- A reviewer with no other context should be able to open the attached evidence and reach the same conclusion independently, without needing to trust the claimant's narrative.
- Cross-check that the evidence's metadata (timestamp, environment, branch/commit, user account) actually matches the claim being made — evidence from the wrong environment or an old run does not support a current claim.
- Where feasible, spot-check by re-running one piece of evidence collection yourself (e.g., re-run the referenced query, reload the referenced CI link) to confirm it's live and matches what's described, not a stale or broken link.

## Failure modes and recovery
- Evidence is described in prose ("ran the tests, all green") with no attached log or link: recovery is to go back and capture/attach the actual run output or CI link before the claim is accepted.
- A screenshot is provided but is cropped to exclude the URL bar, timestamp, or relevant context, making it unverifiable which environment/state it reflects: recovery is to recapture with full context visible (URL, environment banner, timestamp) or supplement with a corroborating log entry.
- Evidence is stale (a screenshot from an earlier version of the code, taken before the last fix) and is presented as current proof: recovery is to always timestamp evidence and, before final submission, recapture anything older than the most recent relevant change.
- A CI run link is provided but the run actually failed on a different, unrelated step and the referenced job is not what's claimed: recovery is to open the link and confirm the specific check status referenced actually matches the claim, not just that a pipeline ran.

## Evidence Requirements
This skill is itself about evidence requirements, so they are stated directly rather than as a separate abstraction: never accept an unverified statement as proof. Concretely, valid evidence includes — test run output/logs with pass/fail counts and a timestamp; a working link to the specific CI run and job/step; screenshots or recordings that include enough surrounding UI (URL, environment indicator, timestamp) to confirm context; raw request/response payloads with status codes for API claims; before/after query result sets with row counts for data claims; and security-finding scan output or a specific negative-test result for security claims. A narrative description of any of the above, without the artifact itself attached, does not meet this bar.

## Outputs
- A verification package: the specific claim stated precisely, paired with the specific evidence artifact(s) that support it.
- Clearly labeled evidence files/links with enough metadata (timestamp, environment, commit) for independent review.
- An explicit list of any claims that could not be evidenced, with the reason (access, environment, reproducibility) rather than a silently dropped gap.
- Where relevant, a before/after pair demonstrating the change (not just an after-only snapshot) for bug-fix claims.

## Anti-patterns
- Writing "tested and confirmed working" with no attached artifact — this is exactly the unverified-statement pattern this skill exists to prevent.
- Attaching evidence that doesn't actually correspond to the claim (e.g., a screenshot of the code editor instead of the running behavior, or a passing unit test when the claim is about end-to-end behavior).
- Reusing old evidence from a previous, similar-looking fix instead of recapturing current evidence for the current change.
- Cherry-picking a single passing log line out of a mixed run without showing that the overall run wasn't failing elsewhere — this can misrepresent a partially-failing run as fully passing.
- Treating "I would expect this to work because the code looks right" as a substitute for actually running and capturing the behavior.

## Examples
Example 1: A PR claims "fixed the null-pointer bug on the receipts export." The evidence package includes: the exact reproduction steps and a log excerpt of the crash before the fix (commit hash noted), the same steps run against the fixed commit showing a successful export with the output row count, and a link to the CI run showing the added regression test passing. A reviewer can independently open the before/after logs and the CI link without needing to trust the description alone.

Example 2: A claim states "the new API endpoint matches the documented contract." The evidence package includes the raw request sent (method, headers, body) and the raw response received (status code, headers, body) for both a valid-input case and a known invalid-input case, plus the specific section of the API contract/schema being checked against, with a note on which fields were verified to match and which (if any) diverged. This lets a reviewer check the response against the contract directly instead of trusting a summary like "looks compliant."
