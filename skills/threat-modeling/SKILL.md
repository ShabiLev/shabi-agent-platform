# Threat Modeling

## Purpose
Produce a structured threat model for a system or change within an authorized scope: assets, trust boundaries, entry points, threats by category, mitigations and residual risk. It analyzes and documents; it does not attack anything.

## When to use
- A new service, integration, data flow or permission model is being designed or changed.
- Security review needs a documented model before test planning.
- An incident or finding needs the surrounding threats enumerated.

## When not to use
- Active scanning or exploitation of a target; that needs an authorized security-review scope and tool governance.
- Targets the requester does not own or has no written authorization to assess.
- Dependency CVE triage only; use dependency-upgrade.

## Procedure
1. Confirm scope and authorization in writing: system, environments, data classes and what is explicitly out of scope; stop if authorization is unclear.
2. Describe the system as a data-flow diagram in text: actors, processes, data stores, external systems, and trust boundaries.
3. List assets worth protecting (credentials, personal data, financial data, availability) and their data classification.
4. Enumerate threats per element using STRIDE categories (spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege); only list a threat when you can state the path and the asset it affects.
5. For each threat record likelihood and impact on a stated ordinal scale (low, medium, high) with the reasoning; do not invent numeric probabilities.
6. Map each threat to an existing or proposed mitigation (control, detection, or accepted risk) and to a verifying test or review.
7. List residual risks, assumptions and unknowns, and name the owner who accepts each residual risk.
8. Hand verification items to security-review as authorized test targets; do not run them within this skill.

## Validation
- Every trust boundary crossing has at least one threat considered or an explicit not-applicable reason.
- Every high-impact threat has a mitigation or a named risk acceptor.
- Scope and authorization statement exists and is referenced.

## Evidence Requirements
- The threat model document with scope, DFD text, asset list, threat table and residual-risk list.
- The authorization reference (ticket, approval) for the scope.
- A list of verification items with owners; unverified mitigations are labelled UNVERIFIED.

## Outputs
- Threat table with mitigations and verification links.
- Residual-risk register.
- Assumptions and out-of-scope list.

## Anti-patterns
- Listing generic threats unrelated to this system to look thorough.
- Claiming a mitigation works without a test or review reference.
- Probing systems outside the authorized scope while modeling.
