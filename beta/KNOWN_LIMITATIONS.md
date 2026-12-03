# Known limitations (preview v0.4.0-preview.1 / 0.4.0rc1)

Sources: `docs/public/SUPPORT_MATRIX.md`, `docs/public/RELEASE_NOTES_v0.4.0-preview.1.md`, `docs/release/v0.4.0/PUBLIC_PREVIEW_ASSESSMENT.md`, and the author run in `VERIFICATION_LOG.md`.

## Not verified or not available
- No AI coding tool has been verified live. Claude Code and Codex are `PARTIAL_CONFIG_ONLY` (configuration surface and installed-version probes only; no live session). A Gemini CLI adapter exists and was never run. 0 of 8 harnesses are natively verified. Do not enable those providers in the beta.
- Container isolation (`--isolation`) was only run against fake engines. The model gateway client was only run against a local fake server. Both are disabled by default and are not live-verified.
- The only execution provider that runs in the beta is `local_command`, a deterministic reference provider that runs declared commands. It is not an AI agent. Results from it are your own attestation (`trust_summary`), not proof against tampering.
- Mission Control has been tested in real browsers on fixture data; it has not been fed by a live AI session.
- No benchmark has been measured. No token, cost or time saving is claimed or should be assumed.
- No security, accessibility or screen-reader certification exists. Secret detection and role matching are heuristic.
- Platforms: Windows 11 with Python 3.13 was exercised locally. Hosted CI ran Ubuntu and Windows with Python 3.12 on earlier commits, not yet on the exported beta revision. macOS and Python 3.11 are untested.
- Install is from source only.
- Licence: Apache-2.0 (see `LICENSE` and `NOTICE`).

## Behaviours that surprise people
- `shabi run --execute` refuses a repository you have not trusted (`BLOCKED_BY_POLICY`). `shabi trust add` needs a clean Git tree with no ignored files; renew it after every commit.
- A failed task is final for its plan id; use a new plan id after you fix the code (`make_plan.py <repo> <out> <plan-id>`).
- `shabi doctor` says `READY WITH WARNINGS` when optional tools are not installed. That is normal.
- On Windows, run state lives under `%LOCALAPPDATA%\shabi\state\<id>\sandboxes\...`. A very long profile or working path can make the sandbox clone fail with a Git `Filename too long` error. Observed once in the author run when `%LOCALAPPDATA%` was redirected to a deeply nested folder; the default short path worked. Workaround: shorter path or `git config --global core.longpaths true` (the workaround was not tested).
- Some tests in the platform's own suite are skipped on Windows (symlinks, POSIX modes); expected.
- The upload-egress check can refuse a large binary or image file ("secret-shaped value(s)") by chance (about 1 to 2% of random-pixel JPEGs of about 8 MB in a 60-sample measurement). It fails closed and was not loosened.

## Found during kit verification
- `shabi init --apply` initially wrote `platform.version: 0.4.0` while the installed package is `0.4.0rc1`, so `shabi validate` failed on a fresh project. This was fixed in the source tree during the author run (the replay recorded in `VERIFICATION_LOG.md` passes). If your checkout is older and `validate` reports a pin mismatch, report it as a defect.
