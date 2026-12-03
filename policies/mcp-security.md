# MCP Security Policy

## Rules
- MCP servers are a first-class security surface. A server enters the registry only through `shabi intake`, with every security-relevant field (network, data egress, telemetry, persistence, read/write powers, license, pinned version) recorded; unknown values fail closed in the Tool Broker.
- Tool-description or schema drift after verification makes the verification STALE (fingerprint mismatch) and the tool is denied until re-verified. Tool names must not shadow CORE tool ids.
- Governed MCP configuration must never use floating versions, auto-accepted installs, unverified installer pipes, public binds or wildcard CORS (enforced by `shabi security-scan` rules SEC-UNPINNED-INSTALL, SEC-CURL-PIPE-SH, SEC-FLOATING-IMAGE, SEC-PUBLIC-BIND, SEC-WILDCARD-CORS).
- Conformance evidence (official MCP Inspector at a pinned version) belongs in the intake report. Absent evidence is reported as NOT_VERIFIED, never as pass.

## Rationale
Tool definitions are untrusted input to the agent. Treating registry listing or popularity as trust is how tool poisoning and shadowing succeed.

## Exceptions
None for security-critical fields. Low-risk read-only CORE tools may omit conformance evidence because they are not MCP servers.
