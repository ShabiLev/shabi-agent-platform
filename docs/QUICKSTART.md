# Quickstart

Goal: from a fresh clone to a first successful, honest result in a few minutes, using only the offline core (no paid
service, no network after installing). Every command below exists in [`CLI_REFERENCE.md`](CLI_REFERENCE.md). The same
flow runs in `tests/test_w3_onboarding.py` and, from an installed wheel in a fresh virtualenv, in `tests/test_clean_install.py`.
No time or success-rate claim is made here: the five-minute target in the specification has not been measured on clean machines.

## 1. Install

```bash
python -m venv .venv
# Windows PowerShell:  .\.venv\Scripts\Activate.ps1      macOS/Linux:  source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Requires Python 3.11 or newer. Installing changes nothing outside the virtual environment.

## 2. Check the platform

```bash
shabi doctor        # exit 0 unless something required is broken; missing optional tools are warnings
shabi audit         # must end with: PASS: all registries and cross-references are valid
```

`READY WITH WARNINGS` is normal on a machine without Docker, Postman, CodeQL and similar tools: they are optional.

## 3. Rehearse on your project (writes nothing)

```bash
shabi quickstart <PROJECT_ROOT>
```

Expected shape of the output: `init create`, `doctor READY WITH WARNINGS` (or `READY`), `plan_only PLAN_ONLY`, then next
steps. `PLAN_ONLY` is the honest result: no provider executed anything and nothing was verified.

## 4. Connect the project

```bash
shabi init <PROJECT_ROOT>                 # preview of .shabi/project.yaml (dry run)
shabi init <PROJECT_ROOT> --apply         # writes it; never overwrites an existing file
cd <PROJECT_ROOT>
shabi validate
shabi project
shabi plan "add a unit test for the add function"
```

Options: `--profile corporate|private`, `--classification LEVEL` (can keep or tighten the default `CONFIDENTIAL`, never
loosen it), `--packs software-engineering` (domain packs from `shabi packs`), `--guided` (plain-language explanation).

## 5. Save and dry-run a plan

```bash
shabi quickstart <PROJECT_ROOT> --write-plan plan.json
shabi run plan.json                       # dry run: PLAN_ONLY
```

`shabi run plan.json --execute --repo <PROJECT_ROOT>` really executes through the provider in a sandbox clone, but a
result is `EXECUTED_VERIFIED` only for a repository you explicitly trusted (`shabi trust add <repo>`); otherwise it ends
as `EXECUTED_UNISOLATED` (exit code 3). Read [`EXECUTION_RUNTIME.md`](EXECUTION_RUNTIME.md) before using `--execute`.

## 6. Look around

```bash
shabi agents && shabi skills && shabi tools && shabi workflows
shabi broker "analyse the API"            # which tools would be allowed, deferred or denied, and why
shabi profile "fix a typo in the readme"  # FAST / STANDARD / DEEP / CRITICAL
shabi mission-control serve --demo        # local dashboard on 127.0.0.1 with clearly labelled DEMO data
shabi harness-matrix                      # what is and is not verified per harness
shabi release-gate                        # preliminary release readiness (never a GO); lists every blocker
```

## Optional extras

```bash
python -m pip install -e ".[artifacts]"   # DOCX/XLSX/PPTX/PDF production and validation
python -m pip install -e ".[browser]" && python -m playwright install chromium   # real-browser checks
```

## Uninstall

`python -m pip uninstall shabi-agent-platform`. Per-user state (keys, run state, dashboards) is not removed by pip; see
[`MIGRATION_AND_ROLLBACK.md`](MIGRATION_AND_ROLLBACK.md). Problems: [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md). No coding background: [`GUIDED_START.md`](GUIDED_START.md).
