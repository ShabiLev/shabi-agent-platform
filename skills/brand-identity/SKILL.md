# Brand Identity

## Purpose
Define and review a visual identity system (logo usage, color palette, typography, imagery style, voice cues) as a documented, testable specification so that products and materials stay consistent, accessible and correct in both Hebrew RTL and English LTR. It produces specifications and review findings; it does not claim generated images exist unless real artifact files were produced.

## When to use
- A brand or product needs a palette, type scale, logo usage rules or a lightweight identity guide.
- Existing materials must be audited for consistency against an identity specification.
- Design tokens must be derived from or checked against brand rules.

## When not to use
- Generating logos, illustrations or video; generative image production is NOT CONNECTED in this platform, so deliver a brief for a designer or tool instead.
- Trademark or legal clearance; that needs a qualified professional.
- Judging general usability; use usability-review.

## Procedure
1. Collect the brief: audience, positioning, values, existing assets, constraints (print, screen, languages) and the owner who approves identity decisions.
2. Define the palette as named tokens with hex values and roles (primary, secondary, surface, text, success, warning, error); keep the set small.
3. Verify accessibility for every text and background pair in use by computing the WCAG contrast ratio (4.5:1 for body text, 3:1 for large text and UI components) and record the ratio per pair; reject or adjust pairs that fail.
4. Specify typography: families with fallbacks that include Hebrew glyph coverage, a type scale with sizes, weights and line heights, and rules for mixed Hebrew and English runs.
5. Specify logo rules: clear space, minimum size, approved color versions, forbidden modifications, and RTL placement; reference real logo files only if they exist.
6. Specify imagery and voice cues in plain testable terms (for example subject, tone, do and do not examples) and record mirroring rules for RTL layouts.
7. Audit supplied materials against the specification and list each deviation with element, rule and severity; capture rendered evidence only where a rendering was actually produced and list the rest as NOT RUN.
8. Publish the identity as DRAFT with open decisions for the owner; do not claim approval or trademark status.

## Validation
- Every foreground and background token pair used in the guide meets its WCAG contrast ratio, recomputed by formula.
- Token names and hex values are unique and consistent across the guide and the audit.
- A Hebrew sample and an English sample are both covered by the typography rules.

## Evidence Requirements
- The token table with hex values and computed contrast ratios.
- The typography and logo rules and the audit findings with element references.
- The NOT RUN and NOT CONNECTED list, including generative image production.

## Outputs
- Brand identity specification (DRAFT) and token set.
- Audit findings against the specification.
- Brief for external designers where assets are needed.

## Anti-patterns
- Choosing colors by taste without checking contrast.
- Claiming a logo or mockup exists when no valid file was produced.
- Latin-only typography that falls back to an unplanned font for Hebrew.
- Letting several near-identical colors drift into the system.
