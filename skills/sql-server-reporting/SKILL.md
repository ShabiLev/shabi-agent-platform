# sql-server-reporting

## Purpose

This skill exists to write and validate correct, performant, production-grade T-SQL reports and stored procedures — the kind that survive contact with real data volume, Hebrew text, deleted-row flags, and finance rounding rules, not just a clean demo dataset. It covers CTEs, window functions, join grain, UNION vs. UNION ALL contracts, temp tables vs. table variables, NULL semantics, collation and Hebrew handling, and execution-plan awareness, plus the validation discipline needed to trust a report's numbers before they reach a KPI dashboard or a Hebrew RTL HTML email. **Critical rule, stated explicitly: when modifying a SQL query, always return the complete runnable updated query, never a fragment or diff-only snippet, unless the user explicitly asks for just a fragment.** A partial query is not usable and forces the reader to reconstruct context that should have been provided.

## When to use

- Writing or modifying a stored procedure, report query, or KPI calculation against SQL Server.
- Debugging a report that returns wrong totals, duplicate rows, missing rows, or unexpected NULLs.
- Building or modifying Hebrew RTL HTML email reports where collation, text direction, and numeric formatting all interact.
- Reviewing or extending a query that already uses CTEs, window functions, or temp tables, where grain and join behavior need to be preserved exactly.

## When not to use

- Do not use this for the safety/rollback mechanics of a destructive schema change or bulk operation — that's `database-change-review`, though this skill's query craft feeds into that review.
- Do not use this for MongoDB aggregation pipelines — that's `mongodb-reporting`.
- Do not use this for BI-tool-layer reporting (Metabase question/dashboard construction) — that's `metabase-reporting`; this skill is the underlying T-SQL layer such tools may query.
- Do not use this to judge UI/email visual consistency — that's `ui-consistency`/`visual-quality-review` for the rendered HTML email's appearance; this skill covers the data correctness feeding into it.

## Triggers

Keywords and situations: "stored procedure", "T-SQL", "SQL Server report", "KPI dashboard query", "window function", "CTE", "UNION vs UNION ALL", "temp table", "table variable", "duplicate rows in report", "IsDeleted", "soft delete flag", "collation conflict", "Hebrew text garbled", "join blew up row count", "execution plan", "query is slow", "VAT/amount with vs without VAT", "date range report".

## Required context

- The full current query or stored procedure being modified, not a snippet — modifications must be returned as a complete runnable query, so the starting point must be complete too.
- The expected grain of the report: what does one output row represent (one row per order? per customer per day? per invoice line?) stated explicitly before writing or changing joins.
- Which flags mark rows as deleted/inactive (e.g., an `IsDeleted`-style bit column) and on which tables they exist, since these must be applied consistently across every joined table that has one.
- The collation setting(s) in play if the query joins across databases/linked servers with different collations, since collation conflicts are a common, confusing failure mode with Hebrew text specifically.
- Whether amounts in scope are with-VAT or without-VAT, and which one the requester actually wants, since this is a frequent source of silently-wrong totals in financial reports.

## Procedure

1. **State the expected grain before writing a single join.** "One row per X" must be explicit and agreed, because every subsequent join/aggregation decision depends on it.
2. **Build from the grain outward**: start from the table that defines the grain, then join outward, aggregating any one-to-many relationship *before* joining it back in (subquery or CTE that pre-aggregates), rather than joining raw and hoping a later `GROUP BY` fixes it — that approach silently changes which rows get summed.
3. **Use CTEs to name intermediate steps**, especially for multi-stage reports (raw data → filtered → aggregated → final shape). This makes grain and filter logic auditable step by step rather than buried in one large nested query.
4. **Use window functions (`ROW_NUMBER()`, `RANK()`, `SUM() OVER`, `LAG`/`LEAD`) where they express intent more clearly than self-joins or correlated subqueries** — e.g., "latest record per customer" via `ROW_NUMBER() OVER (PARTITION BY CustomerId ORDER BY CreatedDate DESC) = 1` rather than a correlated max-date subquery, and running totals via `SUM(...) OVER (ORDER BY ...)` rather than a self-join.
5. **Apply deleted/active-row filters on every joined table that has them**, not just the primary table — a common defect is filtering `IsDeleted = 0` on the main table while a joined lookup or child table's soft-deleted rows leak through unfiltered.
6. **Be deliberate about `UNION` vs `UNION ALL`.** `UNION` de-duplicates (and sorts) and is more expensive; use it only when duplicate elimination across the combined sets is actually intended. Default to `UNION ALL` when the sets are already known disjoint or duplicates are acceptable/expected, and state which contract is intended in a comment.
7. **Choose temp tables vs. table variables deliberately**: temp tables (`#temp`) support indexes and statistics and are usually better for larger intermediate sets or when reused across multiple statements; table variables (`@table`) have minimal statistics (SQL Server historically assumes very low row counts) and can produce poor execution plans if used for large intermediate results — don't default to table variables purely out of habit.
8. **Handle NULLs explicitly.** Remember `NULL = NULL` is not `TRUE` in standard comparisons — use `IS NULL`/`IS NOT NULL`, and use `COALESCE`/`ISNULL` deliberately when a default is semantically correct, not just to silence an error.
9. **Handle collation and Hebrew text deliberately.** When joining across databases/linked servers with mismatched collations, expect `Cannot resolve collation conflict` errors and resolve with explicit `COLLATE` clauses on the join predicate — pick the collation that correctly preserves Hebrew text comparison/sort behavior, not just whichever silences the error. Confirm Hebrew text round-trips correctly (not mojibake) through any intermediate CSV/export/email step.
10. **Be explicit about VAT.** State clearly, in both the query (aliased column names like `AmountExVat`/`AmountIncVat`) and in the handoff to the requester, which amount is being reported, and never let a single ambiguous `Amount` column stand in for both.
11. **Consider the execution plan for anything non-trivial.** Check whether filter/join columns are indexed, watch for implicit conversions (e.g., comparing an `NVARCHAR` parameter against a `VARCHAR` column, which can silently disable index usage), and be alert to a scan replacing an expected seek as data volume grows.
12. **Validate before handing off** (see Validation below) — a query that compiles and "runs" is not the same as a query that's correct.
13. **Return the complete, runnable, updated query** — full `CREATE OR ALTER PROCEDURE`/full `SELECT` statement including all CTEs and joins — never a fragment, unless the requester explicitly asked only for a small isolated fragment.

## Decision rules

- If the requester asks to modify an existing query, then the response must include the complete runnable updated query, not just the changed lines — this is a hard rule, not a style preference.
- If a join is one-to-many relative to the stated grain, then aggregate the many side before joining, or explicitly justify why fan-out is intended (e.g., an intentionally per-line report) and name that in the grain statement.
- If a soft-delete/active flag exists on a joined table, then it must be filtered explicitly on that table, regardless of whether the primary table's filter "usually" covers it.
- If the report involves money and the source system distinguishes VAT-inclusive from VAT-exclusive amounts, then both must be named unambiguously in the output, and the requester's intended one confirmed rather than assumed.
- If combining result sets from multiple queries, then default to `UNION ALL` unless de-duplication is specifically required, and state the choice explicitly in a comment so a future reader doesn't "fix" it incorrectly.
- If a temp object holds more than a small, fixed number of rows or is reused across multiple statements, then prefer a temp table over a table variable, since table variables' lack of statistics can silently degrade the plan as row counts grow.
- If Hebrew text is involved across a join with mismatched collations, then resolve with an explicit `COLLATE` clause rather than casting away the conflict blindly, and verify the resulting text still sorts/compares correctly for Hebrew.

## Validation

- **Row count check**: run the new/changed query and compare its row count against an independent expectation (a simpler count query, or the previous version's count if a fix was intended to be count-neutral).
- **Duplicate-key check**: for the stated grain's key column(s), run `GROUP BY <key> HAVING COUNT(*) > 1` against the query's output and confirm zero rows, unless duplicates are intentionally expected.
- **Date boundary check**: confirm date range filters use correct inclusive/exclusive boundaries (e.g., `>= @StartDate AND < DATEADD(day,1,@EndDate)` rather than `<= @EndDate`, which silently drops or double-counts time-of-day-bearing rows at the boundary).
- **Totals/subtotals check**: confirm any subtotal/grand-total in the report actually equals the sum of its constituent detail rows (spot-check with an independent `SUM` query), catching join fan-out or filter mismatches that shift the total without breaking the query.
- **VAT check**: confirm which amount column is being validated against source data — with or without VAT — and check both if the report surfaces both.
- **Join cardinality check**: before trusting a join, run each side's count independently and compare against the joined result's count to catch unexpected fan-out or unexpected row loss (an inner join silently dropping unmatched rows when a left join was intended).

## Failure modes and recovery

- **A fix is delivered as a diff/fragment instead of the full query**, forcing the reader to manually merge it and risking a mistake. Recovery: always regenerate and return the complete runnable statement, per the critical rule above.
- **Table variable used for a large intermediate result, causing a bad execution plan** (SQL Server assumes ~1 row for table variables in older compatibility levels/versions). Recovery: switch to a temp table with appropriate indexing once row counts are non-trivial, and re-check the plan.
- **Collation conflict "fixed" by casting one side to match the other without checking Hebrew sort/comparison correctness.** Recovery: verify Hebrew string comparisons and `ORDER BY` results are still correct after the collate fix, not just that the error disappeared.
- **Date range off-by-one at the boundary silently drops the last day's rows** (using `<= @EndDate` against a `datetime` column with time components). Recovery: switch to a half-open range (`>= start AND < end+1day`) and re-run the date-boundary validation.
- **A left join intended to preserve unmatched rows was written as an inner join, silently dropping rows and shrinking a total.** Recovery: independently count each side and the joined result to catch the discrepancy, then correct the join type.

## Evidence Requirements

Never accept "the query runs without error" as proof of correctness. Required evidence: (1) the stated grain and confirmation the output's key column(s) have zero duplicates, (2) an independent row-count and/or total-sum cross-check, (3) explicit date-boundary reasoning for any date-filtered report, (4) explicit VAT labeling and confirmation of which amount was validated, (5) the complete runnable query text handed back, not a fragment.

## Outputs

- The complete, runnable updated T-SQL query or stored procedure (full `CREATE OR ALTER`/full statement, including all CTEs).
- A short validation summary: grain confirmed, duplicate check result, row-count/total cross-check result, date-boundary handling, and VAT labeling.
- Notes on any collation/Hebrew-specific handling applied, and why.
- Any execution-plan concerns (missing index, implicit conversion, scan-vs-seek risk) flagged separately from the functional result.

## Anti-patterns

- Returning a diff or fragment instead of the complete runnable query when asked to modify one — this violates the skill's core rule and forces the reader to reconstruct context that should have been supplied.
- Joining a one-to-many child table without pre-aggregating, then "fixing" the inflated total with an ad hoc `DISTINCT` instead of correcting the join/aggregation logic — `DISTINCT` can mask fan-out without actually restoring correct grain.
- Defaulting to table variables out of habit for large intermediate result sets, ignoring their lack of cardinality statistics and the resulting risk of a poor execution plan.
- Silencing a collation-conflict error by casting to whichever side compiles first, without checking that Hebrew text still sorts/compares correctly afterward.
- Reporting a single ambiguous `Amount` column without stating whether it is VAT-inclusive or VAT-exclusive, leaving the requester to guess or misuse the figure.

## Examples

**Example 1 — KPI dashboard with duplicate rows.** A daily revenue KPI shows totals roughly double the expected value. Investigation: the query joins `Orders` to `OrderPayments` (one-to-many, since an order can have multiple payment attempts) and sums `Orders.Amount` per joined row instead of per order, so each order's amount is counted once per payment row. Fix: pre-aggregate `OrderPayments` to one row per order (or move the payment-related columns into a separately joined, pre-aggregated CTE) before summing `Orders.Amount`, add a duplicate check on `OrderId`, and return the complete corrected stored procedure with a comment noting the grain fix.

**Example 2 — Hebrew RTL HTML email with garbled text after a cross-database join.** A nightly email report joins a local reporting database (`Hebrew_CI_AS` collation) to a linked server table (`Latin1_General_CI_AS` collation) on a customer name column, and SQL Server throws a collation conflict, which was previously "fixed" by wrapping one side in `COLLATE Latin1_General_CI_AS` — causing Hebrew names to display as mismatched/garbled characters in the emailed report. Fix: apply `COLLATE Hebrew_CI_AS` on the linked-server side of the join predicate instead (matching the collation that correctly represents Hebrew), verify Hebrew names render correctly in a test export, and return the full corrected query along with a note explaining why the collation direction matters here.
