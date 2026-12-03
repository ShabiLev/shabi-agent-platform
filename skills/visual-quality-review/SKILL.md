# visual-quality-review

## Purpose

This skill exists because a UI feature is not actually verified until it has been seen rendering correctly in a real browser — unit tests passing tells you the logic is correct, not that the pixels are right, that no console error fired, or that a network request silently failed while the UI displayed nothing wrong. This skill covers real-browser, screenshot-based visual verification (Playwright-style), console/network error checking, and responsive/visual-regression checks across viewports and themes. Its foundational rule: **a UI feature is never declared complete on the strength of unit or component tests alone** — it must be observed rendering in a real or real-equivalent browser environment before sign-off.

## When to use

- Any UI change is being marked "done" or ready for review/release — before that claim is made, a real render must be captured.
- After a CSS/layout/theme change, to catch visual regressions in areas not directly touched by the change (shared styles, responsive breakpoints, dark/light theme).
- When a bug report mentions something rendering wrong, a console error, or a broken network call, and needs live reproduction rather than code-reading alone.
- Before/after comparison for a visual fix, to prove the fix actually changed what was rendered, not just what the code says should render.

## When not to use

- Do not use this to judge whether the interaction pattern/spacing/typography matches the rest of the app's design system — that's `ui-consistency` (though this skill's screenshots are often the evidence `ui-consistency` reviews against).
- Do not use this to judge task flow clarity, navigation, or error-message wording — that's `usability-review`.
- Do not use this for formal accessibility compliance (contrast ratios, ARIA roles, screen reader behavior) — that's `accessibility-testing`, though a visually-obvious contrast problem spotted here should be flagged and handed off.
- Do not use this as the full pre-release checklist — it is one required input to `release-gating` ("browser verification when enabled"), not a replacement for the rest of that checklist.

## Triggers

Keywords and situations: "does it actually render correctly", "take a screenshot", "check in the browser", "visual regression", "console error", "network error", "responsive check", "does this work on mobile width", "dark mode broken", "before/after screenshot", "prove this UI change works", "unit tests pass but does it look right".

## Required context

- A running instance of the app (local dev server, staging, or built preview) reachable by a real or headless browser — code inspection alone cannot satisfy this skill's requirements.
- The specific screens/components/viewports in scope for this review, and which themes (light/dark) and locales (e.g., Hebrew RTL vs. English LTR) are relevant if the project supports them.
- Any existing baseline screenshots for visual-regression comparison, if the project maintains them, so "changed" can be judged against a real prior state rather than guesswork.
- Network conditions or backend state needed to exercise loading/empty/error states deliberately (a way to force a slow response, an empty dataset, or a failing endpoint), since these states are otherwise easy to miss on a fast, fully-populated dev environment.

## Procedure

1. **Load the actual page/component in a real or headless browser** (e.g., Playwright) rather than relying on a component test renderer's DOM snapshot alone — visual layout, CSS cascade, and font rendering only manifest in a real render pipeline.
2. **Capture a screenshot of the affected area(s)** at each relevant viewport (mobile, tablet, desktop breakpoints the project supports) and, if applicable, each relevant theme (light/dark) and locale (LTR/RTL).
3. **Check the browser console for errors and warnings** during page load and during the specific interaction being verified — a silent console error (failed fetch, React warning, uncaught exception) often precedes or accompanies a subtle visual bug and is invisible in a screenshot alone.
4. **Check the network tab/log for failed or unexpectedly slow requests** tied to the feature under review — a 4xx/5xx response that the UI swallowed silently is a defect even if the screen "looks fine," since the user is seeing stale or missing data without knowing it.
5. **Deliberately trigger non-happy-path visual states**: empty state (no data), loading state (slow/throttled network), and error state (forced failure), and screenshot each — these are the states most likely to be broken or missing, and they are invisible if only the fully-loaded happy path is ever screenshotted.
6. **Compare against a baseline if one exists** (prior screenshot, prior release, or the unaffected equivalent screen) to identify what specifically changed, rather than describing the new screenshot in isolation.
7. **Check responsiveness by actually resizing/re-rendering at multiple widths**, not by reasoning about the CSS — flex/grid layouts can look correct in code and still overflow, wrap wrong, or clip content at a specific width that wasn't tested.
8. **Zoom in on the specific area of concern** in the screenshot (crop or annotate) when reporting a defect, so the reader doesn't have to hunt across a full-page screenshot to find a small misalignment.
9. **Record the evidence** (screenshots, console log excerpt, network log excerpt) alongside the pass/fail conclusion — the conclusion without the evidence is not sufficient for this skill's purpose.

## Decision rules

- If a UI change is being marked complete or ready for review, and no real-browser screenshot has been captured, then it is **not yet verified** — unit/component test passing is necessary but not sufficient, and this must be stated plainly rather than glossed over.
- If the console shows an error or warning during the flow under test, then this is a defect to report even if the screen visually appears correct — a swallowed error frequently indicates a real problem that will surface differently for some users/data.
- If a network request relevant to the feature returns a non-2xx status or times out, then the resulting UI state must be checked explicitly (does it show an error, or does it silently show stale/empty data as if nothing went wrong) — silent failure is always a defect, regardless of the visual result.
- If only the happy path was screenshotted and empty/loading/error states were not exercised, then say so explicitly in the report rather than implying full coverage — an unverified state is not the same as a verified-passing state.
- If a visual regression baseline exists and the new screenshot differs in an area unrelated to the intended change, then flag it as a potential regression even if the intended change itself looks correct, since it indicates unintended side effects (shared CSS/theme change bleeding elsewhere).
- If the environment only allows headless/no-visual capture, then state this limitation explicitly rather than asserting the same confidence level as an actual visual screenshot would provide.

## Validation

- The screenshot file itself, at a resolution sufficient to read text/spacing clearly, for each viewport/theme/locale combination in scope.
- The literal console output captured during the page load and the specific interaction, not a paraphrase of "no errors seen."
- The literal network request/response status for any request tied to the feature, especially any non-2xx or unusually slow response.
- A recorded before/after pair (or new-vs-baseline pair) when the review is about a specific fix, so the claimed improvement is demonstrable rather than asserted.

## Failure modes and recovery

- **UI marked "done" based on passing unit tests, with no real render ever captured.** Recovery: this is precisely the gap this skill closes — require an actual screenshot before accepting the completion claim, and treat its absence as a blocking gap, not a formality.
- **Only the desktop/happy-path viewport is checked, and mobile breaks.** Recovery: always include at least one narrow-viewport screenshot for any layout-affecting change, since flex/grid issues frequently only appear below a certain width.
- **A console error is present but dismissed as "unrelated noise."** Recovery: investigate whether it's actually unrelated (pre-existing, out of scope) or newly introduced by this change before dismissing it — a quick check of whether it appears on the unaffected baseline screen settles this.
- **A failed network request is masked by a UI that shows old cached data, making the screen look fine.** Recovery: check network status independently of visual appearance; a "correct-looking" screen fed by a failed request is still a defect that will surface as stale data for real users.
- **Screenshots taken only in light mode / only in one locale when the project supports dark mode / RTL.** Recovery: capture the other supported themes/locales too, or explicitly state they were out of scope and why.

## Evidence Requirements

Never accept "I checked it in the browser and it looks fine" without the artifacts. Required evidence: (1) actual screenshot file(s) for each viewport/theme/locale in scope, (2) literal console log output (or explicit "no errors observed" with the check method stated), (3) literal network status for feature-relevant requests, (4) explicit confirmation of which states were exercised (happy/empty/loading/error) and which were not, (5) a before/after or new-vs-baseline comparison when verifying a specific fix.

## Outputs

- Screenshot set covering the in-scope viewports/themes/locales and states (happy/empty/loading/error as applicable).
- Console and network findings, each tied to the specific screen/interaction where observed.
- A pass/fail conclusion per checked dimension (rendering, console cleanliness, network health, responsiveness), not a single blended verdict.
- An explicit "not checked" list for anything out of scope or not exercised, so gaps are visible rather than silently assumed covered.

## Anti-patterns

- Declaring a UI feature complete because "the tests pass," without ever rendering it in a real browser.
- Screenshotting only the fully-loaded happy path and skipping empty/loading/error states, which are the states most likely to be broken.
- Ignoring a console error because the screen "looks right" — visual correctness and absence of errors are independent facts and both must be checked.
- Reporting a visual finding as prose only, without the actual screenshot attached as evidence.
- Checking only one viewport width when the project supports responsive layouts, missing breakpoint-specific breakage.

## Examples

**Example 1 — feature marked done from unit tests alone.** A developer reports a new settings panel is complete because all unit tests pass. Visual quality review loads the actual panel in a browser: the panel renders, but the console shows a repeated warning about a missing key prop in a list, and at a mobile viewport width the save button is clipped off-screen by an overflow: hidden container. Both are reported as blocking findings with screenshots and the console excerpt, and the "done" claim is revised to "not yet verified" until fixed.

**Example 2 — error state silently swallowed.** A dashboard widget is reviewed after a backend endpoint change. The happy-path screenshot looks correct. Forcing the endpoint to return a 500 (via a test toggle) shows the widget continuing to display the last successfully loaded data with no error indicator and no console log distinguishing this from a real successful load. Finding: the UI cannot distinguish stale-from-failure to the user, reported as a defect with the forced-error screenshot and the network log showing the 500 status, even though nothing "looks broken" on screen.
