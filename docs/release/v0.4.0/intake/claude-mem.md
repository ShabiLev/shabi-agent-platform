# Intake report: claude-mem

- Name: claude-mem (thedotmack/claude-mem); Grok Mem is a related project by the same author
- Retrieved: 2026-11-28
- Disposition: **BLOCKED**
- Trust tier / verification_status in tools/claude-mem.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/thedotmack/claude-mem
- URL status: exists (PR3 source null). 'Grok Mem': only thedotmack/grok-mem (public site repo for grok-mem.ai, no licence, 1 star) found; claude-mem has a 'Grok Bot' integration. No standalone Grok Mem software verified.
- Current stable version: v17.0.2 (npm claude-mem 17.0.2)
- Release date: 2026-11-26
- Commit/tag SHA: 019a36df177c9e952a125d9be4a32e23dd59cbf9 (tag v17.0.2)
- Maintenance: Very active (push 2026-11-28; 120k stars; major v17).

## License
- SPDX: Apache-2.0 (registry restriction field: none)
- Notes: Apache-2.0 (LICENSE + NOTICE 'Copyright 2026 Alex Newman'); NOTICE must be preserved. No 'ragtime' directory in the current top-level tree. Licences of bundled integrations not audited.

## Integrity (how a pinned install would be verified)
npm sha512-iswpY8r+Cqy+Bn8G1HMhaebCpUFmoL0WachvfU34hlqRo4mCMIozRo2q8p+IzmnOqIEKtRfRd8r/mMWrwCpunQ== (signatures + provenance); GitHub asset Claude-Mem-Messages.zip sha256:9f3481fa9bb846353bf83fbfb9da98065b052fee3dfcd6979f8b45a6c2da450c.

## Install, network, telemetry, persistence
- Install: `npx claude-mem install`: installs hooks/plugins into many IDEs/agents (installer writes agent configs).
- Network: Cloud sync opt-in; Grok Bot integration defaults to hosted 'CMEM Pro'; anonymous analytics ON by default (`npx claude-mem telemetry disable`).
- Telemetry: Anonymous usage analytics ON by default.
- Persistence: Yes: ~/.claude-mem database of captured observations; injected into future sessions.
- MCP transport/auth: NOT_VERIFIED
- Data egress: Analytics; optional cloud sync/hosted provider; observer may call a model provider with session content.
- Read/write powers: Hooks capture everything the agent does and write persistent memory that is re-injected into prompts (memory-poisoning/privacy surface).
- Windows: README has Windows Setup Notes; own test NOT_VERIFIED.

## Security advisories / supply chain
- No GitHub advisories published (0)

## Disposition
**BLOCKED**

Blockers:
- Policy spec s21: external memory must be non-canonical and disabled by default; it captures all session content including potentially private data
- Default-on analytics; hosted-provider default for Grok Bot
- Installer modifies agent configs broadly

Conditions / notes:
- Only via reviewed candidate import path; re-evaluate after platform memory/privacy controls exist

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- MCP transport/auth
- Windows own test
- Any standalone 'Grok Mem' software

## Evidence (retrieved 2026-11-28)
- https://github.com/thedotmack/claude-mem
- https://github.com/thedotmack/claude-mem/blob/main/NOTICE
- https://registry.npmjs.org/claude-mem/latest
- https://github.com/thedotmack/grok-mem
