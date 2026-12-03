# Tutorial Authoring

## Purpose
Write a tutorial that a learner can complete from start to finish, with every command and result verified on a clean setup, clear prerequisites and a check at the end of each section.

## When to use
- A new contributor or user needs a guided path through a task.
- A concept needs a worked example that runs.
- An existing tutorial is reported as broken or outdated.

## When not to use
- Reference documentation, which lists facts rather than a guided path.
- Marketing walkthroughs; use marketing-planning.
- Internal procedures for operators; use sop-authoring.

## Procedure
1. State the learner profile, goal, time estimate and prerequisites including versions.
2. Break the goal into small sections, each ending with a visible result the learner can check.
3. Write each step with the exact command or action and the expected output; run every step yourself on a clean environment and record the real outputs.
4. Explain why each step matters in one or two sentences, and flag common mistakes with the actual error messages observed.
5. Add an exercise or question per section with a worked answer.
6. Have a person who did not write it follow the tutorial and record where they got stuck; fix and repeat.
7. Record the versions and date verified and the owner who keeps it current.

## Validation
- Every command ran successfully on a clean setup with outputs matching the text.
- A fresh reader completed the tutorial unaided or the gaps were recorded and fixed.
- Version and verification date are stated.

## Evidence Requirements
- Run log of the steps with outputs.
- Reader walkthrough notes.
- Versions used.

## Outputs
- Tutorial document.
- Exercises with answers.
- Verification record.

## Anti-patterns
- Showing outputs that were never produced.
- Skipping prerequisites that the author already had installed.
- Leaving errors out so the learner meets them unprepared.
