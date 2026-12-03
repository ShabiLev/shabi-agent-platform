# Cardinality Analysis

## Purpose
Check the row-count behavior of joins and aggregations before trusting a report: key uniqueness, join fan-out, orphan rows and double counting. Uses read-only queries and records counts at each step.

## When to use
- A report total changes after adding a join.
- A new join or group by is introduced between tables with unknown key uniqueness.
- A reconciliation shows duplicates or missing rows.

## When not to use
- Writing or running data modifications; this skill is read-only.
- Query performance tuning; use the database review skills.
- Schema or migration design; use database-change-review.

## Procedure
1. Confirm read-only access and the environment; stop if only a writable production connection exists without an approved read-only path.
2. For each table in the query, state the expected grain (one row per what) and verify it with a count of rows against a count of distinct key values.
3. For each join, measure fan-out: rows before the join, rows after, and the count of keys with more than one match on each side; compare with the expected relationship (one to one, one to many).
4. Find orphans: keys present on one side only, counted in both directions.
5. Check aggregation grain: compare the aggregate to a direct count on the base table with the same filters.
6. Check filters on outer joins (a filter in the where clause can turn a left join into an inner join) and soft-delete or tenant filters.
7. Record every count with the query text and run time and state the conclusion per join: safe, fans out (needs dedup), or loses rows.

## Validation
- Row counts before and after each join are recorded and explained.
- Totals recomputed at the base-table grain agree with the report, or the difference is explained.
- All queries are read-only select statements.

## Evidence Requirements
- Query text and results for each count.
- Join-by-join conclusion table.
- Statement of read-only access.

## Outputs
- Cardinality report.
- Recommended query fixes as text.
- Open questions about key semantics.

## Anti-patterns
- Assuming a key is unique because its name ends in id.
- Fixing a duplicate total with distinct without understanding why rows repeat.
- Running exploratory queries with write permissions.
