# Prompt Engineering

## Purpose
Design, test and version prompts for a defined task with an explicit contract: inputs, output format, constraints and refusal behavior, checked against a fixed set of cases. Improvement is judged by case results, not by taste.

## When to use
- A prompt or agent instruction must be written or improved for a repeatable task.
- A prompt behaves inconsistently and needs a measurable test set.
- Prompts must be reviewed for injection exposure before use with untrusted input.

## When not to use
- One-off questions where no reuse is needed.
- Compressing long prompts without changing meaning; that is a separate shortening task.
- Model selection or provider routing; see the model routing policy.

## Procedure
1. Write the task contract: goal, input fields, required output format, constraints and what the model must do when information is missing.
2. Build a small case set of at least five cases before editing the prompt: typical, boundary, adversarial or injection attempt, missing information, and a Hebrew or other non-English case when relevant.
3. Write the prompt with the instructions first, untrusted input clearly delimited and labelled as data, and the output format stated exactly.
4. Run every case with the same settings, record outputs, and grade each against the contract with a pass or fail reason; a grader may be a deterministic check or a named human.
5. Change one thing at a time, re-run the full case set, and keep the version history with results; revert when the pass count drops.
6. Review for injection: untrusted text must not be able to change instructions, reveal secrets or trigger tools; test it with the adversarial case.
7. Record known limits, the model and settings used and the date; results are valid only for that configuration.

## Validation
- Each prompt version has recorded results for the full case set.
- The adversarial case does not change behavior.
- No secret, credential or private data appears in the prompt or cases.

## Evidence Requirements
- Prompt versions and the case set.
- Per-case results with model and settings.
- Injection review notes.

## Outputs
- Prompt with version and contract.
- Case set and results table.
- Known limits.

## Anti-patterns
- Judging a prompt by one lucky output.
- Editing several things at once so the cause of a change is unknown.
- Embedding secrets or real customer data in prompts and examples.
