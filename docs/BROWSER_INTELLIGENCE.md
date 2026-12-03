# Browser Intelligence (W7)

Typed Playwright scenarios with redacted, hash-recorded evidence, DOM accessibility checks and visual regression against reviewed baselines. It **expands the existing Playwright capability** (`playwright==1.62.0`, `browser` extra; Chromium revision 1234) rather than adding a framework. Code: `src/shabi_platform/browser/`. CLI: `shabi browser run|baseline|report|ab-status`. Artifact render checks reuse the same runner (`docs/ARTIFACT_ENGINE.md`).

```
pip install -e ".[browser]" && python -m playwright install chromium
shabi browser run tests/fixtures/browser/smoke.yaml --out .shabi-browser-evidence/smoke
shabi browser baseline tests/fixtures/browser/visual.yaml --reason "why this change is accepted" --reviewer "name"
shabi browser report .shabi-browser-evidence/smoke
```

Exit codes: 0 PASS, 1 FAIL, 2 invalid scenario or refused baseline update, 3 PARTIAL (nothing failed, but a declared browser was not installed, so it is NOT_VERIFIED; `--strict` turns this into 1).

## Scenario format

YAML validated by `schemas/browser-scenario.schema.json`. Fixed action vocabulary (`goto, click, fill, press, wait_for, expect_text, expect_visible, expect_hidden, expect_count, screenshot`): no `eval`, no arbitrary JavaScript. `target` is exactly one of `dir` (served from an ephemeral loopback-only static server, confined to the scenario directory), `file` (`file://`, confined) or `url` (loopback/allowlisted only). `browsers`, `viewports`, `color_scheme`, `locale`, `timeout_ms` (500-120000) and `checks` (`console_errors`, `network_errors`, `external_requests`, `accessibility`, `visual_regression {threshold, tolerance}`) complete it. Non-loopback `allowed_hosts` are rejected at load time; a scenario cannot authorize external navigation.

## Safety model

* **Navigation limits (round 6):** `target.url` and `allowed_hosts` are validated at load time: backslash, `@` (userinfo), whitespace/control characters are rejected anywhere in the URL, ports must be 1-65535, `allowed_hosts` entries must be loopback hosts **with an explicit port** (`127.0.0.1:8080`; there is no implicit any-port allowance) and a `target.url` must be listed there with its port. Chromium is launched with `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, `--webrtc-ip-handling-policy=disable_non_proxied_udp` and DNS prefetch/preconnect disabled (`runner.CHROMIUM_ARGS`), because WebRTC and prefetch bypass request routing. **Residual:** a scenario can still navigate to and screenshot any *allowed local service* (anything listening on an allowlisted loopback port); only list ports you intend the run to see, and treat evidence screenshots as potentially sensitive.
* **Isolation:** every browser x viewport run gets a fresh ephemeral Playwright context: no shared profile or storage state, service workers blocked, no permissions, downloads off, no persistent user-data directory. A test proves cookie/localStorage set in one run is invisible to the next. (Nothing persists, so there is no profile to delete; this satisfies the "profile deleted after run" intent by construction rather than by cleanup.)
* **External navigation blocked by default:** every request goes through a route gate; only `data:`/`blob:`/`about:`, the served loopback origin and allowlisted loopback hosts continue. Everything else (images, fetches, link clicks) is aborted and listed in `blocked_requests`; the `external_requests` check fails the run when anything was blocked.
* **No CDP:** no CDP session, no `connect_over_cdp`, no remote-debugging port; a test greps the runner for these APIs.
* **No real accounts:** scenarios only reach loopback fixtures. `fill` values are never written to evidence.
* **Redacted evidence:** cookies, headers, request/response bodies and form values are never captured. URLs are stored without credentials, query values or fragments; console text passes through secret redaction (bearer tokens, JWTs, `token=`/`password=`/`session_id=` style pairs, long hex/base64 runs). `evidence.json` records the scenario sha256, library and browser versions, and the sha256 of every screenshot.

## Checks

`console_errors` (console errors and uncaught page errors), `network_errors` (failed requests, HTTP >= 400; the favicon is answered 204 by the fixture server), `external_requests`, `non_blank` (a screenshot with a single colour fails), `accessibility` (see below), `visual_regression`.

**Accessibility** is a DOM rule set evaluated from the driver (`browser/a11y.py`): html lang, title, h1, heading order, img alt, button/link names, form labels, duplicate ids, main landmark, positive tabindex, viewport zoom lock, Hebrew without `dir=rtl`, and colour contrast on solid backgrounds. It is **not axe-core** and not a screen-reader or keyboard test. axe-core 4.14.0 (MPL-2.0) is vendored for tests only (`tests/browser/vendor/`, sha256-pinned, see `docs/release/v0.4.0/intake/axe-core.md`); `browser/a11y.py::load_axe_source` verifies the pin and `run_axe` reports serious/critical violations WITH selectors via the driver (no page script tag, CSP untouched, never fetched). The scenario runner's own `accessibility` check still uses the DOM rule set; wiring axe into scenarios is not done.

## Visual regression and reviewed baselines

Baselines live in `<scenario dir>/baselines/<scenario id>/<browser>-<viewport>-<shot>.png` with a `baseline.json` manifest (sha256 per file plus a history of reason, reviewer, time, scenario hash and tool versions). `run` compares screenshots pixel-by-pixel with Pillow (`tolerance` per channel, `threshold` fraction of differing pixels): a mismatch, a size change, a missing baseline, a missing manifest or a baseline that no longer matches its recorded checksum **FAILS** and writes a diff image. **Nothing updates a baseline automatically**: `run` has no update flag; only `shabi browser baseline` writes baselines, it requires `--reason` (10+ characters) and `--reviewer`, appends to the history, and refuses to bless a run whose functional checks failed. The reviewer must be a **different identity from the invoking actor label** (`--actor`, default the OS user; compared case-insensitively) or the actor must pass `--confirm`, an explicit non-interactive self-review acknowledgement that is recorded in the history (`self_review_confirmed`). This is a governance label check, not authentication. Baseline PNGs and the manifest are written atomically (temp file + `os.replace`) after a link check: a planted symlink/junction is refused, never followed. The manifest also gets a local HMAC attestation (`baseline.json.hmac`, keyed with `keys.user_key("baseline")`); `run` fails with `BASELINE_TAMPERED` when a present attestation does not match (an edited manifest whose checksums were rewritten to match a swapped image). The attestation is per-user and per-machine: do not commit the `.hmac` file; baselines committed without it are still verified by the manifest checksums (so a repo reviewer, not the HMAC, is the control for committed baselines). Review the PNGs before committing the manifest.

Limits: baselines are pixel-exact to the OS/browser/font stack that produced them. The committed fixture uses a text-free colour-block page so it is stable across operating systems; text-bearing pages need per-platform baselines (not implemented). The committed baseline was generated and verified on Windows 11 with Chromium 151; Linux CI has not run it yet (NOT_VERIFIED there).

## Multi-browser

Chromium 151, Firefox 153 and WebKit 26.5 (playwright 1.62.0) are all installed on the development machine and the Mission Control suite passes 42/42 on each with no skips (engine support matrix and the three engine-specific harness accommodations: `docs/MISSION_CONTROL.md`, 'Engine support matrix'); the artifact browser tests and the scenario runner remain Chromium-only by design. CI at head has not yet confirmed the matrix. Earlier note: the CI `browser` job is a matrix over chromium/firefox/webkit (Mission Control tests via `--browser-name`). Scenarios may list `firefox` and `webkit`; when the executable is missing the result is recorded as `NOT_VERIFIED` with the reason and the run is `PARTIAL`. It is never counted as a pass.

## CLI vs MCP comparison harness: NOT_CONNECTED (design only)

Playwright MCP (`microsoft/playwright-mcp`) is not installed or pinned and was not installed for this work. `src/shabi_platform/browser/ab.py` holds only the protocol and `status()` returns `NOT_CONNECTED`. Protocol (deterministic, tiny, comparable):

* Arms: A = direct Playwright through `shabi browser run` (the stable fallback), B = Playwright MCP at a pinned version.
* Tasks on the committed loopback fixtures: T1 read the h1 of `index.html` (expected `Fixture Home`), T2 fill `#name` with `Ada`, click `#go`, read `#out` (expected `Hello Ada`), T3 count `li` in `#list` (expected `3`).
* Metrics per task and arm: correct (exact match), tool calls, tokens (agent-reported input plus output), wall seconds. 3 repetitions per task per arm; report median and range with raw results kept as hashed evidence.
* Rules: same fixture server, viewport 1280x800, model and prompt template for both arms; partial answers are incorrect; no external navigation, real accounts or CDP escalation in either arm; no claim before both arms ran.

No correctness, token, tool-call or time numbers exist for MCP; P1-H-09 and P1-H-13 are therefore not complete.

## Real-browser acceptance gate

The runner marks missing browsers explicitly and `render_check` refuses to render unsafe HTML. `shabi release-gate` marks changed functional UI files (html/css/js/jsx/tsx/vue/svelte outside tests, docs, examples, generated and vendored paths, compared with the merge-base of `main`) without passing real-browser evidence (`docs/release/v0.4.0/evidence/*browser*.json`, `failed == 0`, recorded at a SHA that includes the last UI change) as NOT VERIFIED and blocks with `UI_CHANGES_WITHOUT_BROWSER_EVIDENCE` (P1-H-14). When the merge-base cannot be determined the result is NOT_VERIFIED with a warning.
