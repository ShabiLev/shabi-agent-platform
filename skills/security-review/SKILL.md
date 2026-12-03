# security-review

## Purpose

This skill exists to find real, verifiable security risk in code, configuration, and dependencies before it reaches production — dependency vulnerabilities, leaked secrets, insecure code patterns, weak authentication/authorization, unvalidated input, unnecessary data exposure, risky configuration, and supply-chain risk. It is deliberately scoped to **authorized targets only**: local development environments, staging, and ephemeral test environments the reviewer has explicit permission to test. It never performs aggressive or exploit-style testing (fuzzing live endpoints, credential-stuffing, injection attempts against a running system) against production or any system without explicit, documented authorization — static analysis and read-only inspection of production-bound code/config is fine; active probing of a live production system is not.

## When to use

- Reviewing a PR that touches authentication, authorization, session handling, input parsing, file uploads, external API calls, or dependency versions.
- Before a release, when the project's process requires a security gate (see `release-gating`, which consumes this skill's result as one input).
- Investigating whether a secret (API key, token, credential, connection string) may have been committed to the repo or logged.
- Evaluating a new dependency or a dependency version bump for known CVEs or supply-chain risk (typosquatting, maintainer takeover, suspicious postinstall scripts).
- Reviewing configuration files (env, CI, infra-as-code) for overly permissive access, exposed debug modes, or default credentials.

## When not to use

- Do not use this to perform live penetration testing or exploit attempts against production systems — that requires separate, explicit authorization and is out of scope for this skill entirely.
- Do not use this for reviewing SQL migration safety/rollback mechanics — that's `database-change-review` (though a security-relevant DB finding, like a query vulnerable to injection, is in scope here).
- Do not use this for general code correctness/quality review unrelated to security — that's `code-review`.
- Do not use this for accessibility or usability concerns — see `accessibility-testing` and `usability-review`.

## Triggers

Keywords and situations: "security review", "is this safe to expose", "secret in the repo", "API key committed", "dependency vulnerability", "CVE", "SAST", "CodeQL", "SBOM", "auth bypass", "authorization check", "input validation", "SQL injection", "XSS", "SSRF", "supply chain", "npm audit", "who can access this endpoint", "PII exposure", "data leak".

## Required context

- Explicit confirmation of the target environment (local/dev/staging/ephemeral test) and that testing beyond static/read-only review is authorized there — if the target is production or authorization is unclear, stop and ask before doing anything beyond passive code/config inspection.
- The dependency manifest and lockfile (package.json/lock, requirements.txt, pom.xml, etc.) for dependency-vulnerability scanning.
- Access to the actual code paths handling authentication, authorization, and any user-supplied input relevant to the review scope.
- Any existing SBOM, prior security review findings, or CI security-scan configuration (CodeQL workflow, dependency-audit job) already in place, so the review builds on and doesn't duplicate or contradict existing tooling.

## Procedure

1. **Confirm authorization and target scope first.** State explicitly which environment this review covers and confirm no active testing will touch production or any system without clear authorization. If unclear, stop and ask rather than assuming.
2. **Dependency and supply-chain scan.** Check the lockfile against known-vulnerability data (audit tooling appropriate to the ecosystem, e.g., `npm audit`/`pip-audit`/equivalent) for known CVEs; check for typosquatted or newly-transferred packages, suspicious install scripts, and unpinned/floating versions on security-sensitive dependencies. Generate or reference an SBOM/CycloneDX-style inventory if the project maintains one, since it makes future audits and disclosure response far faster.
3. **Secret scanning.** Search the diff and repo history (not just current files) for committed credentials, API keys, tokens, connection strings, or private keys. Check `.env`-style files are gitignored and that no real secret was ever pushed, even if later removed (git history retains it) — a secret found in history needs to be rotated, not just deleted from the current commit.
4. **Static analysis (SAST/CodeQL or equivalent).** Run or review results from static analysis tooling for injection flaws (SQL/command/template injection), unsafe deserialization, path traversal, SSRF-prone URL handling, and unsafe use of `eval`/dynamic code execution.
5. **Authentication and authorization review.** Confirm every sensitive endpoint/action checks *both* authentication (who is this) and authorization (are they allowed to do this specific thing) — a common defect is checking only that a user is logged in, not that they own/may access the specific resource requested (broken object-level authorization).
6. **Input validation review.** Confirm user-supplied input is validated/sanitized at the trust boundary (not just client-side), parameterized queries are used instead of string-concatenated SQL, and file uploads are restricted by type/size and stored outside directly-executable paths.
7. **Data exposure review.** Check API responses and logs for over-fetching (returning more fields than the client needs, including internal IDs or other users' data), verbose error messages leaking stack traces or internal paths to end users, and PII appearing in logs or third-party analytics unnecessarily.
8. **Configuration risk review.** Check for permissive CORS, debug modes enabled in production configs, default/example credentials left in config templates, and overly broad IAM/role permissions granted "just in case."
9. **Synthesize by severity and exploitability**, not just by category — a theoretical low-likelihood issue and a directly-exploitable auth bypass do not belong in the same bucket, and the report should make that distinction obvious.

## Decision rules

- If a target is production, or authorization for anything beyond static/read-only review is not explicitly confirmed, then do not perform active testing (requests designed to probe/exploit) against it — restrict to code/config/dependency review and say so explicitly in the output.
- If a secret is found anywhere in git history, even if already removed from the current HEAD, then it must be treated as compromised and rotated — deleting it from the current commit does not remove it from history and does not neutralize the exposure.
- If an endpoint checks authentication but not resource-level authorization (e.g., any logged-in user can fetch `/orders/{id}` for any id), then this is a high-severity finding regardless of how unlikely exploitation "feels," since object-level authorization gaps are commonly and cheaply exploitable.
- If a dependency has a known CVE but the vulnerable code path is not reachable in this project's usage, then note the CVE but downgrade severity accordingly, rather than either ignoring it or treating it as automatically critical — reachability matters for prioritization, not for whether it gets reported.
- If a finding requires production access to confirm exploitability and that access isn't authorized, then report it as a *potential* finding with the reasoning, and explicitly state it is unconfirmed rather than asserting it as proven.

## Validation

- Re-run the dependency audit tool and capture its literal output (package, version, CVE id, severity) rather than summarizing from memory of "roughly what it said."
- For secret findings, confirm via git history search (not just current tree) whether the secret was ever committed, and confirm whether it has since been rotated.
- For auth/authz findings, trace the actual code path from request entry to the specific check (or its absence) — do not conclude a check is missing without reading the exact handler/middleware chain.
- For data exposure findings, inspect an actual sample response/log line (in a non-production environment) to confirm the specific fields present, rather than inferring from the schema alone.

## Failure modes and recovery

- **Reviewer performs an exploit attempt against production "just to confirm" a suspected vulnerability.** Recovery: this should not happen — if confirmation requires active testing beyond static review, do it only in an authorized non-production environment, or report the finding as unconfirmed and request explicit authorization before any further testing.
- **Secret rotation is skipped because the file was deleted in a later commit.** Recovery: check whether the secret is reachable via git history/any fork/any CI log, and treat any historical exposure as requiring rotation regardless of current-tree state.
- **Dependency audit run against the wrong lockfile or stale cache.** Recovery: confirm the audit tool actually read the current lockfile version (check the tool's reported package versions against the lockfile directly).
- **Finding reported with inflated severity because "SQL injection" sounds critical everywhere it appears**, without checking whether the query is parameterized elsewhere in the same call chain. Recovery: trace the actual query construction before assigning severity.

## Evidence Requirements

Never accept "looks secure" or "I didn't see anything obvious" as a finding. Required evidence: (1) explicit statement of environment scope and authorization basis for this review, (2) literal tool output for dependency/SAST scans (not paraphrased), (3) for auth/authz findings, the specific file/function/line where the check is missing or insufficient, (4) for secret findings, confirmation of current-tree vs. git-history presence and rotation status, (5) severity rationale tied to exploitability and reachability, not category alone.

## Outputs

- A findings report categorized by area (dependency/secrets/SAST/authn-authz/input-validation/data-exposure/configuration/supply-chain), each with severity, evidence, and a concrete remediation step.
- An explicit statement of what was in scope/authorized and what was intentionally not tested (e.g., "no active testing performed against production; static review only").
- An SBOM/dependency inventory reference if generated or updated as part of the review.
- A prioritized remediation list (fix-now / fix-before-release / track-as-debt) distinct from the raw findings list.

## Anti-patterns

- Running exploit-style or fuzzing traffic against a production system without explicit, documented authorization — never acceptable under this skill.
- Treating a deleted-from-HEAD secret as resolved without checking git history and rotating the credential.
- Reporting every dependency CVE at the same severity regardless of whether the vulnerable code path is actually reachable in this project.
- Confusing "requires login" with "properly authorized" — authentication and object-level authorization are different checks and both must be verified.
- Writing findings without a concrete remediation step, leaving the reader to figure out what to actually do.

## Examples

**Example 1 — dependency bump review.** A PR bumps a logging library to fix a functional bug. Dependency audit shows the *previous* version had a known moderate-severity CVE (unsafe deserialization) that is fixed by this bump — a positive finding worth noting in the release report. The new version also introduces a transitive dependency with a low-severity CVE in an unreachable code path (a CLI feature not used by this project). Report: overall security posture improved by the bump; note the low-severity transitive CVE as tracked debt, not a blocker.

**Example 2 — API endpoint authorization gap.** A new `/api/reports/{id}/export` endpoint checks that the requester is authenticated but the handler fetches the report by `id` directly without checking it belongs to the requester's tenant/account. Static review of the handler code confirms the missing check (traced from route to handler to data-access call). This is reported as a high-severity broken object-level authorization finding, with the exact file/line and a concrete fix (add a tenant/ownership check before the fetch), and is explicitly called out as blocking for release regardless of how the endpoint is currently used in the UI.
