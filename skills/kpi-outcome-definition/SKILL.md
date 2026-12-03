# KPI and Outcome Definition

## Purpose
Define outcome metrics so they are measurable, attributable and auditable: precise definition, data source, baseline, guardrail metrics and review cadence. It never fabricates baselines or targets.

## When to use
- A PRD, roadmap item or experiment needs success metrics.
- An existing metric is disputed because its definition or source is unclear.
- A dashboard request needs the metric spec before queries are written.

## When not to use
- Building the dashboard or query; use the data-bi skills after the definition exists.
- Choosing among roadmap items; use prioritization-roadmap.
- Experiment design for marketing; use experiment-design.

## Procedure
1. State the outcome the metric should reflect in one sentence and the decision the metric will inform.
2. Write the exact definition: numerator, denominator, time window, filters, inclusion and exclusion rules, deduplication, timezone and currency.
3. Name the data source (table, event, report) and its owner; mark the metric NOT MEASURABLE YET if no source exists.
4. Record the baseline only from real data with the query or report reference and date; otherwise write BASELINE UNKNOWN. Targets are proposals labelled as such, with the reasoning.
5. Add one or two guardrail metrics that would reveal harm (error rate, support contacts, latency, cost).
6. Document known biases and data quality limits (late-arriving data, sampling, bot traffic, tenant differences).
7. Set the review cadence and the owner who decides what happens if the metric moves the wrong way.

## Validation
- A second person can recompute the metric from the definition and get the same number.
- No baseline or target appears without a source reference or a PROPOSAL label.
- Each metric has an owner and a data source.

## Evidence Requirements
- Metric spec table (definition, source, owner, baseline source, guardrails).
- The baseline query or report reference.
- List of metrics marked UNKNOWN or NOT MEASURABLE YET.

## Outputs
- Metric specifications.
- Baseline references or explicit unknowns.
- Guardrail list.

## Anti-patterns
- Vanity metrics with no decision attached.
- Writing a plausible baseline or target number that nobody measured.
- Changing a metric definition mid-quarter without recording the change.
