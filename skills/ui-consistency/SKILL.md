# ui-consistency

## Purpose

Consistency is what makes an interface feel designed rather than assembled. This skill exists to catch drift in spacing, typography, color tokens, component variants, and interaction patterns before it reaches users — the kind of drift that accumulates silently across sprints when different contributors touch different screens. It treats the project's existing design system (tokens, component library, style guide, or an extracted "SkillUI-style" audit of current screens) as the baseline to reconcile against, not a rulebook to blindly enforce, because sometimes the system itself is wrong or incomplete. The goal is a codebase and UI that reads as one coherent product, built by one hand, even when it was built by many.

## When to use

- A new screen, component, or feature is being added and needs to match existing visual language (spacing scale, color tokens, border radius, elevation, iconography).
- Reviewing a PR that touches shared components, CSS/theme files, or design tokens, where inconsistency could ripple across many screens.
- Auditing an existing app or site for drift after multiple contributors or multiple releases (e.g., mismatched button styles, inconsistent padding, three different date-picker patterns).
- Before merging a UI change that a designer did not directly review, to catch deviations from established patterns.

## When not to use

- Do not use this for judging whether a flow is *understandable* or *easy to complete* — that is `usability-review` (navigation, discoverability, task success).
- Do not use this for pixel-level rendering bugs, broken layouts, or cross-browser visual regressions caught via screenshots — that is `visual-quality-review`.
- Do not use this for accessibility compliance (contrast ratios, screen reader labels, RTL mirroring correctness) — see `accessibility-testing` and `accessibility-rtl-review`.
- Do not use this to gate a release end-to-end — it is one input into `release-gating`, not a substitute for it.

## Triggers

Keywords and situations: "does this match our design system", "new component", "spacing looks off", "inconsistent buttons/cards/modals", "design token", "style guide", "component library", "this screen feels different from the rest of the app", "refactor to shared styles", "design review", "before/after screenshots for a UI PR".

## Required context

- Access to the existing design tokens or theme source (CSS variables, a `theme.ts`/`tokens.json`, Tailwind config, or equivalent) if one exists.
- Access to at least 2-3 reference screens/components that represent the current, accepted pattern for the type of element being changed (e.g., other modals, other form layouts).
- The actual rendered output of the change under review — a running app, a Storybook entry, or screenshots — not just the source diff, since token misuse can look correct in code but render inconsistently.
- Any documented design guidelines (brand doc, Figma library, style guide) if they exist; absence of one is itself a finding worth noting.

## Procedure

1. **Establish the baseline.** Identify the token/style source of truth. If none exists, extract an implicit baseline by sampling 3-5 representative existing screens/components and noting the actual spacing scale, type scale, color usage, and component variants in use (a SkillUI-style extraction). Write this baseline down before judging the change — do not rely on memory or vibes.
2. **Diff the change against the baseline**, dimension by dimension: spacing/layout grid, typography (family, size, weight, line-height), color (surface, text, border, state colors), corner radius/elevation/shadow, iconography style and sizing, and component variant usage (is this a new button style or reuse of an existing one?).
3. **Check interaction-pattern consistency**, not just visual: does a similar action elsewhere use a modal while this uses an inline panel? Does hover/focus/disabled state styling match equivalent components?
4. **Classify each deviation** as: (a) an intentional, documented exception, (b) an accidental drift that should be fixed to match the baseline, or (c) a case where the *baseline itself* is inconsistent or outdated and the new work exposes that — flag this back to the design owner rather than perpetuating it silently.
5. **Check responsiveness of the pattern**, not just one viewport — confirm the token usage holds at mobile/tablet/desktop breakpoints if the project supports multiple.
6. **Propose the smallest fix** that restores consistency: prefer reusing an existing token/component over inventing a new one-off value, per the "prefer safe, small, reversible changes" default.

## Decision rules

- If a new screen introduces a spacing/color value not present in the token set, then treat it as a defect unless there is a documented, deliberate reason (e.g., a one-off marketing page) — do not accept "it looks fine to me" as justification.
- If two existing components already conflict with each other (e.g., two different card paddings), then do not pick one arbitrarily — surface the conflict and recommend consolidating to a single pattern, flagging it as pre-existing debt rather than blaming the current change.
- If the design-system extraction (automated token/style scan) disagrees with a human design reference (Figma, style guide), then the human reference wins, but note the discrepancy — automated extraction is supporting evidence, not ground truth, and can misread intentional variants as bugs.
- If a component must diverge from the pattern for a real functional reason (e.g., a data-dense table needs tighter spacing than a marketing card), then allow it but require it to be named as an explicit exception, not left ambiguous.
- If no design system exists at all, then do not fabricate one — recommend establishing minimal tokens for the highest-churn elements (buttons, spacing scale, text colors) rather than inventing sweeping new conventions inside an unrelated PR.

## Validation

- Side-by-side screenshot comparison of the new element against 2-3 existing equivalents, at the same viewport width.
- Grep/search the codebase for the token or hard-coded value in question to confirm whether it's reused elsewhere or a true one-off (e.g., search for the hex code or px value being introduced).
- If a token/theme file exists, confirm the new component actually references the token (variable/class) rather than a hard-coded value that happens to match it today but will drift on the next token update.
- Re-render at minimum one narrow and one wide viewport to confirm the pattern holds responsively, not just at the viewport it was designed in.

## Failure modes and recovery

- **Automated extraction misclassifies an intentional variant as an error** (e.g., a hero section's larger type scale flagged as inconsistent). Recovery: cross-check against design intent/Figma or ask the requester before "fixing" it; do not silently overwrite intentional design decisions based on tool output alone.
- **Baseline itself is contradictory** (three prior components each do padding differently). Recovery: do not force the current change to match an arbitrary one of the three; report the pre-existing inconsistency and pick the most-used or most-recent pattern, explicitly noting this is a judgment call, not a discovered rule.
- **Hard-coded value coincidentally matches a token's current value.** Recovery: check computed styles or class usage, not just the visual result, since a future token update would silently break the hard-coded instance and the review would have missed it.
- **Reviewing only source diff without rendering.** Recovery: token math or class names can be correct in code yet render wrong due to CSS specificity/cascade issues — always confirm against the rendered output before signing off.

## Evidence Requirements

Never accept "looks consistent" or "matches the design" as a finding on its own. Required evidence: (1) named source of truth used (token file path, Figma link, or list of reference screens sampled), (2) the specific dimension(s) checked (spacing/type/color/radius/interaction) with concrete before/after values, (3) at least one screenshot or rendered comparison, not source-only inspection, (4) explicit list of deviations found and how each was classified (defect vs. intentional vs. pre-existing debt).

## Outputs

- A consistency findings list: each item with location, dimension (spacing/type/color/pattern), current vs. expected value, and classification (fix / accepted exception / pre-existing debt to track separately).
- Concrete fix recommendations referencing existing tokens/components to reuse, not new bespoke values.
- Screenshot evidence (before/after or new-vs-reference) supporting each finding.
- A short note on any gaps in the design system itself discovered during review, filed separately from the current change's defects.

## Anti-patterns

- Enforcing a rule the design system does not actually have, invented from a single example ("I've only seen 16px so it must be the standard") — verify across multiple instances first.
- Rewriting unrelated components to "fix" inconsistency spotted along the way — stay scoped to the change under review; file the rest as separate debt.
- Treating an automated token/style scanner's output as authoritative without human cross-check — it is supporting evidence, and it cannot tell intentional exceptions from bugs.
- Approving based on the source diff alone without ever rendering the UI — code can look token-correct and still render wrong.
- Introducing a brand-new one-off design value inside a bug-fix or unrelated feature PR instead of reusing what exists or flagging the gap.

## Examples

**Example 1 — new modal component.** A PR adds a "confirm delete" modal. Baseline check against 4 existing modals shows they all use 24px padding, a 8px border radius, and a centered single primary action button; the new modal uses 16px padding, 4px radius, and left-aligns two buttons. Classification: accidental drift (developer copied from an older, now-superseded pattern). Fix: reuse the shared `Modal` component/tokens instead of a bespoke layout; flag the older pattern it was copied from as debt to clean up.

**Example 2 — dashboard KPI cards.** A new report screen adds KPI cards with a drop shadow not used anywhere else in the app, where all other cards use a 1px border and no shadow. Extraction tool flags it as an error. Human check against the Figma reference shows the designer explicitly specified a shadow for this dashboard's cards to visually separate them from a busy background. Classification: intentional exception — approve, but document it in the token/style guide so the next reviewer doesn't re-flag it as a bug.
