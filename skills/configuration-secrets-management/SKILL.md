# configuration-secrets-management

## Purpose
Govern how configuration values and secrets flow through the platform so that behavior is predictable across environments and no credential, token, connection string, or private business data ever lands in git history, logs, example files, or chat output. This skill defines the layered precedence model configuration must follow, the conventions for documenting required configuration without exposing real values, and the discipline of treating secret rotation as a planned, recoverable operation rather than an ad hoc one. It exists because config and secrets bugs are rarely loud — they surface as "works on my machine," a leaked key in a public repo, or a silent fallback to the wrong environment.

## When to use
- Adding, renaming, or removing a configuration key, environment variable, or settings file entry.
- Introducing a new secret (API key, database credential, signing key, OAuth client secret, connection string) anywhere in the system.
- Writing or updating a `.env.example`, sample config, onboarding doc, or deployment manifest that references configuration.
- Reviewing a diff, log statement, or example that might contain a real secret or connection string.
- Planning or executing a secret rotation, or reacting to a suspected/confirmed secret leak.
- Reconciling why an environment (local, staging, prod) is behaving differently than expected due to configuration.

## When not to use
- Pure business-logic changes that read an already-defined config value but don't add, remove, or restructure configuration or secrets.
- Infrastructure provisioning decisions unrelated to how config/secrets are sourced (pair with solution-architecture-design instead).
- General CI/CD pipeline design questions that don't specifically concern secret handling (use ci-cd-pipeline-engineering, and cross-reference this skill only for the secrets-handling portion).

## Triggers
- Prompts containing "secret", "API key", "token", "connection string", "credential", "`.env`", "environment variable", "config precedence", "rotate", "leaked", "committed a secret", or "vault".
- A new integration (payment provider, cloud service, third-party API) that requires its own credentials.
- A `git diff` or PR that touches any file named `.env*`, `secrets.*`, `appsettings*.json`, `config/*.yml`, or similar.
- A question about why a local override isn't taking effect, or why prod picked up a dev value.

## Required context
- The project's actual config precedence chain as implemented (not assumed): platform defaults, then project-level adapter/config, then local developer overrides, then environment variables or a secret manager at deploy time — confirm the real order by reading the loader code, since projects sometimes invert pieces of this.
- Whether a secret manager (e.g., a cloud provider's secret store, vault, CI secret store) is already in use for this project, versus plain environment variables.
- The existing `.env.example` (or equivalent) to understand established naming and documentation conventions before adding to them.
- Whether the value in question is genuinely secret (credential, key, PII) versus ordinary non-sensitive configuration (timeouts, feature flags, URLs) — these are handled differently.
- Any existing `.gitignore` entries covering local env/secret files, and confirmation they're actually effective (not overridden by a force-add elsewhere).

## Procedure
1. Classify the value: is it a secret (must never be committed, must be rotatable, must be redacted from logs) or ordinary configuration (can live in a committed default file)? When in doubt, treat it as a secret.
2. Determine where it belongs in the precedence chain: platform-wide default, project-adapter-specific, developer-local override, or environment/secret-manager-only. Secrets belong only at the environment-variable/secret-manager layer or a local, gitignored override file — never in a committed default.
3. If it's a secret, add a placeholder entry to `.env.example` (or the project's equivalent) using an obviously fake value (e.g., `API_KEY=changeme` or `API_KEY=<set-in-secret-manager>`), never a real or real-looking value.
4. Confirm the actual secret file (`.env`, `local.settings.json`, etc.) is covered by `.gitignore` before any local testing that would populate it with a real value.
5. Wire the code to read the secret through the existing config-loading mechanism, respecting the established precedence order, rather than adding a new bespoke lookup path.
6. Ensure the secret is never interpolated into a log statement, error message, exception trace, or debug print; use redaction/masking helpers if the project has them, or add one if a bare log line would otherwise include it.
7. If this is a rotation: confirm the new secret works in a non-production environment first, deploy it alongside a brief overlap window if the system supports dual-validity, then revoke the old secret and confirm nothing still depends on it.
8. Document what the new configuration key does and which layer it's expected to be set at, in the project's existing config documentation (not by inventing a new document format).

## Decision rules
- If a value grants access to a system, unlocks funds, or identifies a real customer, treat it as a secret by default, even if it "looks like" ordinary config.
- Environment variables and secret managers always win at deploy time; local developer overrides never leak into shared defaults, and platform defaults never silently override an explicit environment-set value.
- A secret discovered already committed to git history is treated as compromised, full stop — rotate it; do not assume that removing it from the latest commit is sufficient, since history retains it.
- Prefer a secret manager over a bare environment variable when the project has one available; use plain env vars only where that's the established project convention.
- Never widen `.gitignore` exceptions or force-add a file that matches a secrets pattern, even temporarily, to "just get this working."

## Validation
- `.env.example` (or equivalent) contains every key the code actually reads, with placeholder values only, and no key that the code reads is undocumented.
- No real secret value appears anywhere in the diff being committed — check example files, test fixtures, seed scripts, and inline comments, not just the primary config file.
- Log output, when exercised locally, does not print the secret's value even when logging level is verbose/debug.
- Local `.env`/secret files are confirmed absent from `git status` and `git diff` staged output.
- If a rotation occurred, the old secret is confirmed revoked/invalid and the new one is confirmed functional in at least one non-production environment.

## Failure modes and recovery
- A secret was committed to git: rotate the secret immediately at the provider/system that issued it (this is non-negotiable even after history is scrubbed), then coordinate with repo owners on history remediation (e.g., BFG/filter-repo) as a separate, deliberate operation — do not attempt destructive history rewrites unilaterally.
- A secret is accidentally logged: rotate it, then add redaction at the logging call site so this cannot recur, and check log aggregation/retention systems for where the leaked value may have already been shipped.
- Config precedence produced an unexpected value (e.g., prod picked up a stale env var): trace the actual load order in code rather than guessing, and confirm the fix against all four layers, not just the one that looked wrong.
- `.env.example` drifted from the real required config (missing or stale keys causing onboarding failures): reconcile it against the code's actual config reads as part of the fix, not just the one key that was reported broken.
- A rotation broke production because the old and new secrets weren't both valid during cutover: roll back to the old secret if still available, otherwise treat as an incident and follow incident-response.

## Evidence Requirements
- The specific config-loading code path read and cited (file/function) to confirm the real precedence order, not an assumption about how it "should" work.
- A diff of `.env.example` (or equivalent) showing the new placeholder entry, with confirmation the value is a placeholder, not real.
- Confirmation (e.g., `git status`, `git check-ignore`) that any local secret file is excluded from version control.
- For rotations: confirmation of validation in a non-production environment before the old secret was revoked, and the timestamp/method of revocation.
- Any log output reviewed to confirm the secret does not appear, quoted with the secret value itself redacted in the evidence too.

## Outputs
- Updated `.env.example`/sample config with clearly fake placeholder values and accurate key coverage.
- Code changes that read secrets exclusively through the established config-loading/precedence mechanism.
- A short written note on where the new config key sits in the precedence chain and who/what is expected to set it at each layer.
- For rotations or leaks: a rotation/incident record noting what was rotated, when, why, and what was validated before and after.

## Anti-patterns
- Committing a real API key "temporarily" with a comment saying to remove it later.
- Putting a secret directly in application code, a Dockerfile `ENV` instruction baked into an image layer, or a CI YAML file in plaintext.
- Logging full request/response payloads that include authorization headers, tokens, or connection strings "for debugging."
- Treating `.gitignore` as sufficient protection without also checking that the file was never previously committed.
- Rotating a secret in production without first confirming the new value works anywhere, risking an outage if it's wrong.

## Examples
- A new payment integration requires a secret API key. It's added to `.env.example` as `PAYMENT_API_KEY=changeme`, read via the existing config loader at the environment-variable layer, never logged, and the real key is stored only in the deploy target's secret manager.
- A developer's local override of `DATABASE_URL` was accidentally committed in a personal `.env` file. The fix rotates the database credential immediately, confirms `.gitignore` covers `.env`, and verifies the file is no longer tracked — history remediation is escalated to the repo owner rather than attempted solo.
- A support engineer asks to log the full inbound webhook payload "to debug an issue," and the payload includes a signing secret in its headers; the request is fulfilled by logging the payload with the `Authorization`/signature header explicitly redacted instead of logged verbatim.
