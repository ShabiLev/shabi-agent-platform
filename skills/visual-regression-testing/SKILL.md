# Visual Regression Testing

## Purpose
Detect unintended visual change in a user interface by comparing rendered screenshots against approved baselines under controlled conditions, so that layout, color, spacing and RTL regressions are found with evidence instead of by eye. It complements browser-verification (does the flow work) and visual-quality-review (is the design good).

## When to use
- A UI, stylesheet, theme, design token or component library change could alter how screens render.
- A baseline of approved screenshots exists or is about to be approved by a human.
- Hebrew RTL and English LTR layouts must both stay correct.

## When not to use
- Judging whether a design is good or on brand; use visual-quality-review or ui-consistency.
- Functional behaviour checks; use e2e-testing or browser-verification.
- Any environment where a real browser cannot render the pages; then report NOT RUN and do not describe how the UI would look.

## Procedure
1. Fix the capture conditions: browser and version, viewport sizes, device scale, locale, language direction, fonts, time zone, and a frozen clock and data fixture; unstable conditions create false diffs.
2. Mask or stub dynamic regions (timestamps, ads, animations, random avatars) and record each mask and why it is allowed; a mask may never cover the element under test.
3. Capture screenshots of the listed pages and states, in LTR and RTL where the product supports both, and store them with page, state and viewport in the name.
4. Compare with the approved baselines using a pixel or perceptual diff with an explicit threshold set by the owner; record per-image diff ratio and keep diff images.
5. Triage each difference: expected change (update the baseline only after a human approves it), defect (record severity, element and screenshot), or noise (fix capture stability, do not raise the threshold to hide it).
6. Re-run to prove stability: two captures of an unchanged build must produce a zero or sub-threshold diff before the result is trusted.
7. Prove the check can fail: confirm that a deliberately altered fixture (moved element, changed color) is reported above the threshold.
8. List every page, viewport or state that was not captured as NOT RUN with the reason.

## Validation
- An unchanged build compared with its own baseline passes; a deliberately altered rendering fails.
- Every baseline update has a named human approver and a reason.
- Mirrored RTL captures exist for every screen that contains Hebrew or supports RTL.

## Evidence Requirements
- Captured screenshots, baselines and diff images with page, viewport, browser version and direction.
- Diff ratios, the threshold and who set it, the masks used and their justification.
- The NOT RUN list. Only screenshots actually captured from the rendered interface may be cited.

## Outputs
- Visual regression report with per-screen verdicts.
- Defect list with severity, element and image references.
- Proposed baseline updates, pending human approval.

## Anti-patterns
- Auto-accepting new baselines in CI, which turns the test into a rubber stamp.
- Raising the threshold until the noise disappears instead of stabilising the capture.
- Masking the very region the change affects.
- Claiming a visual check passed from the code diff without rendering.
