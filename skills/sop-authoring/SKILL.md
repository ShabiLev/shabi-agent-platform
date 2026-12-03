# SOP and Checklist Authoring

## Purpose
Write a standard operating procedure and checklist that a new person can follow without asking questions, with owners, preconditions, safe stop points and verification of each step.

## When to use
- A recurring operational task is done differently by different people.
- An incident postmortem produced a procedure that must be written down.
- A handover requires a runnable checklist.

## When not to use
- One-off tasks that will not recur.
- Procedures that execute destructive or production changes automatically; the SOP documents human steps and approvals, it does not run them.
- Policy or legal text.

## Procedure
1. Define purpose, scope, owner, audience and the trigger that starts the procedure.
2. List preconditions: access needed, environments, tools, approvals and what must be backed up first.
3. Write numbered steps, each with one action, the expected result and how to check it, using exact command or screen names only when verified on the current system.
4. Mark risky steps with a warning, the rollback action and a STOP point where a human must confirm before continuing.
5. Add a verification section with explicit pass and fail criteria and the escalation path when a check fails.
6. Run the procedure once as a dry walkthrough with someone who did not write it and record every question they asked; fix the SOP until no question remains.
7. Record version, date, owner and review cadence.

## Validation
- A person unfamiliar with the task completed the walkthrough using only the document.
- Each step has an expected result and a check.
- Every destructive step has a stop point and a rollback.

## Evidence Requirements
- The SOP and checklist with version and owner.
- Walkthrough notes listing questions raised and fixes.
- List of commands verified on the current system, with dates.

## Outputs
- SOP document.
- Printable checklist.
- Walkthrough record.

## Anti-patterns
- Documenting commands from memory without verification.
- Steps that combine several actions so failures cannot be located.
- Omitting rollback for risky steps.
