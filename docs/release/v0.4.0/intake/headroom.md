# Intake report: headroom

- Name: Headroom (headroom-ai)
- Retrieved: 2026-11-28
- Disposition: **PILOT_CANDIDATE**
- Trust tier / verification_status in tools/headroom.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/headroomlabs-ai/headroom
- URL status: exists (PR3 had source null; org headroomlabs-ai verified; created 2026-01-07)
- Current stable version: v0.45.0 (PyPI headroom-ai 0.45.0; npm headroom-ai 0.45.0)
- Release date: 2026-11-22
- Commit/tag SHA: ce0460cfa8598dc939243dbc7aec4b2d35f4e44a (tag v0.45.0)
- Maintenance: Very active (last push 2026-11-27; 81k stars; v0.45.0 six days before retrieval).

## License
- SPDX: Apache-2.0 (registry restriction field: none)
- Notes: Apache-2.0 (GitHub, PyPI, npm). A commercial 'Headroom Enterprise' offering exists; enterprise boundaries/NOTICES not reviewed.

## Integrity (how a pinned install would be verified)
GitHub release assets with sha256 digests, e.g. headroom_ai-0.45.0-cp310-abi3-win_amd64.whl sha256:9ddcf12e6a70c73525783a7db31b7261a612215e47dcedec2e94d72260aa2648; PyPI wheel hashes identical (macosx x86_64 8a7d039f3f99..., arm64 3b7f9ee26603..., manylinux x86_64 75c386fb9d91...). npm headroom-ai sha512-3keNqXp/MgLzicYLCOlUvFy2WQ/kLzol/wuUsmN4LSCUBcaJq5DEP3/xLp4XQVE1T6dxKAGsMVZlpzrvlmXOFA== (signatures, no provenance). Pinned install: pip --require-hashes.

## Install, network, telemetry, persistence
- Install: PyPI wheel (Rust core, cp310-abi3, win_amd64 wheel present) or npm; proxy/`headroom wrap` modes route agent traffic.
- Network: `headroom wrap` proxies OpenAI/Anthropic-compatible traffic to the provider upstream (default api.openai.com/v1): it sits in the prompt path. HEADROOM_OFFLINE=1 gives a zero-network run.
- Telemetry: Anonymous beacon ON by default (ratios, counters, provider/model IDs, OS/arch; no prompts). Disable: HEADROOM_BEACON=off / HEADROOM_TELEMETRY=off / DO_NOT_TRACK=1 / HEADROOM_OFFLINE=1.
- Persistence: Yes: local retrieval store for compressed originals; details NOT_VERIFIED.
- MCP transport/auth: Provides an MCP server (headroom_read etc.); transport/auth NOT_VERIFIED.
- Data egress: Beacon (unless disabled); upstream LLM traffic is proxied unchanged.
- Read/write powers: Reads and rewrites prompt/tool-output content in flight; retrieval tool can read files (see advisory).
- Windows: win_amd64 wheel published; Copilot Windows auth caveats in README.

## Security advisories / supply chain
- GHSA-8g49-pg6g-xgrf medium arbitrary file read in headroom_read MCP tool (>=0.5.20,<0.43.0, fixed 0.43.0); plausibly the 'previously disclosed CCR exposure' noted in tools/headroom.yaml, mapping NOT_VERIFIED
- GHSA-h46j-26q3-rggf high Cross-Site WebSocket Hijacking (0.23.0, fixed 0.35.0)

## Disposition
**PILOT_CANDIDATE**

Conditions / notes:
- Pin 0.45.0 with hashes; HEADROOM_OFFLINE=1 and DO_NOT_TRACK=1
- Compression benchmark must prove exactness (spec s12-13) before any enablement; no memory authority
- MCP/retrieval tool disabled or scoped; proxy mode only in isolation
- Not for corporate profile until retrieval-store semantics are verified

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Mapping of the 'CCR exposure' note to a specific advisory
- MCP transport/auth
- Persistence format/location
- Exactness of compression (own benchmark)

## Evidence (retrieved 2026-11-28)
- https://github.com/headroomlabs-ai/headroom
- https://github.com/headroomlabs-ai/headroom/releases/tag/v0.45.0
- https://github.com/headroomlabs-ai/headroom/security/advisories
- https://pypi.org/project/headroom-ai/0.45.0/
- https://registry.npmjs.org/headroom-ai/latest
