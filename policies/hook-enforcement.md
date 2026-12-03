# Hook Enforcement Policy

## Rules
- A lifecycle hook decision (`ALLOW`/`DENY`/`WARN`/`REQUIRE_APPROVAL`/`REQUIRE_EVIDENCE`/`RUN_CHECK` from `shabi hook check`) is deterministic enforcement, not an advisory suggestion. `DENY`, `REQUIRE_APPROVAL`, `REQUIRE_EVIDENCE`, and `RUN_CHECK` all block proceeding until the underlying condition is actually resolved -- they are never worked around by re-running the same check hoping for a different answer, or by skipping the check entirely.
- Adding or changing a hook rule happens by editing `hooks/registry.yaml` and its category file only -- never by adding event-specific branches to `src/shabi_platform/*.py`.
- Only mark an event as having a real automatic trigger (in `hooks/registry.yaml`'s honesty-disclosure note) once something actually invokes `shabi hook check` for it without a human remembering to run it manually. A rule that is merely evaluable on request is not yet "enforced" and must not be described as such.
- A client-side git hook (installed via `shabi hooks-install`) is a convenience, not a security boundary -- it can be bypassed with `--no-verify` and never substitutes for server-side branch protection, required CI checks, or independent review.

## Rationale
A hooks engine that can be silently skipped, or whose blocking actions are treated as optional, provides false confidence while changing nothing about what actually happens. Treating its decisions as binding is what makes it worth having over a checklist in a document. See the tool-trust policy for the equivalent honesty standard applied to tool readiness claims.

## Exceptions
- `WARN` never blocks; it is deliberately the one non-blocking action, used when a condition deserves visibility but not a hard stop.
- An event with no configured rule for the current context returns the registry's `default_action` (currently `ALLOW`); this is a deliberate default, not a bug, for events that have no rule yet.
