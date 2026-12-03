# Intake report: mcp-inspector

- Name: MCP Inspector (@modelcontextprotocol/inspector)
- Retrieved: 2026-11-28
- Disposition: **PILOT_CANDIDATE**
- Trust tier / verification_status in tools/mcp-inspector.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/modelcontextprotocol/inspector
- URL status: exists (official MCP org)
- Current stable version: 2.17.0 (npm @modelcontextprotocol/inspector; GitHub release 2.17.0; v2 line, v2-alpha-N tags also exist)
- Release date: 2026-11-27
- Commit/tag SHA: 2069a1a4d8c777360621f4c90c04017012bd5fae (commit from git ref lookup of 2.17.0)
- Maintenance: Very active; v2 is a new line with alpha churn and many fresh advisories: treat as a high-risk tool when pointed at untrusted servers.

## License
- SPDX: Apache-2.0 AND MIT (registry restriction field: none)
- Notes: LICENSE: MCP project transitioning MIT -> Apache-2.0; new contributions Apache-2.0, contributions without relicense consent remain MIT; docs CC-BY-4.0. GitHub reports NOASSERTION; npm says 'SEE LICENSE IN LICENSE'. Preserve both notices.

## Integrity (how a pinned install would be verified)
npm dist.integrity sha512-2EjVj03M7w5ntc1ZGZy2ktbnPR43ctoi24+S+LkuUc6yrgK6jLhrMQH76jqqJDUFCbyfhirXxK+9fpO/p/Jx+w== with registry signatures and provenance attestation (verify via `npm audit signatures`; not run here).

## Install, network, telemetry, persistence
- Install: `npx @modelcontextprotocol/inspector` (web UI/--cli/--tui). Pin exact version in a lockfile; no floating npx.
- Network: Local UI + proxy; connects to the MCP servers under test (stdio spawn or remote HTTP/SSE/OAuth).
- Telemetry: NOT_VERIFIED (none mentioned in README).
- Persistence: Stores OAuth tokens/client secrets/stdio env values in the OS keychain when available (README warns for machines without a keychain).
- MCP transport/auth: MCP client for stdio, SSE, streamable HTTP; supports OAuth; this is the conformance/inspection tool.
- Data egress: To whichever servers the operator connects; OAuth endpoints.
- Read/write powers: Spawns arbitrary stdio server commands (code execution by design); holds secrets.
- Windows: Node-based; Windows own test NOT_VERIFIED.

## Security advisories / supply chain
- GHSA-q978-78c7-phqw high remote MCP server can execute code on the user's machine (2.0.0-2.11.0, fixed 2.12.0)
- GHSA-wmjf-2m46-2352 high missing authentication for critical function (<=1.0.2, fixed 1.0.3)
- 10+ further medium/low in Oct-Nov 2026 (SSRF, CSP escape, server.json import, DoS), all fixed <=2.17.0 (e.g. GHSA-v2gx-m79c-pvxj fixed 2.17.0 on 2026-11-27)

## Disposition
**PILOT_CANDIDATE**

Conditions / notes:
- Pin exactly 2.17.0 (or newer reviewed) via lockfile integrity; --ignore-scripts
- Run only against servers we operate or trusted fixtures, in isolation with no real secrets
- localhost bind with auth token on; never expose the proxy
- CLI (--cli) smoke mode preferred for CI

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Telemetry
- Windows own test
- Annotated tag object for 2.17.0

## Evidence (retrieved 2026-11-28)
- https://github.com/modelcontextprotocol/inspector
- https://github.com/modelcontextprotocol/inspector/security/advisories
- https://registry.npmjs.org/@modelcontextprotocol/inspector/latest
- https://github.com/modelcontextprotocol/inspector/blob/main/LICENSE
