# Mission Control

A local-first, read-only-by-default dashboard and CLI for the work Shabi's agents are doing, across projects.
Architecture decision: `docs/adr/ADR-mission-control.md`. Status: IMPLEMENTED_NOT_VERIFIED (needs independent review).

## Quick start

```
shabi mission-control register --project myproj --plan <path/to/plan.json> [--state-root DIR --namespace NS] [--checkpoints DIR] [--backlog FILE]
shabi mission-control ingest events.jsonl --project myproj      # validated, redacted, signed, appended
shabi mission-control status [--json]
shabi mission-control report --project myproj --format md|json [--out FILE]
shabi mission-control ingest-run result.json --project myproj --state-dir <runner state> --repo <repo>   # VERIFIED run only (signed plan + evidence)
shabi mission-control serve [--port 8765] [--demo] [--enable-ingest]
```

State lives in `$SHABI_MC_HOME` (default `%LOCALAPPDATA%/shabi/mission-control` or `$XDG_STATE_HOME/shabi/mission-control`).
`serve` binds `127.0.0.1` only; a non-loopback `--host` is refused unless `--allow-remote`. With `--allow-remote`:
the host must be an **IP literal** (hostnames are refused cleanly before any bind), every `/api/` GET requires a read token
(`X-MC-Read-Token: <token>` or `Authorization: Bearer <token>`; the dashboard page itself cannot send a header, so use
`curl`, a header-injecting proxy or an SSH tunnel to loopback instead), and a warning states that the transport is
**plain HTTP without TLS** (token and data cross the network in clear text). The read token and the ingest token are
**never printed**: they are written to `<home>/read-token` and `<home>/ingest-token` (owner-only: 0600 on POSIX,
owner-only ACL on Windows) and the paths are printed.

## What is LIVE data

| Source | Read from | Shown |
|---|---|---|
| Plan / task state | the persisted plan JSON (validated; HMAC `_sig` status reported) | state, owner, reviewer, deps graph, attempts, review status, approvals (token presence only), blockers |
| Run info | signed `run.json` next to the plan | run id, base SHA (only if the signature verifies) |
| Evidence | `evidence/` content-addressed store next to the plan | per-ref status `verified` / `missing` / `corrupt` by re-hashing; executed SHA if present |
| Runtime hook events | the existing runtime store (`<state-root>/projects/<ns>/events`), which `hook_dispatcher.forward_runtime_event` writes to | counts per event type, sessions, freshness |
| Checkpoints | checkpoint directory (content hash re-verified) | id, time, gates, integrity |
| Backlog | `backlog.yaml` | status summary |
| Ingested events | Mission Control log (`eventlog.py`) | tool calls, errors, retries, current action, approvals reported by adapters, tokens/cost, SHA/PR/CI **only if an event carried it** |

## Honesty rules

* **Progress = verified tasks / planned tasks** from the plan, with a *plan changed* indicator (task set/content differs
  from the first-observed baseline; state transitions alone do not count). With no readable plan, progress is
  "unavailable", never estimated.
* **Task state** comes from the plan. Event-reported state is shown as `reported` and never overrides the plan.
* **Tokens/cost** are `known`, `estimated` or `unavailable`; known and estimated are never added; numbers are rejected
  without an explicit status; `unavailable` events carry no numbers.
* **Freshness**: `LIVE` (activity within `freshness.live_window_seconds`), `STALE`, `UNAVAILABLE`, `DEMO`.
  Timestamps that do not exist (the plan records none per transition) are shown as "not available".
* **Demo data** (`--demo`) is built in, shown under a persistent DEMO banner and badge, never written to the log and
  never mixed with a live project.
* Corrupt/forged log lines are **quarantined** (counted and located by segment/line/sha256 in the UI, never trusted);
  a torn final line is ignored until a later append terminates it; deleted lines show as chain gaps.

## Event log

`<home>/projects/<project_id>/events-NNNNNN.jsonl`, one line = `{seq, prev, event, hash, sig}`. `hash` chains lines,
`sig` is an HMAC with the per-user key (`execution/keys.py`, purpose `mission-control`). Bounded by `eventlog.*`
(segment size, max segments, max age, event size, batch size). Events follow `schemas/mc-event.schema.json`.
Prompt/tool payload attributes (`gen_ai.input.messages`, `tool_input`, ...) are stored as `{bytes, sha256}` only;
there is no switch that stores text. Secrets and PII (emails, phone numbers, IPv4, home paths, tokens) are redacted
before storage and again in reports.

OpenTelemetry GenAI attribute names (`gen_ai.usage.input_tokens`, ...) are accepted through the pinned mapping in
`config/mission-control.yaml` (`semconv_version`, `stability: development`). The conventions are pre-1.0/experimental
and the mapping was written offline: re-validate against the upstream registry before relying on it. Cost has no OTel
equivalent and is a Shabi field.

## Server security

GET-only API; the only mutating route is `POST /api/v1/projects/<id>/ingest`, absent unless `--enable-ingest`, which
creates a per-session random token (written to `<home>/ingest-token`, never printed) required in `X-MC-Token` (plus JSON
content type, Origin / Sec-Fetch-Site checks, body cap, and a **total deadline** `server.ingest_deadline_seconds` for
receiving the body so a slow-drip POST cannot hold a thread open; the drain of an oversized body uses a 0.5 s socket timeout and a 2 s
deadline checked per read). Concurrent handler threads are capped by `server.max_connections` (default 64): beyond it a connection gets an
immediate 503. `ingest-run` ingests only a VERIFIED run: the result JSON is a pointer; the run is loaded through a signed PlanStore with
the runner's evidence verification and the verdict is derived from the verified task states (unsigned/unverifiable runs are refused). The number of projects per home is capped
(`eventlog.max_projects`, default 200) for both ingestion and registration. Host header allow-list, fixed static allow-list, strict CSP (no inline script/style), nosniff, frame deny,
no-store, request timeout, bounded queries, uniform 404 for unknown/invalid project ids, no exec/shell endpoints,
no request logging.

## What is NOT connected (limitations)

* No live harness feed: nothing streams from Claude Code / Codex unless an adapter writes events. Hook-dispatcher
  events appear only if the runtime store is registered (`--state-root/--namespace`) and the dispatcher forwards
  them. The execution runner does **not** emit events; its plan/evidence/`run.json` are read instead. A small additive
  runner event hook is a documented handoff (not done, to avoid altering runner behaviour).
* Elapsed time/current action exist only where events carry timestamps/actions.
* SHA/PR/CI are shown only when present in local data (events or evidence objects); nothing is fetched from GitHub.
* Execution profile is shown only if the plan/task/event carries one.
* Tamper evidence does not stop a same-user process that can read the key file.
* **Log tail truncation is not detectable.** The chain proves that what is present is consistent and that deleted
  MIDDLE lines are chain gaps, but removing the newest lines leaves a valid shorter chain: there is no external anchor
  (no remote counter, no signed head published elsewhere) to compare against. Treat a quiet log as "no more events
  recorded", not as proof that none were removed.
* The Markdown report escapes every registry/event value (`redaction.md_escape`: headings, list items and table cells are
  single-line and carry no live HTML, links or code spans). Redaction of secrets uses the shared `redaction` module
  (best-effort patterns, see `docs/TOKEN_EFFICIENCY.md`).
* `http.server` is single-process and not hardened for hostile networks; keep it on loopback.
* Hebrew translations are provided by the implementer and have not been reviewed by a native speaker.
* Opt-in external telemetry/export is not implemented (no network egress at all).

## Browser tests

`tests/browser` (marker `browser`) drive real Chromium (and Firefox/WebKit where installed: `--browser-name chromium|firefox|webkit|all`, default `all`; an uninstalled browser SKIPs with a reason, CI runs one matrix job per browser with a per-browser no-skip gate, `tests/browser/check_evidence.py` + `allowed_skips.yaml`) against the real server and a real signed event store:
states (loading/empty/error/offline/stale/demo), filter/search/pagination, drill-down + SVG graph, keyboard order and
focus visibility, DOM accessibility assertions (landmarks, accessible names, scopes, unique ids, aria-live, heading
order), WCAG contrast computed from the CSS variables in light and dark, RTL layout, phone viewport, dark mode,
CSP enforcement, XSS payloads inert, external requests aborted and asserted absent, zero console/page errors, project
isolation, concurrent ingestion while reading, corrupted-file recovery, and a 10,000-event store (paginated; numbers
recorded). Results: `docs/release/v0.4.0/evidence/mission-control-browser.json` (written with
`SHABI_MC_WRITE_EVIDENCE=1`). Screenshots go to `.mc-shots/` (gitignored).

axe-core 4.14.0 (MPL-2.0) is vendored unmodified under `tests/browser/vendor/` (sha256-pinned, never loaded from a CDN, test-time only;
provenance in `docs/release/v0.4.0/intake/axe-core.md`). The suite asserts zero serious/critical axe violations in light and dark, English
and Hebrew (task detail with the dependency graph, catalog panel, demo mode). The run found and fixed one real violation
(`label-content-name-mismatch` on graph nodes). axe covers a subset of WCAG; a manual screen-reader pass is still needed.
Evidence per browser: `mission-control-browser.json` (chromium) and `mission-control-browser-<firefox|webkit>.json` (written by the CI matrix).

### Engine support matrix (Mission Control browser suite, 42 tests per engine)

Verified locally on Windows 11 with playwright 1.62.0 at an uncommitted working tree on top of 3216de1. CI at head has NOT yet run this matrix (NOT VERIFIED there).

| Engine | Version | Passed | Skipped | Allowed skips (`allowed_skips.yaml`) |
|---|---|---|---|---|
| Chromium | 151.0.7922.34 | 42 | 0 | none |
| Firefox | 153.0 | 42 | 0 | none |
| WebKit | 26.5 | 42 | 0 | none |

Engine-specific behaviour the harness accounts for (the product code and every assertion are unchanged; no test is skipped):

* **Firefox drops colour-scheme emulation on navigation to a COOP page.** Playwright's context-level `color_scheme` is lost when Firefox navigates to a document served with `Cross-Origin-Opener-Policy: same-origin` (the dashboard sends it; reproduced against a bare `http.server`). The `mkpage` fixture re-applies `page.emulate_media(color_scheme=...)` after every `goto`. The CSS (`prefers-color-scheme`) itself is correct and renders dark in Firefox once emulation is applied.
* **WebKit screenshots inject a stylesheet** that the strict `style-src 'self'` CSP refuses, logged as a console error. The CSP is intentionally not relaxed; the `shot` fixture ignores that single message only while a screenshot is in flight, so a real CSP violation at any other time still fails the zero-console-errors tests.
* **WebKit does not Tab to `<a href>` links by default.** The keyboard-order test asserts the skip link is a focusable `<a>` that becomes visible on focus, then asserts the same subsequent Tab order; Chromium/Firefox assert the first Tab lands on it.
* **Filter test race (all engines, found on WebKit):** the filter test now waits for the T1 row rather than "one row", which was also true of the stale previous view.

Without playwright or a browser build the tests skip with a reason. Pinned dependency: `playwright==1.62.0`
(extra `browser`; it expects Chromium revision 1234, matching the installed `chromium-1234`). PyPI sha256:
win_amd64 `92c0d98ed04eb35af557b709875edba415b1f548bdb22ddb5bb3e1e6c835c2f1`,
manylinux1_x86_64 `ba33bae6a13b3d9d354c751cb618af357d20fe1d57767cbcce52079bbef17ad3`.
CI has a separate `browser` job (ubuntu) that runs `playwright install chromium --with-deps` and fails if any
browser test is skipped.

## Catalog view

`GET /api/v1/catalog` (read only, no project data) lists registered skills, agents, workflows and packs with versions
and status, plus skill-hub entries with license and quarantine/approval state; the hub state file is parsed directly and
never created. The static UI adds a Catalog panel (header button, `aria-expanded`, client-side filter) that renders
every value with `textContent` only. It has the same CSP, Host allow-list and no-mutation properties as the other routes.
