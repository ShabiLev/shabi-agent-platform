"""Guided onboarding helpers: plain-language walkthrough, sample plan and ``shabi quickstart``.

Nothing here prompts interactively (every path is safe in CI and pipes), writes outside the project root,
or executes project code. ``quickstart`` is a dry run by design: it previews ``init``, runs the doctor and
validates a PLAN_ONLY sample plan -- no task is executed and nothing is reported as verified.
"""
from __future__ import annotations

import sys
from pathlib import Path


def configure_stdio() -> None:
    """Make output UTF-8 safe on Windows consoles and pipes (Hebrew / RTL text is never mangled or fatal).

    ``errors='replace'`` guarantees a legacy code page can never raise UnicodeEncodeError; when stdout is
    redirected (not a tty) it is also switched to UTF-8 so JSON consumers always receive valid UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf is None:
            continue
        try:
            if not stream.isatty():
                reconf(encoding="utf-8", errors="replace")
            else:
                reconf(errors="replace")
        except (ValueError, OSError):
            pass


def _plain_list(items) -> str:
    items = [str(i) for i in items if i]
    return ", ".join(items) if items else "nothing recognised"


def guided_walkthrough(preview: dict) -> str:
    """Plain-language explanation of what ``init`` found and will do. English first; no jargon, no prompts."""
    facts = preview.get("facts") or {}
    lines = [
        "Shabi guided setup (read-only so far: nothing has been written)",
        "",
        "1. What I looked at",
        "   I scanned this folder (and only this folder) for the languages and tools it uses.",
        "   I did not open passwords, keys or .env files: I only noted whether they exist.",
        "",
        "2. What I found",
        f"   Languages: {_plain_list(facts.get('languages'))}",
        f"   Project files: {_plain_list(facts.get('manifests'))}",
        f"   Test tools: {_plain_list(facts.get('test_tools'))}",
        f"   Automated checks (CI): {_plain_list(facts.get('ci'))}",
        f"   Databases: {_plain_list(facts.get('databases'))}",
        f"   AI assistants already configured: {_plain_list(facts.get('harnesses'))}",
    ]
    if facts.get("secret_files_present"):
        lines.append(f"   Sensitive-looking files present: {facts['secret_files_present']} (kept out of AI context)")
    status = preview.get("status")
    lines += ["", "3. What happens next"]
    if status == "create":
        lines += ["   I would create one small file: .shabi/project.yaml.",
                  "   It records what I found and starts with the safest settings:",
                  "   no sending data outside, no writing files, nothing trusted by default.",
                  "   Nothing is written until you re-run the same command with --apply (or --yes).",
                  "   I never overwrite an existing file."]
    elif status == "unchanged":
        lines += ["   Your .shabi/project.yaml already matches. Nothing to do."]
    else:
        ex = preview.get("existing") or {}
        lines += ["   A .shabi/project.yaml already exists, so I will not change it.",
                  f"   Suggested next step: {ex.get('next_step') or preview.get('reason')}"]
    lines += ["", "4. Good next commands",
              "   shabi doctor        check that your computer is ready",
              "   shabi plan \"describe your task\"   see which helpers would work on it",
              "   shabi quickstart    a safe end-to-end rehearsal that changes nothing"]
    return "\n".join(lines)


def sample_plan(root) -> dict:
    """A tiny, valid, structured plan used only to rehearse ``shabi run`` in PLAN_ONLY mode."""
    from .plan_lifecycle import new_plan
    task = {
        "id": "quickstart-1", "owner": "operator", "risk": "low", "deps": [],
        "acceptance_criteria": ["the sample plan validates and reports PLAN_ONLY"],
        "allowed_paths": ["README.md"], "test_refs": ["tests/test_sample.py::test_sample"],
        "expected_evidence": ["tests"],
    }
    return new_plan("quickstart-sample", str(Path(root).resolve()), [task])


def quickstart(root, profile: str = "corporate", packs=None) -> dict:
    """Dry-run rehearsal: init preview + doctor + PLAN_ONLY sample. Returns a structured result."""
    from .initdetect import plan_init, InitError
    from .plan_lifecycle import run_plan
    from .doctor_report import build_report
    result: dict = {"mode": "dry-run", "steps": {}}
    try:
        preview = plan_init(root, profile, packs=packs)
    except InitError as exc:
        result["steps"]["init"] = {"status": "error", "error": str(exc)}
        result["status"] = "FAILED"
        return result
    result["steps"]["init"] = {"status": preview["status"], "existing": preview.get("existing"),
                               "languages": (preview.get("facts") or {}).get("languages")}
    report = build_report(probe_host=False)
    result["steps"]["doctor"] = {"overall": report["overall"], "failures": report["failures"],
                                 "warnings": len(report["warnings"])}
    plan = sample_plan(root)
    run = run_plan(plan)
    result["steps"]["plan_only"] = {"status": run["status"], "connection": run.get("connection"),
                                    "message": run.get("message")}
    ok = (preview["status"] in ("create", "unchanged") or (preview.get("existing") or {}).get("valid")) \
        and not report["failures"] and run["status"] == "PLAN_ONLY"
    result["status"] = "OK" if ok else "ATTENTION"
    nxt = []
    if preview["status"] == "create":
        nxt.append("shabi init --apply        write .shabi/project.yaml (never overwrites)")
    elif (preview.get("existing") or {}).get("next_step"):
        nxt.append((preview["existing"]["next_step"]))
    nxt += ["shabi doctor --json     full machine-readable health report",
            "shabi plan \"your task\"  see the team, skills and gates for a task",
            "shabi quickstart --write-plan plan.json   save the sample plan, then: shabi run plan.json"]
    result["next_steps"] = nxt
    result["honesty"] = ("PLAN_ONLY: no provider is connected, so no task was executed or verified. "
                         "Nothing was written to your project.")
    return result
