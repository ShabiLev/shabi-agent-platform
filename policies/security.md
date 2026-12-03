# Security Policy

## Rules
- Security testing is performed only against authorized code, systems, and environments -- never against third-party or unauthorized targets.
- Secrets (keys, tokens, passwords, connection strings) must never be committed to code, logs, or configuration.
- Every finding requires evidence and a severity rating; unverified suspicions are not findings.
- Exploit validation must be scoped, minimal, and safe -- proving impact, not causing it.
- Critical confirmed issues block release unless a documented, approved exception exists.
- Strix (or any automated security tool) targets local, staging, or ephemeral environments by default; production is only in scope with explicit authorization.

## Rationale
Security work that touches unauthorized systems, causes real damage while "proving" a vulnerability, or ships with unresolved critical findings creates the exact harm the review was meant to prevent.

## Exceptions
- A documented exception for a critical issue must record who approved it, why, and the remediation timeline -- silence is not an exception.
- Scope expansion beyond local/staging/ephemeral requires explicit, written authorization before any tooling runs.
