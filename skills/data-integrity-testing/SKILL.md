# data-integrity-testing

## Purpose
Data-integrity-testing validates that data changes, exports, and reports are structurally and semantically correct after a pipeline, migration, or export runs — grain (one row means what it should), row counts, duplicate keys, NULL semantics, date-boundary handling, and end-to-end reconciliation (e.g., `mongoRead → filtered → eligible → exportedRows` accounting, or SQL join-cardinality and totals/subtotals correctness). The defining discipline of this skill is that "the query returned rows" or "the export ran without error" is never accepted as proof of correctness — every number must be reconciled against an independent count or expectation.

## When to use
- After any data export, migration, ETL/pipeline run, or report-generation change (MongoDB exports, SQL Server reports, CSV/Excel outputs) before the output is trusted or delivered.
- When row counts, totals, or subtotals in a report look plausible but haven't been independently reconciled against source data.
- When a join is added or changed in a SQL report and there's a risk of fan-out (duplicate rows from a one-to-many join inflating counts/sums).
- When investigating a discrepancy between an expected number (e.g., "we should have X orders this month") and what a report/export actually shows.

## When not to use
- For validating an API's response schema/contract — that's contract-testing; this skill is about the correctness of the data values and structure themselves, not the interface shape.
- For general database schema/migration review focused on safety of the change mechanism (locking, rollback) — that's database-change-review; this skill focuses on whether the resulting data is correct, not on how safely the change was deployed.
- For MongoDB/SQL reporting workflow mechanics themselves (connection, tooling, output formatting) — see mongodb-reporting, mongo-data-pipeline, sql-server-reporting for the how; this skill is the correctness discipline applied on top of those workflows.
- For validating that a scheduled pipeline/job actually ran on schedule and produced output at all (freshness/liveness) rather than whether its content is correct — that overlaps more with observability-engineering or golden-data-drift.

## Triggers
"row count looks off", "duplicate rows", "totals don't match", "export validation", "reconciliation", "grain of the table", "NULLs are showing as zero", "date boundary", "join is fanning out", "does mongoRead match exported", "subtotals don't add up to the total".

## Required context
- A clear definition of the expected grain: what does one row in the output represent (one order, one order-line, one customer-per-day)? If this isn't already explicit, it must be established first, since most integrity bugs are actually grain mismatches.
- The source-of-truth count(s) to reconcile against: an independent count from the source system (raw MongoDB collection count, raw SQL table count) taken with the same filters/date range as the output being validated.
- The filter/business logic applied at each stage of the pipeline (read → filter → eligibility → export) so each stage's row count can be checked against the next.
- Knowledge of the join structure for SQL reports (one-to-one vs one-to-many relationships) to anticipate where fan-out could occur.
- The declared date/timezone boundaries in use (inclusive/exclusive range edges, timezone of stored timestamps vs. reporting timezone) since date-boundary bugs are a frequent, specific source of off-by-one-day errors.

## Procedure
1. Establish the expected grain explicitly in words before checking any numbers ("each row = one receipt, one customer should not repeat unless they had multiple receipts in the window") — write this down, it becomes the yardstick for every other check.
2. Reconcile the funnel: get an independent count at each stage — raw source count (e.g., mongoRead count with the same date filter), count after business filters applied, count of eligible records, and final exported row count — and confirm each stage's number is explained by the filter applied at that step (`mongoRead − excluded_by_filter = eligible`, `eligible == exportedRows` unless a documented reason for divergence exists).
3. Check for duplicate keys: group the output by its intended primary/business key and confirm no key appears more times than the defined grain allows; if duplicates exist, identify whether they're genuine (multiple real events) or an artifact of a join fan-out or a re-run/upsert bug.
4. For SQL reports with joins, verify join cardinality directly: check whether any joined table is one-to-many relative to the grain, and if so confirm the query aggregates/deduplicates correctly rather than silently multiplying rows (a classic case: joining orders to order-lines without aggregating inflates the order-level count and sum).
5. Check NULL semantics explicitly: confirm whether NULLs are being silently coerced to 0/empty-string in aggregations (which can understate or overstate totals) and whether the business logic actually intends to treat missing data as zero versus excluding it versus flagging it.
6. Check date-boundary handling: confirm whether range filters are inclusive or exclusive at each end, whether stored timestamps are in UTC vs. local time and whether the reporting boundary accounts for that, and specifically test values right at the boundary (midnight of the first/last day) to catch off-by-one-day errors.
7. Validate totals/subtotals arithmetic: confirm subtotals sum to the reported total, and that the total independently matches a raw aggregate query (e.g., `SUM(amount)` directly on the source table with the same filters) rather than only trusting the report's own internal arithmetic.
8. Only after all of the above reconcile cleanly, accept the output as correct — if any stage's numbers can't be explained, treat it as unresolved, not as an acceptable rounding/timing difference, until it is actually explained.

## Decision rules
- If `mongoRead` count minus records excluded by documented filters does not equal the eligible count, or eligible does not equal exported row count, treat this as a defect until a specific, verifiable reason for the divergence is found (e.g., a specific filter not yet accounted for) — never write off an unexplained gap as "probably fine."
- If a joined query's row count exceeds the expected grain's independent count (e.g., more rows than distinct orders when grain should be one row per order), assume join fan-out until proven otherwise, and check the join's cardinality directly.
- If NULLs are present in a field feeding an aggregation and the business meaning of NULL (unknown vs. zero vs. not-applicable) is not documented, do not assume database default coercion is correct — confirm the intended semantics with the report's business owner or existing spec before accepting the aggregate.
- If a date-range filter is at a day boundary and the underlying timestamps are UTC while the report is meant to reflect a local business day, treat this as a likely off-by-one-day risk requiring an explicit boundary test, not an assumption that a simple `>=` `<` filter is correct.
- If reconciliation can't be completed because a source count can't be independently obtained, report this as a validation gap explicitly rather than accepting the output on the basis of "it looks reasonable."

## Validation
- An independently-run raw count/aggregate query against the source system (same filters, same date range) that matches the pipeline/report's own reported figures at each funnel stage.
- A duplicate-key check (group-by on the business key with a count) showing no unexpected multiplicities, or a documented, verified reason for any that appear.
- A specific boundary test: records with timestamps exactly at the start and end of the filtered range, checked against whether they are included/excluded as intended.
- A join-cardinality check: for any one-to-many join in the report, an independent count of the "one" side compared against the report's row count for that grain, confirming no unintended multiplication.
- Subtotal-to-total arithmetic check performed independently of the report's own internal computation.

## Failure modes and recovery
- An export's row count matches expectations by coincidence, but the underlying grain is wrong (e.g., silently one row per order-line instead of one row per order, with counts still "looking right" for that particular data slice): recovery is to always state and check the intended grain explicitly rather than relying on row-count plausibility alone.
- A one-to-many join inflates sums (e.g., an order joined to multiple line items multiplies the order total by the line count): recovery is to aggregate at the correct grain before joining, or use a pre-aggregated subquery, and re-verify the total against an independent `SUM()` on the base table.
- Timestamps stored in UTC are filtered using a naive local-date range, silently shifting the reporting day boundary and dropping/including records incorrectly: recovery is to make timezone conversion explicit in the filter and specifically test records near midnight in both timezones.
- A NULL value in a numeric field is coerced to 0 in a `SUM()`, silently understating a total for records with genuinely missing (not zero) data: recovery is to check whether the business logic should exclude, flag, or default such records, and make the choice explicit and verified rather than accepting the database's default behavior.
- Reconciliation is treated as done because "the export finished without an error" — a successful run with no error and a materially wrong row count is still a defect: recovery is to always require the funnel-count reconciliation regardless of whether the job exited cleanly.

## Evidence Requirements
Never accept "the query returned rows" or "the export completed successfully" as proof of correctness. Evidence must include: the actual independent count(s) at each funnel stage (source count, filtered count, eligible count, exported count) with the query used to obtain each, a duplicate-key check's actual output (group-by counts), a boundary test's actual result for records at the edge of the date range, and an independently-computed total/subtotal check shown alongside the report's own figures. A statement that "the numbers looked right" without the underlying reconciliation queries and their results attached does not meet this bar.

## Outputs
- A funnel reconciliation table: source count → filtered → eligible → exported, with each transition's expected and actual delta explained.
- Duplicate-key and grain verification results.
- Join-cardinality verification for any one-to-many relationships involved.
- Boundary-condition test results for date/time filters.
- A totals/subtotals cross-check against an independent aggregate query.
- A clear pass/fail statement per check, with any unexplained discrepancy flagged as a defect rather than smoothed over.

## Anti-patterns
- Accepting a report/export as correct because it "ran without error" or "returned a plausible-looking number" without independently reconciling counts.
- Joining a one-to-many relationship without aggregating first and not checking whether row counts or sums were inflated as a result.
- Assuming NULL behaves as zero (or vice versa) in an aggregate without confirming the intended business semantics.
- Using naive date-range filters without accounting for timezone storage vs. reporting timezone, especially near midnight boundaries.
- Declaring "totals match" after only checking the report's own internal subtotal-to-total arithmetic, without cross-checking against an independent raw aggregate on the source data.

## Examples
Example 1: A MongoDB export of "eligible customers for a campaign" is expected to reconcile as `mongoRead(date filter) − excluded(opted-out) − excluded(missing phone) = eligible = exportedRows`. Validation runs each stage as a separate count query: mongoRead returns 15,204; opted-out exclusion removes 1,340; missing-phone exclusion removes 212; eligible = 13,652; the actual export file contains 13,598 rows. The 54-row gap is investigated and traced to a third, undocumented filter (duplicate phone numbers deduped) that wasn't accounted for in the funnel — this is documented as the explanation and the funnel definition is updated so future validations account for it, rather than accepting the unexplained gap.

Example 2: A SQL Server KPI report joins an `Orders` table to an `OrderPayments` table to compute total revenue, but a small number of orders have two payment rows each (partial payments). The report's total is checked against an independent `SELECT SUM(Amount) FROM Orders WHERE ...` (using the orders table's own total field) and found to be roughly 8% higher than expected. Investigating the join shows it multiplies each order by its payment-row count before summing. The fix aggregates payments per order in a subquery before joining, and the corrected total is re-validated against the independent `SUM()` check to confirm the discrepancy is resolved before the report is delivered.
