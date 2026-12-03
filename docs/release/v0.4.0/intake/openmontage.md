# Intake report: openmontage

- Name: OpenMontage
- Retrieved: 2026-11-28
- Disposition: **DEFERRED**
- Trust tier / verification_status in tools/openmontage.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/OpenMontageInc/OpenMontage
- URL status: RENAMED/TRANSFERRED: PR3 URL calesthio/OpenMontage redirects to OpenMontageInc/OpenMontage (same repo; org-owned now).
- Current stable version: No releases or tags; pin by commit 2e003e65fa99a0f329478a2c1cdcf26bc481933a (main, 2026-11-16)
- Release date: 2026-11-16 (commit)
- Commit/tag SHA: 2e003e65fa99a0f329478a2c1cdcf26bc481933a
- Maintenance: Active (push 2026-11-16; 84k stars) but no versioned releases.

## License
- SPDX: AGPL-3.0 (registry restriction field: none)
- Notes: LICENSE: GNU AGPL v3 (GitHub id AGPL-3.0; 'only' vs 'or-later' NOT_VERIFIED). Strong network copyleft: do not copy/link into the platform; use as a separate tool only. Registry restriction 'none' means no noncommercial clause, NOT that it is permissive.

## Integrity (how a pinned install would be verified)
None: no releases/tags/signatures.

## Install, network, telemetry, persistence
- Install: Python + Node (remotion-composer) + many external services; requirements.txt/requirements-gpu.txt; clone and set up.
- Network: Calls many third-party media/AI provider APIs (100+ tools; most need paid keys).
- Telemetry: NOT_VERIFIED
- Persistence: Writes large media/project artifacts in the working dir.
- MCP transport/auth: Agent-skill/pipeline project, not an MCP server (NOT_VERIFIED).
- Data egress: Prompts/assets sent to chosen provider APIs.
- Read/write powers: Writes media files; runs rendering/ffmpeg tools.
- Windows: NOT_VERIFIED

## Security advisories / supply chain
- No GitHub advisories published (0)

## Disposition
**DEFERRED**

Conditions / notes:
- Optional media workflow, not a release dependency (spec s22); AGPL-3.0: separate process only, never vendor; corporate coding profiles stay disabled

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Telemetry
- MCP surface
- Windows support
- AGPL only vs or-later

## Evidence (retrieved 2026-11-28)
- https://github.com/OpenMontageInc/OpenMontage
- https://github.com/OpenMontageInc/OpenMontage/blob/main/LICENSE
- https://github.com/calesthio/OpenMontage (redirect)
