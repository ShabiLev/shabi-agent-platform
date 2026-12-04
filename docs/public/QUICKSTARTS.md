# Quickstarts

Step-by-step guides to install the platform and connect a project. They match the [website guides](https://shabilev.github.io/shabi-agent-platform/installation.html) and the commands were run against the released preview, v0.4.0-preview.1 (package 0.4.0rc1). Replace `<project>` with the folder of your own project.

> This is a public preview. The platform plans and checks work locally; it does not run live sessions inside an AI coding tool, and no AI assistant is verified in a live session. See the limitations at the end.

## 1. Install

You need Git and Python 3.11 or newer. Install the released tag from source (there is no PyPI package yet).

```bash
git clone --branch v0.4.0-preview.1 --depth 1 https://github.com/ShabiLev/shabi-agent-platform.git shabi-agent-platform
cd shabi-agent-platform
python -m venv .venv
source .venv/bin/activate          # Windows Git Bash: source .venv/Scripts/activate ; PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e .
shabi --help
shabi doctor                       # "READY WITH WARNINGS" is normal when optional tools are not installed
shabi audit                        # ends: PASS: all registries and cross-references are valid
```

Uninstall: `python -m pip uninstall shabi-agent-platform`, then delete the folder.

## 2. Connect a project (no AI assistant needed)

Nothing is written to your project until you add `--apply`.

```bash
shabi quickstart <project>                 # a rehearsal: shows a plan, writes nothing, ends with PLAN_ONLY
shabi init <project>                       # preview what would be created
shabi init <project> --apply               # writes <project>/.shabi/project.yaml (never overwrites)
cd <project>
shabi validate                             # expect PASS
shabi plan "fix the failing add test in src/calc.py"
shabi profile "fix a typo in the readme"   # how much checking a task needs: FAST, STANDARD, DEEP or CRITICAL
shabi quickstart . --write-plan plan.json
shabi run plan.json                        # a dry run: PLAN_ONLY, nothing executed
```

Undo: delete `<project>/.shabi/` and `plan.json`.

The [first-project guide](https://shabilev.github.io/shabi-agent-platform/first-project.html) generates these commands for your project type and shell, with copy buttons.

## 3. See your work in Mission Control

```bash
shabi mission-control serve --demo         # a demo dashboard at http://127.0.0.1:8765 (stop with Ctrl+C)
```

To register your own project and export a report, follow the [Mission Control guide](https://shabilev.github.io/shabi-agent-platform/mission-control.html).

## 4. Use it with Claude Code or Codex (configuration support only)

The platform can write its skills as files your assistant can read. Preview first, apply, inspect, then roll back if you want.

```bash
shabi sync claude <project>                # preview: lists the files that would be created under .claude/skills
shabi sync claude <project> --apply        # writes them and keeps a backup
git -C <project> status                    # see exactly what appeared
shabi sync claude <project> --rollback     # undo
```

For Codex use `shabi sync codex <project>` (files go under `.codex/skills`). For any other assistant, `shabi sync generic <project> --apply` writes `.shabi/adapters/generic/commands.json`, a plain list of the platform's commands.

Syncing only provides files. It does not start the assistant, and it does not make the assistant run work under the platform's gates. To check what the platform sees of an installed assistant: `shabi native-verify claude --json` (it reports the installed version; `live_session: NOT_EXECUTED`).

## 5. Real execution (advanced, optional)

Executing a plan needs a provider you enable yourself, the explicit `--execute` flag and, for AI providers, your own account and usage. It runs commands as you, so use a throwaway copy of a repository and read [docs/EXECUTION_RUNTIME.md](../EXECUTION_RUNTIME.md) first. The built-in `local_command` provider is a deterministic reference, not an AI agent. A full `--execute` run is not part of these quickstarts.

## 6. A sample project to try

```bash
python scripts/make_fixture.py <empty-dir>            # a tiny repository with a failing test, plus plan.json
shabi run <empty-dir>/plan.json --repo <empty-dir>/repo          # a dry run: PLAN_ONLY
```

## Limitations that matter here

- Gemini CLI has an adapter that was never run. Copilot, Cursor, OpenCode and Windsurf are not connected. Run `shabi harness-matrix` for the current state.
- `shabi generate-commands` writes command reference files into the platform checkout; it is instructions only.
- Tested on Windows 11 and, in CI, Ubuntu; macOS and Python 3.11 are untested.

## If something fails

See [FAQ_TROUBLESHOOTING.md](FAQ_TROUBLESHOOTING.md), ask in [Discussions](https://github.com/ShabiLev/shabi-agent-platform/discussions) or open an [issue](https://github.com/ShabiLev/shabi-agent-platform/issues).
