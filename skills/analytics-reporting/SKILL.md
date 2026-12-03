# Analytics Reporting

## Purpose
Define tracking and produce marketing and product analytics reports that are reproducible: named events, consistent attribution parameters, explicit metric definitions and honest handling of missing or sampled data. It never reports a number that was not computed from data the user supplied.

## When to use
- A tracking plan, UTM convention or event schema must be specified or audited.
- A campaign, funnel or channel report is needed from exported data.
- Metric definitions disagree between tools or teams and must be reconciled.

## When not to use
- Querying live analytics platforms without authorisation or a connected tool; then request an export.
- Revenue or financial reporting for accounting purposes; use the finance skills.
- Predicting results; reports describe observed data and label projections as PROPOSAL.

## Procedure
1. Collect the questions the report must answer, the audience, the period, and the data sources with owner and export date.
2. Write metric definitions: name, formula, numerator and denominator, unit, source, filters, deduplication rule and time window; ratios list their denominators explicitly.
3. Specify the tracking plan: event names in one naming convention, required parameters, trigger, owner, and consent handling; marketing links follow one lowercase UTM convention for source, medium and campaign.
4. Validate the data before analysis: schema and types, duplicates, missing days or channels, bots or internal traffic, timezone, and consent-related loss; record exclusions and counts.
5. Compute the metrics with a documented, repeatable method; recompute at least one headline number independently from the raw rows and reconcile any difference.
6. Segment and compare only with enough volume; state sample sizes, avoid reading noise as trend, and mark small samples as inconclusive.
7. Report findings with the definitions beside the numbers, list data gaps and sampling or attribution limits, and separate observation from recommendation.
8. Label unverifiable inputs NOT VERIFIED and propose the next measurement rather than guessing.

## Validation
- The headline figures reproduce from the raw export with the stated formula.
- Every event and UTM value in the sample matches the naming convention; violations are listed.
- Gaps and exclusions are counted, not hidden.

## Evidence Requirements
- Source export descriptions (owner, date, row counts) and the metric definition table.
- The independent recomputation result and the data quality findings.
- The list of limitations: attribution model, sampling, consent loss.

## Outputs
- Tracking plan and UTM convention.
- Analytics report with definitions and limitations.
- Data quality findings and next measurements.

## Anti-patterns
- Reporting ratios without stating the denominator.
- Filling missing periods with estimates presented as actuals.
- Mixing attribution windows or time zones between charts.
- Declaring a channel a winner from a handful of conversions.
