# Environment Management

## Purpose
Define, compare and promote configuration across environments (local, test, staging, production) so that differences are intentional, documented and reproducible, and so that secrets never live in files. It is the configuration-side counterpart of ci-cd-pipeline-engineering and configuration-secrets-management.

## When to use
- A new environment is introduced or an existing one is audited for drift.
- A change must be promoted through environments and the configuration differences must be reviewed.
- An incident or failed deploy may be caused by an environment mismatch (version, flag, variable, resource size).

## When not to use
- Creating or changing cloud resources or secrets in a live account; this skill produces a proposal and a review, a human applies it.
- Choosing or storing secret values; use configuration-secrets-management and keep values in a secret manager.
- Application feature design.

## Procedure
1. Inventory the environments, their purpose, owner, promotion order and who may change each; production changes need a named approver.
2. Build a configuration matrix: every variable, flag and version per environment, with its type (plain, secret reference, per-environment override) and its source (environment variable, secret manager path, config file).
3. Check secrets hygiene: secret values must be references such as an environment variable name or a secret manager path; any literal credential, token or connection string in a file is a blocking finding and is reported without echoing the value.
4. Check parity: every variable required in production exists in all earlier environments; any difference must be on an explicit allowed-difference list with a reason (for example endpoint, scale, log level).
5. Check promotion safety: artifacts are built once and promoted unchanged; the promotion order is respected; production is never configured by hand; a rollback path and previous version are recorded.
6. Detect drift by comparing the declared matrix with the observed state supplied by the owner (read-only exports); list each divergence with its likely cause.
7. Document the change plan with risk, approval, verification steps after the change and rollback; do not execute external-write actions.
8. Record what could not be verified (observed state not provided, access not authorised) as NOT VERIFIED.

## Validation
- A required production variable that is missing in staging is detected and reported.
- A literal secret planted in a fixture file is detected and the finding does not contain the value.
- Every difference in the matrix is either on the allowed list or reported as drift.

## Evidence Requirements
- The configuration matrix with sources and the allowed-difference list.
- The secrets-hygiene result and the parity result, each with counts.
- Approval record for production-affecting changes and the rollback plan.
- NOT VERIFIED list for anything not observed read-only.

## Outputs
- Environment matrix and drift report.
- Proposed change plan with approvals and rollback.
- Findings with severity and owner.

## Anti-patterns
- Copying production data or secrets into lower environments for convenience.
- Rebuilding the artifact per environment so that what was tested is not what ships.
- Hand-editing production configuration without a recorded change.
- Allowing silent differences: any divergence without a reason is drift.
