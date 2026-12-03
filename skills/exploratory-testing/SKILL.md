# exploratory-testing

## Purpose
Exploratory-testing exists to find the defects that a predefined test matrix cannot, because it wasn't written with them in mind — the interactions, sequences, and edge conditions a scripted plan simply didn't anticipate. It is structured, charter-based, time-boxed investigation of a feature or system area, run with simultaneous learning, test design, and execution, and it produces both bug reports and new knowledge about the system that feeds back into future test-design matrices. It exists as a distinct, complementary discipline to test-design/api-testing precisely because scripted cases only find what someone thought to specify in advance.

## When to use
- After scripted tests (unit/API/e2e) pass, as a final human-judgment pass before a risky or user-facing release, to catch what the matrix didn't anticipate.
- Investigating a vague, hard-to-pin-down bug report ("sometimes it glitches", "users say it feels off") where there's no specific reproduction step yet to write a scripted test against.
- Onboarding to an unfamiliar feature/area of the codebase, where session-based exploration builds real understanding faster than reading code alone.
- Time-boxed risk-based testing when there isn't time for full test-design/execution but real coverage is still needed before shipping.
- Validating a feature's actual usability/robustness under realistic, messy, non-linear usage patterns rather than the clean linear script a test plan assumes.

## When not to use
- Verifying a well-understood, already-specified contract (exact status codes, exact schema) — that's api-testing/test-design, which are more efficient and repeatable for known-shape checks.
- As a replacement for regression test automation on a well-understood, frequently-changing area — exploratory sessions are not repeatable in the same way and shouldn't be the only safety net for known-risk regressions.
- Formal usability/UX assessment against heuristics — that's usability-review, a more structured discipline aimed at UX quality rather than defect-finding.
- When the goal is root-cause diagnosis of an already-reproduced bug — that's root-cause-analysis; exploratory-testing is for finding and characterizing not-yet-understood problems, not diagnosing ones already pinned down.

## Triggers
"explore this feature", "click around and see what breaks", "session-based testing", "charter", "poke at it", "see if you can break it", "does anything feel off", "final check before release", "explore the edge cases", "test this like a real user would", vague bug reports lacking clear repro steps, requests to validate an area with no existing test coverage.

## Required context
- A charter: a stated mission/scope for the session (e.g., "explore the checkout flow's handling of expired sessions and back-button navigation") — exploring with no scope at all produces unfocused, low-value notes.
- Time-box for the session (e.g., 30-90 minutes) — exploratory testing without a time limit tends to either stop too early or sprawl without direction.
- Access to the actual running system/app to interact with (not just source code) — this skill is fundamentally about real interaction, not static review.
- Awareness of what's already covered by scripted tests in this area, so the session focuses on genuinely unexplored territory rather than re-treading known-good paths.
- A way to capture notes/evidence during the session (screenshots, logs, exact repro steps) since findings must be reproducible to be actionable.

## Procedure
1. Write the charter before starting: state the area/feature in scope, the specific risk or question motivating the session (e.g., "does the form handle rapid back/forward navigation without losing state"), and what's explicitly out of scope for this session.
2. Time-box the session (typically 30-90 minutes) and commit to stopping at the boundary rather than open-endedly continuing — if more is needed, schedule a follow-up session with its own charter.
3. Start with a normal/expected usage pass to build a baseline understanding of correct behavior, then deliberately deviate: unexpected input order, rapid repeated actions, browser back/forward, refresh mid-flow, multiple tabs/sessions, interrupted network, unusual but plausible data (very long names, special characters, different locales/RTL text).
4. Actively vary one dimension at a time when something interesting happens (e.g., if refreshing mid-form loses data, then try refreshing at a different step to see if it's universal or step-specific) — this turns a single observation into a characterized pattern, which is far more valuable to whoever fixes it.
5. Take notes continuously, not retroactively: for every anomaly, capture the exact steps taken, the exact observed result, and the exact expected result, plus a screenshot/log snippet where possible — memory of "something felt weird twenty minutes ago" is not actionable.
6. Triage anomalies as you find them into rough severity (blocks core function vs. cosmetic vs. unclear/needs follow-up) so the most important findings surface first in the final report rather than being buried in a long undifferentiated list.
7. When a genuine bug is found, attempt to narrow the minimal reproduction (fewest steps that still trigger it) before moving on — a report with a tight repro is immediately actionable; a vague one requires someone else to redo the exploration.
8. Note not just bugs but risk observations: areas that felt fragile, confusing, or under-tested even if nothing broke outright — this is valuable input for future test-design and risk-analysis even without a concrete defect.
9. At the time-box boundary, stop and write the session report: charter, duration, areas covered, bugs found (with repro steps and severity), and open questions/areas needing a follow-up session.
10. Feed findings back into the system: file/report bugs with the specific repro captured, and flag any newly discovered edge case worth adding to the permanent test-design matrix so it isn't re-discovered by exploration every time.

## Decision rules
- If an anomaly cannot be reproduced after two or three deliberate attempts, still record it as a "possible, unconfirmed" finding with what was tried, rather than discarding it — intermittent issues are often real and valuable, especially candidates for flaky-test-investigation or root-cause-analysis follow-up.
- If a found issue looks severe (data loss, security-relevant, crashes core flow) stop broad exploration and immediately narrow to a minimal repro and report it — don't keep exploring unrelated areas while a serious live issue sits unreported.
- If the session charter turns out to be too broad to cover in the time-box, narrow it explicitly mid-session (and note the narrowing) rather than superficially skimming everything.
- If most of the session finds nothing genuinely new beyond what scripted tests already cover, that itself is a useful (if less exciting) finding — report it as confirmation of existing coverage rather than manufacturing marginal findings to seem productive.
- If a finding reveals a systemic gap (e.g., no area of the app handles session-expiry gracefully), report it as a pattern/theme, not just as one isolated bug, since it likely affects other flows too.

## Validation
- Every reported finding includes an actual reproduction attempt result (reproduced consistently / reproduced intermittently / reproduced once, could not repeat), not just a one-time observation stated as fact.
- The charter and time-box were actually respected and stated in the report, so scope and effort are transparent to whoever reads it.
- Each bug finding has concrete steps, expected vs. actual result, and evidence (screenshot/log) attached — not a vague description.
- The session covered genuinely varied conditions (not just repeating the same happy path with cosmetic variation) — check that the notes show deliberate deviation, not five variations of the same click-through.
- Findings were triaged by severity, not left as an undifferentiated list requiring the reader to guess importance.

## Failure modes and recovery
- **Unfocused exploration with no charter**: session produces a scattershot list of trivial cosmetic notes and misses the actual risk area. Recovery: restart with a written charter naming the specific risk/question before continuing.
- **No time-box, session runs indefinitely**: diminishing returns as most of the time is spent re-covering ground already explored. Recovery: impose a hard stop and split remaining scope into a separate follow-up charter.
- **Anomaly noted but not reproduced or detailed**: report says "something broke in the form" with no steps — unactionable for whoever must fix it. Recovery: go back (if still possible) and re-attempt with careful step tracking; if not possible, mark explicitly as unconfirmed/low-confidence rather than presenting it as a solid bug.
- **Only happy-path variations tried despite calling it "exploratory"**: gives false confidence that deep exploration occurred. Recovery: deliberately introduce the deviation categories from step 3 (rapid actions, interruption, unusual data, navigation edge cases) before considering the session complete.
- **Findings never fed back into permanent test coverage**: the same edge case has to be rediscovered by exploration every release. Recovery: at session end, explicitly flag any reusable edge case to test-design for permanent inclusion in the matrix.

## Evidence Requirements
- A written charter and time-box actually adhered to, stated in the session report.
- For each reported bug: exact repro steps, expected result, actual result, and a screenshot or log excerpt where feasible.
- Explicit reproduction confidence (always / intermittent / once-only) for every finding — never presented as uniformly certain.
- A list of areas/conditions actually explored (not just "the checkout flow" broadly, but the specific variations tried), so the report's coverage claim is checkable.
- Session findings that are meant to become permanent test cases are explicitly flagged as such, distinguishing them from one-off observations.

## Outputs
- A session report: charter, time-box, areas/conditions covered, bugs found (with severity and repro), and unconfirmed/intermittent observations.
- Concrete bug reports with minimal reproductions for anything confirmed.
- Flagged candidates for permanent addition to the test-design matrix.
- Risk observations (fragile-feeling areas) even where no concrete bug was found, for risk-analysis's benefit on future changes to that area.

## Anti-patterns
- Exploring with no charter or scope, producing a list of trivial or unfocused observations that miss the actual risk area — "exploratory" is not a synonym for "unplanned."
- Running a session with no time-box, leading to diminishing-return over-exploration of the same territory instead of covering breadth.
- Reporting an anomaly with no reproduction steps or evidence — indistinguishable from a guess to whoever has to act on it.
- Treating exploratory testing as a substitute for regression automation on a known, frequently-changing risk area — sessions aren't repeatable and shouldn't be the only safety net there.
- Only clicking through the same happy-path flow with minor cosmetic variation and calling it exploratory — real exploratory value comes from deliberate, varied deviation.

## Examples
**Example 1 — Charter: "Explore the multi-tenant reporting dashboard's behavior when a user's session expires mid-session."** Time-box: 45 minutes. Exploration: log in, let session expire (or force-expire via dev tools/cookie removal), then attempt various actions — clicking a report link, submitting a filter form, navigating via browser back button, opening a second tab with the same session. Finding: submitting the filter form after expiry silently returns an empty result set instead of redirecting to login or showing a clear "session expired" message — reproduced 3/3 times with the same steps (expire session, wait 2 minutes, submit filter form). Severity: high — silently wrong data (empty result presented as if valid) is worse than an explicit error. Repro captured with screenshot of the empty dashboard and the browser network tab showing a 401 response that the UI ignored. Flagged for permanent regression test in test-design's matrix for this dashboard.

**Example 2 — Charter: "Explore the Android app's TTS playback behavior when Bluetooth disconnects mid-message and the phone is locked."** Time-box: 60 minutes. Exploration: start TTS playback, lock the phone, then disconnect Bluetooth headset mid-sentence; try reconnecting Bluetooth during playback; try triggering a new notification (new TTS request) while a prior one is still finishing; try disconnecting Bluetooth right as playback is about to start versus mid-playback versus at the very end. Finding: disconnecting Bluetooth exactly as playback starts (within roughly the first 200ms) causes the audio to silently route to nothing (neither speaker nor headset) and no further TTS plays until the app is restarted — reproduced 4/6 attempts, so noted as intermittent rather than guaranteed. Severity: high (core function silently breaks with no user-visible error). Flagged for root-cause-analysis follow-up given it's not fully understood yet, and flagged to bluetooth-integration and android-development for the eventual fix.
