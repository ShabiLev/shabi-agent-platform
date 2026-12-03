# Database Testing

## Purpose
Test database changes (schema migrations, constraints, stored logic, data loads) against a disposable copy so that integrity, idempotence, rollback and performance regressions are caught before the change touches a shared or production database. Complements data-integrity-testing, which reconciles data after the fact; this skill tests the change itself.

## When to use
- A migration, schema change, index, constraint, trigger, stored procedure or bulk load is proposed.
- A report or API depends on a table whose shape or semantics changes.
- A rollback or restore path must be proven rather than assumed.

## When not to use
- Reconciling report totals against source data; use data-integrity-testing.
- Running anything against a production or shared database; this skill works on a disposable copy or an in-memory fixture only and never needs write access to live data.
- Query tuning on live systems that needs a DBA and real workload data.

## Procedure
1. Identify the database engine and version, the change under test, and a disposable target (container, temp file database or restored copy with synthetic or masked data); record the target and confirm it is not shared.
2. Build the baseline: schema snapshot, row counts per table, and a small seed set that includes edge rows (empty strings, NULLs, boundary lengths, duplicates, orphan candidates, Unicode and Hebrew text).
3. Apply the change forward on the baseline; assert the expected schema diff and nothing else changed.
4. Check integrity after the change: row counts preserved or changed exactly as designed, foreign keys and uniqueness hold (run the engine's own integrity check), no orphans, NOT NULL and CHECK constraints reject bad rows (test with deliberately invalid inserts that must fail).
5. Re-run the change a second time; it must be idempotent or fail cleanly without partial effects.
6. Apply the rollback or down-migration (or restore) and assert the schema and data return to the baseline snapshot; if no rollback exists, record that as a finding.
7. Run the dependent queries or procedures on the new shape and compare results with the baseline; record the query plan or timing only as a relative smoke check on the same fixture.
8. Record the commands, engine version, fixture hash and results; list what could not be tested (concurrency, production-scale volume, real collation) as NOT RUN with the reason.

## Validation
- A deliberately invalid row is rejected by each new constraint, proving the constraint is enforced and not merely declared.
- The forward then backward cycle restores the baseline snapshot exactly in the schema and by count in the data.
- A second forward run leaves the database in the same state as the first.

## Evidence Requirements
- Engine and version, target identification and the statement that it is disposable.
- Schema snapshots before and after, row counts, and the integrity-check output.
- Outcomes of the negative inserts, the idempotence run and the rollback run.
- The NOT RUN list; never claim production-scale or concurrency behaviour from a small fixture.

## Outputs
- Database test report with pass or fail per check.
- Fixture and seed description (synthetic or masked).
- List of untested risks for the DBA or owner.

## Anti-patterns
- Testing a migration only on an empty database, which hides data-dependent failures.
- Running the test against a shared or production database because it is convenient.
- Treating a successful forward migration as proof without a rollback or idempotence run.
- Using real customer data in the fixture instead of synthetic or masked rows.
