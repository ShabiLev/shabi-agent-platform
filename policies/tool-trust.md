# Tool Trust Policy

## Rules
- A tool is never reported READY solely because its executable is present on PATH. Declared health/smoke checks, version bounds, required configuration, and required authentication must each pass independently before a tool is READY; an installed tool with nothing else verified is DEGRADED, not READY.
- A high-risk tool (`risk.level: high` in its `tools/<id>.yaml` contract) is BLOCKED by default. It only becomes usable once the current project's `.shabi/project.yaml` explicitly enables it under `tools.<id>` -- risk level is never bypassed by installation or configuration alone.
- Supabase (and any future high-risk data-access tool) defaults to read-only capabilities. Any write capability requires an explicit, separate project-level authorization and is out of scope for automatic/unattended execution.
- Adding, removing, or changing a tool's contract happens by editing `tools/registry.yaml` and its `tools/<id>.yaml` file only -- never by adding tool-specific branches to `src/shabi_platform/*.py`. If a check requires a Python code change to support a new tool, the check is too specific and must be generalized first.
- `shabi tool doctor <id>` output must show every declared check (`Declared`, `Installed`, `Version`, `Configuration`, `Authentication`, `Permissions`, `Health Check`, `Smoke Test`, `Evidence Support`) individually -- collapsing them into a single PASS/FAIL hides exactly the failure modes this runtime exists to catch.

## Rationale
"The binary exists" and "the tool is safe and ready to use for this task" are different claims. Conflating them is how a missing config file, an expired token, or an unreviewed high-risk integration gets silently treated as production-ready. See `src/shabi_platform/tool_runtime.py` for the implementation this policy governs.

## Exceptions
- A tool with no declared `health` command (nothing to run yet) may still report `DEGRADED` rather than `BLOCKED`; this reflects "unverified", not "denied". It must never be reported as `READY`.
- Read-only, low-risk ad-hoc tools (e.g. `curl`, `pytest`) do not require a project-level enablement entry; only `risk.level: high` tools do.
