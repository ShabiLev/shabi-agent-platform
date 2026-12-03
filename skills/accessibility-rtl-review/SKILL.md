# accessibility-rtl-review

## Purpose
Review UI for screen-reader/keyboard/ARIA accessibility and for correct Hebrew RTL vs. English LTR layout behavior together, because these two concerns interact and reviewing them separately misses real bugs (e.g., a screen reader's focus order can be technically "present" while traversing an RTL screen in a visually backwards, disorienting sequence). This skill covers drawer/menu side correctness, mixed-language text ordering (a Hebrew sentence containing an English word or number), right-alignment of Hebrew content, and focus/tab order within an RTL layout, alongside standard accessibility checks (labels, contrast, keyboard reachability, ARIA roles/states).

## When to use
- Reviewing any screen, component, or flow that will be shown in both Hebrew and English (or ships with a language toggle).
- Auditing a new or changed UI for screen-reader and keyboard accessibility before release.
- Investigating a bug report like "the menu opens on the wrong side in Hebrew", "the text reads in the wrong order", "tab order is backwards", or "the screen reader skips a Hebrew label."
- Reviewing a drawer, navigation menu, or directional icon (back/forward arrows, chevrons) that must flip correctly between RTL and LTR.

## When not to use
- Pure visual styling review with no layout-direction or assistive-technology component (colors, spacing only) — use ui-consistency or visual-quality-review instead.
- A backend/API change with no rendered UI in scope.
- A single-language (English-only, no RTL support planned) product where RTL correctness is not applicable — accessibility review alone still applies, but the RTL half of this skill does not.

## Triggers
- "Review this for RTL", "check Hebrew layout", "does the drawer open on the right side", "screen reader test", "keyboard navigation review", "ARIA labels missing", "mixed Hebrew/English text looks wrong", "tab order is broken in Hebrew mode".

## Required context
- Which languages/directions the screen must support (Hebrew-only, English-only, or both with runtime switching) and how direction is set (`layoutDirection`, `android:supportsRtl`, CSS `dir`/`direction`, or framework-level RTL handling).
- Whether the component uses direction-aware layout primitives (e.g., `start`/`end` instead of `left`/`right` in Android; logical CSS properties instead of physical ones) or hard-coded physical-direction values.
- The assistive technology target(s) in scope: TalkBack/VoiceOver-equivalent screen reader, keyboard-only navigation, or both.
- Any strings that mix Hebrew and English/numerals within the same line, since Unicode bidi algorithm behavior around these is a frequent source of visually-reversed or word-order bugs.
- The intended drawer/menu side and icon-direction convention for the product (standard convention: primary navigation drawer opens from the reading-start side — right in RTL, left in LTR).

## Procedure
1. Confirm layout direction is driven by the platform's direction mechanism (`start`/`end`, logical CSS properties, `layoutDirection` attribute) rather than hard-coded `left`/`right` — hard-coded physical values are the most common root cause of "wrong side in Hebrew" bugs.
2. Check drawer/menu open side: in RTL (Hebrew) it should open from the right (reading-start side); in LTR (English) from the left; verify by actually switching the app/device language, not by inspecting code alone.
3. Check directional icons (back arrows, chevrons, "next" indicators): confirm they mirror correctly in RTL (a "back" chevron should point right in RTL, left in LTR) and are not a fixed image asset that fails to flip.
4. Check text alignment: Hebrew body text should be right-aligned by default; confirm this holds inside cards, list items, form labels, and error messages, not only in the top-level screen container.
5. Check mixed-language line ordering: construct a test string containing Hebrew text plus an embedded English word, brand name, or number (e.g., a Hebrew sentence containing "WiFi" or a phone number) and confirm it renders in the expected visual order rather than reversed or interleaved incorrectly.
6. Run a screen-reader pass (TalkBack or platform equivalent) over the screen in both language modes: confirm every interactive element has a meaningful label, confirm reading order matches the logical/visual flow for that direction, and confirm no element is silently skipped.
7. Verify focus order specifically in the RTL layout: keyboard/switch-access tab order should follow the RTL reading flow (typically right-to-left, top-to-bottom) and must match what a screen-reader user would expect — a focus order that still advances left-to-right underneath an RTL visual layout is a real bug even if each individual element is otherwise labeled correctly.
8. Check standard accessibility items regardless of direction: sufficient color contrast, minimum touch target size, ARIA roles/states (or platform equivalents) present and correct, and no reliance on color alone to convey state.
9. Verify language-switch behavior live (not just cold-start with a device locale): if the app supports switching language at runtime, confirm layout direction, drawer side, and focus order all update correctly without requiring a restart, if that is the product's intended behavior.

## Decision rules
- If a directional element (drawer, icon, alignment) is implemented with a hard-coded `left`/`right` value instead of `start`/`end` or a logical property, flag it even if it currently looks correct — it will break the moment layout direction changes.
- If screen-reader focus order does not match the visual RTL reading order, this is a defect even if every individual label is accurate — order matters as much as content for screen-reader usability.
- If a mixed Hebrew/English string renders with the English/numeric portion in the wrong visual position, this must be verified against the actual rendered UI, not assumed correct from the Unicode bidi spec alone, since real-world text controls often override or fight the default algorithm.
- If the product supports a live language toggle, both the accessibility and RTL checks must be re-run after switching, not only at initial load in each language.
- If contrast, label, or focus-order accessibility issues are found in an LTR-only review, they must still be flagged — accessibility defects are not conditional on RTL support being in scope.

## Validation
- Drawer/menu side, directional icons, and text alignment confirmed correct by actually switching the app to Hebrew and observing rendered output, not by code inspection alone.
- At least one mixed-language test string exercised and visually confirmed correct in both directions.
- Screen-reader pass completed in both language modes with focus/reading order confirmed to match the direction-appropriate expected flow.
- Standard accessibility checks (contrast, labels, touch targets, keyboard reachability) completed independent of language.
- If runtime language switching is supported, re-verification after switching (not just cold start) is completed.

## Failure modes and recovery
- Drawer opens from the same physical side regardless of language: check for a hard-coded `left`/`right` constraint or a manually-set gravity/anchor instead of a direction-aware one; replace with `start`/`end` or the framework's RTL-aware equivalent.
- Back/chevron icon does not flip in RTL: check whether the icon asset is a plain bitmap (which never flips) versus a vector marked as auto-mirrored; use the auto-mirrored variant or an explicit RTL-aware icon swap.
- Mixed Hebrew/English string displays reversed (e.g., a phone number's digits appear out of order, or an English word appears in the wrong position in the sentence): isolate whether the container is a plain text view honoring the Unicode bidi algorithm correctly or a custom-rendered/concatenated string fighting it; adjust string composition (avoid manual concatenation of directional fragments) rather than patching each instance visually.
- Screen reader announces elements in a left-to-right order on an RTL screen: check the underlying view/DOM order — screen readers generally follow source/traversal order, not just visual position, so RTL layouts achieved purely via visual mirroring without matching source order will read wrong; reorder the underlying structure or set explicit traversal order.
- Contrast or label issues found but dismissed as "not in scope" because the review request was framed as "check the Hebrew layout": accessibility findings are always in scope for this skill and must be reported regardless of the framing of the request.

## Evidence Requirements
- Screenshots (or recordings) of the screen in both Hebrew and English showing drawer side, icon direction, and text alignment.
- The exact mixed-language test string used and a screenshot of its rendered order.
- Screen-reader session notes or recording showing the actual announced order of elements in the RTL layout.
- Specific component/file references for any hard-coded directional value found.
- Confirmation of which assistive technology and OS/browser version was used for the screen-reader pass.

## Outputs
- A findings list separating RTL-specific defects, accessibility-specific defects, and interaction defects (where the two concerns compound), each with severity and evidence.
- Specific code-location references for hard-coded directional values or missing ARIA/labels.
- A recommendation on whether the screen is release-ready from an RTL+accessibility standpoint, or which specific items block release.

## Anti-patterns
- Reviewing RTL correctness only by reading the code for `dir="rtl"` or `supportsRtl="true"` without ever rendering the screen in Hebrew.
- Treating a screen reader pass as complete after confirming labels exist, without checking the actual reading/focus order.
- Assuming a mixed-language string is fine because "Unicode bidi handles it automatically" without visually confirming the rendered result.
- Fixing a drawer-side bug by adding a language-specific if/else branch instead of switching to direction-aware (`start`/`end`) layout properties, which will re-break under any future direction-handling refactor.
- Scoping accessibility findings out of an RTL review because the request was framed narrowly, when the two concerns were explicitly meant to be reviewed together.

## Examples
- A settings screen's navigation drawer is implemented with `layout_alignParentLeft`, so it opens on the left in both English and Hebrew; the RTL review catches this because the drawer should open from the right in Hebrew, and the fix is switching to `layout_alignParentStart`.
- A Hebrew notification string "התראה מ-WiFi בשעה 14:30" renders with the time and network name displaced from their intended position because the string was built by string concatenation instead of a single localized format string; verified by rendering the actual string, not by inspecting the source template.
- TalkBack traverses a Hebrew RTL settings screen in the same left-to-right element order as the English version because the underlying view hierarchy order was never adjusted for RTL, producing a disorienting reading order despite every element having a correct label.
