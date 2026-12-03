# Intake report: omniroute

- Name: OmniRoute
- Retrieved: 2026-11-28
- Disposition: **BLOCKED**
- Trust tier / verification_status in tools/omniroute.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/cheaper-inference/OmniRoute
- URL status: RENAMED/TRANSFERRED: spec names diegosouzapw/OmniRoute, which GitHub resolves to cheaper-inference/OmniRoute (npm package `omniroute` points there). The PR3 claim URL KooshaPari/OmniRoute is a FORK of it (created 2026-05-01; its v3.9.0 tag sits on an agent branch) and is NOT the canonical project. Canonical = cheaper-inference/OmniRoute.
- Current stable version: v3.8.54 (npm omniroute 3.8.54; fork KooshaPari has v3.9.0, not upstream)
- Release date: 2026-11-17
- Commit/tag SHA: 1c880c5c95b3f0240d5e4c6c8f0947ec46b5d25e (tag v3.8.54)
- Maintenance: Very active (90k stars; daily pushes) with a very large, fast-moving surface (375 providers).

## License
- SPDX: MIT (registry restriction field: none)
- Notes: MIT (GitHub + npm). Bundles 375 provider integrations whose own terms (free tiers, web-cookie routes) are separate and not covered.

## Integrity (how a pinned install would be verified)
Release assets with sha256 digests (e.g. OmniRoute-3.8.54.AppImage sha256:3ec63b98d6094bbab778b353287bfeec420101044b302fb5d610d93d615e98b9). npm sha512-CwAq+cK1fm2EnWqHCvQObfR+ACAEbEGQvgOGf/Fe0HxWRPvBqLO3+8Kry852g+q65nLBavcUAx/3zgMNkNdhAQ== with signatures + provenance attestation.

## Install, network, telemetry, persistence
- Install: npm / Docker / desktop AppImage-dmg; listens on 20128 (fork README): must bind 127.0.0.1.
- Network: Routes to 375 providers incl. free tiers with unknown data retention; OAuth subscription and web-cookie style providers.
- Telemetry: Fork README says 'no telemetry' (claim; not verified on canonical).
- Persistence: SQLite with encrypted keys (AES-256-GCM claimed).
- MCP transport/auth: MCP (stdio/HTTP/SSE) and A2A server.
- Data egress: By design: prompts to many third-party providers.
- Read/write powers: Holds provider credentials and OAuth tokens; ACP custom-agent feature executes commands.
- Windows: Desktop/npm/Docker claim cross-platform; own test NOT_VERIFIED.

## Security advisories / supply chain
- GHSA-hf57-cqmx-p4gr CRITICAL ACP custom-agent RCE (<3.8.49, fixed 3.8.49), published 2026-09-03

## Disposition
**BLOCKED**

Blockers:
- Policy: deny unknown providers, unknown-retention free providers and cookie routes (spec s18)
- Critical RCE advisory in 2026; ACP custom agents
- Repo identity moved; PR3 URL was a fork
- No isolation runtime

Conditions / notes:
- Unblock only for private lab with provider allowlist, localhost bind, ACP disabled, exact pin >=3.8.54 with digest

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Telemetry on canonical repo
- Windows test
- Whether the ownership move diegosouzapw -> cheaper-inference is authorised (GitHub redirect only)

## Evidence (retrieved 2026-11-28)
- https://github.com/cheaper-inference/OmniRoute
- https://github.com/diegosouzapw/OmniRoute (redirect)
- https://github.com/KooshaPari/OmniRoute (fork)
- https://registry.npmjs.org/omniroute/latest
- https://github.com/cheaper-inference/OmniRoute/security/advisories
