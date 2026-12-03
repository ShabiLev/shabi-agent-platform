# boundary-testing

## Purpose
Boundary testing exists to catch the specific defect class that concentrates at the exact edges of valid ranges: off-by-one errors, wrong comparison operators, and mishandled empty/single/many collection sizes. It tests values that are the *correct type* but sit at the extreme of a valid range — min, max, one past either end, zero, empty, single-element, and date boundaries such as month-end or DST transitions — where implementation bugs disproportionately live.

## When to use
Use this whenever a feature has numeric ranges, date windows, pagination, quantity limits, or string/collection length limits, and whenever reviewing loop or comparison logic (`<` vs `<=`). Use it before release-gating any feature with a documented limit.

## When not to use
Do not use this for wrong-type, malformed, or unauthorized input — that is negative-testing; boundary values are always the correct type, just at an extreme position. Do not use this for full user-journey validation (e2e-testing). Boundary-testing and negative-testing are commonly run back to back on the same feature but answer different questions: "is this valid-but-extreme value handled correctly" versus "is this invalid value rejected correctly."

## Triggers
"off-by-one", "edge case", "min/max", "empty list", "date range boundary", "pagination limit", "what happens at zero", fields with documented min/max/length constraints, comparison operators surfaced in code review, and date-window logic such as start-of-month, end-of-year, or DST transitions.

## Required context
The documented or inferred valid range/constraint for each field, the collection or pagination page size, the exact date-range boundaries relevant to the feature (fiscal year start, midnight, DST changeover), and, if source is available, the exact comparison operators used in the implementation.

## Procedure
1. For every bounded field, enumerate: below-min, exactly-min, min+1, exactly-max, max-1, above-max.
2. For every collection-consuming feature, test zero results, exactly one result, exactly page-size results, page-size+1, and a large result set.
3. For date logic, test the first and last instant of the boundary day, month/year rollover, leap year (Feb 29), DST transition dates, and timezone-shifted boundaries if the system spans timezones.
4. Distinguish null vs. empty string vs. missing field explicitly — test all three where applicable since they are frequently mishandled differently.
5. When code is accessible, inspect the comparison operators directly rather than relying only on black-box probing.
6. Confirm whether the boundary is inclusive or exclusive against the actual specification — never assume.
7. Record the actual output for each boundary case alongside the exact input value used.

## Decision rules
If the spec doesn't explicitly state inclusive/exclusive at a boundary, treat that ambiguity itself as a finding to clarify before declaring a pass/fail verdict. If the "one past" collection case (page-size+1) silently truncates instead of paginating, treat it as a defect even though page-size and page-size-1 both pass — the failure is specific to the transition. If null and empty string produce identical behavior where the domain treats them as semantically different, treat it as a data-integrity defect, not cosmetic. If a date-boundary suite never crossed a DST transition on a timezone-sensitive feature, treat coverage as incomplete regardless of other passing cases.

## Validation
Produce a table of boundary input → actual output for every enumerated case, not just the comfortable middle values. For date boundaries, show actual timestamps or query results proving correct inclusion/exclusion. For collections, show the actual returned count against the expected count at each size tested.

## Failure modes and recovery
Assuming a range is inclusive on both ends without checking the spec, producing a false pass when max was meant to be exclusive — recover by locating the authoritative spec (ticket, current-documentation, or a source constant) before finalizing the verdict. Testing only exactly-min and exactly-max while skipping min-1/max+1, missing an operator bug that only manifests one step past the boundary — recover by always including the "just outside" values alongside the boundary itself.

## Evidence Requirements
Never accept "the boundary value didn't crash" as sufficient — the returned value or record count must match the exact expected result for that boundary. Never accept "looks correct" for date-boundary tests — show the actual query result or timestamp comparison. A passing test at the middle of a range is never evidence for the boundary itself.

## Outputs
A boundary test matrix (field/collection/date × edge value × expected vs. actual), flagged off-by-one defects with the exact triggering input, and a note on any ambiguous inclusive/exclusive spec that required clarification.

## Anti-patterns
Testing only comfortable mid-range values and calling boundaries "implicitly covered." Testing exactly-min/exactly-max but skipping the one-before/one-after values where off-by-one bugs actually live. Assuming inclusive/exclusive behavior instead of confirming it against spec or code. Treating null and empty string as interchangeable without checking whether the domain distinguishes them. Ignoring DST/leap-year/month-length edge cases because "the normal dates work."

## Examples
A discount code is valid for order quantities 1 through 10 inclusive. Boundary testing confirms 0 is rejected, 1 and 10 are accepted, and 11 is rejected — but also finds that quantity 10.0 sent as a float is silently truncated and lands on 11 due to a rounding bug in the comparison, a defect the exactly-min/max tests alone would have missed. In a second case, a monthly KPI report stored procedure uses `WHERE OrderDate >= @start AND OrderDate <= @end`; boundary testing an order placed at 23:59:59.997 on the last day of the month reveals it is excluded because `@end` is computed as midnight with no time component — an off-by-one-day exclusion bug caught only by testing the literal last instant of the month, not by testing "an order sometime in the last week."
