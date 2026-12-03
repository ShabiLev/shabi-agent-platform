# Support matrix (PUBLIC PREVIEW, v0.4.0-preview.1 / 0.4.0rc1)

Sources: `shabi harness-matrix` (run 2026-12-01), `shabi doctor`, `docs/COMPATIBILITY.md`, `the maintainer's private claim ledger`. "Tested" means a recorded run; everything else is untested. This is not a certification. **Nothing is live-verified.**

Verification levels used here: `VERIFIED` (a live native session ran and passed; none has), `PARTIAL_CONFIG_ONLY` (installed version and generated names checked with safe probes; no live session), `NOT_VERIFIED`, `NOT_CONNECTED` (no adapter), `EXPORT_ONLY`.

## Operating systems and Python
| Platform | Python | Level | Evidence |
|---|---|---|---|
| Windows 11 (AMD64) | 3.13.13 | tested locally: editable install into a fresh venv, CLI commands and Mission Control demo run on 2026-12-01 | this document; local suite 7203 passed, 0 failed, 26 skipped |
| Windows (hosted CI, windows-latest) | 3.12 | CI green (regression, clean install, browsers) at `e8ccd40`; not yet on the version-staged candidate | `the maintainer's private claim ledger` row 8 |
| Linux (hosted CI, ubuntu-latest) | 3.12 | CI green at the same commits; never run locally by the maintainer | same |
| macOS | any | untested, unsupported | none |
| Python 3.11 | | declared minimum (`requires-python >=3.11`), not tested | `pyproject.toml` |

Not independently reviewed: CI results are a consistency check, not an audit.

## AI environments (from `shabi harness-matrix`)
| Harness | native verification | skills | commands | hooks/events | tool policy | delegation | state | checkpoints |
|---|---|---|---|---|---|---|---|---|
| Claude Code | PARTIAL_CONFIG_ONLY | PARTIAL | INSTRUCTION_BACKED | PARTIAL | INSTRUCTION_BACKED | NOT_VERIFIED | PARTIAL | INSTRUCTION_BACKED |
| Codex | PARTIAL_CONFIG_ONLY | PARTIAL | INSTRUCTION_BACKED | PARTIAL | INSTRUCTION_BACKED | NOT_VERIFIED | PARTIAL | INSTRUCTION_BACKED |
| Gemini CLI | not verified (adapter never run) | PARTIAL | INSTRUCTION_BACKED | PARTIAL | INSTRUCTION_BACKED | NOT_VERIFIED | PARTIAL | INSTRUCTION_BACKED |
| Copilot, Cursor, OpenCode, Windsurf | not verified | NOT_CONNECTED | NOT_CONNECTED | NOT_CONNECTED | NOT_CONNECTED | NOT_CONNECTED | NOT_CONNECTED | NOT_CONNECTED |
| Generic export | not applicable | EXPORT_ONLY | INSTRUCTION_BACKED | UNSUPPORTED | EXPORT_ONLY | UNSUPPORTED | UNSUPPORTED | INSTRUCTION_BACKED |

`INSTRUCTION_BACKED` means the behaviour is written as instructions for the assistant, not enforced by the platform. 0 of 8 harnesses are natively verified. On the maintainer's machine the config-surface probes read Claude Code 2.1.226 and Codex 0.143.0 (versions as recorded in `docs/COMPATIBILITY.md`).

## Execution providers (from `shabi doctor`, 2026-12-01)
| Provider | Status |
|---|---|
| `local_command` | CONNECTED; deterministic reference, not an AI agent |
| `claude_code`, `codex`, `gemini_cli` | NOT_CONNECTED: disabled in `config/execution.yaml` (opt-in, paid-model use). Contract-tested against a fake executable only |
| container isolation (docker, podman) | NOT_CONNECTED: disabled; tested against fake engines only |
| model gateway | disabled by default; tested against a local fake server only |

## Features
| Feature | Level |
|---|---|
| Registries, `shabi audit`, Conductor classification and `shabi plan` | works offline; run on 2026-12-01; covered by the test suite |
| `shabi quickstart`, `shabi init`, `shabi validate` | work; `init` pins the installed version (0.4.0rc1) and `validate` passes (checked 2026-12-01) |
| `shabi run` dry run | works (PLAN_ONLY) |
| `shabi run --execute` with `local_command` | implemented; not run for this document |
| Verified status from agent providers | not available: self-reported, no live run |
| Mission Control (`serve --demo`, `register`, `report`) | works on recorded and demo data; real-browser tests on Chromium, Firefox and WebKit with fixture data; no live harness has fed it |
| Isolation, model gateway, native enforcement, Gemini CLI | experimental; not live-verified |
| Advanced context compression, third-party tool pilots | experimental or unverified; no saving claimed |
| Hebrew right-to-left (artifacts, Mission Control) | implemented; Hebrew UI strings not reviewed by a native speaker |
| Accessibility | no screen-reader or accessibility certification claimed |
| Benchmarks | none measured |

## Optional tools
`shabi doctor` on the maintainer machine warned that codeql, docker, newman, postman and sbom tooling were not installed. These are optional; the offline core does not need them.
