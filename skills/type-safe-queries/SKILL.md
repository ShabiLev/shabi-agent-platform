# Type-Safe Queries

## Purpose
Write database queries whose types, collations, null handling and parameterization are explicit, so results do not change silently with data or locale. Covers SQL Server and MongoDB at the guidance level and runs read-only.

## When to use
- A query compares or joins columns of different types or collations.
- A MongoDB query filters on fields whose stored type varies.
- User-provided values reach a query and must be parameterized.

## When not to use
- Schema changes or data fixes; use database-change-review.
- Dashboard layout work; use metabase-reporting.
- Performance-only tuning.

## Procedure
1. List the columns or fields used and their actual types, found from the schema or a sampled read-only query; do not assume types from names.
2. Make conversions explicit and safe: use try conversions where bad data is possible, state the date and time zone assumptions, and avoid implicit conversions in join and where predicates.
3. For text comparisons state the collation and resolve conflicts with an explicit collation clause only where needed; check Hebrew and case sensitivity behavior with a sample.
4. Handle null deliberately: define what null means for each filter and aggregate and test with a null row.
5. Parameterize every user-supplied value; never build queries by string concatenation.
6. For MongoDB, check field type distribution with an aggregation, write filters with the correct BSON types (for example date, objectId, number versus string), and project only needed fields.
7. Run the query read-only on a bounded sample first, record row counts, and compare against an independent count.

## Validation
- No implicit type conversion remains in join or filter predicates.
- Parameterized values are passed separately from query text.
- Sample run counts match an independent count.

## Evidence Requirements
- Type inventory with source.
- Final query and sample run counts.
- Collation or type findings.

## Outputs
- Query with type and null handling notes.
- Findings list.
- Sample counts.

## Anti-patterns
- Concatenating user input into query text.
- Casting to varchar to silence a type error without checking truncation.
- Assuming all documents in a collection store a field with one type.
