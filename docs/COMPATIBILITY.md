# Compatibility and support matrix

What is supported, what has been tested, and by whom. "Tested" means a recorded run in this repository; everything else
is untested. Nothing here is a certification. The harness table is generated from code in
[`HARNESS_SUPPORT.md`](HARNESS_SUPPORT.md) (`shabi harness-matrix`).

## Operating systems and Python

| Platform | Python | Status | Evidence |
|---|---|---|---|
| Windows 11 (AMD64) | 3.13 | Tested locally by the maintainer: targeted suites, wheel build, clean install from wheel into a fresh virtualenv | `docs/release/v0.4.0/evidence/clean-install-windows.json` (measured by `tests/test_clean_install.py`) |
| Windows (CI) | 3.12 | Configured in CI on every push; hosted CI is currently **blocked by account billing (B6)**, so no hosted result exists for the current head: NOT_VERIFIED | `.github/workflows/quality.yml` |
| Linux (Ubuntu, CI) | 3.12 | Configured in CI (tests, audit, security scan, clean install). **NOT_VERIFIED**: never run locally and hosted CI is blocked (B6); a Linux evidence file would be produced by CI | `.github/workflows/quality.yml` |
| macOS | any | Unsupported / untested (no CI job, no evidence) | none |
| Python below 3.11 | | Unsupported (`requires-python >=3.11`) | `pyproject.toml` |

Windows specifics that are implemented and tested: Job Object process containment, refusal of `.cmd`/`.bat` shims
(npm-installed CLIs cannot be run by the execution runtime), console UTF-8 handling for Hebrew output, junction handling in
sandbox removal. POSIX specifics: process-group containment (a `setsid` descendant escapes), `dir_fd`-relative removal.

### Browsers (Mission Control suite, local run on Windows 11)

| Browser | Version | Result | Evidence |
|---|---|---|---|
| Chromium | 151 | passes locally (87 passed, 0 skipped in the recorded run) | `docs/release/v0.4.0/evidence/mission-control-browser.json` |
| Firefox | 153 | passes locally (42/42 Mission Control tests) | `docs/MISSION_CONTROL.md` engine matrix |
| WebKit | 26.5 (Playwright build) | passes locally (42/42 Mission Control tests) | `docs/MISSION_CONTROL.md` engine matrix |

Hosted-CI confirmation of the three-browser matrix is NOT_VERIFIED (B6). The artifact browser tests and the scenario runner are
Chromium-only by design. The release gate blocks when functional UI files changed without passing browser evidence.

### MCP protocol revision

The platform contains no MCP client/server. The latest MCP specification revision checked is 2026-07-28 (retrieved 2026-11-29, see
[`release/v0.4.0/intake/mcp-spec.md`](release/v0.4.0/intake/mcp-spec.md)); compatibility of any MCP tool is established per tool by a
pinned MCP Inspector run, which has not happened (NOT_VERIFIED, B1).

## Required and optional dependencies

Runtime: PyYAML, jsonschema, cryptography (ranges in `pyproject.toml`). Optional extras: `dev` (pytest, coverage,
xdist), `artifacts` (exact pins: DOCX/XLSX/PPTX/PDF libraries), `browser` (`playwright==1.62.0` and Pillow; Chromium is
installed separately). Exact installed versions and licenses: [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md). External
tools (Docker, Postman, Node, ...) are optional and detected by `shabi doctor`; missing ones are warnings.

## Harness support

Native verification levels (from `tests/native/<harness>/evidence.yaml`, computed by `readiness.py`):

* `VERIFIED`: a live native session ran and passed. **No harness has this.**
* `PARTIAL_CONFIG_ONLY`: the installed version's CLI surface and the names our adapters generate were checked with safe
  `--version`/`--help`/listing probes and static scans; **no live session ran** and it counts for nothing toward the public
  launch claim.
* `NOT_VERIFIED`: no evidence either way.

| Harness | Adapter | native_verification | Tested version (config surface only) |
|---|---|---|---|
| Claude Code | yes | `PARTIAL_CONFIG_ONLY` | 2.1.226 |
| Codex | yes | `PARTIAL_CONFIG_ONLY` | 0.143.0 |
| Copilot, Cursor, Gemini CLI, OpenCode, Windsurf | no (`NOT_CONNECTED`) | `NOT_VERIFIED` | none |
| Generic export | Markdown/reference export | not applicable | none |

Public launch requires three harnesses fully verified; 0 are. The third harness is a `BLOCKED_EXTERNAL` item
(`P1-K-04`; see [`release/v0.4.0/BLOCKED_EXTERNAL.md`](release/v0.4.0/BLOCKED_EXTERNAL.md)). Markdown export and contract fixtures are not
native verification. Refresh the matrix with `shabi harness-matrix` and `shabi native-verify`.

## Execution providers

| Provider | Status |
|---|---|
| `local_command` | Real, deterministic, enabled. Not an AI agent. |
| `claude_code`, `codex` | Disabled by default; contract-tested against a fake executable only; `NOT_VERIFIED` until a live verification is recorded; paid model use needs explicit opt-in |
| Container isolation (docker/podman) | `NOT_CONNECTED` on the validation host; contract-tested against a fake engine only |

## Project adapter schema

`schemaVersion` 1, 2 and 3 validate; v3 is current ([`PROJECT_PROFILES.md`](PROJECT_PROFILES.md)). `shabi migrate` upgrades.

## Languages

Hebrew RTL is supported in generated artifacts (DOCX/PDF/HTML), Mission Control (RTL layout tested in Chromium) and the
Hebrew guides. Hebrew UI strings in Mission Control were written by the implementer and have not been reviewed by a native
speaker. The documentation is English-first; Hebrew onboarding is in [`START_HERE_HE.md`](START_HERE_HE.md).
