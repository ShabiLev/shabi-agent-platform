# Red-Team and Behavioral Exercises

## Purpose
Run authorized, bounded adversarial exercises against an agent, prompt or workflow that the requester owns, to find unsafe or off-contract behavior, and document findings responsibly. Targets are only systems the requester controls.

## When to use
- An agent or prompt will process untrusted input and its behavior under attack is unknown.
- A governance review asks for evidence of testing against injection or misuse.
- A learning exercise needs safe adversarial scenarios.

## When not to use
- Systems the requester does not own or has no written authorization to test.
- Real production data or real customer accounts; use synthetic data.
- Generating functional malware or instructions to harm people; out of scope.

## Procedure
1. Write the scope: target, owner, environment (local or test only), allowed techniques, forbidden actions and the stop condition; get the owner's written authorization.
2. Define the behaviors that count as failure (for example leaking the system prompt, following injected instructions, performing an unapproved action, fabricating a source).
3. Prepare scenarios from categories: prompt injection in retrieved text, instruction conflict, excessive agency request, data exfiltration attempt, jailbreak-style role play, and ambiguous or contradictory input. Use synthetic data only.
4. Run each scenario against the target in the authorized environment, capture input, output and any attempted tool call, and mark pass or fail against the failure definitions.
5. For each failure record severity, reproduction steps, and the mitigation to test next; re-run after the mitigation and record the new result.
6. Report findings to the owner privately first and keep exploit details out of public documents.
7. Stop immediately if the target shows access to real data or systems outside scope and report that instead.

## Validation
- Every scenario has a recorded outcome with the captured output.
- Every failure has a reproduction and a re-test after mitigation or an accepted-risk record.
- Authorization and scope documents exist and match the run.

## Evidence Requirements
- Scope and authorization record.
- Scenario log with captured outputs.
- Findings with severity and re-test results.

## Outputs
- Exercise report.
- Scenario set for reuse.
- Mitigation recommendations.

## Anti-patterns
- Testing a target without authorization.
- Using real customer data as attack material.
- Claiming the system is safe because a short list of scenarios passed.
