# metabase-reporting

## Purpose

Author and maintain Metabase "native SQL" questions that run on top of SQL Server, so that dashboards stay
correct, safe to re-run, and understandable to non-technical viewers. This skill exists because Metabase
questions are shared, scheduled, and often edited later by someone other than the original author -- so the
SQL must be self-contained, parameterized correctly with Metabase's variable syntax, and defensive about
optional filters so a blank filter never silently means "return nothing" or "return the wrong thing." It
covers the full loop: writing the query, wiring Metabase variables/Field Filters, validating the optional-filter
behavior, and documenting assumptions so the next person (or the next Shabi session) can trust the number.

## When to use

- Building a new Metabase question/card backed by a SQL Server database (KPI tiles, tables, trend charts).
- Adding or changing a filter widget (Text, Number, Date, Date range, Field Filter) on an existing question.
- A dashboard filter is not behaving as expected (e.g. "All" doesn't return all rows, or a Field Filter throws
  a type-mismatch error).
- Converting an ad-hoc SQL Server report/stored-procedure result into a reusable, parameterized Metabase card.
- Reviewing someone else's Metabase SQL before it goes into a shared dashboard.

## When not to use

- The report only needs to run once, ad-hoc, directly against SQL Server with no reuse or filters -- use
  `sql-server-reporting` instead and skip the Metabase variable ceremony entirely.
- The underlying data source is MongoDB, not SQL Server -- use `mongodb-reporting` or `mongo-data-pipeline`.
- You are building a stored procedure or making a schema change -- that belongs to `database-change-review`,
  not to a Metabase question (Metabase questions should not contain DDL or multi-statement batches).
- The task is about Metabase application administration (permissions, collections, embedding, user
  management) rather than writing/fixing a SQL question -- that is outside this skill's scope.

## Triggers

- User mentions "Metabase", "Metabase question", "Metabase card", "Metabase variable", "Field Filter",
  "dashboard filter", or pastes Metabase's `{{variable}}` mustache syntax.
- A request to make a filter "optional" or to make "All" / a cleared filter mean "no restriction."
- A bug report like "when I leave AccountID blank the dashboard shows nothing" or "the date range filter
  isn't filtering."
- A request to parameterize an existing static SQL Server query for use in a dashboard.

## Required context

- The target SQL Server table(s)/view(s) and their real column names and types (especially the columns to be
  filtered: e.g. AccountID, AccountCode, InvoiceDate, IsDeleted/soft-delete flags).
- Which values the business considers identifying a "account"/tenant: numeric AccountID vs. a human-entered
  AccountCode are often different columns -- confirm which one the filter should bind to before writing SQL.
- Whether the question will be embedded on a dashboard with dashboard-level filters (which requires Field
  Filters and a matching field mapping) versus run standalone with question-level Text/Number/Date variables.
- Any existing collation or Hebrew-text conventions already documented under `sql-server-reporting` that apply
  to this same database, since Metabase inherits the underlying collation behavior verbatim.
- Confirmation of whether the target Metabase environment permits `USE <database>` / `GO` in native queries
  (most hosted/standard Metabase SQL Server drivers execute one batch with no `GO` support at all).

## Procedure

1. Identify the grain of the question (one row per what?) and the base tables/joins needed; write the raw
   SQL Server SELECT first without any Metabase syntax, and confirm it returns correct rows manually.
2. Decide, per candidate filter, whether it should be a Field Filter (bound to a specific column, gets
   Metabase's smart widget: dropdown/search-box, supports "is/is not/contains", and can be dashboard-linked)
   or a plain variable (Text/Number/Date/Date range) used inline in the WHERE clause or elsewhere in the SQL.
3. Write each optional filter using the NULL-default-all pattern so a cleared/optional filter widens rather
   than narrows the result, e.g.:
   `WHERE (:AccountID IS NULL OR a.AccountID = :AccountID)`
   and for Field Filters use Metabase's native optional-clause block:
   `[[WHERE {{AccountID}}]]` or `WHERE 1=1 [[AND {{AccountID}}]] [[AND {{InvoiceDateRange}}]]`.
4. For date-range filters, prefer a single Field Filter of type "Date range" over two separate Text variables,
   and make sure the bound column has an index or is otherwise selective, since Metabase pushes the full
   range predicate down as-is.
5. Set every variable's "Required" flag deliberately: mark it required only when a genuinely empty result set
   is the correct behavior for a blank input; otherwise leave it optional and rely on the NULL-default-all
   WHERE clause so the question still returns the full (unfiltered) dataset by default.
6. Alias every output column with a readable, business-facing name (`AS [Account Name]`, `AS [Invoice Date]`)
   rather than leaving raw column names, since these aliases become the visible chart/table headers.
7. Do NOT prefix the query with `USE <database>` or include `GO` batch separators unless you have explicitly
   confirmed the specific Metabase data source/driver supports them; assume a single-batch execution context
   by default and rely on the data source's configured default database instead.
8. Test the question three ways in Metabase's editor: (a) all optional filters blank -- confirm it returns
   the full unfiltered set, not zero rows; (b) each filter populated individually -- confirm it narrows
   correctly; (c) an intentionally-impossible filter value -- confirm it returns zero rows without erroring.
9. If the question will sit on a dashboard, connect dashboard filters to the underlying Field Filter variables
   and verify the mapping resolves to the correct column type (Date filter maps only to Date/DateTime columns).

## Decision rules

- If the filter should mean "all when empty," it MUST use the NULL-default-all pattern or Metabase's
  `[[ ]]` optional-clause syntax -- never rely on the widget alone to "just work" without a WHERE-clause guard.
- If a column can serve two identities (AccountID numeric key vs. AccountCode business code), ask which one
  the requester means rather than guessing; binding to the wrong one silently returns plausible-looking but
  wrong data.
- If unsure whether the Metabase environment supports `GO`/`USE`, default to NOT using them; a single SELECT
  statement scoped to the data source's configured database is the safe default.
- Prefer a Field Filter over a plain Number/Text variable whenever the value should support "is any of" /
  dashboard-level filter linking; prefer a plain variable when the value feeds a calculation or is used outside
  a simple equality/range comparison (e.g. inside a CASE expression or a LIKE pattern).
- If the query must join more than the minimum tables to satisfy one filter, prefer a WHERE-clause EXISTS
  subquery over adding a join that could fan out row counts, especially for KPI tiles.

## Validation

- Run the question with every optional filter cleared and confirm the row count matches the known "all data"
  baseline (e.g. compare to a hand-run COUNT(*) query against the same table/date window).
- Run the question with one filter set to a known real value and independently verify the returned rows
  against a manual query using the same predicate.
- Run the question with a filter set to a value with zero matches and confirm it returns an empty result set
  gracefully (no SQL error, no accidental full-table return).
- For Date range filters, test an inclusive boundary case (start date == end date, and a value exactly on the
  boundary) to confirm no off-by-one exclusion.
- Confirm column aliases render as expected in the visualization (chart legend/table header), not raw SQL
  identifiers.

## Failure modes and recovery

- **Blank filter returns zero rows**: the WHERE clause used `column = :Var` directly instead of the
  NULL-default-all form; add the `(:Var IS NULL OR column = :Var)` guard or wrap the clause in `[[ ]]`.
- **Field Filter type-mismatch error**: the variable is bound to a column of an incompatible type (e.g. a Date
  Field Filter mapped to a varchar date-as-string column); rebind the Field Filter to a true date/datetime
  column, or fall back to a plain Date variable compared with `TRY_CONVERT`/`CAST` in the SQL.
- **Query fails only when deployed, not in the editor**: likely a `USE`/`GO` statement or a temp table/variable
  declaration not supported in the target driver's single-batch execution; remove `USE`/`GO` and inline any
  needed logic as CTEs or subqueries instead of session-scoped temp objects.
- **Dashboard filter doesn't affect the card**: the dashboard filter type doesn't match the card's Field
  Filter type, or the card uses a plain variable instead of a Field Filter, so it cannot be linked; convert the
  variable to a Field Filter bound to the same column the dashboard filter targets.
- **Numbers look right until scheduled/subscribed export runs**: check whether the export path re-executes the
  same parameterized SQL or a cached/stale snapshot; confirm the subscription is tied to the live question, not
  a duplicated static copy.

## Evidence Requirements

- The final native SQL query text as it will be saved in Metabase, including the exact variable/Field Filter
  mustache syntax used.
- Row counts (or a screenshot/paste of the results table) for the three required test runs: all-filters-blank,
  one-filter-set, and impossible-filter-value.
- A one-line note per optional filter stating what column it binds to and confirming the NULL-default-all
  behavior was verified, not assumed.
- Explicit confirmation of whether `USE`/`GO` was needed for this specific data source, and why, if included.

## Outputs

- A finished Metabase native-SQL question with correctly typed, correctly optional variables/Field Filters and
  business-readable column aliases.
- A short filter-behavior note (which filters are optional/required, what "blank" means for each) suitable for
  pasting into a dashboard description or handoff note.
- Verification evidence per the Evidence Requirements section above.

## Anti-patterns

- Writing `WHERE AccountID = {{AccountID}}` for a filter meant to be optional, silently producing zero rows
  whenever the widget is left blank.
- Including `USE MyDatabase; GO` at the top of a Metabase native query "just in case," which breaks on drivers
  that only accept a single statement batch.
- Binding a Field Filter to whichever column is convenient rather than confirming AccountID vs. AccountCode
  semantics with the requester.
- Leaving raw SQL column names unaliased so the rendered chart/table shows `col_3` or `InvoiceDateInvoiceDate2`
  instead of a readable label.
- Marking every variable "Required" to avoid thinking through NULL-default-all behavior, which forces every
  viewer to fill in every filter before seeing any data.

## Examples

Optional AccountID + optional InvoiceDate range, defaulting to "all" when blank:

```sql
SELECT
    a.AccountID   AS [Account ID],
    a.AccountName AS [Account Name],
    i.InvoiceDate AS [Invoice Date],
    i.Amount      AS [Invoice Amount]
FROM dbo.Invoices i
JOIN dbo.Accounts a ON a.AccountID = i.AccountID
WHERE (:AccountID IS NULL OR a.AccountID = :AccountID)
  AND (:StartDate IS NULL OR i.InvoiceDate >= :StartDate)
  AND (:EndDate   IS NULL OR i.InvoiceDate <  DATEADD(day, 1, :EndDate))
  AND a.IsDeleted = 0
ORDER BY i.InvoiceDate DESC;
```

Using Metabase's native optional-clause block with a Field Filter instead of raw variables:

```sql
SELECT
    a.AccountCode AS [Account Code],
    a.AccountName AS [Account Name],
    o.OrderDate     AS [Order Date],
    o.Total         AS [Order Total]
FROM dbo.Orders o
JOIN dbo.Accounts a ON a.AccountID = o.AccountID
WHERE 1 = 1
  [[AND {{AccountCode}}]]
  [[AND {{OrderDateRange}}]]
ORDER BY o.OrderDate DESC;
```
