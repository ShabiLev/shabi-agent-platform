# Accounting-Aware Review

## Purpose
Review financial data, reports or reconciliations with accounting hygiene in mind: period cut-off, currency, VAT or tax treatment, sign conventions, rounding and tie-out between sources. It flags issues for a qualified human; it does not give accounting or tax conclusions and does not move money.

## When to use
- Two financial extracts (for example invoices vs ledger, or orders vs payments) need to be tied out.
- A finance report must be checked for period, currency and rounding consistency before it is shared.
- A reviewer needs a checklist of common accounting pitfalls for a dataset.

## When not to use
- Posting, approving, paying or reversing any transaction; out of scope and prohibited.
- Statutory filings, tax advice or audit opinions.
- General data-quality checks with no financial semantics; use data-integrity-testing.

## Procedure
1. Record the scope: entity, period boundaries with timezone, currency, and which systems are the sources of truth for each side.
2. Confirm read-only access to the data; if any step would write to a financial system, stop.
3. Check cut-off: transactions near period edges are assigned to the correct period under the stated rule.
4. Check currency and conversion: single currency per total, conversion rate source and date, no mixing of net and gross or VAT-inclusive and exclusive amounts.
5. Check signs and types: credits, refunds, reversals and adjustments carry the expected sign and are not double counted.
6. Tie out totals between sources; list every difference as a row with amount, likely category and an UNEXPLAINED label when the cause is not proven.
7. Check rounding: state where rounding occurs and whether differences are within one smallest currency unit per line.
8. Summarize findings by materiality using a threshold the user provided; do not choose a threshold silently.

## Validation
- Totals reconcile or every residual difference is listed and labelled.
- No financial figure was created, estimated or filled in by this review.
- A human with finance responsibility is named as the reviewer of the findings.

## Evidence Requirements
- Source extract references and extraction dates.
- Tie-out table with differences and categories.
- Statement confirming read-only access and no transactions performed.

## Outputs
- Findings list ordered by materiality.
- Tie-out table.
- Open questions for the finance owner.

## Anti-patterns
- Explaining differences with a guess instead of labelling them UNEXPLAINED.
- Netting differences against each other to make the total match.
- Issuing a tax or accounting opinion.
