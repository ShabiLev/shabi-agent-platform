# Intake report: serena

- Name: Serena (oraios/serena, PyPI serena-agent)
- Retrieved: 2026-11-28
- Disposition: **PILOT_CANDIDATE**
- Trust tier / verification_status in tools/serena.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/oraios/serena
- URL status: exists (matches claim)
- Current stable version: v2.1.0 (PyPI serena-agent 2.1.0)
- Release date: 2026-10-19
- Commit/tag SHA: 5e4f5cd173c7ff3eed37ee3f1de6c266b937c5dc (tag v2.1.0)
- Maintenance: Very active: last push 2026-11-27; v2.0.0 then v2.1.0 (Oct 2026). Three serious advisories in 4 months: scrutinise.

## License
- SPDX: GPL-3.0-or-later AND MIT (registry restriction field: none)
- Notes: CLAIM CORRECTED: PR3 claimed MIT. Repo LICENSE: SolidLSP components MIT; Serena application GPL-3.0-or-later; the combined serena-agent package as a whole is GPL-3.0-or-later (PyPI license_expression GPL-3.0-or-later). Copyleft: do not embed/redistribute/link into platform code; running it as a separate MCP process is use, not distribution. Repo also has CLA.md (contributor CLA).

## Integrity (how a pinned install would be verified)
PyPI sha256: wheel cc6ae542c39b4de5d98cdf35a4ceb0b551f316c5f22e9d0f0b0c5f35d6b95d87, sdist 312c8c7cb3fa70e3fa7fe4685e09594e31e9a9d7d090d59136a0faf2fa939a91. Pinned install via pip --require-hashes or a uv lock with these hashes. No GitHub release assets; no attestation/signature found (NOT_VERIFIED).

## Install, network, telemetry, persistence
- Install: Python >=3.11 (PyPI/uvx). Downloads language servers (LSP) on demand; JetBrains plugin optional.
- Network: Network needed for install and automatic LSP/runtime downloads (docs 050_configuration: Windows x64/ARM64 supported). Optional HTTP/SSE mode.
- Telemetry: Anonymous usage reporting ON by default at each start (version, OS, interface, backend, dashboard/context flags); opt out with SERENA_USAGE_REPORTING=false (docs/01-about/070_privacy.md).
- Persistence: Yes: ~/.serena config, logs, project .serena/ memories; LSP caches.
- MCP transport/auth: stdio default; streamable-http/SSE optional (docs 070_security.md warns about HTTP mode); web dashboard (see advisory).
- Data egress: Only the usage ping unless disabled; language-server downloads.
- Read/write powers: Read: project source via LSP. Write: semantic edits to project files (read_only project setting available), memories, caches.
- Windows: Documented: %USERPROFILE%\.serena paths, automatic LSP download for Windows x64/ARM64; some dashboard tray features Windows-first.

## Security advisories / supply chain
- GHSA-pp25-4cg4-qcr9 CRITICAL SSTI in mode/context prompt rendering -> RCE (serena-agent <=1.6.1, fixed 1.7.0)
- GHSA-pp6p-xvxf-8hhx high RCE via pickle deserialization of LSP symbol cache (<=1.7.1, fixed 2.0.0)
- GHSA-37h2-6p4f-mp3q high unauthenticated Flask dashboard / DNS rebinding -> memory poisoning (<1.5.2, fixed 1.5.2)

## Disposition
**PILOT_CANDIDATE**

Conditions / notes:
- Pin serena-agent==2.1.0 with --require-hashes
- Set SERENA_USAGE_REPORTING=false
- stdio only; dashboard disabled; read_only project mode first
- Isolated worktree copy of repo; GPL: run as a separate process only, never import/bundle

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Attestation/signature (none found)
- Integrity of language-server binaries downloaded at runtime

## Evidence (retrieved 2026-11-28)
- https://github.com/oraios/serena
- https://github.com/oraios/serena/blob/main/LICENSE
- https://github.com/oraios/serena/blob/main/docs/01-about/070_privacy.md
- https://github.com/oraios/serena/security/advisories
- https://pypi.org/project/serena-agent/2.1.0/
