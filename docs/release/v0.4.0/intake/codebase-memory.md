# Intake report: codebase-memory

- Name: codebase-memory-mcp
- Retrieved: 2026-11-28
- Disposition: **PILOT_CANDIDATE**
- Trust tier / verification_status in tools/codebase-memory.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/DeusData/codebase-memory-mcp
- URL status: exists (matches claim)
- Current stable version: v0.12.1 (PyPI codebase-memory-mcp 0.12.1 also exists)
- Release date: 2026-10-16
- Commit/tag SHA: a7158ac2f48ca646b4527341b76f930f2aeff87e (tag v0.12.1)
- Maintenance: Very active: last push 2026-11-28, releases through v0.12.1 (2026-10-16). Memory-safety class bugs (native C) imply ongoing risk.

## License
- SPDX: MIT (registry restriction field: none)
- Notes: GitHub license API: MIT; PyPI metadata: MIT; THIRD_PARTY.md lists vendored grammars (notices must be preserved).

## Integrity (how a pinned install would be verified)
Release assets carry GitHub-recorded sha256 digests (checksums.txt sha256:103ddf75ccbe4e4de9faa57f074ee5f16b88edab6fd2f7dfd34e50d147dddffe; windows-amd64.zip sha256:4e4e0f16b45233af5c757a1fcbe3c3b16e9056375b1fbe2ce020b6de75dedcc0; sbom.json sha256:5cd10369a2fa1414475357c5b8ef60c269b920d2122635e968e3591ddc19d909). Per-asset Sigstore .bundle files are published; SECURITY.md states SLSA Build L3 provenance, cosign keyless signing, SHA-256 checksums and VirusTotal scans. Pinned-install verification: download the release zip, compare sha256 to checksums.txt and to the GitHub asset digest, verify the .bundle with cosign verify-blob (not executed here). PyPI sdist sha256 b46f7a2619990a81e27f4a24131746b985de0f610531fec4352c89f84e2e7a71.

## Install, network, telemetry, persistence
- Install: Prebuilt native C binary (release zip/tar.gz, install.ps1/install.sh, .mcpb, PyPI wrapper). No Docker or language runtime needed. The installer also writes client config/hooks/skills (broad write to agent configs): use manual unzip, not the installer.
- Network: Local indexing; installer/self-update download from GitHub only on user action. Optional CBM Lens UI binds 127.0.0.1:9749; optional browser-AI model download only after opt-in.
- Telemetry: None (README: 'collects no telemetry'; SECURITY.md: no source/env/usage metrics sent).
- Persistence: Yes: graph DB in cache dir (CBM_CACHE_DIR); optional opt-in .codebase-memory/graph.db.zst snapshot; background coordination daemon.
- MCP transport/auth: MCP over stdio (17 tools); daemon/UI on 127.0.0.1; no remote auth documented.
- Data egress: None documented for MCP use (SECURITY.md 'Runtime Network Behavior').
- Read/write powers: Read: source tree, docs, config, infra. Write: graph cache; optional persisted snapshot; installer writes client configs. Some tools shell out to git.
- Windows: Supported: windows-amd64/arm64 zip + UI zip published; README notes SmartScreen warning for unsigned exe; Windows self-update uses staged swap.

## Security advisories / supply chain
- GHSA-8xwq-xv2x-853r high heap overflow on artifact import (fixed 0.9.0)
- GHSA-vpgh-g3jg-ggx9 high stack OOB write in query_graph (fixed 0.9.0)
- GHSA-2vj2-hwgx-6f23 medium git option injection in detect_changes (fixed 0.9.0)
- GHSA-r2qv-x3rg-p49m medium UI process-kill route ownership check on Windows (fixed 0.10.0)
- GHSA-cjhf-76h2-4hwg medium gitignore glob catastrophic backtracking (fixed 0.10.0). All published 2026-11-17; v0.12.1 is above every fixed version.

## Disposition
**PILOT_CANDIDATE**

Conditions / notes:
- Pin v0.12.1 (zip sha256 + cosign bundle verified); never auto-update
- Manual unzip; do NOT run the installer that edits client configs
- Run in isolation (read-only mount of target repo, cache dir outside repo, daemon UI not exposed)
- Do not enable the persisted graph.db.zst snapshot in git

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Real behaviour under Windows isolation (own test)
- Cosign bundle verification not run (no third-party code/tools executed)

## Evidence (retrieved 2026-11-28)
- https://github.com/DeusData/codebase-memory-mcp
- https://github.com/DeusData/codebase-memory-mcp/releases/tag/v0.12.1
- https://github.com/DeusData/codebase-memory-mcp/blob/main/SECURITY.md
- https://github.com/DeusData/codebase-memory-mcp/security/advisories
- https://pypi.org/project/codebase-memory-mcp/0.12.1/
