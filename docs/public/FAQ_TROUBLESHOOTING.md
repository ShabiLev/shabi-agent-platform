# FAQ and troubleshooting (PUBLIC PREVIEW, v0.4.0-preview.1 / 0.4.0rc1)

## FAQ
**Is this a stable release?** No. It is a public preview. The full production gate (`shabi release-gate`) is not passed, and many capabilities are not live-verified.

**How do I install it?** From source only: `git clone https://github.com/ShabiLev/shabi-agent-platform`, create a virtual environment, `python -m pip install -e .`. There is no PyPI package, Homebrew formula or Docker image.

**What gets installed or written?** A Python package inside your virtual environment, and a folder you cloned. Your project gets one file, `.shabi/project.yaml`, only when you run `shabi init --apply`. Mission Control keeps state in a per-user directory (or `$SHABI_MC_HOME`).

**Does it send my code anywhere?** Planning, validation and Mission Control are designed to run locally. A harness or model provider you connect may send prompts and code under its own policy. Optional network features must be switched on explicitly. This is design intent, not an audited guarantee.

**Do I need a paid model?** Not for planning, validation or Mission Control. Real AI execution needs a harness you provide, is disabled by default, and consumes your quota.

**Which AI tools work?** Claude Code and Codex have config-surface support (`PARTIAL_CONFIG_ONLY`); no live session has been verified. Run `shabi harness-matrix` for the current state. See [SUPPORT_MATRIX.md](SUPPORT_MATRIX.md).

**Does it save tokens or money?** No such claim is made; nothing has been measured.

**How do I update or roll back?** Check out the revision you want (`git checkout <revision>`) and reinstall with `python -m pip install -e .`. Update the `platform.version` pin in your `.shabi/project.yaml`. `shabi migrate` is a dry run unless you add `--apply`. See `docs/MIGRATION_AND_ROLLBACK.md`.

**What is the licence?** Apache-2.0 (see `LICENSE` and `NOTICE`). The vendored accessibility test asset (axe-core) is MPL-2.0 and keeps its own licence files.

**How do I report a problem?** Open an issue at `https://github.com/ShabiLev/shabi-agent-platform/issues` with a reproducible example. Security problems: privately, see `SECURITY.md`.

## Troubleshooting
| Symptom | Cause and fix |
|---|---|
| `shabi doctor` says READY WITH WARNINGS | normal: it warns about tools you have not installed (for example docker, newman, postman, codeql). Warnings are not failures |
| `shabi doctor` lists a harness as VERIFIED with a version | that only means an installed version was read; native verification is still `0 fully verified` |
| `shabi quickstart` or `shabi run plan.json` ends in PLAN_ONLY | correct: no provider is connected, so nothing is executed or verified |
| `ERROR: No .shabi/project.yaml found in this directory or its parents.` | run the command inside a project that has been through `shabi init --apply` |
| `shabi plan fix the test` fails with `unrecognized arguments` | quote the task: `shabi plan "fix the test"` |
| `shabi packs` asks for an action | use `shabi packs list` |
| an upload-egress check refuses a large photo or other binary file with "secret-shaped value(s)" | known false positive of a fail-closed check: the scanner reads image and binary bytes as text, and a short query-parameter pattern (for example `;sv=`) can match random bytes. Measured on random-pixel JPEGs of about 8 MB: 1 of 60 refused (about 1 to 2%). It refuses rather than allows, and it was not loosened. Re-save or re-export the file, or send it by another channel you trust |
| Harness shows NOT_VERIFIED with "resolved to a .bat/.cmd shim" | on Windows an npm-installed CLI is a `.cmd` shim; the probe refuses to execute shims. Use `shabi native-verify <harness>` to read the version from the package |
| `--accept-untrusted-code` is required | an agent provider or an untrusted repository runs arbitrary code as you; use an isolated environment and a throwaway copy |
| Mission Control port in use | `shabi mission-control serve --demo --port <other>`; it binds `127.0.0.1` only |
| Some tests are skipped on Windows (symlinks, POSIX modes) | expected; they need Linux or the symlink privilege |
| pytest prints no summary line | the project configures quiet output; check the exit code (`0` means all passed) |
