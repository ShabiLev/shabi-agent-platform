<!-- Provenance: ported from PR #3 commit 5178351 (docs/MODEL_GATEWAY.md); enforcement lives in
     src/shabi_platform/context_policy.py::model_policy_decision and policies/model-routing.md. -->
# Provider-Neutral Model Gateway

The Shabi layer owns task/risk/data classification, provider allowlists, model tiers, audit and fallback policy. Adapters such as LiteLLM or OmniRoute do not own policy. Tiers are economy, standard, high-reasoning and specialist; no commercial model is permanently assigned to a tier.

Financial SQL, production migration, security review, architecture/release gates and destructive operations require approved high-capability routing. Unknown providers and silent weaker/cross-provider fallbacks are denied. Actual provider/model evidence is mandatory; otherwise status is NOT_VERIFIED.

## MCP intake examination checklist (from PR #3 docs/TOOL_GOVERNANCE.md)

Provenance, exact version, transport, advertised schemas/names, name collisions/shadowing, filesystem/network/OAuth scopes, writes/destructive operations, prompt injection, drift, persistence, telemetry, subprocesses, sensitive values, timeout and cleanup. The Inspector stays disabled until an exact pinned version and live conformance evidence exist.

## Compression/memory prohibition (from PR #3 policies/context-authority.md)

Compression and external-memory tools must never write to steering files (AGENTS.md/CLAUDE.md) or enable tool-side learning.

## Status in this repository (W4b): gateway NOT_CONNECTED

No model gateway exists here and nothing contacts a provider. What exists is the policy layer only: `shabi route-check --provider P --kind K --tier T [--data-classification C] [--risk R]` runs `context_policy.model_policy_decision` against the project manifest and prints the decision and reasons. Every result carries `gateway: NOT_CONNECTED` and `actual_model_verified: false`: the model that would really serve a request, any fallback, and any provider switch are not observed or verified. LiteLLM/OmniRoute remain adapters-to-be (see the backlog); the pilot is BLOCKED_EXTERNAL.

`shabi route-check --json` output always includes `gateway: NOT_CONNECTED`, `actual_model_verified: false` and a `note`; the exit code is 0 only for `ALLOW`. Unknown providers are denied; each failed check is listed in the decision.

## Operational client (round 16): implemented, never run against a real provider

`src/shabi_platform/gateway_client.py` implements the `GatewayAdapter` contract over one wire protocol (`openai-chat`: `POST <base>/v1/chat/completions`, `GET <base>/v1/models`), standard library only. `config/model-gateway.yaml` ships fully disabled; nothing is contacted until the operator enables a provider **and** exports its credential in the environment variable named by `credential_env` (only the variable NAME is stored).

What it enforces: https only (plain http solely for an explicitly allowed loopback host); the endpoint host must be in `allowed_hosts`; no userinfo, query or fragment; no redirects; the resolved address must be globally routable (private, link-local, CGNAT, mapped and NAT64 ranges are refused, and the address that was checked is the address connected to); a model allowlist; request and response validation and size limits; the model text is redacted; a data-classification allowlist per provider (default PUBLIC and INTERNAL; an unstated classification is treated as CONFIDENTIAL); secret-shaped request content is blocked (or redacted if configured); an ALLOW policy decision must cover the provider, model and classification of the request; per-attempt timeout, total deadline and cooperative cancellation; bounded retry with capped back-off; fallback only when the caller's policy callback ALLOWs the fallback provider; token and cost observability (sizes and hashes, never content).

Local budget (`budget:` in the config): request, token and cost limits with a worst-case reservation before every call (input bytes bound input tokens), fail-closed when a cost limit has no configured price, when the persisted ledger is unreadable, negative or unwritable, and 5xx/timeouts are booked at worst case. **This is a client-side guard in one process.** Another process, another tool, or the same API key used elsewhere bypasses it, and a provider console budget is a separate control that is NOT shown here to be a hard enforcement boundary.

Honest states: `status()` is CONNECTED only after a successful `probe()` (never assumed); a served result reports `actual_model` as `provider_self_reported_in_response` and `actual_model_verified` only on an exact match; cost is computed from operator-supplied prices and is `NOT_VERIFIED` against any invoice. It has only ever run against a fake loopback HTTP server in tests. The B3 pilot still needs the owner's provider choice, credential and spend ceiling; LiteLLM/OmniRoute remain optional adapters behind the same contract.
