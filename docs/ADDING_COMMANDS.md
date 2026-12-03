# Adding and Reviewing Slash Commands

Use this checklist with `commands/README.md` and `schemas/command.schema.json`.

## Definition checklist

1. Confirm the use case recurs and is not an alias of an existing command.
2. Choose one category and a truthful `implementation_type`.
3. Use lowercase and hyphens; reserve aliases for genuine ambiguity.
4. Define the subject requirement and only flags that change behavior.
5. Write an actionable prompt with evidence and failure behavior.
6. Reference registered Agents, Skills, Tools, and at most one Workflow.
7. Declare output, guardrails, formats, examples, and existing related commands.
8. Add `visual_example` only where a future example asset is useful.

## Verification checklist

```powershell
$env:PYTHONUTF8='1'
./.venv/Scripts/shabi.exe audit
./.venv/Scripts/shabi.exe command-help <name>
./.venv/Scripts/shabi.exe command /<name> "representative subject"
./.venv/Scripts/shabi.exe generate-commands
./.venv/Scripts/python.exe -m pytest --cov=shabi_platform --cov-report=term-missing --cov-fail-under=80
```

Review the landing record and both Skill adapters. Confirm no custom command is labeled
native, no secret or production data appears, and a second generation is deterministic.
