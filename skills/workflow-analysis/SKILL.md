# Workflow Analysis

## Purpose
Map a current operational workflow as it actually runs, find bottlenecks, handoff gaps and rework with evidence, and propose small changes. Observations come from data or interviews, not assumptions.

## When to use
- A process is slow, error-prone or depends on one person.
- Handoffs between teams drop information.
- A change to a process needs a baseline to compare against.

## When not to use
- Automating or executing the process; this skill analyzes only.
- Software architecture design; use solution-architecture-design.
- Incident handling in progress; use the incident workflow.

## Procedure
1. Define the process boundary: start event, end event, owner and the output that matters.
2. Collect evidence for how it runs: ticket timestamps, logs, interviews with the people doing it; label each source and its date.
3. Map the steps as a numbered list with actor, input, output, tools and wait time where measured; mark unmeasured times UNKNOWN.
4. Identify handoffs, approval waits, rework loops and single points of failure with a reference to the evidence for each.
5. Rank problems by measured impact; when impact is not measured, say so and propose how to measure it.
6. Propose small, reversible changes with the expected effect labelled as a hypothesis and the measure that will confirm it.
7. Review the map with the people who run the process and record corrections.

## Validation
- The process owner confirmed the map matches reality.
- Each identified problem links to evidence.
- Proposed improvements include a measure and a rollback.

## Evidence Requirements
- Source list and dates.
- Process map and corrections log.
- Measured numbers with the query or report reference, or UNKNOWN.

## Outputs
- Current-state process map.
- Problem list with evidence.
- Improvement proposals with measures.

## Anti-patterns
- Mapping the documented process instead of the real one.
- Quoting cycle times nobody measured.
- Proposing a large redesign without a baseline.
