# Experiment Design

## Purpose
Design a measurable experiment with a hypothesis, primary and guardrail metrics, sample and duration reasoning, and a decision rule fixed before data is seen. It designs and interprets; it never fabricates results.

## When to use
- A change in product or marketing should be tested before wide rollout.
- A team wants to claim an effect and needs to know whether the evidence supports it.
- An existing experiment lacks a decision rule.

## When not to use
- Changes that cannot be randomized or measured; use a qualitative review instead.
- Dashboard building; use the data-bi skills.
- Safety-critical changes that should not be tested on users without separate approval.

## Procedure
1. Write the hypothesis as: changing X for group Y will change metric M because of reason R.
2. Define the primary metric through kpi-outcome-definition and one or two guardrail metrics; name the data source for each.
3. Define units, randomization method, exposure rules and exclusions.
4. Reason about sample size and duration from the baseline and the smallest effect worth acting on; if the baseline is unknown, state that sample size cannot be computed yet and how to obtain the baseline.
5. Write the decision rule before the run: what result ships, what stops, what extends.
6. After the run, report observed numbers exactly from the data export with the query reference, including uncertainty; if the result is inconclusive, say so.
7. Record learnings and whether the decision rule was followed.

## Validation
- The decision rule is dated before the data collection began.
- All reported numbers trace to a data export.
- Inconclusive results are reported as inconclusive.

## Evidence Requirements
- Experiment plan with dated decision rule.
- Data export and query references.
- Result summary with uncertainty.

## Outputs
- Experiment design document.
- Result report.
- Decision record.

## Anti-patterns
- Peeking at results and stopping when they look good.
- Reporting an effect without uncertainty or sample size.
- Inventing baseline numbers to compute sample size.
