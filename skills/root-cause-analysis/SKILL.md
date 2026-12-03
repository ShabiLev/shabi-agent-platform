# root-cause-analysis

## Purpose
Root-cause-analysis exists to stop the single most common failure of bug-fixing: patching the symptom that was observed instead of the mechanism that produced it, which leaves the real defect in place to resurface later in a different guise. It is a disciplined progression — reproduce, isolate, distinguish symptom from cause, verify the fix actually addresses the cause — that turns "it broke, I changed something, it stopped breaking" into an actual, defensible diagnosis. It exists as its own skill because genuine root-causing requires deliberately resisting the pressure to close the ticket the moment the visible symptom disappears.

## When to use
- A bug has a symptom (error, wrong output, crash, hang) but the actual mechanism producing it is not yet understood.
- A "fix" was already attempted and the symptom recurred, or recurred in a slightly different form — a strong signal the original fix addressed a symptom, not the cause.
- An intermittent/flaky failure needs to be understood well enough to fix deliberately rather than paper over.
- A production incident needs a genuine cause established, not just a mitigation, before it can be marked resolved (feeds into incident-response's postmortem).
- Multiple seemingly-unrelated symptoms are suspected to share a common underlying cause.

## When not to use
- The defect is already fully understood and reproducible with an obvious, singular cause (e.g., a clear typo, an off-by-one visible directly in a stack trace) — apply the fix and verify it; a full root-cause procedure would be needless ceremony.
- Deciding what to test for a feature that hasn't shipped yet, where there's no observed failure to diagnose — that's test-design.
- Specifically diagnosing why an automated test is flaky (passes/fails inconsistently in CI) as opposed to a product defect — that narrower, tooling-specific case is flaky-test-investigation, though the reproduce/isolate mindset here still applies conceptually.
- Diagnosing why a CI pipeline itself failed (build/infra failure rather than application logic) — that's ci-failure-investigation.

## Triggers
"why is this happening", "root cause", "the fix didn't actually work", "it came back", "same bug again", "intermittent", "sometimes fails", "can't explain why", "postmortem", "what actually caused this", a bug report describing a symptom without an explanation, a previously "fixed" issue recurring.

## Required context
- A precise description of the observed symptom: exact error message/stack trace, exact input/conditions, exact frequency (always/sometimes/once), and when it started (if known — correlate with recent changes/deploys).
- Whatever logs, error traces, or monitoring data already exist for the failure — read these before forming a hypothesis, since guessing before looking at available evidence wastes cycles.
- The relevant code path(s) actually involved, read directly rather than recalled from memory or assumption.
- Recent changes to the affected area (git log/blame, recent deploys, recent config/dependency changes) since root causes are disproportionately found in what changed recently.
- Environment details where the symptom occurs versus where it doesn't (works locally but not in prod, works for one tenant but not another) — these differentials are often the single most useful diagnostic clue.

## Procedure
1. Reproduce the symptom under controlled conditions first — do not start hypothesizing about causes before you can reliably (or at least occasionally, for intermittent issues) trigger the observed behavior yourself. If it cannot be reproduced at all, gather more evidence (logs, user reports, monitoring) before proceeding rather than guessing blind.
2. Capture the exact, complete symptom: full error message and stack trace (not a summary of it), the exact input/state that triggered it, and the exact expected-versus-actual behavior. Vague symptom descriptions produce vague, wrong diagnoses.
3. Establish a timeline: when did this start happening, and what changed around that time (deploy, config change, dependency upgrade, data volume change, a specific user/tenant action)? Correlate the failure onset with recent changes before assuming an ancient, unrelated cause.
4. Isolate variables one at a time: does it happen in every environment or just one? For every tenant/user or just some? On every input or a specific class of input? Each isolation narrows the hypothesis space concretely rather than through guesswork.
5. Trace the actual execution path for a reproduced instance, following the real code from the point of the observed symptom backward toward its origin, rather than assuming based on function/variable naming. Add temporary logging or breakpoints if needed to see actual runtime state, don't infer it.
6. Explicitly distinguish symptom from cause at each layer: an exception at line X is often itself caused by bad state produced several steps earlier — keep tracing backward until you reach the point where an invariant was actually first violated, not just the point where it was first noticed.
7. Form a specific, falsifiable hypothesis for the root cause (not "something about concurrency" but "two requests both read the stale counter value before either writes back, so the second write clobbers the first") and design the smallest possible test that would confirm or refute it.
8. Test the hypothesis directly — reproduce with the specific condition it predicts, or add instrumentation that would show the predicted mechanism occurring. If the hypothesis is refuted, say so explicitly and form a new one; do not quietly keep the disproven hypothesis in the final explanation.
9. Once the actual mechanism is confirmed, design the fix to address that mechanism specifically, and explicitly check whether the same mechanism could be causing other symptoms elsewhere in the codebase (the same race condition pattern, the same missing validation) — a real root cause often has more than one visible symptom.
10. Verify the fix by reproducing the original failure condition again post-fix and confirming it no longer occurs, plus confirming the previously-passing behavior still passes (no regression) — never declare a root cause fixed based on the symptom simply "not showing up" without deliberately trying to retrigger it.
11. Record the investigation as a structured debugging record (`shabi_platform.engineering.debugging`; validate with `shabi engineering debug-validate <record.json>`): the reproduction (steps, exact observation, evidence), the trace, the hypothesis list and the evidence for each, the impact scope, the regression test and the escalation state. A diagnosis that does not validate is not a finished diagnosis.
12. Trace layer by layer with recorded input AND output evidence at every boundary the data crosses (for example: UI request -> API handler -> service -> query -> storage; or notification -> listener -> queue -> TTS engine). Name the first layer whose OUTPUT is wrong although its INPUT was right: that layer, not the layer where the symptom surfaced, is where the cause lives. At least two layers with input/output evidence are required.
13. Keep a hypothesis list with at least two competing hypotheses. Every hypothesis you dismiss is FALSIFIED with a written experiment: what you did, what you expected if it were true, what you observed, and the evidence reference. Only then confirm the surviving one, with its own confirming evidence. A hypothesis is never "ruled out" because it felt unlikely, and a cause is never "confirmed" while an alternative is still open.
14. Test hypotheses WITHOUT speculative edits to production code. Allowed probes: read-only inspection (logs, queries, debugger, `git log`/`blame`), a failing or characterization test, temporary instrumentation that is removed afterwards. Not allowed: editing production logic to "see if the symptom goes away" and treating that as evidence — a symptom disappearing after a guess proves nothing about the mechanism, and the validator rejects it as evidence.
15. Determine the scope of impact before fixing: which files, modules, callers, tenants/environments and data shapes share the confirmed mechanism, and what could regress. Record it; an empty scope needs an explicit justification.
16. Write the regression test FIRST: it must fail for the right reason against the unfixed code (RED, an assertion failure — not an import or setup error) and pass after the fix (GREEN), as a test-first cycle with evidence (see the test-first skills and `shabi_platform.engineering.tdd_runner`). Reference its RED and GREEN evidence in the record.
17. Count failed fixes. After the configured number of failed fix attempts (`config/engineering.yaml`, `debugging.escalate_after_failed_fixes`, default 2) STOP applying fixes: either the diagnosis is wrong or the design is. Escalate (record the reason and who it goes to) or change the approach (re-open the hypothesis list, question the architecture), and do not attempt another fix under the same hypothesis.

## Decision rules
- If a proposed fix would make the symptom disappear but you cannot explain *why* it disappears in terms of the mechanism found in steps 5-8, treat it as a symptom patch, not a root-cause fix — keep investigating even if pressured to close the issue.
- If the bug is intermittent and reproduction is inconsistent, add logging/instrumentation to capture the failing state next time it occurs rather than guessing from a single anecdotal report — an unreproduced intermittent bug should get better observability, not a speculative fix.
- If two or more seemingly distinct bugs share the same triggering conditions (same recent change, same environment, same data shape), investigate whether they share one underlying cause before treating them as separate issues.
- If the isolation step reveals the issue only occurs in production and not locally/staging, prioritize environment differences (config, data volume, concurrency level, external service versions) as the likely axis, since "works everywhere except one place" almost always points to an environmental factor rather than pure logic.
- If, after reasonable investigation, the true root cause genuinely cannot be pinned down (e.g., requires production data/traffic patterns that can't be reproduced), say so explicitly, ship the best available mitigation, and record it as an open root-cause question rather than falsely claiming certainty.
- If you are about to change production code "just to test" a hypothesis, stop: build a failing test, add read-only instrumentation, or inspect the code path instead. A speculative production edit is never accepted as evidence for a hypothesis.
- If a hypothesis has no falsification attempt recorded, it is a guess, not a candidate cause; if only one hypothesis was ever considered, the investigation is not finished.
- If a fix fails, return to the hypothesis list rather than stacking a second patch on the first; after the configured number of failed fixes, escalate or change approach instead of continuing.

## Validation
- The failure was actually reproduced (or, for intermittent issues, captured with enough instrumentation to observe the mechanism) before a cause was declared — not inferred purely from reading code.
- The stated root cause, when reversed/removed, was confirmed to stop the symptom in a real re-test, not just in reasoning.
- The fix was checked against the original exact reproduction steps and confirmed to no longer trigger the symptom.
- A regression check confirms previously-working behavior in the same area still works after the fix.
- If other locations in the codebase share the same mechanism, they were checked (not just the one place where the symptom was first observed).
- The debugging record validates (`shabi engineering debug-validate`): reproduction, a layer-by-layer trace with input/output evidence, falsified alternatives, impact scope and a regression test with RED and GREEN evidence.
- No speculative production edit appears as evidence for any hypothesis, and no fix was attempted beyond the failed-fix limit without escalation.

## Failure modes and recovery
- **Symptom patched, cause untouched**: e.g., wrapping a crashing call in a try/catch that swallows the error instead of fixing why it throws — the underlying bad state persists and resurfaces elsewhere. Recovery: trace back to where the invariant was actually violated and fix there; keep the try/catch only as defense-in-depth if genuinely appropriate, not as the actual fix.
- **Hypothesis never actually tested, just assumed correct because the symptom stopped**: coincidental timing (e.g., a restart cleared bad in-memory state) is mistaken for a real fix. Recovery: explicitly try to re-trigger the original failure condition; if it still occurs under the right conditions, the hypothesis was wrong.
- **Investigation stops at the first plausible-looking cause without isolating variables**: e.g., blaming "a network issue" without confirming it correlates with the actual failures. Recovery: go back to step 4 and isolate the specific variable before accepting the hypothesis.
- **Reproducing in the wrong environment and declaring the cause found**: e.g., a bug that's actually data-dependent is "reproduced" with synthetic data that doesn't share the real triggering property, leading to a wrong diagnosis. Recovery: reproduce with data/conditions matching the real reported case as closely as possible.
- **Fix verified only by symptom absence, no regression check**: the fix works for the reported case but breaks a previously-working adjacent case. Recovery: always re-run the surrounding behavior, not just the one failing case, after applying the fix.

## Evidence Requirements
- The exact reproduction steps and the exact observed failure (error/log/screenshot), not a paraphrase.
- The specific mechanism identified as the root cause, stated concretely enough that reversing it would predictably stop the symptom (a testable claim, not a vague narrative).
- Confirmation that the hypothesis was actually tested (instrumentation output, a targeted repro, or an experiment) rather than assumed from code reading alone.
- Post-fix confirmation that the original reproduction no longer triggers the symptom, plus confirmation that adjacent/previously-working behavior is unaffected.
- If the true cause could not be fully confirmed, an explicit statement of that uncertainty and what mitigation was applied instead — never a confident root-cause claim without the above evidence.
- For each dismissed hypothesis: the experiment, the expected and observed results and an evidence reference; for the confirmed one: its confirming evidence. Layer-by-layer input/output evidence for at least two layers.
- The scope-of-impact statement and the regression test identity with distinct RED (assertion failure at the base SHA) and GREEN evidence.
- The count of failed fix attempts and, when the limit was reached, the escalation record.

## Outputs
- A precise root-cause statement describing the actual mechanism, not just the symptom.
- A timeline/isolation summary showing how the hypothesis space was narrowed (what varies, what doesn't).
- A fix targeted at the confirmed mechanism, plus a note on any other locations sharing the same mechanism that were checked.
- Verification evidence: pre-fix repro, post-fix non-repro, and regression check on adjacent behavior.
- If unresolved, an explicit statement of the current best hypothesis, its confidence, and the mitigation applied in the meantime.

## Anti-patterns
- Declaring victory because the visible symptom stopped, without an explanation of the mechanism that was fixed — indistinguishable from luck.
- Wrapping the failure point in error-swallowing code (broad try/catch, silently ignoring a null) instead of fixing the state that caused the failure — hides the defect rather than removing it, and often surfaces worse later.
- Jumping to a fix before reproducing the issue at all — "probably a race condition, I added a sleep()" without confirming a race condition is actually occurring.
- Investigating only the one place the symptom was observed, ignoring that the same underlying mechanism (same bad pattern) may exist elsewhere in the codebase.
- Treating an intermittent failure as unfixable and shipping no mitigation or instrumentation at all, leaving the next occurrence just as hard to diagnose as the first.
- Using a production edit as a "probe" and calling the symptom's disappearance a confirmation — it is a guess with a side effect.
- Keeping only one hypothesis, or dismissing alternatives without a recorded experiment.
- Stacking fix on fix after two failures instead of escalating or re-opening the diagnosis.
- A regression test written after the fix that has never been seen failing for the intended reason.

## Examples
**Example 1 — A nightly SQL Server KPI report email sporadically shows a wrong (doubled) revenue figure for a subset of tenants.** Reproduce: re-run the stored procedure manually against a known affected tenant/date and confirm the doubled figure appears. Isolate: check whether it happens for every tenant (no — only tenants with more than one active store location) and every date (no — dates with any same-day order edits). Trace: follow the query's joins and discover a join to a store-locations table that, for multi-location tenants, produces one row per location per order, inflating the SUM. Distinguish symptom from cause: the doubled number is the symptom; the cause is a join fan-out from an unintended one-to-many relationship, not the SUM function or the email template. Fix: add a GROUP BY/DISTINCT or restructure the join to aggregate store locations before joining to the revenue query. Verify: re-run against the same known affected tenant/date and confirm the correct (non-doubled) figure, then re-run against several previously-correct single-location tenants to confirm no regression.

**Example 2 — An Android app occasionally fails to speak an incoming-message TTS notification, silently doing nothing.** Reproduce: attempt to trigger the condition repeatedly; find it correlates with rapid back-to-back notifications rather than a single notification. Isolate: confirm it doesn't happen with a single notification under any condition, and does happen roughly 1 in 5 times when two notifications arrive within about a second of each other. Trace: add logging around the TTS queue and audio-focus request; discover the second notification's audio-focus request is being made before the first one's playback fully releases focus, causing the second request to silently fail rather than queue. Distinguish symptom from cause: "TTS didn't speak" is the symptom; the cause is a missing queue/wait mechanism for audio focus requests arriving in quick succession. Fix: queue TTS requests and only request audio focus for the next one after the previous fully completes/releases. Verify: reproduce the original rapid-notification condition post-fix and confirm both messages are now spoken in sequence, and confirm single-notification playback (the previously-working case) still behaves correctly.
