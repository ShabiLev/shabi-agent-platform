# Author verification log (2026-12-01): NOT participant results

Environment: Windows 11, Python 3.13.13, fresh virtual environment, editable install of the working tree (`python -m pip install -e .`, package `shabi-agent-platform 0.4.0rc1`), `pytest` installed. Per-user state redirected to a short scratch folder through `LOCALAPPDATA` so the author's real state was not touched. No model, account or network service was used by the commands under test (pip downloaded `pytest` and build dependencies from the public index). One person ran this once; it proves the commands work on this machine, not that a newcomer will succeed.

| # | Command | Observed result |
|---|---|---|
| 1 | `pip install -e .` then `pip show shabi-agent-platform` | `Version: 0.4.0rc1` |
| 2 | `shabi doctor` | `Overall: READY WITH WARNINGS` (warnings: tools not installed) |
| 3 | `shabi quickstart` | `PLAN_ONLY: no provider is connected, so no task was executed or verified. Nothing was written to your project.` |
| 4 | `python -m pytest -q -p no:cacheprovider` in the sample copy | `1 failed` (`assert -1 == 3`) |
| 5 | `shabi init`, `shabi init --apply`, `shabi validate` | dry run text; `status: created`; `PASS` |
| 6 | `shabi plan "fix the failing add() test"` | Classification bug-fix, Risk low, Workflow bug-fix, team `senior-qa`, `shabi-conductor`, 7 gates, `enforcement=PLAN_TIME_ONLY` |
| 7 | `shabi run plan1.json --repo .` (dry run) | `"status": "PLAN_ONLY"` |
| 8 | `shabi run ... --execute` on an untrusted repository | `BLOCKED_BY_POLICY`, `ran: false`, nothing run |
| 9 | `shabi trust add .` (clean tree), `shabi run plan1.json --repo . --execute` with the bug present | `"status": "FAILED"`, task `failed`, `ran: true` |
| 10 | fix `calc.py`, commit, `shabi trust add .`, new plan id, `--execute` | `"status": "EXECUTED_VERIFIED"`, task `verified`, sandbox `changed_files: []` |
| 11 | `shabi mission-control status` | one project, `freshness=LIVE`, `tasks=1`, `events=6` |
| 12 | `shabi mission-control serve --port 8765`, `curl http://127.0.0.1:8765/` | `HTTP 200` |
| 13 | `shabi trust remove .`; `shabi trust list`; `pip uninstall -y shabi-agent-platform`; delete the per-user state folder; delete `.shabi` | `removed`; `[]`; `Successfully uninstalled shabi-agent-platform-0.4.0rc1`; the state folder held `keys`, `mission-control`, `state`; the scratch Git tree showed only the deleted `.shabi` file |

## Defects and surprises found while verifying
1. FIXED in the tree during the run (by the maintainers, outside this kit): `shabi init --apply` wrote `platform.version: 0.4.0` while the package is `0.4.0rc1`, so `shabi validate` failed, and the project schema rejected `0.4.0rc1`. After the fix (`initdetect.py` reads `VERSION`; `schemas/project.schema.json` accepts an `a|b|rc` suffix) the replay above passes `validate`. Add a regression check if one is not already present.
2. OPEN: with `LOCALAPPDATA` redirected to a deeply nested folder, `shabi run --execute` failed in the sandbox step with a Git `Filename too long` error. The default per-user path worked. Listed in `KNOWN_LIMITATIONS.md`.
3. BEHAVIOUR: a failed task is terminal for its plan id (re-running prints `ran: false`); a first attempt to mark the task with the TDD fields (`tdd_phase`, `test_id`) produced `FAILED` with `tdd_validation INVALID` (`BASE_EQUALS_TARGET`, `MISSING_RED`, `MISSING_COUNTS`) because the code change was made outside the plan. The tutorial plan therefore declares only a plain `green_run` command. This is the platform correctly refusing weak TDD evidence, but a beginner may find it confusing; consider a clearer message.
4. SIDE EFFECT: the author's earlier runs against the real per-user folder created entries (trust record, run state, a Mission Control project). They were removed by hand, including one trust record edited out of `trust.json`. A `shabi` command that forgets a project (state and Mission Control) would make beta cleanup safer.

Not tested: Linux, macOS, Python 3.11, a real newcomer, any AI harness, the `--isolation` backend, a long-lived Mission Control session.
