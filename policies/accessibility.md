# Accessibility Standard Policy

## Rules
- Functional UI changes must consider keyboard operability, screen-reader compatibility, and color contrast -- not just visual/mouse interaction.
- Both RTL (Hebrew) and LTR (English) layouts must render correctly, including drawer/menu side, icon mirroring, and mixed-language text ordering.
- Interactive elements must be reachable and operable via keyboard alone (tab order, focus states, no keyboard traps).

## Rationale
Accessibility and RTL correctness are easy to break silently -- a change that looks fine in one language or input mode can be unusable in another. Explicit checks catch what casual visual review misses.

## Exceptions
- Non-interactive, purely internal/debug UI may relax screen-reader/keyboard requirements, but user-facing surfaces do not get this exception.
- If RTL rendering cannot be verified directly (no Hebrew-locale test environment), flag it as an open risk rather than assuming correctness from the LTR result.
