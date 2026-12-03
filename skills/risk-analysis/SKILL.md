# risk-analysis

## Purpose
Risk-analysis exists to classify a proposed or in-progress change along the dimensions that determine how carefully it must be handled: blast radius (how much can be affected), reversibility (how easy it is to undo), destructive potential (can data or state be permanently lost), and required gates (which reviews/approvals must happen before or after the change). This is the reusable judgment layer that feeds the platform's automated risk classification (conceptually, the rules encoded in conductor/risk-rules.yaml): it turns a diff or plan into a risk tier and a set of required checks, so that trivial changes move fast and dangerous ones get the scrutiny they need. Without this skill, every change either gets the same (too much or too little) process regardless of actual danger.

## When to use
- Before merging or deploying any change that touches production data, authentication/authorization, payment/billing, permissions, migrations, or irreversible external side effects (emails sent, charges made, files deleted).
- When a task-decomposition plan produces a step whose risk is unclear and needs an explicit tier before proceeding.
- When someone asks "is this safe to ship" / "how risky is this" / "what could go wrong" about a specific diff, deployment, or configuration change.
- Before granting an agent or automation broader autonomy on a task — to decide whether human-in-the-loop approval gates are required.
- When a change looks small in diff size but touches a sensitive area (e.g., a one-line change to a SQL WHERE clause on a billing table).

## When not to use
- Pure root-cause investigation of an existing bug with no proposed change yet — do root-cause-analysis first, then risk-analysis on the fix.
- General security posture review unrelated to a specific change (secrets scanning, dependency CVEs across the whole repo) — that is closer to security-review or configuration-secrets-management.
- Deciding whether a test case is a positive/negative/boundary case — that's test-design's job, not risk-analysis's, even though risk level should influence how much test-design invests.
- Assessing whether current library documentation is accurate — that's current-documentation.

## Triggers
"is this safe", "how risky", "what's the blast radius", "could this break prod", "irreversible", "destructive", "delete", "drop table", "migration", "schema change", "permission change", "auth change", "payment", "billing", "mass update", "bulk delete", "production data", "rollback plan", "approval needed", "gate this", requests to deploy, requests to run scripts against live/prod data.

## Required context
- The actual diff or precise description of the change — risk cannot be assessed from a vague summary; read the real files/queries/config being changed.
- What environment(s) the change targets (local/dev/staging/prod) and whether it's reversible in each (e.g., a dev DB reset is cheap; a prod DB reset is not).
- What data or systems are downstream of the change — who/what consumes this table, API, or config; are there other tenants/customers who would be affected.
- Existing safeguards already in place: backups, feature flags, dry-run modes, transactions, staging environments, monitoring/alerting on the affected path.
- Prior incidents or near-misses in this area, if known, since repeat-risk areas deserve a higher default tier.

## Procedure
1. Identify exactly what changes: files, schemas, configs, permissions, infra. Do not risk-assess a description of the change — read the actual diff/query/script.
2. Classify blast radius: does this affect one user, one tenant, all tenants, or the whole system/infra? Does it affect only a code path or also stored data?
3. Classify reversibility: can the change be undone by a revert/redeploy (low risk), does it require a manual data-fix or backup restore (medium), or is it permanently destructive with no undo path — e.g., dropped column, sent email/SMS, executed payment, deleted file (high)?
4. Classify destructive potential specifically for data: does the change read-only, write additively (safe to leave), update in place (needs a way back), or delete/overwrite (needs a verified backup or dry-run first)?
5. Check for compounding factors that escalate an otherwise-moderate change: no test coverage on the affected path, no staging environment to rehearse in, change runs during business hours / peak traffic, change touches multiple tenants' data simultaneously, change is authored/reviewed by only one person with no second reviewer.
6. Assign a risk tier (e.g., low/medium/high/critical) based on the worst dimension, not the average — a change that is low blast-radius but fully irreversible and destructive (e.g., a single customer's payment record permanently deleted) is still high risk.
7. Determine required gates for the assigned tier: e.g., low — proceed with normal review; medium — require a dry-run/staging pass and a second reviewer; high/critical — require explicit human approval, a rollback plan written before execution, and a backup/snapshot taken immediately before the change.
8. Write the rollback plan concretely: what exact command/action reverts this, and has it been verified to work (not just assumed)?
9. State the risk tier and gates explicitly to whoever will execute or approve the change — do not bury it in prose; lead with it.
10. Re-assess if the change's scope grows during implementation (e.g., "just update this field" becomes "and also backfill 2M rows") — risk tier is not fixed at the start of a task, it must be re-evaluated when scope changes.

## Decision rules
- If the change is destructive AND irreversible AND affects more than one tenant/customer, classify as critical even when the diff itself is tiny.
- If a database migration includes a `DROP COLUMN`, `DROP TABLE`, `TRUNCATE`, or destructive `UPDATE`/`DELETE` without a `WHERE` on a narrow, verified key, treat as high risk minimum and require a pre-change backup/snapshot plus a dry-run count query before executing.
- If the change only affects a feature flag, config default, or code path with a fast, tested revert path, and no data is touched, classify as low risk even if the change "feels" scary due to area (e.g., toggling a flag in the auth module is lower risk than migrating the auth table).
- If there is no rollback plan and the action is not trivially re-runnable, do not proceed — escalate for a rollback plan before execution, regardless of how confident the author is.
- If the same class of change has caused a prior incident in this codebase, default one tier higher than the mechanical classification would suggest, and say so explicitly.
- If uncertain between two tiers, choose the higher one and state the specific uncertainty driving that choice — never round down silently to keep things moving.

## Validation
- The stated blast radius is backed by an actual check (e.g., a `SELECT COUNT(*)` / dry-run showing how many rows/tenants are affected), not a guess.
- The rollback plan has been sanity-checked (e.g., the revert command exists, the backup was actually taken and is restorable) — not just described in the abstract.
- The assigned tier and required gates are stated in a single clear line the executor cannot miss, separate from supporting narrative.
- For high/critical changes, confirm a human approval step actually exists in the process before execution, not just recommended.
- Cross-check that no compounding factor (peak hours, missing tests, single reviewer) was silently dropped from the writeup.

## Failure modes and recovery
- **Assessing the description instead of the diff**: risk looks low because the request sounds routine, but the actual query has no WHERE clause. Recovery: always read the literal change before classifying; retract and re-classify if the real diff differs from the description.
- **Averaging dimensions instead of taking the worst**: a "mostly safe" change with one catastrophic edge case gets under-classified. Recovery: re-apply the "worst dimension wins" rule explicitly.
- **No rollback plan verified in practice**: team assumes "we can just revert" but the revert was never tested and fails under real conditions. Recovery: require a dry-run of the rollback itself for high-tier changes before approving the forward change.
- **Risk tier fixed at task start, not updated as scope grows**: a low-risk task quietly becomes high-risk mid-execution without re-classification. Recovery: treat any material scope change as a trigger to re-run this procedure, not just continue under the original tier.
- **Escalation fatigue** — everything gets marked "critical" to be safe, and stakeholders stop trusting the signal. Recovery: hold the line on the mechanical criteria above; reserve critical for genuinely destructive/irreversible/broad-blast-radius changes.

## Evidence Requirements
- The actual diff, migration script, or config change reviewed (quote the specific destructive statement, if any).
- A concrete blast-radius measurement (row/tenant/user count affected) for any change touching stored data, not an estimate.
- A written, concrete rollback plan for medium+ tier changes, with confirmation of whether it has been tested.
- Explicit statement of the assigned tier and the reasoning tied to the dimensions above — never "this seems fine."
- For critical/high tier, evidence that a human approval gate exists and was exercised (not bypassed).

## Outputs
- A risk tier assignment (e.g., low/medium/high/critical) with the specific dimension(s) that drove it.
- A concrete rollback/recovery plan.
- A list of required gates before/after the change (dry-run, backup, second reviewer, staged rollout, monitoring window).
- Flags for handoff to sibling skills where relevant (database-change-review for schema changes, security-review for auth/secrets, change-management for coordinated multi-system rollout).

## Examples
**Example 1 — SQL Server report change: altering a stored procedure that feeds a KPI dashboard email.** Blast radius: all recipients of the daily KPI email across tenants. Reversibility: code change is revertible via redeploy, but if the procedure already ran and sent a wrong Hebrew RTL HTML email to stakeholders, that email cannot be unsent. Destructive potential: read-only on data, but output-destructive in the sense of irreversible external communication. Compounding factor: no staging environment for the email step. Tier: medium-high — require a dry-run against a non-prod recipient list first, and a rollback plan of reverting the procedure and manually re-sending a correction email if needed.

**Example 2 — MongoDB export script change: adding a bulk "cleanup" step that deletes duplicate customer records before export.** Blast radius: all tenants' customer collections. Reversibility: deletion without a prior export/backup is not reversible. Destructive potential: high — direct data deletion. Decision: this hits the rule "destructive + irreversible + multi-tenant" — classify critical. Required gates: take a full collection backup/export before running, run the dedup logic first in dry-run/report-only mode and manually review the candidate delete list, get explicit human sign-off on the list, then execute with the backup retained until validated. No execution without a verified restore path.

## Anti-patterns
- Classifying risk from the ticket description instead of the actual code/query/migration — descriptions omit the dangerous detail.
- Treating all database changes as automatically "high risk" or all as automatically "low risk" without examining reversibility and blast radius individually — both blanket rules produce bad decisions.
- Approving a change with "we'll figure out rollback if needed" — a rollback plan must exist before execution, not be improvised after failure.
- Letting risk tier stay fixed once assigned even after scope grows mid-task — risk must be re-evaluated whenever the actual change grows beyond what was first assessed.
- Skipping a dry-run/count check for a destructive query because "it's probably fine" — probable is not evidence; run the dry-run.
