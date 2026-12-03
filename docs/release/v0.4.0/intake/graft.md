# Intake report: graft

- Name: Graft -> renamed Trail-Code (trailhq/Trail-Code, 'previously graft')
- Retrieved: 2026-11-28
- Disposition: **BLOCKED**
- Trust tier / verification_status in tools/graft.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/trailhq/Trail-Code
- URL status: RENAMED: github.com/trailhq/Graft redirects to trailhq/Trail-Code; README says 'Trail-code (previously graft), by Trail'. NOT silently adopted: owner must confirm this is the intended 'Graft'. Other unrelated 'graft' repos exist (e.g. AEndrix03/Graft Apache-2.0 local memory; amaar-mc/graft MIT) and were NOT assumed to be the intended project.
- Current stable version: Repo tag v0.21.1 (no GitHub Releases); npm @trailhq/trail-code latest 0.30.5. Repo tag and npm version DISAGREE (unexplained).
- Release date: repo created 2026-07-03; tag date NOT_VERIFIED
- Commit/tag SHA: 375a37e0b6a21d28f12fce2d220d692726bb0730 (tag v0.21.1)
- Maintenance: Active (last push 2026-11-27, 11.5k stars) but scope expanded from code map to conversational memory.

## License
- SPDX: MIT (registry restriction field: none)
- Notes: LICENSE: MIT, 'Copyright (c) 2026 Context Graph Engine contributors' (holder name differs from the Trail brand).

## Integrity (how a pinned install would be verified)
npm dist.integrity sha512-jrFT0Z3j11fjJ/yoKOTd2zbFswNeiozGwAito40wtYwkZ2n+n9IS28L/NbE4MeCqao7jA1Bk9DKjb0mx54fufA== (0.30.5) with npm registry signatures; no provenance attestation. No GitHub release assets.

## Install, network, telemetry, persistence
- Install: npm (@trailhq/trail-code, `trail init`); tree-sitter based; optional `trail build --deep` calls language models.
- Network: Deep pass uses LLM providers; telemetry endpoint.
- Telemetry: Anonymous usage stats ON by default (opt-out `trail telemetry disable`; TELEMETRY.md).
- Persistence: Yes: code map plus 'Learnings' captured from your conversations (agent-memory component).
- MCP transport/auth: NOT_VERIFIED (MCP transport/auth not read).
- Data egress: Telemetry; optional model passes; team 'Learnings' sync NOT_VERIFIED.
- Read/write powers: Reads repo; writes map + learnings; hooks into agent conversations.
- Windows: NOT_VERIFIED

## Security advisories / supply chain
- None published via GitHub advisories API (empty/unavailable; not proof of safety)

## Disposition
**BLOCKED**

Blockers:
- Project identity: renamed to Trail-Code; owner must confirm it is the intended 'Graft' before intake continues
- Default-on telemetry and conversation-capturing Learnings component conflict with no-memory-authority policy
- Repo tag (0.21.1) vs npm (0.30.5) inconsistency unexplained

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- MCP transport/auth
- Windows support
- Whether Trail-Code is the project the owner meant

## Evidence (retrieved 2026-11-28)
- https://github.com/trailhq/Trail-Code
- https://github.com/trailhq/Trail-Code/blob/main/README.md
- https://www.npmjs.com/package/@trailhq/trail-code
- https://registry.npmjs.org/@trailhq/trail-code/latest
