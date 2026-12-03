# Context Intelligence (v0.4.0)

- **Canonical memory** is Shabi (checkpoint/resume/context/learn/promotion). Precedence is in `config/governance.yaml` and `policies/context-precedence.md`; `context_policy.resolve_claims` surfaces conflicts.
- **Codebase intelligence** is a provider-neutral capability (`codebase-intelligence`). Candidate providers are declared in `tools/*.yaml`; none is verified yet, so none is routed. Task tags `codebase-investigation`, `impact-analysis`, `symbol-navigation`, `repository-orientation` and `cross-layer-trace` exist in the taxonomy (justification per tag: [`ADR-codebase-routing.md`](release/v0.4.0/ADR-codebase-routing.md)) and route through the broker, not through vendor code. One provider per capability is selected, so Codebase Memory, Serena and Graft are never loaded together; Graft, LiteLLM and OmniRoute are `BLOCKED` (their intake dispositions are BLOCKED, see `docs/release/v0.4.0/intake/dispositions.yaml`).
- **Deferred loading** (spec section 27): every plan carries `context_loading` (immediate vs deferred skills/tools, why, and chars/4 token estimates for metadata-only versus full-body loading). `shabi context-budget <task>` prints it. Progressive disclosure here means: skill bodies are not loaded until a skill is used; deferred tools expose nothing until discovered. This is a plan-time description. No harness is verified to honour it, and no runtime budget enforcement exists.
- **Compression policy** (`context.compression.mode`, default `off`): exact-evidence classes (stack traces, SQL/Mongo counts, security and release evidence, hashes, secrets, test failures, user instructions, policies) always bypass compression. `exactness_probe` rejects a compression pass that alters an exact value (error code, row count, NULL vs 0, timezone, sign). `shabi compress` implements only lossless-safe transforms with an automatic round trip and probes; lossy modes are NOT_CONNECTED and the Headroom pilot is BLOCKED_EXTERNAL.
- **Model gateway** policy is in `policies/model-routing.md` / `context_policy.model_policy_decision`; `shabi route-check` exposes it. The gateway is NOT_CONNECTED and `actual_model_verified` is always false (see `MODEL_GATEWAY.md`).

## Measured vs estimated vs unavailable

Measured (deterministic, offline): routing regression, round-trip exactness of the lossless transforms, hash-chain integrity of the token ledger. Estimated (chars/4, labelled): context loading cost and the offline baseline in `docs/release/v0.4.0/evidence/benchmark-baseline.json`. Native when supplied by a harness log: token counts (ingest formats are NOT_VERIFIED). UNAVAILABLE: live token use, cost, latency, correctness of any agent run.

Limitations: no external code-intelligence, compression or gateway tool has been installed or live-tested in this release.
- **What a plan carries** (every key is asserted by `tests/test_docs_feature_claims.py`): `context_loading` (loaded-now vs deferred), `context_policy` (embedded `plan_context_policy` output: memory precedence, compression and model-routing decisions), `tools_read_only` and `tool_permissions` (tools the broker allowed read-only, with write powers withheld), `deferred_tools`, `phases` (read-only investigation before edit tasks) and `execution_profile` (the effective profile and its gates). These are plan-time descriptions: the platform does not run a model, so nothing here is observed in a live session.
- **Intake** (`shabi intake <tool>|--all`) answers the 21 questions of spec section 37 per tool from the registry, the recorded intake disposition and registry-computed overlap; anything not recorded is `NOT_VERIFIED`. Rollback/uninstall text is derived from the tool's installer provider and labelled as such.

## Operating notes
Corporate vs personal enablement of context tools follows the trust tiers in [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md#corporate-vs-personal-enablement). Run benchmarks with `shabi benchmark-baseline` and `shabi benchmark-ab` (offline, estimates labelled). Inspect trust with `shabi tools-status`; revoke a context tool with `tool_policy.denied_tools` and recover from a bad integration as described in [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md#recover-from-a-bad-integration).

## Design invariants 4.1-4.7 as they apply to context

The full statement of the seven invariants (with enforcement points and tests) is in [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md#core-design-invariants-spec-41-47).
For context specifically: 4.1 Measure Before Optimize (estimates are labelled and compared BEFORE/AFTER), 4.2 One Canonical Memory (Shabi's store is
the only memory), 4.4 Read-Only by Default (context loading is a plan-time description), 4.5 Source Verification (claims carry provenance) and
4.6 Corporate Data Boundary (classification limits what may reach a model or external tool).
