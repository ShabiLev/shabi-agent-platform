# documentation-accuracy-review

## Purpose
Verify that README files, architecture docs, runbooks, and setup guides actually match the current state of the implementation, rather than trusting that documentation is correct because it exists. This means running the commands the docs tell a reader to run, confirming referenced paths and versions are real, and explicitly flagging documentation that is stale, broken, or describes features that were only ever planned, not built.

## When to use
- Before a release, to make sure setup/runbook instructions still work for whoever reads them next.
- After a significant refactor, dependency upgrade, or architecture change that could have silently invalidated existing docs.
- When someone (a new hire, a new agent) followed the docs and hit a wall — a signal that a broader audit is warranted, not just a one-line fix.
- As a periodic documentation health check on a project that has been evolving faster than its docs.

## When not to use
- Not for writing new documentation from scratch where none exists — that is a documentation-authoring task, not an accuracy review.
- Not a substitute for knowledge-transfer, which builds a broader handoff document (though a KT doc should not be trusted until its cited docs pass this review).
- Not during an active production incident — incident-response takes priority; documentation accuracy is not the urgent concern mid-incident.

## Triggers
"does the README still work", "check our docs are accurate", "audit the setup guide", "docs vs code drift", "is the runbook still correct", "the architecture doc looks outdated".

## Required context
- The actual documentation files under review (README, architecture docs, runbooks, setup guides).
- Repo access with an environment capable of actually running the documented commands where it is safe to do so.
- The current manifest/lockfile versions and directory structure to check referenced paths and version numbers.
- Any known recent changes (git log) that might explain why a doc could be out of date.

## Procedure
1. List every documentation file in scope and extract every discrete, checkable claim it makes: a command to run, a path referenced, a version number stated, a described behavior or architecture.
2. Actually execute each documented command where it is safe to do so (non-destructive, no production impact), and record its real exit code and output.
3. Verify every referenced path (file, directory, config key, environment variable) exists in the current repo exactly as named.
4. Verify every stated version (language runtime, dependency, tool) against the current manifest/lockfile.
5. Distinguish aspirational language ("will support", "planned", "TODO") that may have been left in place after the feature shipped or been abandoned, from present-tense claims about current behavior.
6. Categorize every claim as Confirmed, Stale (was true, no longer is), Broken (command fails or path doesn't exist), or Aspirational (describes something not actually implemented).
7. Prioritize findings by impact: a broken setup command that blocks onboarding outranks a cosmetic wording issue.

## Decision rules
- A claim is only "Confirmed" if it was directly executed or directly checked against the current file system/manifest — never assumed correct because it "looks right."
- Distinguish clearly between Broken (the command fails or the path/version does not exist) and Stale (it works, but describes behavior that has since changed) and Aspirational (describes a feature that was never actually completed) — these require different fixes and must not be lumped together.
- Never execute a documented command that is destructive (data deletion, force-push, production writes) as part of a review; instead, read it carefully and mark it "not executed — destructive, verified by inspection only."

## Validation
- Every flagged item must have reproduction evidence: the exact command run, its output, or the specific path/version checked.
- Re-run any commands that were corrected as part of the review to confirm the fix actually works before closing the review.
- Confirm the review covers all in-scope doc files, not just the first one checked.

## Failure modes and recovery
- Running a destructive command found in a doc without reading it first: always read before executing; never run drop/delete/force operations as part of a review.
- Marking a doc "fine" without actually running anything: this defeats the purpose of the skill — every claim needs direct verification, not a read-through impression.
- Treating aspirational language as a bug rather than flagging it distinctly: aspirational content should be moved to a roadmap section or removed, not silently "fixed" as if it were a factual error.

## Evidence Requirements
- Command text plus actual output and exit code for every executed check.
- Direct confirmation (via file listing or manifest read) for every path or version claim.
- A explicit note for any claim that could not be safely executed, stating why.

## Outputs
An accuracy report listing every checked claim, categorized as Confirmed / Stale / Broken / Aspirational, each with its evidence, plus a prioritized fix list ordered by impact (setup-blocking issues first, cosmetic issues last).

## Anti-patterns
- Declaring documentation accurate without running any of its commands.
- Fixing a doc's wording without confirming the underlying behavior actually matches the new wording.
- Silently deleting aspirational/roadmap language instead of flagging it as a distinct category.
- Reviewing only the file that prompted the request and skipping related docs that reference the same commands or paths.

## Examples
- Example 1: The README says "run `npm run migrate` then `npm start`." Running `npm run migrate` fails because the script was renamed to `db:migrate` in a recent refactor. This is categorized as Broken, with the exact error output as evidence, and the fix is to update the README to the current script name.
- Example 2: An architecture doc states "notifications are delivered via the legacy webhook queue." Inspection of the code shows the webhook queue was replaced by a message bus six months ago, but the queue code still exists, unused, behind a feature flag. This is categorized as Stale, not Broken, since nothing fails — the doc simply describes an outdated architecture.
