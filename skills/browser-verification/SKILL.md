# browser-verification

## Purpose
Browser verification exists because a UI feature is never "done" on the strength of unit tests or component renders alone — only evidence gathered from a real, running browser proves it. This skill uses Playwright-style real-browser automation to navigate, click, fill forms, capture screenshots, and inspect console/network activity across responsive viewports and authenticated sessions, producing concrete proof rather than an assumption that the UI "should" work.

## When to use
Use this for any user-facing web UI change before it is considered complete, when reproducing a UI-specific bug report, when verifying responsive/mobile layouts, when checking for console errors or failed network requests that unit tests cannot see, and as the evidence-gathering mechanism inside a broader e2e-testing journey.

## When not to use
Do not use this for native Android UI — that belongs to android-development/mobile-qa-testing, not web-browser automation. Do not treat this as a replacement for e2e-testing's full-stack scope: browser-verification proves the UI layer renders and behaves correctly, but confirming the underlying data is actually correct in the database still requires the backend-verification step that e2e-testing or data-integrity-testing performs. Do not use this for screen-reader or keyboard-depth accessibility checks — accessibility-testing owns those, even though this skill's tooling can help gather some of the raw evidence.

## Triggers
"verify this UI change actually works", "take a screenshot", "check the browser console for errors", "does this work on mobile viewport", "is this feature done" for any web-facing change, an authenticated user flow needing verification, or "prove it renders correctly."

## Required context
The URL/environment to test against, valid test credentials for authenticated flows, the target viewport sizes if responsive behavior matters, the expected UI state/copy to compare against, and confirmation the app under test is actually running (use the `run` skill/pattern to launch it if not).

## Procedure
1. Launch or connect to a real browser instance — never a static HTML snapshot or a component-test renderer.
2. Navigate to the actual running application at the relevant URL/route.
3. Perform the real user interactions — click, type, select, submit — using the same interaction path a real user has, not internal test hooks that bypass real event handling.
4. Capture a screenshot after each meaningful state change, not only the final state.
5. Capture browser console output and network request/response logs throughout the session, and inspect them for errors, warnings, failed requests, or unexpectedly slow calls — do not just glance at the visible page.
6. For responsive features, repeat key interactions at representative viewport sizes (mobile, tablet, desktop) and check for layout breakage, overlap, or hidden controls.
7. For authenticated flows, verify both correct login state and that permission boundaries are respected — a restricted control must be actually absent/disabled in the DOM, not merely hidden by CSS while still clickable.
8. Compare captured state against expected behavior explicitly, element by element, rather than an overall "looks fine" glance.

## Decision rules
If the console shows any error-level log during the flow, treat it as a finding requiring triage even if the visible UI looked correct — a caught error can mask a feature that fails silently. If any network request in the flow returns 4xx/5xx, treat the overall flow as failed even if the UI never visibly showed an error state. If a control is disabled or hidden only via CSS but still present and operable in the DOM, treat it as a security/permission defect, not a cosmetic one. If responsive testing is skipped because "it's desktop-only," confirm that is an actual documented decision rather than a default assumption.

## Validation
Produce actual screenshots at each state, actual captured console/network logs (not a summary claim of "no errors"), and a side-by-side comparison of expected vs. actual for visible text/values/states.

## Failure modes and recovery
An automation script clicks through the flow successfully and is reported as "pass" without anyone checking the console/network tabs, missing a background API failure hidden behind a visibly-happy path — recover by making console/network inspection a mandatory step every run, not an optional add-on. Screenshots taken but never actually compared against expected content, attached only as decoration — recover by annotating what each screenshot is meant to prove and confirming it does.

## Evidence Requirements
Never accept "the page loaded" or "it renders" as proof a feature works — confirm the specific expected content/state via screenshot or DOM assertion. Never accept "no visible error" as proof — check console and network logs explicitly. Never accept a component-test/Storybook-style render as a substitute for checking the actual running application.

## Outputs
A screenshot set covering each meaningful state, console/network log excerpts with errors/warnings called out, a pass/fail table of expected vs. actual UI state per step, responsive-check results per viewport tested, and any permission/security-relevant DOM findings flagged separately.

## Anti-patterns
Treating "the automation script didn't throw" as proof the UI is correct instead of inspecting captured evidence. Skipping console/network log review because the visible page looked fine. Testing only one viewport size for a feature meant to be responsive. Testing only the logged-in-as-admin path and assuming lower-privilege roles behave the same without checking. Relying on a static mockup or design file instead of the actual running application.

## Examples
A settings form gets a new toggle. Browser-verification navigates to the real running settings page, screenshots the initial state, toggles the control, submits, and screenshots the confirmation — then checks network logs and finds the PATCH request actually returned a 500 that the UI silently swallowed, showing a stale "saved" toast anyway; flagged as a defect the visible flow alone would have missed. In a second case, a responsive layout change is verified at 1440px, 768px, and 375px viewports; at 375px a critical "Submit" button is found positioned off-screen behind a fixed header, reproducible only at that viewport and invisible in the desktop screenshot.
