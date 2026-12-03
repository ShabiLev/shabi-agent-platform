# Eval Authoring

## Purpose
Author evaluation definitions that grade an agent, skill or workflow behavior deterministically, following the platform schema, with cases, graders and baselines that can be reproduced offline.

## When to use
- A capability needs a regression check that can run without a live model.
- A new agent or skill needs a measurable acceptance test.
- A baseline must be established or compared.

## When not to use
- Subjective quality judgments with no gradable expected result.
- Load or performance testing; use performance-smoke.
- Ad hoc manual testing; use exploratory-testing.

## Procedure
1. Pick the target (agent, skill, workflow, command or runtime) and the behavior being protected; write it as one sentence.
2. Choose a runner and grader available in the schema (exact, contains, regex or json_field) and justify that it is deterministic.
3. Write cases with ids, inputs and expected values: typical, boundary and negative; include a Hebrew or other non-English case when relevant.
4. Validate the definition against schemas/eval-definition.schema.json and run the eval; record the result.
5. Make sure the eval fails when the behavior is broken: change the expected value or the target behavior and confirm a failure, then restore it.
6. Record the baseline only from a real run with the run id; never type baseline numbers by hand.
7. Register the definition in the evals registry and run the platform audit.

## Validation
- Schema validation passes and the audit is clean.
- A deliberately broken variant fails the eval.
- Baselines come from recorded runs.

## Evidence Requirements
- Schema validation output.
- Passing run and failing mutation run.
- Run ids for baselines.

## Outputs
- Eval definition.
- Run results.
- Baseline entry.

## Anti-patterns
- Evals that always pass because the grader is too loose.
- Hand-written baselines.
- Cases that depend on a live external service.
