# Intake report: repomix

- Name: Repomix
- Retrieved: 2026-11-28
- Disposition: **PILOT_CANDIDATE**
- Trust tier / verification_status in tools/repomix.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/yamadashy/repomix
- URL status: exists (matches claim)
- Current stable version: v1.19.0 (npm repomix 1.19.0)
- Release date: 2026-11-08
- Commit/tag SHA: 20cc7837e9a72e646c7dbfeeb20dbf7b6f5ea12d (tag v1.19.0)
- Maintenance: Very active (last push 2026-11-28; frequent releases). Five advisories in 6 months, 2 high; latest fix 1.18.1 (Sep 2026).

## License
- SPDX: MIT (registry restriction field: none)
- Notes: LICENSE MIT (GitHub + npm).

## Integrity (how a pinned install would be verified)
npm dist.integrity sha512-MzzbJjbZ4OmcBDzMFNM41FxtMxQANsEcjnOpJB9X4fYJZVxuU70t3v8rRXwOqSTj9629ZOQqi9k7zEsBCPElSA==; npm registry signatures AND provenance attestations present. Verify with `npm audit signatures` and lockfile integrity (not executed here).

## Install, network, telemetry, persistence
- Install: npm / npx / Docker; Node.js. Prefer a pinned local install with --ignore-scripts, not floating npx.
- Network: Offline after install; network only for --remote repos and manual update check (privacy policy).
- Telemetry: CLI: none (docs privacy.md). The website uses Google Analytics (irrelevant to the CLI).
- Persistence: Writes packed output file only (transient).
- MCP transport/auth: `repomix --mcp` stdio MCP server exists; `--sandbox` confines file tools. Recommended: CLI one-shot only, no MCP mode.
- Data egress: None for local CLI; --remote clones from a URL.
- Read/write powers: Read: repo files. Write: output file. Executes git.
- Windows: Node-based; README advertises macOS/Linux/Windows. Own test NOT_VERIFIED.

## Security advisories / supply chain
- GHSA-9mm9-rqhj-j5mx high command injection via --remote-branch (<1.14.1)
- GHSA-hwpp-h97w-2h3j medium attach_packed_output bypasses secret scan (<=1.14.0, fixed 1.14.1)
- GHSA-w8cw-mgw9-74h7 medium cleartext credential exposure in URL logging (<=1.17.0, fixed 1.18.0)
- GHSA-rpmv-562j-qxrv low MCP file tools claimed protections not implemented (<=1.17.0, fixed 1.18.0)
- GHSA-4p5g-gh74-q524 high executes repo-level git config helpers (gpg.program, diff.external) (>=0.2.41,<1.18.1, fixed 1.18.1); relevant when packing untrusted repos

## Disposition
**PILOT_CANDIDATE**

Conditions / notes:
- Exact pin >=1.19.0 via lockfile; --ignore-scripts
- One-shot CLI only; no --mcp, no --remote; secret scan left ON
- Never pack untrusted repos outside an isolated copy (GHSA-4p5g)
- Output stays local; treat as transient

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Windows own test

## Evidence (retrieved 2026-11-28)
- https://github.com/yamadashy/repomix
- https://github.com/yamadashy/repomix/security/advisories
- https://registry.npmjs.org/repomix/latest
- https://github.com/yamadashy/repomix/blob/main/website/client/src/en/guide/privacy.md
