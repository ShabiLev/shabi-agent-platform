# usability-review

## Purpose

This skill exists to judge whether a real person can actually accomplish their goal in the interface without confusion, wasted effort, or dread — independent of whether the pixels match the design system. It focuses on information hierarchy, navigation and discoverability, feedback and error prevention, empty/loading/error states, keyboard operability, and RTL/LTR and Hebrew/English language handling, because these are the places where technically-correct UIs quietly fail users. Where `ui-consistency` asks "does this look like the rest of the app," usability-review asks "can someone unfamiliar with the code actually use this," which is a different and often more consequential question.

## When to use

- Reviewing a new feature or flow before or shortly after it ships, especially multi-step flows (forms, checkout, settings, onboarding).
- A user or QA has reported "confusing," "hard to find," "not sure if it worked," or similar friction complaints.
- Reviewing empty states, loading states, and error states, which are frequently designed last (or not at all) and are a common source of real-world confusion.
- Any screen with mixed Hebrew/English content or RTL layout, where mirroring, alignment, and reading order need explicit verification, not assumption.
- Reviewing keyboard-only operability (tab order, focus visibility, form submission via Enter, escape-to-close) for any interactive component.

## When not to use

- Do not use this for verifying visual/token consistency with the rest of the app — that's `ui-consistency`.
- Do not use this for rendering bugs, cross-browser layout breaks, or console/network errors seen in a real browser — that's `visual-quality-review`.
- Do not use this for formal WCAG contrast/ARIA/screen-reader compliance testing — that's `accessibility-testing`; this skill covers the RTL/Hebrew-English *usability* angle, and can hand off formal compliance testing to that skill.
- Do not use this as a substitute for structured functional test cases (`test-design`) — usability review judges experience quality, not whether the feature works per spec.

## Triggers

Keywords and situations: "is this confusing", "user can't find", "not sure if my action worked", "empty state", "loading spinner", "what happens on error", "onboarding flow", "first-time user", "keyboard navigation", "tab order", "RTL", "Hebrew UI", "mixed language screen", "hard to use", "friction", "drop-off", "where do I click".

## Required context

- The actual running flow (app, staging site, or high-fidelity prototype) — usability cannot be judged from static mockups or code alone; you need to walk the flow as a user would.
- Who the primary user is and what their goal is for this specific flow (a data-entry clerk and a first-time customer have very different usability bars).
- The full step sequence of the flow, including edge entry points (deep links, back button, refresh mid-flow), not just the "happy path" screen.
- Language/locale context: does this screen need Hebrew, English, or both, and is the RTL direction expected to be full-page or mixed (e.g., Hebrew UI labels with LTR numeric/phone fields)?

## Procedure

1. **Walk the flow as a first-time user**, not as the person who built it. Note every point of hesitation: "what does this button do," "did that save," "where did the item go."
2. **Check information hierarchy**: is the primary action visually and structurally the most prominent element? Are secondary/destructive actions clearly subordinate? Is the most important information (status, total, result) the first thing scanned?
3. **Check navigation and discoverability**: can the user tell where they are, how they got there, and how to get back or forward? Are features findable without prior knowledge (no "secret" gestures or hidden menus for core tasks)?
4. **Check feedback loops**: does every user action (save, submit, delete, toggle) produce a visible, timely confirmation? Is there a way to know an async action is still in progress vs. silently failed?
5. **Check error prevention and recovery**: are destructive actions confirmed or reversible (undo, are-you-sure)? Are validation errors shown near the field, in plain language, before or immediately after submission — not just as a generic toast after a failed save?
6. **Check the "boring" states deliberately**: empty state (first use, zero results), loading state (spinners, skeletons, perceived performance), and error state (network failure, permission denied, not-found) — these are the states most likely to be missing or broken because they're built last.
7. **Check keyboard operability**: tab order follows visual/logical order, focus is visible, Enter submits forms, Escape closes modals/overlays, no keyboard traps.
8. **Check RTL/LTR and Hebrew/English handling explicitly**: mirrored layout direction for Hebrew (icons, alignment, scroll direction), correct reading order when Hebrew and English are mixed on one line, numerals/phone numbers/dates remaining LTR within RTL text where locale convention expects it, and that RTL mirroring didn't accidentally flip elements that should stay fixed (e.g., a play/pause icon).
9. **Synthesize findings by severity**: blocks task completion > causes user doubt/re-work > cosmetic friction — do not flatten all findings to the same priority.

## Decision rules

- If a user cannot tell whether their action succeeded within a few seconds, then this is a defect regardless of whether the backend actually succeeded — perceived feedback is the requirement, not just correctness.
- If a destructive action (delete, cancel subscription, discard) has no confirmation and no undo, then flag it as a defect unless the product explicitly accepts that risk for a low-stakes action.
- If an empty state simply shows a blank screen or "No data" with no next action, then flag it — an empty state should tell the user what to do next, not just report absence.
- If Hebrew and English are mixed on a screen and reading order breaks (e.g., punctuation or numbers appear in the wrong visual position), then treat it as a functional bug, not a nitpick — it directly affects comprehension for Hebrew-reading users.
- If a flow is technically usable but requires prior knowledge not available in the UI (e.g., "you have to know to long-press"), then flag as a discoverability defect, even though nothing is "broken."
- If time or access does not allow walking the full flow live, then say so explicitly rather than inferring usability from the code or design mockup alone.

## Validation

- Actually perform the flow end-to-end as a naive user, including at least one deliberate wrong turn (wrong input, back button, refresh mid-flow) to see how the UI recovers.
- For RTL/Hebrew checks, view the screen with the locale actually set to Hebrew, not just visually estimate the mirrored layout from an LTR screenshot.
- For keyboard checks, physically tab through the flow without touching the mouse and confirm every interactive element is reachable and its focus state is visible.
- For feedback/loading states, throttle or simulate a slow network (or note if this wasn't possible) to see whether the loading state actually appears and is not simply invisible on fast connections.

## Failure modes and recovery

- **Reviewer walks only the happy path.** Recovery: deliberately trigger at least one error case (bad input, network failure, permission denial) before concluding the flow is usable — most real usability defects live in the unhappy paths.
- **RTL checked visually in a screenshot rather than a live locale switch.** Recovery: screenshots can look mirrored while actual reading order or numeral direction is still wrong under real Hebrew text; verify live.
- **Confusing "it's fine because I understand the app already" bias.** Recovery: explicitly restate the user's actual context/knowledge level before judging — a reviewer who built the feature cannot self-assess its discoverability without simulating naivety.
- **Loading/empty states skipped because they're rarely triggered in dev with fast local data.** Recovery: force these states deliberately (empty test account, throttled network) rather than assuming they were built correctly.

## Evidence Requirements

Never accept "seems intuitive" or "I didn't get confused" as a finding. Required evidence: (1) the exact flow/steps walked, in order, (2) for each finding: what state was observed (screenshot or description), what a first-time user would conclude at that point, and why that's wrong, (3) explicit confirmation of whether error/empty/loading states and keyboard/RTL checks were actually performed or skipped (and why), (4) severity classification per finding (blocks completion / causes doubt / cosmetic).

## Outputs

- A friction/findings log ordered by severity, each with the step where it occurs, what the user would experience, and a concrete fix suggestion.
- Explicit pass/fail notes for: feedback on actions, error prevention on destructive actions, empty/loading/error state coverage, keyboard operability, and RTL/Hebrew-English handling (if applicable to the screen).
- Screenshots or short descriptions of the specific confusing moment, not just a verbal summary.
- A short list of what was *not* checked (e.g., "keyboard nav not tested — no keyboard-driven build available") so gaps are visible rather than silently assumed covered.

## Anti-patterns

- Judging usability purely by reading the code or design file instead of walking the actual running flow — usability is an experiential property, not a code-review property.
- Treating "no user complained yet" as evidence of good usability — silent drop-off is invisible without walking the flow yourself.
- Skipping empty/loading/error states because they weren't part of the ticket's happy-path description — they are usually the most fragile part of any flow.
- Assuming RTL is "handled" because the framework has RTL support enabled, without checking a real Hebrew rendering of the specific screen.
- Flattening all findings into one undifferentiated list without severity — this buries task-blocking issues under cosmetic ones.

## Examples

**Example 1 — settings toggle with no feedback.** A user taps a toggle to enable notifications. The toggle visually flips but there is no confirmation the backend call succeeded; on a slow connection the toggle can silently revert with no visible error. Finding: severity "blocks completion" (user believes the setting is on when it isn't). Fix: show an inline saving/saved/failed indicator tied to the actual API result, not just the local toggle state.

**Example 2 — Hebrew/English mixed order form.** A form has an English "Phone:" label followed by a Hebrew-localized page, and the phone number field right-aligns and reverses digit order under RTL. Walking the flow with Hebrew locale live (not a screenshot) reveals the phone number displays digits in reversed order. Finding: functional defect, not cosmetic — the number is misread. Fix: force LTR direction specifically on the numeric input regardless of page RTL direction, a standard mixed-direction pattern.
