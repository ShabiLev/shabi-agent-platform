# Model & Provider Routing Policy

## Rules
- The Shabi layer owns policy, provider allowlist, tier requirement, audit and fallback rules; an external gateway only executes within them (`model_policy_decision`).
- Fail closed: unknown provider, web-cookie provider, unknown tier, or a data classification above the provider ceiling is DENY. Corporate defaults: no external free models, no cookie providers, no cross-provider fallback.
- High-risk tasks require the high-reasoning tier and must never silently fall back to a weaker tier.
- A gateway HTTP 200 is not evidence of which model served the request. Until the gateway reports actual provider/model, `actual_model_verified` stays false (NOT_VERIFIED).
- LiteLLM versions 1.82.7 and 1.82.8 are prohibited; OmniRoute is private/lab only.

## Rationale
Cost-driven routing must not become an invisible bypass of the data boundary.

## Exceptions
Private profiles may opt into broader providers through the project adapter `model_routing` block.
