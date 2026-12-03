# Reply Drafting With Approval

## Purpose
Draft a customer reply from verified facts, in the customer's language and direction, and hold it for explicit human approval. The draft is never sent by this skill.

## When to use
- A triaged issue needs a reply draft for a human to review and send.
- A reply must be adapted to Hebrew or English with correct direction.
- A reviewer needs to check a draft for unsupported promises.

## When not to use
- Any step that would transmit the message; sending needs explicit approval by a named human and is performed outside this skill.
- Legal, refund or compensation decisions; draft only the factual text and route the decision to the owner.
- Issue classification; use issue-triage-escalation first.

## Procedure
1. Collect verified facts: what the customer asked, what is confirmed true, the source of each fact, and what is unknown.
2. Draft the reply: acknowledge the issue, state only confirmed facts, give next steps with owners, and state unknowns honestly instead of promising outcomes or dates.
3. Use the customer's language; keep Hebrew right to left, keep numbers, identifiers, order numbers and links exactly as in the source.
4. Do not include personal data beyond what the customer already provided in the thread, and never include internal notes, secrets or other customers' data.
5. Mark the draft status DRAFT - NOT SENT and list the facts the approver must verify before sending.
6. Present the draft to the approver and record the decision: approved, changes requested or rejected, with the approver identity.
7. Stop: only after an explicit recorded approval may a human send it through their own channel.

## Validation
- Each factual statement in the draft maps to a verified fact in the fact list.
- No promise, refund, date or compensation appears unless the approver supplied it.
- The draft is labelled NOT SENT and an approval record exists before any human sends it.

## Evidence Requirements
- Fact list with sources.
- The draft and its status label.
- Approval record (approver, decision, time reference).

## Outputs
- Reply draft in the customer's language.
- Fact-check list.
- Approval record.

## Anti-patterns
- Sending or scheduling the message automatically.
- Inventing a resolution time or policy.
- Pasting internal diagnostics or other customers' details into the reply.
