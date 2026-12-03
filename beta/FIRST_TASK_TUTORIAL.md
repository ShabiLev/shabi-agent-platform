# First task on the synthetic sample project

Run `INSTALL_CHECKLIST.md` first, with the virtual environment active. Every command below was executed on 2026-12-01 on Windows 11 with Python 3.13 (see `VERIFICATION_LOG.md`). Outputs marked "expected" were seen; your paths and ids will differ. `<PATH_TO_CHECKOUT>` is the platform checkout from the install checklist.

What this teaches: a plan states what evidence a task needs; the runtime runs only what is declared; a failing task is reported as failed, not verified; a task becomes `verified` only after the declared command really passes. The reference provider used here is deterministic and is NOT an AI agent. No model, account or network is involved.

## 0. Make a scratch copy (never run `shabi init --apply` inside the platform checkout)
```bash
cp -r <PATH_TO_CHECKOUT>/beta/sample-project ~/shabi-beta-sample    # PowerShell: Copy-Item -Recurse
cd ~/shabi-beta-sample
export PYTHONDONTWRITEBYTECODE=1                      # PowerShell: $env:PYTHONDONTWRITEBYTECODE = "1"
git init -q && git add -A && git commit -q -m base    # needs git user.name and user.email set (any local values)
python -m pytest -q -p no:cacheprovider               # expected: 1 failed (assert -1 == 3); add() has a deliberate bug
```
(`PYTHONDONTWRITEBYTECODE` and `-p no:cacheprovider` keep the tree free of ignored files, which the trust step in section 4 refuses.)

## 1. Connect the project (a preview first, then a write)
```bash
shabi init            # expected last line: Dry run: re-run with --apply (or --yes) to write .shabi/project.yaml (never overwrites).
shabi init --apply    # expected: result: {'status': 'created', 'path': '.shabi/project.yaml'}
shabi validate        # expected: PASS: <path>/.shabi/project.yaml
```
Open `.shabi/project.yaml`. Read `data.classification` (CONFIDENTIAL by default), `tool_policy` (`allow_write: false`, `allow_external_egress: false`) and the `onboarding.uncertainty` list: these are things the tool says it could not detect.

## 2. Ask what the platform would do
```bash
shabi plan "fix the failing add() test"
```
Expected: `Classification: bug-fix`, `Risk: low`, `Workflow: bug-fix`, a team, a skill list and a gate list (automated_tests, evidence_report, independent_review, and others). It runs nothing. The last line shows `enforcement=PLAN_TIME_ONLY`.

## 3. Write a one-task plan and rehearse it (runs nothing)
```bash
python <PATH_TO_CHECKOUT>/beta/make_plan.py . ../beta-plan-1.json beta-sample-1
shabi run ../beta-plan-1.json --repo .      # expected: "status": "PLAN_ONLY", "No execution provider connected; no task was executed or verified."
```

## 4. Trust the scratch repository, then run for real (the bug is still there)
`--execute` refuses a repository you have not explicitly trusted. Trust needs a clean Git tree, so commit the manifest first.
```bash
git add -A && git commit -q -m "add shabi manifest"
shabi trust add .                           # records trust for this exact tree; it expires (shabi trust --help)
shabi run ../beta-plan-1.json --repo . --execute
```
Expected: `"status": "FAILED"`, `"fix-add": "failed"`, `"ran": true`. The test failed, so the platform does not call it verified; that is the point of the exercise. Without `shabi trust add` you get `BLOCKED_BY_POLICY` and nothing runs. The run happens in a sandbox clone; `git status` in your folder stays clean.

## 5. Fix the code yourself, then run a fresh plan
A failed task is terminal for its plan id, so use a new id.
```bash
sed -i 's/return a - b/return a + b/' calc.py     # or edit calc.py in any editor: change "a - b" to "a + b"
git commit -q -am fix
shabi trust add .                                 # the tree changed, so trust must be renewed
python <PATH_TO_CHECKOUT>/beta/make_plan.py . ../beta-plan-2.json beta-sample-2
shabi run ../beta-plan-2.json --repo . --execute
```
Expected: `"status": "EXECUTED_VERIFIED"`, `"fix-add": "verified"`, `"changed_files": []`. Read `trust_summary.meaning`: it says the result is your attestation, not proof against tampering, and that code you did not trust voids it. This is the boundary to describe in feedback question 1.

## 6. Look at Mission Control (local dashboard)
```bash
shabi mission-control status                      # expected: one project, freshness=LIVE, tasks=1, events=6
shabi mission-control serve --port 8765           # open http://127.0.0.1:8765/ ; stop with Ctrl+C
```
The server listens on loopback only unless you pass `--allow-remote` (do not). Expected: HTTP 200 and a dashboard of your own run.

## 7. Uninstall and confirm
Follow `UNINSTALL.md`, then confirm your scratch project holds only the files you committed.

## What not to expect
No AI model ran. The `claude_code`, `codex` and `gemini_cli` providers are disabled by default and are not live-verified; do not enable them in the beta. Passing this toy task shows the evidence mechanism works on a toy project. It says nothing about speed, cost or quality on a real project.
