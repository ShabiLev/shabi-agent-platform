# incident-response

## Purpose
Handle a live production incident in the correct order: stabilize the system first, then collect evidence, scope the blast radius, find the root cause, verify the fix actually resolved the problem, and close with a postmortem that has concrete, assigned follow-up actions — including new tests or monitors so the same failure cannot silently recur.

## When to use
- Production is down or degraded and users/tenants are actively affected right now.
- A monitor/alert is firing indicating a real, current failure.
- A customer-impacting bug is live in production, not merely discovered in code review.

## When not to use
- Not for pre-emptive design review before anything is built — that is solution-architecture-design's job.
- Not for routine bug triage with no active user impact — use normal root-cause-analysis or task-decomposition instead; this skill's urgency-first ordering is specifically for live incidents.
- Postmortems written with no real incident behind them are not this skill's use case, though writing the postmortem is the correct final step whenever this skill was actually invoked for a real incident.

## Triggers
"prod is down", "customers are affected right now", "P1/P2 incident", "service is failing in production", "urgent — something is broken live", "the alert just fired and users are impacted".

## Required context
- Current alert/monitor state and recent metric history.
- Recent deploys or configuration changes (git log, deployment/release history) around the time the incident started.
- The affected scope: which tenants, services, endpoints, or user segments are impacted, and since when.
- Logs and error traces from the affected window.
- Rollback capability: is there a known-good previous version or config that can be restored quickly.

## Procedure
1. **Stabilize first.** Identify the fastest safe mitigation — rollback, feature-flag disable, scale-up, restart — and apply it before spending time on deep root-cause investigation. Do not let curiosity about the cause delay stopping the bleeding.
2. **Collect evidence** immediately alongside or right after stabilizing: exact timestamps, error rates, logs, the specific recent change (commit/deploy) that correlates with onset.
3. **Scope the blast radius**: which users/tenants/systems are affected, since precisely when, and how severely — this determines communication urgency and whether data integrity is at risk.
4. **Find the root cause**, explicitly separating the containment fix (the workaround that stopped the immediate impact) from the permanent fix (the change that actually addresses the underlying defect) — these are not the same thing and both must be tracked.
5. **Verify resolution** using real metrics/logs/tests showing the error condition is actually gone, not just that the dashboard "looks quiet" for a few minutes.
6. **Write the postmortem**: timeline, root cause, impact scope, the containment action taken, the permanent fix (applied or ticketed), and concrete follow-up actions with owners — including specifically what new test or monitor was added so this exact failure mode is caught automatically next time.

## Decision rules
- Under time pressure, prioritize the fastest reversible mitigation over the theoretically "correct" permanent fix; the permanent fix can follow once stable.
- Any irreversible or destructive action (deleting data, force-pushing over history, permanently disabling a safeguard) requires explicit human sign-off per autonomous-execution-governance — never apply this unilaterally even mid-incident.
- Escalate immediately, before continuing standard triage, if the blast radius includes data integrity loss or a security exposure.

## Validation
- Confirm the relevant error rate or health metric has actually returned to baseline after the mitigation, with a timestamped before/after comparison.
- Confirm the mitigation itself did not introduce a new class of error (check logs after applying it, not just before).
- Confirm the postmortem's follow-up items are concrete and assigned (a ticket, a named owner, a due date) — not vague statements like "investigate further."

## Failure modes and recovery
- Chasing root cause before stabilizing: stop, apply the fastest safe mitigation first, then resume investigation.
- Declaring the incident resolved without checking metrics/logs: go back and confirm against real data before closing.
- Postmortem with vague, unassigned action items: rewrite each one as a concrete, owned ticket.
- Closing the incident with no regression-prevention item (no new test or monitor added): the incident is not actually closed — add at least one before considering it done.

## Evidence Requirements
- Timestamps for detection, mitigation applied, and verified resolution.
- Log and metric snapshots from before and after the mitigation.
- The exact commit, deploy, or configuration change identified as the root cause.
- Confirmation that the permanent fix (or its tracking ticket) exists and, if applied, that it was verified.

## Outputs
An incident timeline, the containment action taken, a root-cause statement distinguishing containment from permanent fix, and a postmortem document with a concrete, owned follow-up action list that includes at least one new test or monitor.

## Anti-patterns
- Investigating root cause at length while the system remains down.
- Closing an incident on the basis that "it looks fine now" without metric verification.
- A postmortem that assigns blame to a person rather than examining the system or process gap.
- No regression-prevention action (test/monitor) added, leaving the platform exposed to the identical failure recurring.

## Examples
- Example 1: A deploy at 14:02 correlates with a spike in 500 errors on the checkout endpoint. The fastest mitigation is rolling back to the previous deploy (applied at 14:11); evidence collection shows the new deploy introduced a null-pointer path in a payment validator; the permanent fix (null check plus a new unit test covering that input) is applied and verified by 15:00; the postmortem records the timeline, the containment rollback, the permanent fix, and adds a new monitor on 500-rate for that endpoint.
- Example 2: A tenant reports data appearing for the wrong account. Blast radius scoping shows it is isolated to one tenant's read replica lag, not a systemic data leak. Because this touches data integrity, it is escalated immediately per the decision rules even before root cause is fully known, and any corrective data action is held for explicit sign-off rather than applied unilaterally.
