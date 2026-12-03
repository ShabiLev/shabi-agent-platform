# Issue Triage and Escalation

## Purpose
Classify an incoming customer issue by category, severity and urgency using the user's own category list, decide whether it must be escalated, and record why. Works on anonymized text and never contacts the customer.

## When to use
- A batch or single customer issue needs a category, severity and next owner.
- A support lead needs consistent escalation criteria and an audit trail of decisions.
- Issue text must be checked for personal data before it is shared with other teams.

## When not to use
- Sending any reply; use reply-drafting-approval, and sending always needs explicit human approval.
- Root-cause investigation of a defect; use root-cause-analysis after triage.
- Security incidents involving active compromise; escalate to the incident workflow immediately.

## Procedure
1. Remove or mask personal data (names, emails, phone numbers, account or card numbers) before analysis; if the input is not anonymized, ask for an anonymized copy.
2. Classify the issue using the categories supplied by the user; when none are supplied, use only the neutral set bug, question, request, billing, access, other and say the set was a default.
3. Rate severity from observable facts only: number of users affected if stated, data loss, security or privacy exposure, availability, workaround exists; record which facts were absent.
4. Apply escalation criteria: any privacy or security exposure, data loss, legal or safety language, repeated contacts, or a named high-value account supplied by the user goes to a human owner immediately.
5. Record the decision (category, severity, escalate yes or no, owner role, reason) in a table row per issue.
6. Mark uncertain classifications NEEDS HUMAN REVIEW instead of guessing.
7. Stop: triage never sends messages and never changes ticket systems.

## Validation
- Every issue has category, severity, escalation decision and reason.
- No personal data appears in the output.
- Escalation criteria hits are all routed to a human owner role.

## Evidence Requirements
- Triage table with reasons.
- Statement that input was anonymized and no message was sent.
- List of NEEDS HUMAN REVIEW items.

## Outputs
- Triage table.
- Escalation list.
- Open questions for the support lead.

## Anti-patterns
- Guessing severity when facts are missing.
- Copying personal data into notes.
- Auto-closing or auto-replying to issues.
