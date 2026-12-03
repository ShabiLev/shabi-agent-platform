# MCP specification revision check (P2-7-04)

- Retrieved: 2026-11-29 (read-only: `gh api` against the official `modelcontextprotocol/modelcontextprotocol` repository; nothing was installed, executed or written outside this file).
- Source: `docs/specification/` in https://github.com/modelcontextprotocol/modelcontextprotocol (published at modelcontextprotocol.io/specification).
- Revisions present: 2024-11-05, 2025-03-26, 2025-06-18, 2025-11-25, **2026-07-28** (latest dated revision), plus `draft`.
- Current revision: **2026-07-28**; last commit touching that directory 2026-11-24 (commit 2bbace557bbf2cb5d03d6f9b48905415cd7607b0). Latest repository release tag: 2026-07-28 (published 2026-07-28T16:47:49Z). This equals the research baseline (2026-07-28); no newer dated revision exists at the retrieval date.
- Previous revision: 2025-11-25.

## Changes since 2025-11-25 that matter for compatibility (from the revision's own changelog)
- Stateless protocol: `initialize` handshake and `Mcp-Session-Id` removed; every request carries protocol version and client capabilities in `_meta`; new mandatory `server/discover`.
- `subscriptions/listen` replaces the GET endpoint and `resources/subscribe`; `ping`, `logging/setLevel`, `notifications/roots/list_changed` removed; SSE resumability removed.
- Tasks moved to the `io.modelcontextprotocol/tasks` extension; server-initiated requests replaced by multi round-trip requests (`resultType`, `InputRequiredResult`).
- Required `ttlMs`/`cacheScope` on list/discover results; resource-not-found code now -32602; authorization tightened (RFC 9207 `iss` validation, issuer-bound client credentials).

## Compatibility note for this platform
- shabi-agent-platform v0.4.0 contains **no MCP client or server implementation** (no module in `src/shabi_platform` speaks the MCP wire protocol). MCP-speaking tools are external, registered in `tools/*.yaml` with `mcp_conformance` unset and verification NOT_VERIFIED. Revision compatibility is therefore a property of each pinned external tool, not of the platform.
- MCP Inspector 2.17.0 (see `mcp-inspector.md`) is the intended conformance probe: before any MCP tool is promoted above PILOT, run it against the pinned tool and record which revision(s) the tool negotiates. Tools that only implement 2025-11-25 or earlier will fail the 2026-07-28 `server/discover` probe; record that as a compatibility limitation, not a pass.
- Status: spec version/date check = recorded (this file). Tool-level protocol conformance = NOT_VERIFIED (needs a pinned Inspector run, tracked under B1).
