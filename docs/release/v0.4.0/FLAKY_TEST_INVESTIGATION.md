# Flaky test investigation (round 15)

Scope: the two failures observed in full-suite runs at the round-14 candidate. No assertion was weakened, skipped, xfailed or retried to green.

## 1. `tests/browser/test_artifact_browser.py::test_evidence_files_are_hash_recorded_and_match` (ROOT-CAUSED, FIXED)

| Item | Finding |
|---|---|
| Original failure | `assert ev["schema"] == ... and ev["files"]` with `ev["files"] == {}` (no screenshot was recorded) on xdist worker gw12 of a 16-worker run, Windows 11, Python 3.13 |
| Cause | `shabi evidence-summary --run` used `pytest -n auto`, which started 16 workers on this host. Each real-browser test launches Chromium and navigates a local static server; under that oversubscription navigation exceeded the scenario timeout (4 s in the test fixture), the `goto` step failed, no screenshot was taken, and the run correctly recorded FAIL. The product behaved correctly; the harness configuration and a too-tight fixture timeout were the cause. |
| Reproduction | `pytest tests/browser/test_artifact_browser.py --browser-name chromium -n 16 --dist=load`: a sibling test with an 800 ms timeout failed 5 of 6 diagnostic runs (`IndexError` at `steps[1]`, because the `goto` step itself timed out); the hash test did not fail in those 10 runs (it needs a larger delay), but the mechanism is identical (a failed navigation leaves no files). |
| Fix | (a) `run_suite` now uses `-n min(8, cpu_count) --dist=loadfile`, the documented standard, instead of `-n auto`; (b) the fixture default scenario timeout is 15 s (the product default) instead of 4 s; (c) the 0.8 s timeout of the one fail-fast test is 3 s (still far below 15 s, so it still proves the configured timeout is honoured and the run stops); (d) the two tests now print the browser results/reason when they fail instead of an opaque empty dict. |
| Verification | at `-n 8 --dist=loadfile`: 6/6 runs of the file passed; at the failing `-n 16 --dist=load` setting after the fix: 4/4 passed (before the fix: 3 of 4 failed). |
| Residual | Any real-browser suite is load-sensitive when the host is oversubscribed. The documented run configuration is 8 workers. Hosted CI (blocked, B6) has not been observed. |

## 2. `tests/test_learning.py::test_prune_archives_unreferenced_records` (NOT REPRODUCED, UNCERTAINTY RETAINED)

| Item | Finding |
|---|---|
| Original failure | `FileNotFoundError: [WinError 3]` for a path under `<tmp_path>/projects/<namespace>/...` during one full-suite run (16 workers); the test passed in isolation and in the previous and next full runs. The original complete traceback was not preserved (the output file was overwritten by the next run). |
| Hypothesis tested | Another pytest session pruning the live `pytest-of-<user>` temp root while the full run was in progress (review sub-agents were running tests at that time). Deterministic test: a 25 s session holding `tmp_path` while 4 other sessions started: the long session survived (pytest's session lock protects a live root). **Hypothesis rejected.** |
| Code review | `StateStore.lock()` creates its lock file with `O_CREAT|O_EXCL` in `projects/<namespace>/`; the directory exists after the preceding `learn()` call. `archive()` uses `replace_retry` (retries transient sharing errors for up to 3 s). No path in `prune()` removes a directory. A `WinError 3` there means the directory vanished or a path component was transiently unavailable; no product code that does that was found. |
| Stress | 15 runs (5 rounds x 3 concurrent sessions, `-n 8`) of `tests/test_learning.py`: **15/15 passed**. 12 earlier attempts at 16 workers were invalid (`--randomly-seed` is not available: the `pytest-randomly` plugin is not installed) and are not counted. |
| Conclusion | Not reproduced. The failure is recorded as an unexplained single occurrence under heavy host load; it is not attributed to the temp-root hypothesis, and no product defect was found by reading the store. If it recurs the next action is to capture the full traceback and the directory state at failure (run with `--basetemp` under the repo's scratch area and keep the junit failure text, which `evidence_summary` now records per test). |

## What this does not claim
A green rerun is not proof of the absence of races. The final regression for the next candidate must still be run at the documented configuration and report any failure.
