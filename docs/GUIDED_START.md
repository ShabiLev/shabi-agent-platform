# Guided start (no coding background needed)

This page explains, in plain language, what the platform is, what it will and will not do to your files, and the
few steps to try it safely. Hebrew speakers: see [`START_HERE_HE.md`](START_HERE_HE.md) and the notes at the end.

## What it is

Think of it as a careful project assistant's rulebook. It does not do your work by itself. It decides which specialist
roles, checklists and safety checks apply to a task, writes that down as a plan, and refuses to call anything "done" without proof.

## What it will not do

* It will not change your files when you only ask it to look (`quickstart`, `plan`, `doctor`, `init` without `--apply` are read-only).
* It will not send your data to the internet or to an AI service by default.
* It will not install anything on your computer outside the Python environment you create for it.
* It will not publish anything or change who can see this repository.

## Before you start

You need a computer with Python 3.11 or newer and a terminal (on Windows: PowerShell). If a teammate set this up for you, skip to "Try it".

## Set it up (once)

Open the terminal in the platform folder and run these lines one by one:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
shabi doctor
```

`shabi doctor` prints a health check. Lines saying a tool is `NOT INSTALLED` are normal; they are optional extras. What matters is
the last line: `READY` or `READY WITH WARNINGS` is fine; `NOT READY` means something needs fixing (see Troubleshooting).

## Try it

Replace `<PROJECT_ROOT>` with the folder of the project you care about.

```powershell
shabi quickstart <PROJECT_ROOT>
```

This is a rehearsal. It shows what setup would do, runs the health check and prepares a sample plan. It ends with `PLAN_ONLY`,
which means "planned, nothing was run". That is the correct and honest result.

When you are happy, connect the project (this is the first step that writes anything, and it never overwrites an existing file):

```powershell
shabi init <PROJECT_ROOT> --apply
```

Then ask for a plan in your own words (Hebrew works too):

```powershell
shabi plan "add a monthly sales summary to the report"
```

You get the roles, skills, checks and gates that apply, and which tools are allowed or held back and why.

## Words you will see

| Word | Meaning |
|---|---|
| `PLAN_ONLY` | Planned only; nothing was executed or verified |
| `NOT_VERIFIED` | No proof exists yet; do not treat it as done |
| `NOT_CONNECTED` | The thing needed to do this is not set up |
| `EXECUTED_VERIFIED` | Ran for real, on code you explicitly trusted, with proof |
| `BLOCKED` / `BLOCKED_EXTERNAL` | Needs a decision or something outside this repository |

## If something looks wrong

Run `shabi doctor` and read [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md). To undo a settings migration: `shabi migrate --rollback`. To remove the
platform: `python -m pip uninstall shabi-agent-platform` (see [`MIGRATION_AND_ROLLBACK.md`](MIGRATION_AND_ROLLBACK.md)).

## Hebrew and right-to-left notes

* Task descriptions and project names can be written in Hebrew; the CLI switches its output to UTF-8 so Hebrew is not garbled or fatal.
* If Hebrew appears reversed in the terminal, that is the terminal's right-to-left handling, not the platform; use a terminal that
  supports RTL, or read the generated documents instead (the artifact engine produces Hebrew RTL DOCX/PDF/HTML).
* Save any file you edit by hand (for example `.shabi/project.yaml`) as UTF-8.
* Mission Control has an RTL layout; its Hebrew strings were written by the implementer and are not yet reviewed by a native speaker.
