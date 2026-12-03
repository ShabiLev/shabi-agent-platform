# Intake report: gitnexus

- Name: GitNexus
- Retrieved: 2026-11-28
- Disposition: **BLOCKED**
- Trust tier / verification_status in tools/gitnexus.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/abhigyanpatwari/GitNexus
- URL status: exists (PR3 had source null)
- Current stable version: v1.6.12 (npm gitnexus 1.6.12)
- Release date: 2026-09-12
- Commit/tag SHA: 26ddd95685f13d07f3661ef37c7ca1b62d29c409 (tag v1.6.12)
- Maintenance: Active (push 2026-11-28; 49k stars).

## License
- SPDX: PolyForm-Noncommercial-1.0.0 (registry restriction field: noncommercial)
- Notes: CONFIRMED: LICENSE is PolyForm Noncommercial 1.0.0 (npm license field matches). Commercial/company use is not permitted without a separate licence. Do not copy code; do not route work/company projects to it.

## Integrity (how a pinned install would be verified)
npm sha512-Wz++hOW73SkluTkQLJbRIT8+IW649Kmf4mI+99ZxzcQg2Nl47sSjlfe89NN/q0uutGTvbVeXaYMHRDSznDsk5g== (signatures + provenance). Not relevant while blocked.

## Install, network, telemetry, persistence
- Install: npm CLI; optional zero-server web UI; MCP over stdio or http://127.0.0.1:3111/mcp.
- Network: Web UI/chat use configured providers.
- Telemetry: NOT_VERIFIED
- Persistence: Local index (details NOT_VERIFIED)
- MCP transport/auth: stdio and streamable HTTP on 127.0.0.1:3111/mcp
- Data egress: Provider-dependent (AI chat/generation).
- Read/write powers: Reads repo; write tools include a `rename` refactor.
- Windows: README mentions Linux/Windows native dependencies; not tested.

## Security advisories / supply chain
- No GitHub advisories published (0)

## Disposition
**BLOCKED**

Blockers:
- License PolyForm Noncommercial: commercial use not approved

Conditions / notes:
- Unblock only with a commercial licence or strictly non-commercial personal context; otherwise implement the capability independently

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Telemetry
- Persistence format

## Evidence (retrieved 2026-11-28)
- https://github.com/abhigyanpatwari/GitNexus
- https://github.com/abhigyanpatwari/GitNexus/blob/main/LICENSE
- https://registry.npmjs.org/gitnexus/latest
- https://polyformproject.org/licenses/noncommercial/1.0.0
