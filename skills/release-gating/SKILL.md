# release-gating

## Purpose

This skill exists to make "are we actually ready to release" an evidence-based decision instead of a vibe. It defines the full pre-release gate checklist — versioning, changelog, automated tests, independent QA, browser verification, security review, and repository/CI state — and it treats each as a gate that must show real evidence of having been done, not merely claimed. Its most important structural rule: **FlowProof (or any equivalent independent external verification gate) is never assumed, never simulated, and never forged by this skill.** If FlowProof is enabled for a release, this skill checks that FlowProof actually ran and reports its real result; it does not substitute its own judgment for FlowProof's, and it does not fabricate a passing FlowProof result under any circumstance, including time pressure.

## When to use

- Immediately before cutting a release, tagging a version, merging a release branch, or deploying to production.
- When asked "are we ready to ship" or "is this release safe to go out."
- When assembling a release checklist/report that stakeholders will rely on to approve a deploy.
- When a release process defines specific required gates (tests, QA sign-off, security review, FlowProof) and someone needs to confirm each gate's actual state before proceeding.

## When not to use

- Do not use this to perform the individual reviews themselves in depth — delegate to `security-review`, `visual-quality-review`, `database-change-review`, etc., and use this skill to confirm those gates ran and to aggregate their results.
- Do not use this for planning what to change or how to roll it back — that's `change-management`, which this skill consumes as one input (is there a rollback plan) rather than replaces.
- Do not use this for post-hoc incident handling after a bad release already shipped — that's `incident-response`.
- Do not use this to invent or run FlowProof yourself — FlowProof, if part of this project's process, is an independent external gate outside this skill's authority.

## Triggers

Keywords and situations: "ready to release", "can we ship", "release checklist", "cut a release", "tag a version", "deploy to prod", "pre-release gate", "sign-off", "go/no-go", "release notes", "changelog", "is FlowProof green", "QA sign-off".

## Required context

- The full diff/scope of what is being released (what changed since the last release tag).
- The project's defined release process/checklist if one exists (some gates may be optional per project — e.g., browser verification or security review may only be "when enabled").
- Current CI status for the release branch/commit (test results, build status, lint/type-check status).
- Whether FlowProof or an equivalent independent gate is part of this project's process, and if so, its actual latest run result — never inferred, always fetched/confirmed.
- Version numbering scheme in use (semver or otherwise) and the current changelog format/location.

## Procedure

1. **Confirm scope.** Enumerate what is actually changing in this release (commits/PRs since last tag). A gate check without a clear scope boundary is meaningless — you cannot verify what you haven't bounded.
2. **Version check.** Confirm the version number was bumped per the project's convention (major/minor/patch per semver, or equivalent) and that it matches what's declared in the manifest/build file, not just the release title.
3. **Changelog check.** Confirm a changelog entry exists for this release, is written in user-facing/reviewable terms (not just raw commit messages), and covers all user-visible changes in scope — not a placeholder line.
4. **Automated test check.** Confirm CI ran on the actual release commit (not a stale prior run) and passed. Note test coverage gaps if the change touched code with no corresponding test evidence.
5. **Independent QA check.** Confirm a human or agent other than the change's author actually exercised the change, and that this is documented (not just "looks fine to me" from the author). If the project requires `test-evidence-collection` artifacts, confirm they exist.
6. **Browser verification (when enabled for this project).** Confirm `visual-quality-review`/`browser-verification` evidence exists for UI-affecting changes — real rendered screenshots and console/network checks, not just unit test green checkmarks.
7. **Security review (when enabled for this project).** Confirm `security-review` ran against this release's changes if the project requires it for this class of change (e.g., dependency bumps, auth changes, new endpoints), and capture its actual findings/status.
8. **FlowProof / independent external gate (when enabled for this project).** Query or ask for FlowProof's actual latest status for this release. Report exactly what it says. **Never** assume it passed because other gates passed, never run a "similar enough" check yourself and call it FlowProof, and never state "FlowProof would likely pass" as if it were a real result — an unresolved or missing FlowProof status is itself a blocking finding, not something to paper over.
9. **Git/PR/CI state check.** Confirm the release branch is up to date with its base, all required PR approvals are present, there are no unresolved merge conflicts, and CI is green on the exact commit being released — not a prior commit on the branch.
10. **Rollback plan check.** Confirm a rollback/rollforward plan exists (consult `change-management`) — what would we do if this release needs to be reverted within the first hour.
11. **Assemble the gate report.** For every applicable gate: state pass/fail/not-applicable/not-run, with the concrete evidence backing that state. A gate with no evidence is "not confirmed," never silently treated as passed.
12. **Post-release verification plan.** Define what will be checked immediately after deploy (smoke test, error-rate dashboard, key transaction check) and who is watching it — release gating includes the plan for the minutes after ship, not just the moment before.

## Decision rules

- If any required gate for this project (per its process) has no evidence of having run, then the release is **not ready**, regardless of how confident anyone is verbally — "not run" and "failed" both block release; only "confirmed passed" clears a gate.
- If FlowProof is enabled for this project and its status cannot be confirmed (unreachable, stale, ambiguous), then treat the release as blocked on that gate — do not proceed on the assumption it "probably passed."
- If a gate is marked "when enabled" in the project's process and is genuinely not enabled/required for this class of change (e.g., no security-relevant change in this release), then mark it not-applicable explicitly, with the reasoning, rather than silently omitting it from the report.
- If CI passed on an older commit but new commits landed on the branch afterward without a re-run, then the CI gate is not satisfied — re-run is required, since the tested code and the shipping code are no longer the same.
- If the version bump doesn't match the actual scope of change (e.g., a breaking change bumped as a patch), then flag it as a release-process defect even if every other gate passed.
- If time pressure is used as a reason to skip a gate, then state the risk explicitly rather than silently proceeding — the decision to accept that risk belongs to the release owner, not to this skill.

## Validation

- Pull the actual CI run URL/ID for the release commit and confirm its status and commit SHA match what's being released.
- Pull the actual changelog file/PR description diff to confirm the entry exists and matches the real scope, rather than trusting a verbal "yes I added it."
- If FlowProof or another independent gate is in play, fetch or ask for its literal latest report/output — a status string, timestamp, and commit reference — not a paraphrase.
- Cross-check version number in the manifest/build file against the git tag being cut, character for character.

## Failure modes and recovery

- **A gate is assumed passed because "it usually does."** Recovery: require the actual artifact/status for this specific release; if unavailable, mark the gate blocked and escalate rather than proceeding.
- **FlowProof (or equivalent) result is stale from a previous release.** Recovery: confirm the timestamp/commit reference on the FlowProof result matches the current release commit; if not, treat as not-run.
- **CI green on a branch that has since received new unreviewed commits.** Recovery: re-check the commit SHA CI ran against versus the commit actually being tagged/deployed; require a fresh CI run if they differ.
- **Pressure to "just ship it" when a gate is unresolved.** Recovery: state the specific unresolved gate and its risk plainly, and let the release owner make an informed override decision explicitly — do not make that call silently on their behalf by fabricating a pass.
- **Changelog exists but only describes internal refactor language, not user-facing impact.** Recovery: flag as incomplete and request a user-facing rewrite before treating the gate as satisfied.

## Evidence Requirements

Never accept "I think it's ready" or "should be fine" as a gate result. Required evidence per gate: (1) version — the actual manifest value and git tag, side by side, (2) changelog — the actual entry text and its scope coverage, (3) tests — CI run ID/URL, commit SHA, pass/fail counts, (4) independent QA — who performed it, what was exercised, and where the record lives, (5) browser verification / security review — their actual output artifacts when enabled, (6) FlowProof or equivalent — its literal reported status and timestamp, fetched, never inferred, (7) git/PR/CI state — branch sync status, approval count, merge-conflict state.

## Outputs

- A gate-by-gate release readiness report: gate name, status (pass/fail/blocked/not-applicable), evidence reference, and residual risk if proceeding despite a gap.
- An explicit go/no-go recommendation with the reasoning tied directly to the gate statuses above.
- A rollback plan summary and a post-release verification plan (what gets checked right after deploy, by whom).
- A clearly flagged list of any gate that could not be confirmed, so the release owner makes an informed, explicit override decision rather than an invisible one.

## Anti-patterns

- Fabricating or approximating a FlowProof (or any independent gate) result instead of fetching/reporting the real one — this defeats the entire purpose of having an independent gate.
- Treating "all the code-level gates passed" as sufficient without confirming git/PR/CI state on the exact commit being shipped.
- Writing a changelog entry that restates commit messages instead of describing user-facing impact.
- Approving a release because "we always ship on Fridays" or similar schedule pressure, without gate evidence.
- Silently skipping a gate marked "when enabled" instead of explicitly stating why it doesn't apply this time.

## Examples

**Example 1 — dependency bump release with FlowProof enabled.** A release bumps three npm dependencies and fixes a minor UI bug. Gate check: version bumped patch-level (correct, non-breaking), changelog entry present and user-facing, CI green on the exact release commit, independent QA exercised the UI fix with screenshots, security-review confirms no known CVEs in the bumped versions. FlowProof status is queried and returns "pending" for this commit. Decision: release is **blocked** until FlowProof completes — it is not assumed to pass just because every other gate is green.

**Example 2 — hotfix under time pressure.** A production bug needs an urgent patch. Independent QA and browser verification are completed quickly, but the security-review gate (required by this project for any auth-adjacent change, which this hotfix touches) has not run. Recommendation: report this gate as blocked with the specific risk (unreviewed auth-adjacent change), and require the release owner to make an explicit, documented override decision if they choose to ship anyway — the skill does not make that override decision itself, nor invent a passing security review to unblock it.
