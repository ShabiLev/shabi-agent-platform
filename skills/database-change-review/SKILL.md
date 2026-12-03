# database-change-review

## Purpose

This skill exists to keep schema and data changes from causing silent corruption, downtime, or unrecoverable loss. It focuses on the mechanics of database safety: whether a migration or query is schema-safe, whether a backup/rollback plan exists before anything destructive runs, whether transactions are used correctly, whether indexes and query plans hold up at real data volume, and whether the change respects the expected grain of the data (no accidental duplicate rows, no silent fan-out from a join). It is the technical safety layer underneath the broader `change-management` framing of blast radius and communication, and underneath the query-writing craft covered in `sql-server-reporting`/`mongodb-reporting`.

## When to use

- Reviewing any schema migration: adding/dropping/altering columns, tables, constraints, or indexes.
- Reviewing any destructive or bulk data operation: `DELETE`, `UPDATE`, `TRUNCATE`, bulk imports, or backfills that touch existing rows.
- Reviewing a new or changed query/report for correctness of grain (one row per what?) and for duplicate-key or fan-out risk from joins.
- Reviewing index changes or query patterns that could affect performance at production data volume, not just on a small local/dev dataset.

## When not to use

- Do not use this for the broader "who is affected, how do we communicate, how do we roll out" framing — that's `change-management`; use this skill for the technical DB-safety mechanics specifically.
- Do not use this for writing the actual T-SQL reporting query end-to-end with deep window-function/CTE craft — that's `sql-server-reporting` (this skill reviews safety of a change; that skill builds the report).
- Do not use this for MongoDB aggregation pipeline construction — that's `mongodb-reporting`.
- Do not use this for application-layer security review (authz, input validation) — that's `security-review`, though a SQL-injection-shaped query defect found here should be flagged and cross-referenced there.

## Triggers

Keywords and situations: "migration", "ALTER TABLE", "DROP COLUMN", "schema change", "backfill", "bulk update", "bulk delete", "TRUNCATE", "index change", "is this safe to run", "rollback plan for this migration", "duplicate rows", "grain", "one row per", "join blew up the row count", "transaction", "table variable", "temp table".

## Required context

- The full migration/change script or query, not a fragment — partial review of a destructive operation is how partial disasters happen.
- Whether the target table has a backup/point-in-time-recovery mechanism available, and whether one will be taken immediately before this specific change runs.
- The approximate production row count and cardinality of the tables involved, since correctness and performance both depend on real volume, not dev-sized sample data.
- The expected grain of any query being reviewed (what does one output row represent) stated explicitly before checking whether the query actually produces that grain.

## Procedure

1. **Classify the change's destructiveness.** Is this additive/reversible (new nullable column, new index) or destructive/hard-to-reverse (drop column, drop table, bulk delete, type-narrowing alter)? Destructive changes get the full backup+rollback treatment below; additive changes get a lighter check.
2. **Require a backup/rollback plan before anything destructive runs.** For any `DROP`, `DELETE`, `TRUNCATE`, or data-altering `UPDATE`/`ALTER` on existing data: confirm a backup or export of the affected rows exists or will be taken immediately before execution, and confirm the concrete restore procedure (not just "restore from backup" in the abstract — which backup, how long does restore take, who can trigger it).
3. **Check transaction usage.** Confirm multi-statement changes are wrapped in an explicit transaction where the database supports it, so a mid-script failure doesn't leave data in a half-migrated state. Confirm the transaction scope isn't so wide it holds locks on a hot table for an unacceptable duration — balance atomicity against lock/blocking risk.
4. **Run a dry-run count first for anything destructive.** Before a real `DELETE`/`UPDATE`, run the equivalent `SELECT COUNT(*)` with the same `WHERE` clause and sanity-check the number against expectations — a count that's 100x higher than expected is the cheapest possible catch of a missing or wrong filter, before any data is touched.
5. **Check index and performance implications.** For new queries or added `WHERE`/`JOIN` conditions, confirm relevant columns are indexed, and be aware of execution-plan risk: a missing index on a join/filter column that works fine on a small dev table can cause a full table scan in production. Ask for or reason about the execution plan when volume is non-trivial.
6. **Check expected grain and duplicate-key risk explicitly.** State what one output row is supposed to represent, then verify the query's joins can't fan out that grain (e.g., joining to a one-to-many child table without aggregating first silently multiplies rows). Check for accidental duplicates with a `GROUP BY` + `HAVING COUNT(*) > 1` sanity query on the key that's supposed to be unique.
7. **Check NULL semantics and filter flags carefully.** Confirm filters intended to exclude soft-deleted or inactive rows (e.g., an `IsDeleted`-style flag) are applied consistently across all joined tables, and that `NULL` handling in comparisons/joins behaves as intended (`NULL = NULL` is not true in standard SQL; `IS NULL`/`COALESCE` may be needed).
8. **Check rollback path for the migration itself**, not just the data — is there a corresponding down-migration/rollback script, and has it actually been considered runnable (not just theoretically written)?
9. **Synthesize a go/no-go** with the destructiveness classification, backup status, dry-run result, and any unresolved grain/performance risk stated explicitly.

## Decision rules

- If a change is destructive (drop, truncate, bulk delete/update) and no backup exists or will be taken immediately before execution, then the change is **not safe to run** — this is non-negotiable regardless of how confident anyone is the `WHERE` clause is correct.
- If a dry-run `SELECT COUNT(*)` returns a number that doesn't match the reviewer's/requester's expectation, then stop and investigate before running the destructive version — a surprising count is the single highest-value safety signal available and must never be waved through.
- If a query joins a one-to-many relationship without aggregating the many side first, then treat it as fan-out risk by default and require an explicit duplicate-check query before accepting the result's row count as correct.
- If a soft-delete/active flag exists on any joined table, then the filter must be checked on *every* joined table that has one, not just the primary table — a single missed filter on a joined table silently reintroduces deleted/inactive rows.
- If production row count is meaningfully larger than the dev/test dataset used to validate the change, then performance conclusions from dev alone are not sufficient — flag index/plan risk explicitly rather than assuming dev-speed generalizes.
- If a migration has no down/rollback script and the change is not trivially reversible, then this itself is a blocking finding, even if the forward migration is correct.

## Validation

- Run the dry-run `SELECT COUNT(*)` (or equivalent) with the exact same filter as the destructive statement and compare against the expected/estimated number before executing.
- Run a duplicate-key check (`GROUP BY <expected unique key> HAVING COUNT(*) > 1`) against the query's actual output to confirm the stated grain holds, rather than assuming the join logic is correct because it "looks right."
- For performance-sensitive changes, obtain or reason through the actual execution plan (not just "it has an index in theory") to confirm the optimizer is expected to use it.
- Confirm the backup/restore mechanism by checking it's actually configured and reachable for this specific table/database, not assumed present because "we have backups generally."

## Failure modes and recovery

- **Destructive change run without a fresh backup because "we have nightly backups anyway."** Recovery: a nightly backup does not cover changes made since the last backup window; require a backup/export immediately before the change, or explicitly accept the data-loss window as a documented, informed risk.
- **Dry-run count skipped to save time, and the real delete removes far more rows than intended.** Recovery: this is exactly the failure this step exists to prevent — always run the count first; if it wasn't run and the delete already executed, immediately stop further writes and assess restore options before doing anything else.
- **Join fan-out silently inflates report totals** (e.g., a customer joined to multiple orders multiplies revenue). Recovery: check output row count against the expected grain and against an independent total (e.g., `SUM` before and after the join) to catch the discrepancy before the report ships.
- **Soft-delete filter present on the main table but missing on a joined lookup table**, causing deleted lookup rows to leak into results. Recovery: explicitly enumerate every joined table's delete/active flag and confirm each is filtered, rather than assuming the primary table's filter is sufficient.

## Evidence Requirements

Never accept "the migration looks fine" or "should be a quick, safe change" as review output. Required evidence: (1) explicit destructiveness classification (additive vs. destructive) with reasoning, (2) backup/rollback plan specifics (what backup, how restored, how long) for any destructive change, (3) the actual dry-run count result compared against the expected number, (4) a duplicate-key/grain check result for any new or changed join-bearing query, (5) confirmation of soft-delete/active-flag filter presence across every relevant joined table.

## Outputs

- A destructiveness classification and backup/rollback plan for the change.
- Dry-run count and duplicate-key check results, stated as concrete numbers, not "looked fine."
- An index/performance note for any change affecting query plans at production volume.
- A go/no-go recommendation with any unresolved risk (missing backup, unexplained count mismatch, missing down-migration) called out explicitly rather than implied.

## Anti-patterns

- Running a destructive statement directly without first running the equivalent `SELECT COUNT(*)` dry-run.
- Assuming a join is safe because it "looks like" a one-to-one relationship without checking cardinality or adding an explicit duplicate check.
- Treating "we have backups" as satisfying the backup requirement without confirming a backup covering the moment right before this specific change exists or will be taken.
- Applying a soft-delete/active filter to the primary table only, ignoring joined tables that carry the same kind of flag.
- Reviewing only a fragment of a migration script instead of the complete script, missing context (e.g., a later statement that undoes an earlier one, or an unguarded statement after a guarded one).

## Examples

**Example 1 — bulk delete of stale rows.** A request asks to delete session records older than 90 days. Review: classify as destructive; require a backup/export of matching rows first; run `SELECT COUNT(*) FROM Sessions WHERE CreatedDate < DATEADD(day,-90,GETDATE())` as a dry run — result is 40,000 rows, matching expectation for this table's volume. Wrap the actual delete in a transaction with the same filter, verify row count deleted matches the dry-run count, and confirm a rollback path (restore from the pre-change export) is documented before execution.

**Example 2 — new report query with join fan-out.** A report is meant to show one row per customer with their total order value. The query joins `Customers` to `Orders` to `OrderLines` without aggregating first, so a customer with 3 orders of 4 lines each appears as 12 rows with the per-line amount, inflating any naive `SUM` if grouped incorrectly. Review: state expected grain ("one row per customer"), run a duplicate check on `CustomerId`, find duplicates, and require the query to aggregate `OrderLines` to order level and `Orders` to customer level via appropriate `GROUP BY`/subqueries before joining, then re-verify the duplicate check returns zero.
