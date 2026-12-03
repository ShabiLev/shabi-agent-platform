# accessibility-testing

## Purpose
Accessibility testing exists to verify that a user-facing feature is actually operable and perceivable by users relying on assistive technology or alternate input — screen readers, keyboard-only navigation, sufficient color contrast, correct ARIA roles/labels, sane focus order — including Hebrew/RTL-specific considerations such as reading order, focus direction, and screen-reader pronunciation of mixed-direction text. A visually-correct UI is not automatically an accessible one, and this skill exists to test that gap directly rather than assume it away.

## When to use
Use this before release-gating any new or changed user-facing UI, when a feature involves forms/dialogs/custom widgets rather than native controls, when the app supports Hebrew/RTL and a layout or navigation change is made, and whenever a UI has passed visual review but has not been checked for non-visual, non-mouse usage.

## When not to use
Do not use this for general RTL layout/mirroring correctness that has no assistive-tech impact — pure visual mirroring bugs belong to ui-consistency or the project's dedicated accessibility-rtl-review skill for Android-specific RTL layout review; use accessibility-testing specifically when the question is whether a screen-reader or keyboard-only user can actually use the feature. Do not use this for general usability with sighted mouse users (usability-review). Do not use this as a performance check (performance-smoke).

## Triggers
"is this accessible", "screen reader", "keyboard navigation", "focus order", "ARIA", "color contrast", "can this be used without a mouse", a new modal/dropdown/custom widget, Hebrew/RTL UI changes, or any mention of WCAG/compliance.

## Required context
The rendered UI to test (a real browser or app, not a mockup), a screen reader available in the target environment (NVDA/VoiceOver/TalkBack as appropriate), keyboard-only access to the UI, the app's supported languages/direction if relevant, and any documented accessibility standard the project targets, such as WCAG AA, if one exists.

## Procedure
1. Ignore the mouse entirely and navigate the whole feature using only the keyboard (Tab, Shift+Tab, Enter, Space, Arrow keys, Escape), confirming every interactive element is reachable and operable in a logical order.
2. Verify focus order matches visual/logical reading order, and that focus is never trapped or lost — e.g., focus should move into a modal on open and return to the triggering element on close.
3. Verify a visible focus indicator exists on every focusable element; if focus is not visibly distinguishable, that is a defect even if keyboard navigation technically works.
4. Run a screen reader through the same flow and confirm every meaningful element announces correctly: labels for form fields, correct roles for custom widgets, state changes (expanded/collapsed, selected, error), and that decorative elements are not announced as noise.
5. Check color contrast of text and meaningful UI elements against background using an actual measured ratio, especially for status colors, which must never be the only indicator of meaning.
6. For Hebrew/RTL content, verify screen-reader reading order follows the correct logical direction, that mixed Hebrew/English/numeral text is pronounced sensibly, and that keyboard tab order follows the mirrored RTL layout, not the LTR default.
7. Verify ARIA roles/attributes are used correctly, not just present — e.g., `aria-expanded` actually toggles, labels aren't confusingly redundant with visible text, and live regions announce dynamic updates.

## Decision rules
If any interactive control cannot be reached or activated via keyboard alone, treat it as a blocking defect — keyboard-only users have zero workaround. If a status or error is conveyed by color alone, treat it as a defect regardless of the measured contrast ratio. If a screen reader announces a custom widget with the wrong or missing role, treat it as a defect even if sighted-and-mouse usage works fine. If an RTL screen has focus order that visibly jumps in a non-mirrored (LTR) sequence, treat it as an accessibility defect distinct from a purely cosmetic RTL mirroring issue.

## Validation
Produce a keyboard-only walkthrough record confirming every control was reached and operated without a mouse, a screen-reader announcement transcript compared against expected announcements per element, measured (not estimated) contrast ratios for key text/status elements, and explicit confirmation of visible focus state at each step.

## Failure modes and recovery
Confirming "the page tabs through fine" but never turning on an actual screen reader, missing that a custom dropdown has no role/label and reads as silence — recover by always including a real screen-reader pass in addition to keyboard traversal, since the two catch different defect classes. Eyeballing contrast as "looks readable" rather than measuring it, missing a borderline-failing gray-on-white combination — recover by calculating the actual contrast ratio against the real rendered colors.

## Evidence Requirements
Never accept "it looks fine visually" as accessibility evidence — visual correctness and assistive-tech operability are independent and must both be checked. Never accept "keyboard works" without also checking screen-reader announcements, or vice versa. Never accept a subjective contrast impression — report the actual measured ratio.

## Outputs
A per-control accessibility checklist (keyboard reachable, correct role, correct label, focus visible, contrast pass) with pass/fail per item, a screen-reader announcement transcript, measured contrast ratios for flagged elements, RTL-specific findings for Hebrew screens, and a prioritized defect list separating blocking issues from minor ones.

## Anti-patterns
Treating "the design looks accessible" as sufficient without operating it via keyboard/screen reader. Testing keyboard navigation but skipping screen-reader announcements entirely, or the reverse. Using color alone to distinguish error/success/warning states. Assuming RTL layout mirroring alone equals RTL accessibility — focus order and screen-reader pronunciation must be separately verified. Running an automated accessibility linter and treating a clean report as sufficient proof, since automated tools cannot verify logical focus order or announcement quality.

## Examples
A new custom dropdown looks correct visually. Keyboard-only testing finds it opens on click but cannot be opened with Enter/Space when focused, and Escape doesn't close it — a blocking defect. Screen-reader testing separately finds it has no `role="listbox"`/`aria-expanded`, so it is announced as an unlabeled generic element — a second, independent defect. In a second case, a Hebrew RTL settings screen is tab-tested and found to move focus left-to-right even though the visual layout is mirrored right-to-left, giving keyboard users a disorienting focus order that doesn't match what they see — logged as an RTL accessibility defect distinct from any visual mirroring bug.
