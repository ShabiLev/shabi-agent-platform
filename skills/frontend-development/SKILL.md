# frontend-development

## Purpose
Frontend-development exists to implement UI functionality (predominantly React/TypeScript in this platform's context, but the principles generalize) that is maintainable, correct across the full range of application states, accessible, and responsive — not just "looks right on the happy path in one browser window." It is the execution skill that turns a decomposed requirement into working component code, and it exists separately from ui-consistency and visual-quality-review because those are review/audit skills that check output after the fact; this skill is about building it correctly the first time, including the states most implementations skip.

## When to use
- Building or modifying a UI component, page, form, or client-side interaction in a React/TypeScript (or comparable) codebase.
- Adding client-side state management, data fetching, or routing logic for a feature.
- Implementing responsive behavior or accessibility support for existing or new UI.
- Wiring a frontend component to a backend API and handling all resulting states (loading, success, empty, error).
- Refactoring frontend component structure for maintainability (e.g., extracting a hook, splitting a god-component) as part of feature work.

## When not to use
- Pure visual/design review of already-built UI for pixel/spacing/consistency issues with no code change intended — that's ui-consistency or visual-quality-review.
- Backend API contract design/implementation — that's backend-development, even if you're the one consuming it from the frontend.
- Assessing whether a UI is usable/intuitive from a UX perspective without touching code — that's usability-review.
- Writing test cases/matrices for the frontend feature — that's test-design; this skill builds the feature, test-design plans how to verify it (though basic self-verification during build is still expected here).
- Accessibility-specific deep audit against WCAG criteria as a standalone review — accessibility-testing owns that depth; this skill is responsible for building with accessibility basics in from the start.

## Triggers
"build a component", "add a form", "new page", "React", "TypeScript", "UI state", "loading spinner", "empty state", "client-side validation", "responsive", "mobile layout", "hook", "component library", "form validation", "wire up the API", "state management", "re-render", "props drilling", requests naming specific frontend frameworks (React, Vue, Angular, Next.js) or UI libraries.

## Required context
- The existing component architecture and conventions in this codebase (folder structure, state management approach — local state/context/redux/query library, styling approach — CSS modules/Tailwind/styled-components/UI kit) so new code matches rather than introduces a second convention.
- The API contract(s) the component depends on: exact request/response shape, error format, loading semantics — read the actual backend code or OpenAPI/type definitions rather than guessing.
- Target breakpoints/devices this app supports (mobile/tablet/desktop) and any existing responsive utility patterns already in use.
- Accessibility baseline already expected in this project (semantic HTML usage, existing ARIA patterns, keyboard nav conventions) so new components don't regress below the existing bar.
- Any Hebrew/RTL or i18n requirements if this project has them (relevant in this platform's ecosystem) — text direction, mirrored layout, locale-specific formatting.

## Procedure
1. Confirm the component/feature's full state space before writing any JSX: what does it render on initial load, while loading, on success with data, on success with zero results (empty state), on error, and after user interaction (e.g., post-submit)? Missing any of these is the single most common frontend defect.
2. Check existing similar components in the codebase for established patterns (data fetching hook style, error boundary usage, form library choice) and follow them rather than introducing a new pattern for one feature.
3. Design the component's props/state boundary: what is purely presentational (props in, JSX out) versus what owns state/side effects (data fetching, mutations). Keep presentational components free of fetch/mutation logic where the codebase's convention supports that split.
4. Implement data fetching with explicit loading/error/success handling — never assume the network call succeeds; render a distinct UI for the error case with enough information for the user to retry or understand what happened.
5. For forms: define validation rules (required, format, cross-field) and decide client-side vs. server-side enforcement per rule; client-side validation improves UX but must never be the only enforcement for anything security- or data-integrity-relevant — the backend must also enforce it (see backend-development).
6. Handle submission states explicitly: disable the submit control during in-flight submission to prevent double-submit, show a clear success confirmation, and surface server-side validation errors mapped back to the specific field where possible rather than a generic banner only.
7. Build with semantic HTML first (button, label, nav, form elements) before reaching for ARIA attributes — ARIA should augment semantics, not replace missing semantic structure. Ensure every interactive element is reachable and operable via keyboard alone (tab order, Enter/Space activation, Escape to close modals/menus).
8. Verify responsive behavior at the project's actual supported breakpoints, not just by shrinking the browser arbitrarily — check text wrapping, touch target sizing on mobile, and that critical actions remain reachable without horizontal scrolling.
9. Check for RTL implications if the project supports Hebrew or other RTL locales: logical CSS properties (start/end rather than left/right) over physical ones where the codebase has adopted that convention, and mirrored icons/layout direction where appropriate.
10. Self-verify before declaring done: actually render the component (via the project's dev server, storybook, or existing test harness — see the `run` capability) and walk through each state identified in step 1, not just the happy path.

## Decision rules
- If a form field's validity affects data integrity, security, or billing, enforce it server-side regardless of client-side validation presence — client-side checks are UX-only in that case, never trust-boundary enforcement.
- If a component needs to be reused in more than one place with only minor variation, extract shared logic into a hook/utility rather than duplicating the component — but don't pre-extract for a single current usage ("rule of three" — wait until a real second usage exists or is clearly imminent).
- If existing codebase convention conflicts with a "best practice" you'd otherwise apply (e.g., project uses class components, or a specific state library), follow the existing convention unless the task is explicitly a migration — consistency beats individual preference.
- If a loading state would resolve in under ~150-200ms typically, still implement it (network conditions vary) but avoid a jarring flash-of-spinner for near-instant responses by using a short delay before showing the spinner, if the codebase has an established pattern for that.
- If accessibility and visual design conflict (e.g., a designer's color choice fails contrast), flag the conflict rather than silently picking one side — accessibility-testing and ui-consistency both have a stake in the resolution.

## Validation
- Every state identified in step 1 (initial/loading/success/empty/error/post-interaction) was actually rendered and visually or programmatically checked, not just coded and assumed correct.
- Keyboard-only navigation was actually attempted (tab through the component, activate controls without a mouse) rather than assumed to work because semantic HTML was used.
- Form validation was tested with at least one invalid input per rule to confirm the error path renders, not just the valid path.
- Responsive check was performed at the actual supported breakpoints (not an arbitrary resize), confirming no clipped/overlapping content or unreachable controls.
- If a backend API is involved, an error response (not just a success response) was simulated or triggered to confirm the frontend's error state actually renders correctly.

## Failure modes and recovery
- **Only the happy path was built and demoed**: empty/error states are missing or show a raw stack trace/blank screen. Recovery: go back to step 1's state enumeration and implement the missing states before considering the work done.
- **Client-side-only validation for something security-relevant**: a determined user bypasses the form and sends invalid/malicious data directly to the API. Recovery: add server-side validation (coordinate with backend-development) and treat the client-side check as UX sugar only.
- **New component introduces a second, inconsistent state-management or styling pattern**: increases long-term maintenance cost. Recovery: refactor to match the dominant existing pattern before merging, or explicitly flag and justify the deviation if there's a real reason for it.
- **Accessibility regressed by a non-semantic custom control** (e.g., a `<div onClick>` used as a button): unreachable via keyboard, invisible to screen readers. Recovery: replace with the correct semantic element or add full keyboard/ARIA support matching native button behavior.
- **Double-submit bug**: submit button not disabled during in-flight request, causing duplicate API calls. Recovery: add in-flight state guarding the control, and check whether the backend also needs idempotency protection (see backend-development) since the frontend fix alone doesn't prevent all duplicate-submission paths (e.g., network retries).

## Evidence Requirements
- A description (or screenshot, if the `run` capability/dev server was used) of each UI state actually observed, not just the code that is expected to produce it.
- Confirmation that keyboard navigation was exercised for new interactive elements.
- Confirmation that at least one invalid-input case was triggered for any new form validation, showing the resulting error UI.
- If consuming an API, confirmation of what happened when that API returned an error or empty result — not just what happens when it returns a normal success payload.
- Never claim "should work on mobile" without having actually checked the layout at a real target breakpoint.

## Outputs
- Working component/page code following existing project conventions.
- All primary UI states (loading/empty/error/success) implemented and observed.
- Client-side validation paired with a note on what server-side enforcement it assumes/requires.
- Accessibility basics in place (semantic structure, keyboard operability) for new interactive elements.
- A brief note of any responsive/RTL-specific handling added.

## Anti-patterns
- Shipping a component that only handles the success-with-data case — the most common and most costly frontend gap.
- Using `<div>`/`<span>` with click handlers instead of semantic interactive elements — breaks keyboard and screen-reader access silently.
- Relying solely on client-side validation for anything that affects data integrity or security — trivially bypassed by direct API calls.
- Introducing a new state-management or styling library for a single component when the codebase already has an established approach — fragments the codebase's maintainability.
- Declaring a feature "responsive" after only resizing a desktop browser window, without checking real target breakpoints or touch interaction.

## Examples
**Example 1 — Adding a "resend verification email" button to a settings page.** State space: default (button enabled), in-flight (button disabled, spinner/label change), success (toast/inline confirmation, button re-enabled after a cooldown), error (inline message distinguishing "rate limited, try again in N minutes" from "server error, contact support" if the API distinguishes them), and empty/edge case (user's email already verified — button should not be shown or should be disabled with explanation). Client-side: disable button immediately on click to prevent double-send while awaiting response; server-side idempotency/rate-limiting still required regardless (flag to backend-development). Keyboard: button must be focusable and activatable via Enter/Space, which is automatic if using a real `<button>` element.

**Example 2 — Building a tenant-selection dropdown for a multi-tenant reporting dashboard.** Requirements: list of tenants fetched from API, loading skeleton while fetching, empty state ("no tenants available for this account") if the list is empty, error state if the fetch fails with a retry action. Accessibility: implement as a proper `<select>` or ARIA-compliant combobox pattern, not a styled `<div>` list, so it's keyboard-navigable and announced correctly by screen readers. RTL: if the app supports Hebrew locale, verify the dropdown's expand direction and text alignment mirror correctly rather than only being tested in LTR English.
