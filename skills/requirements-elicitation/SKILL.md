# Requirements Elicitation

## Purpose
Turn a vague request into a written, testable requirement set before design or code starts. Separates stated needs from assumptions, makes every requirement verifiable, and records open questions instead of guessing.

## When to use
- A request states a solution ("add a button") without the problem, user, or success condition.
- Work is about to start and acceptance criteria, constraints or non-goals are missing.
- Two stakeholders describe the same feature differently and the difference must be surfaced.

## When not to use
- The requirement is already a reviewed PRD with acceptance criteria; use the existing task-decomposition skill to plan it.
- The need is a customer-facing product document with KPIs; use prd-authoring instead.
- Pure bug reproduction with a known expected behavior; use root-cause-analysis.

## Procedure
1. Restate the request in one sentence as problem, user and desired outcome; mark any part that was inferred rather than stated.
2. List actors, inputs, outputs, data touched, environments and external systems involved; note what is unknown for each.
3. Write each requirement as a single verifiable statement ("The system shall ...") with an ID, a priority (must, should, could) and the source (who said it, or ASSUMPTION).
4. For every requirement write at least one acceptance criterion in given/when/then or measurable-threshold form, including one negative or boundary case.
5. Record non-functional constraints only when stated or measurable (latency, availability, privacy, accessibility, locale and RTL); never invent numeric targets, list them as open questions.
6. List explicit non-goals and out-of-scope items so scope creep is detectable later.
7. Produce an open-questions list with an owner for each question and the decision each question blocks.
8. Get the requester to confirm the requirement set or the open questions before handing off to design or tests.

## Validation
- Every requirement has an ID, priority, source and at least one acceptance criterion.
- No requirement contains an untestable adjective (fast, easy, robust) without a measurable definition or an open question.
- Assumptions are labelled ASSUMPTION and none is silently promoted to a fact.

## Evidence Requirements
- The written requirement list with IDs, sources and acceptance criteria.
- The open-questions list and the confirmation record from the requester (message reference or reviewer name).
- A traceability table mapping requirement IDs to later tests once tests exist.

## Outputs
- Requirement set with traceable IDs.
- Acceptance criteria per requirement.
- Assumptions, non-goals and open questions.

## Anti-patterns
- Writing implementation details as requirements, which locks in a solution before the problem is understood.
- Filling gaps with plausible guesses instead of recording them as questions.
- Accepting adjectives as criteria; they cannot be tested.
