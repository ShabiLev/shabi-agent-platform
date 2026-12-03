# Forecasting With Explicit Assumptions

## Purpose
Build a forecast whose assumptions, data sources and method are written down, with scenarios and a back-test where history allows. No figure is stated without its source or assumption label.

## When to use
- A projection of revenue, cost, volume or capacity is needed for planning.
- An existing forecast must be audited for hidden assumptions.
- Stakeholders need a base, low and high scenario with the drivers visible.

## When not to use
- Reporting actuals only; use the data-bi skills and reconciliation.
- Making payments, bookings or any financial transaction; this platform never does that.
- Tax, audit or legal conclusions; those need qualified human professionals.

## Procedure
1. Define the question: metric, horizon, granularity, currency and who uses the forecast for what decision.
2. Collect historical data from named sources provided by the user or read-only exports; record extraction date and any gaps. Never fill missing history with invented values; mark the gap.
3. List every assumption (growth rate, seasonality, price, churn, one-off events) with its source or the label ASSUMPTION and the person who owns it.
4. Choose the simplest method that fits (for example trailing average, seasonal naive, driver-based model) and state why; keep the calculation reproducible in a script or sheet formulas.
5. Back-test against the most recent history window when enough data exists and report the error (for example mean absolute percentage error); when not enough data, say so.
6. Produce base, low and high scenarios by changing named assumptions only; show the driver differences.
7. State limits: what the model cannot see (new products, policy changes) and the date after which it should be refreshed.
8. Have a second reviewer recompute one scenario independently.

## Validation
- Every number in the output traces to a data source or an assumption in the assumption table.
- A reviewer reproduced one scenario from the inputs and got the same result.
- The back-test result or the statement that no back-test was possible is included.

## Evidence Requirements
- Assumption table with owners and sources.
- Input data references (file names, query, extraction date).
- Calculation artifact and back-test output or its explicit absence.

## Outputs
- Forecast scenarios.
- Assumption register.
- Method note and refresh date.

## Anti-patterns
- Presenting a single precise number without a range or assumptions.
- Using fabricated or interpolated data without labelling.
- Hiding a changed assumption between scenario versions.
