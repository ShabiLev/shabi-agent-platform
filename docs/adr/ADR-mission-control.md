# ADR: Mission Control architecture (W8)

Status: accepted for v0.4.0 (IMPLEMENTED_NOT_VERIFIED until independent review). Requirement: P1-L-01.

## Context

Shabi needs a local-first, multi-project view of agent work: plan/task state, evidence, hook events, checkpoints,
review/gate results, backlog, tokens/cost, freshness. It must be real (no mock dashboard), read-only by default,
localhost-only, free of secrets/PII, and verified in a real browser. The platform is a pure-Python CLI with a small
dependency set (PyYAML, jsonschema, cryptography) and must run offline on Windows 11 and Linux CI.

## Decision

* **Backend**: Python standard-library `http.server` (`ThreadingHTTPServer`) in `src/shabi_platform/mission_control/server.py`,
  serving a small versioned JSON API (`/api/v1/...`, GET only) and a fixed allow-list of static files.
* **Frontend**: one static page (`index.html`, `app.css`, `app.js`), vanilla JS, no build step, no CDN, no web fonts,
  no framework, shipped as package data. All dynamic text is written with `textContent`/text nodes.
* **Data**: a *read model* (`store.py`) derived on demand from the existing runtime stores (persisted plan + `run.json`
  + evidence objects, runtime hook-event store, checkpoints, backlog) plus an append-only, per-project, redacted,
  size/age-bounded, hash-chained and HMAC-signed JSONL ingestion log (`eventlog.py`, key from `execution/keys.py`).
  The read model is cached by file signature and never writes to the source stores.
* **Wire format**: `schemas/mc-event.schema.json`; OpenTelemetry GenAI attribute names are accepted through a
  pinned, versioned mapping in `config/mission-control.yaml` (marked pre-1.0/experimental). No prompt/tool payloads
  are stored (only byte sizes + sha256).

## Alternatives considered

| Option | Why not |
|---|---|
| FastAPI/Flask + uvicorn | New runtime dependency tree, async/ASGI stack, larger attack surface and install weight for a localhost read-only API of ~10 GET routes. |
| React/Vue/Svelte + bundler | Build toolchain, node_modules, supply-chain exposure, and no benefit for one page; violates "no build step, no CDN". |
| Electron/Tauri desktop shell | Heavy; adds a second runtime; harder to test and to keep localhost-only. |
| Reusing `hoangsonww/Claude-Code-Agent-Monitor`, `patoles/agent-flow`, `RazinAleksandr/agent-monitor` | Not adopted. They are candidates/references only; no dependency unless upstream intake passes. Not revalidated in this build (no network). |
| Adopting an OpenTelemetry SDK/collector | Adds dependencies and a network-capable exporter; GenAI conventions are experimental. Only attribute *names* are mapped. |
| SQLite read model | Extra state to migrate and to keep consistent with the authoritative stores; the JSONL log + derived in-memory model is enough at the supported scale (retention-bounded). |
| Terminal-only TUI | Does not satisfy browser drill-down, SVG dependency graph, accessibility/RTL requirements. |

## Consequences

* Zero new runtime dependencies. The only new dev dependency is `playwright==1.62.0` (extra `browser`), used only by
  tests; browsers are never downloaded by the package.
* `http.server` is not a hardened production server: it is deliberately confined to loopback, GET-only by default,
  with Host allow-listing, request size/time limits, strict CSP and an in-memory static allow-list. Exposing it to a
  network needs `--allow-remote`, prints a warning, and still provides no read authentication.
* Single-process, thread-per-request; the read model is recomputed when source file signatures change. Bounded by
  retention (default 20 segments x 1 MiB, 30 days) and query limits (max 200).
* Tamper evidence defeats edits by anything without the per-user key; a same-user process that can read the key can
  forge lines (same limit as the other signed local state).
* No live harness feed exists unless something writes events: hook-dispatcher events written to the runtime store are
  read directly; the execution runner does not emit events (its plan/evidence state is read instead). See `docs/MISSION_CONTROL.md`.

## Security properties (tested)

Loopback bind or explicit flag; Host-header allow-list (DNS rebinding); no request path is joined onto a filesystem
path; CSP without inline script/style; nosniff/frame-deny/no-store; opt-in token-protected POST ingestion with JSON
content-type, Origin/Sec-Fetch-Site checks and body cap; no exec endpoints; project ids validated and uniformly 404;
XSS-safe rendering; redaction of secrets/PII before storage and again in exports.
