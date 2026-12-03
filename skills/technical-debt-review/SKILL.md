# technical-debt-review

## Purpose
Identify, size, and prioritize technical debt based on actual risk and cost to the business — bugs it causes, velocity it slows, incidents it enables, security exposure it creates — rather than on personal taste, coding-style preference, or "this isn't how I'd have written it." This skill also draws the line between debt that must be paid down now (actively causing harm) and debt that is legitimately acceptable to defer (annoying but inert), and it explicitly guards against the common failure of bundling unrequested refactors into a change the user asked for something else entirely.

## When to use
- Someone asks for a technical debt audit, code health review, or "what should we clean up" assessment.
- A recurring bug, repeated incident, or repeated slow feature-delivery pattern is traced back to a structural code or architecture problem.
- Planning a roadmap and needing to weigh debt paydown against feature work with a defensible rationale.
- Reviewing a legacy module before extending it, to decide whether to work around the debt or address it first.

## When not to use
- A single, already-scoped bug fix or feature request where no one asked for a broader review — flagging debt in passing is fine, but do not expand scope uninvited (see change-management for the discipline of matching the requested scope).
- Pure style/formatting preferences with no measurable cost (e.g., "I'd prefer this used `const` over `let`") — that is a style-guide matter, not technical debt.
- A greenfield design decision that hasn't been built yet — this skill reviews existing code, not proposals (use solution-architecture-design for that).

## Triggers
- Prompts containing "technical debt", "code health", "refactor priorities", "cleanup", "legacy", "why does this keep breaking", or "should we rewrite this."
- A pattern of similar bugs or incidents recurring in the same module or subsystem.
- Onboarding friction reports — new developers repeatedly confused by or afraid to touch the same area.
- A dependency-upgrade or feature request blocked or made significantly harder by existing structural debt.

## Required context
- Concrete evidence of cost: incident history, bug tracker entries, time-to-ship data, or specific instances where the debt caused a real problem — not just "this code looks messy."
- The blast radius of the debt: how many call sites, teams, or downstream systems are affected if this area breaks or is touched.
- Any existing plans, tickets, or prior decisions to defer this debt intentionally (debt deferred on purpose, with a documented reason, is different from debt nobody noticed).
- The actual scope of the current task, so debt findings can be separated cleanly from what was asked for.
- Team capacity and near-term roadmap, since prioritization is relative to what else competes for the same time.

## Procedure
1. Inventory candidate debt items with a one-line description each, tagged to the specific file/module/service they live in — avoid vague, sweeping claims like "the codebase needs a rewrite."
2. For each item, gather or estimate real cost signals: incident count/severity tied to it, recurring bug reports, measurable slowdown in related feature work, security/compliance exposure, or onboarding cost. Discard items with no discoverable cost signal beyond aesthetic preference.
3. Estimate the cost of paying it down now: engineering time, risk of the remediation itself introducing regressions, and dependencies that would need to move in lockstep.
4. Rank items by a simple risk-versus-cost lens: high recurring cost + low remediation cost first; high cost + high remediation cost needs a deliberate go/no-go decision; low cost items go to a deferred list regardless of how they look.
5. For anything ranked "defer," write down why explicitly (e.g., "isolated, stable, low blast radius, no incidents in 12 months") so it reads as a decision, not neglect.
6. If the review was triggered by an unrelated task, report debt findings separately from the requested change and do not fold remediation into that change without explicit sign-off.

## Decision rules
- Debt that has caused a production incident or repeated bug in the last review period outranks debt that is merely "not how I'd write it," regardless of how each looks in a diff.
- Debt in a hot path (frequently modified, frequently executed, or high blast-radius) outranks equivalent debt in a rarely-touched, low-traffic corner.
- If remediation cost and risk exceed the demonstrated cost of leaving it alone, default to deferring, and say so explicitly rather than recommending cleanup for its own sake.
- Security-relevant debt (e.g., outdated crypto, missing input validation, broad credentials) is escalated regardless of how small the surrounding remediation looks — pair with security-review.
- Never recommend or perform a refactor as a silent add-on to a change the user didn't ask for; surface it as a separate, explicitly-scoped recommendation instead.

## Validation
- Every "must fix now" item is backed by a cited, concrete cost (incident link, bug ticket, measured delay) rather than a subjective description.
- Every "defer" item has a stated reason, not just silence.
- The review's scope matches what was actually requested; any additional findings are clearly labeled as out-of-scope observations, not folded into the delivered change.
- Prioritization is relative and comparative (this item first, because X, over that item, because Y) rather than an unordered wish list.
- If a remediation was performed as part of this review, it was explicitly requested or explicitly approved before being executed, and it is validated with tests per the same rigor as any other code change.

## Failure modes and recovery
- Debt review turns into a subjective style critique with no cost evidence: strip out any item that can't be tied to a concrete cost and re-present the remainder.
- An "aha, let's also fix this" refactor gets bundled into an unrelated bug-fix PR: separate it back out into its own reviewable, revertible change before proceeding, even if it's already written.
- A deferred item later causes an incident: that's a signal to re-open and re-prioritize it, not a reason to hide that it was previously flagged — recheck the deferral rationale against what actually happened.
- Remediation of a "must fix now" item introduces a regression: treat this like any other risky change — stop, use root-cause-analysis, and consider reverting the remediation rather than pushing forward under pressure.
- Team disagreement on priority ranking: make the cost evidence and remediation-cost estimate explicit so the disagreement is about the numbers/assumptions, not vague impressions.

## Evidence Requirements
- Citations (ticket IDs, incident reports, commit references, or specific reproducible bug descriptions) backing every "pay down now" recommendation.
- A clear before/after scope statement distinguishing what was requested versus what was found during review.
- The reasoning written down for every deferred item, not just the ranked list.
- If remediation was performed, the same test-evidence rigor as any code change (before/after test results), plus a note on what was deliberately left out of scope.

## Outputs
- A prioritized debt list with cost evidence, remediation-cost estimate, and a recommended action (fix now / schedule / defer) per item.
- A short rationale document for deferred items so future reviewers don't need to re-derive why they were left alone.
- If remediation was explicitly requested and performed, a scoped, separately reviewable change with its own test evidence — never mixed silently into an unrelated change.

## Anti-patterns
- Recommending a rewrite of a working, stable module because its style doesn't match current preferences.
- Sneaking a refactor into a bug-fix or feature PR without calling it out or getting agreement first.
- Ranking debt by how recently or vocally someone complained about it rather than by measured cost.
- Declaring something "urgent" debt with no incident, bug, or delay evidence to back it up.
- Treating every deferred item as equally low-priority forever, without a trigger condition (e.g., "revisit if another incident occurs here") that would re-open it.

## Examples
- A payment-processing module has caused three production incidents in two months tied to a specific untested retry path; this is ranked "fix now" with the incident tickets cited, remediation is scoped to that retry path only, and tests are added before/after per the same rigor as any risky change.
- A five-year-old internal reporting script uses an outdated but stable pattern with zero incidents and one, predictable, low-traffic caller; it's explicitly logged as "defer — stable, low blast radius, revisit only if incident occurs," rather than bundled into the next unrelated change touching that file.
- While fixing an unrelated null-check bug, the reviewer notices the surrounding function is poorly structured; the null-check fix ships alone, and the structural observation is written up separately as a proposed follow-up rather than refactored inline without being asked.
