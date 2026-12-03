# Developer quickstarts (PUBLIC PREVIEW, v0.4.0-preview.1 / package 0.4.0rc1)

Every command in sections 0 and 1 was run on 2026-12-01 on Windows 11 with Python 3.13.13, in a fresh virtual environment with an editable install from a local checkout. Commands in section 2 and 3 are marked as not run. Nothing here claims live verification of any AI harness. `https://github.com/ShabiLev/shabi-agent-platform` is a placeholder (the public repository does not exist yet) and `<project>` is your own repository.

## 0. Install (from source; no PyPI package exists)
```bash
git clone https://github.com/ShabiLev/shabi-agent-platform shabi-agent-platform
cd shabi-agent-platform
python -m venv .venv
source .venv/bin/activate          # Windows Git Bash: source .venv/Scripts/activate
python -m pip install -e .
shabi --help
shabi doctor                       # expect "Overall: READY WITH WARNINGS"; warnings about tools you did not install are normal
shabi audit                        # expect "PASS: all registries and cross-references are valid"
```

## 1. Any project, no AI harness needed (offline)
```bash
shabi quickstart <project>                 # rehearsal; writes nothing; ends with PLAN_ONLY
shabi init <project>                       # preview
shabi init <project> --apply               # writes <project>/.shabi/project.yaml (never overwrites)
cd <project>
```
```bash
shabi validate
shabi project
shabi plan "fix the failing add test in src/calc.py"
shabi profile "fix a typo in the readme"   # FAST / STANDARD / DEEP / CRITICAL
shabi broker "analyse the API"             # which tools would be allowed, deferred or denied
shabi quickstart . --write-plan plan.json
shabi run plan.json                        # PLAN_ONLY: nothing executed or verified
shabi mission-control serve --demo         # http://127.0.0.1:8765/ with a DEMO banner; stops with Ctrl+C
```
Rollback: delete `<project>/.shabi/` and `plan.json`; `python -m pip uninstall shabi-agent-platform`.

## 2. Claude Code or Codex (config-surface support only; live use NOT verified)
Run on 2026-12-01: `shabi native-verify claude --json` (exits 0; reports the installed version and `live_session: NOT_EXECUTED`). Install and sign in to the harness yourself; the platform never reads your credentials.

Not run for this document: enabling the harness provider (`enabled: true` in `config/execution.yaml`, keep that change out of commits) and `shabi run plan.json --repo <project> --execute --provider <name> --allow-paid-model-usage --accept-untrusted-code`. This runs arbitrary code as you, consumes your paid quota, and results are self-reported. Use a throwaway copy of a repository, and read `docs/EXECUTION_RUNTIME.md` first.

## 3. Gemini CLI, Copilot, Cursor, OpenCode, Windsurf
Gemini CLI: an adapter exists, written from public documentation and never run; its provider is disabled. The others: `NOT_CONNECTED`. Check `shabi harness-matrix` for the current state. Command references for other assistants can be generated with `shabi generate-commands` (not run for this document; it writes files into the platform checkout; instructions only, no enforcement).

## 4. Synthetic fixture (no real project)
```bash
python scripts/make_fixture.py <empty-dir>            # a tiny repo with a failing test, plus plan.json
shabi run <empty-dir>/plan.json --repo <empty-dir>/repo          # run on 2026-12-01: PLAN_ONLY
```
The `local_command` provider is a deterministic reference, not an AI agent. A full `--execute` run was not performed for this document.

## If something fails
See [FAQ_TROUBLESHOOTING.md](FAQ_TROUBLESHOOTING.md).
