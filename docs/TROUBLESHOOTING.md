# Troubleshooting

## `shabi audit` reports a broken reference

```text
FAIL: registry validation errors found
  - agents.<id>: references unknown skill '<skill-id>'
```

The referenced id doesn't exist in the corresponding registry. Either fix the typo in
the referencing file, or add the missing resource + registry entry
(`docs/CONTRIBUTING_CAPABILITIES.md`).

## `shabi validate` fails with "platform.version is pinned to X, but local platform is Y"

The project adapter's `platform.version` doesn't match this repo's `VERSION` file. Update
the project adapter's pinned version once you've confirmed the newer platform version is
compatible with that project.

## A new Agent/Skill isn't showing up in `shabi plan`

Checklist:
1. Is it registered in `agents/registry.yaml` / `skills/registry.yaml`?
2. Does a rule in `conductor/routing-rules.yaml` actually add it (`add_agents` /
   `add_skills`), and does that rule's `when_any` tag get produced by
   `conductor/task-taxonomy.yaml` for your task wording?
3. Run `shabi audit` first -- if the registry itself is broken, routing silently has
   nothing valid to add.

## `pytest` fails on `test_config_driven.py` after a runtime change

That test is the platform's core guarantee: a synthetic agent/skill/routing-rule fixture
must be discovered with zero changes to `src/shabi_platform/*.py`. If it fails after a
runtime change, you likely reintroduced a hard-coded assumption (a specific id checked by
name) into `registry.py`, `classify.py`, or `routing.py`.

## CI is red

Follow `workflows/ci-failure-recovery.yaml`: read the failing step's log first, classify
infra-flake vs. real regression vs. environment mismatch (Windows vs. Linux path
handling is the most common one in this repo), fix the root cause, run the targeted test
locally, then the full suite, then push. Never skip hooks or bypass the required check to
force a merge.

## Windows-specific path issues

`platform_root()` resolves via `Path(__file__).resolve().parents[2]`, which is
OS-agnostic. If you hard-code a path anywhere, use `pathlib.Path` joins, not string
concatenation with `/` or `\` literals, and avoid assuming a Unix-only separator.

## `shabi resume` returns `BLOCKED`

The saved Git HEAD, worktree fingerprint, availability, or age differs. Inspect
`staleReasons`, re-run verification, and create a fresh checkpoint. `--allow-stale`
recovers bounded context but does not refresh old evidence.

## `shabi verify` returns `NOT_VERIFIED`

No trusted check resolved, an executable is missing, a marker is absent, or a check timed
out. Configure only `verification.enabledChecks`; command/argv fields are rejected.

## `shabi sync` refuses an existing file

The file is unowned or a managed file changed outside Shabi. Preserve it, inspect dry-run,
or choose another target. Do not bypass ownership checks.

## A learning candidate will not promote

There is no force mode. Exact content hash, six gates, and three independent approvals must
match. Success is `STAGED` with `active: false`; activation is a separate registry change.

## `pip install` or `python -m build` fails with a network error

The declared dependencies (and the build backend, for `python -m build`) come from PyPI. Retry with network access, or install into an environment that
already has them. `tests/test_clean_install.py` skips (and in CI fails) when PyPI is unreachable; it never fakes success.

## `shabi doctor` says `READY WITH WARNINGS`

Warnings for optional tools (`docker`, `postman`, `codeql`, ...) and for a missing `.shabi/project.yaml` (run `shabi init <PROJECT_ROOT> --apply`)
are expected. `NOT READY` lists failures; fix those first. `shabi doctor --json` gives the full machine-readable report and `--no-probe` skips harness `--version` probes.

## `shabi run --execute` ends as `EXECUTED_UNISOLATED` (exit code 3)

The checks passed, but the repository is not operator-trusted, so the result is self-reported by the target code and is deliberately not "verified". Review the
code, make the work tree clean (including untracked and ignored files), then `shabi trust add <repo>` and re-run. See [`EXECUTION_RUNTIME.md`](EXECUTION_RUNTIME.md).

## `shabi run` reports `NOT_CONNECTED`, or a provider is `NOT_VERIFIED`

No provider is enabled and connected (the harness providers are disabled by default and need a recorded live verification), or the requested isolation backend (docker/podman)
is not installed. Nothing ran. `shabi providers` shows each status and reason.

## `shabi run` refuses the repository

The source work tree is dirty, or its local git configuration or attributes define filters, hooks, includes, aliases or similar executable settings. These are refused on
purpose. Commit or stash changes; remove the setting only if you understand it. Git-lfs repositories are unsupported.

## `shabi sbom` or `shabi readiness` flags licenses or personal data

These are inventories and heuristics that point a human at something to review; they make no legal conclusion. Items with `NOASSERTION` are unverified, not permissive.
`shabi readiness` never changes anything; the repository stays private.

## Hebrew text looks garbled or reversed in the terminal

See the Hebrew notes in [`GUIDED_START.md`](GUIDED_START.md). The CLI emits UTF-8; the terminal font and right-to-left handling decide the display.

## Mission Control will not bind to a network address

By design it binds `127.0.0.1` only; `--allow-remote` is required for anything else and reads are then unauthenticated. Keep it on loopback.

## Docs-consistency or generated-file tests fail

Regenerate, do not hand-edit: `python -m shabi_platform.docs_gen --write` (CLI reference and README overview), `shabi generate-commands` (`COMMAND_REFERENCE.md`),
`shabi sbom` (SBOM and licenses), `shabi backlog report --markdown` redirected to `docs/release/v0.4.0/TRACEABILITY.md` (traceability).

## `shabi release-gate` reports `UI_CHANGES_WITHOUT_BROWSER_EVIDENCE`

Functional UI files (html/css/js/jsx/tsx/vue/svelte outside tests, docs, examples and vendored paths) changed against `main`, and no
passing browser evidence (`docs/release/v0.4.0/evidence/*browser*.json`, `failed == 0`) was recorded at a SHA that includes the last UI
change. Run the browser suite (`python -m pytest tests/browser --browser-name chromium`), commit the refreshed evidence file, and re-run the gate.
It is reported NOT VERIFIED, never guessed.

## Hosted CI cannot start (billing)

Hosted GitHub Actions is blocked for this repository by an account billing problem (category B6, see `release/v0.4.0/BLOCKED_EXTERNAL.md`). That is
an operator action, not a code failure: Linux and hosted Windows results are NOT_VERIFIED until it is cleared. The optional
`optional-pilot-network-checks` job runs only on manual `workflow_dispatch` and is never a required check.
