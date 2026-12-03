# PRD Authoring

## Purpose
Write a Product Requirements Document that states the problem, users, outcomes, scope, requirements and acceptance criteria, with evidence for claims separated from assumptions.

## When to use
- A feature or product change needs a written spec before engineering and QA start.
- Stakeholders disagree on scope and a single reviewed document is needed.
- A PRD exists but lacks acceptance criteria, metrics, or risks.

## When not to use
- The request is a small, clear change that fits a ticket; use requirements-elicitation.
- Visual design details; use usability-review and ui-ux.
- Marketing messaging; use marketing-planning.

## Procedure
1. State the problem and the user in plain language; cite the evidence (user quote, ticket, data source) or label the statement ASSUMPTION.
2. Define the desired outcomes and link each to a metric from kpi-outcome-definition; do not set targets without a stated baseline or label them proposals.
3. List in-scope, out-of-scope and non-goals, and the must, should, could priority of each requirement.
4. Write requirements with IDs and acceptance criteria, including negative and boundary cases, accessibility and Hebrew RTL expectations where relevant.
5. Describe user flows and states (empty, error, loading, permission denied) at the behavior level.
6. List dependencies, risks and open questions with owners and the decision each blocks.
7. Add a rollout and measurement plan: who sees the change first, what is measured, and the stop or rollback condition.
8. Send for review to engineering and QA and record changes requested and resolved.

## Validation
- Each requirement is traceable to an outcome or a stated user need.
- Every metric has a definition, data source and owner, or is listed as an open question.
- A reviewer outside the author confirmed the acceptance criteria are testable.

## Evidence Requirements
- The PRD with problem, outcomes, requirements, acceptance criteria and open questions.
- Evidence references for each factual claim (links, ticket IDs).
- Review record with reviewer identity and resolved comments.

## Outputs
- PRD document.
- Acceptance criteria list.
- Open questions and risk list.

## Anti-patterns
- Inventing market size, conversion or usage numbers to justify the feature.
- Writing a PRD as a solution description without a stated problem.
- Leaving acceptance criteria for QA to invent.
