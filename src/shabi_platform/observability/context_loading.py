"""Deferred capability loading (spec section 27) and plan-time budget policy (Part I section I).

Progressive disclosure model, measured with the local ``chars/4`` estimator (ESTIMATES, not native counts):
  * skills: metadata (id + first purpose sentence) is exposed now; the full SKILL.md body is loaded only when
    the skill is used, so its cost is deferred;
  * selected tools: their definition is exposed now;
  * deferred tools: nothing is exposed now; a metadata-only cost applies when discovered;
  * naive baseline: every selected skill body and every selected+deferred tool definition up front.

The budget check is a PLAN-TIME check only. Nothing here enforces a budget while an agent runs.
"""
from __future__ import annotations

import json
import re
from typing import Any

import yaml

from ..governance import load_governance_config
from .tokens import estimate_tokens

LABEL = "plan-time estimate (chars/4); not native telemetry; no runtime enforcement"
BUDGET_KEYS = ("max_context_tokens_loaded_now", "max_tokens_per_task", "max_wall_clock_seconds")
ON_VIOLATION = ("warn", "block")


def _tok(text: str) -> int:
    return estimate_tokens(text)["tokens"]


def _skill_metadata(skill_id: str, text: str) -> str:
    m = re.search(r"^## Purpose\s*\n+(.+?)(?:\n\n|\Z)", text, re.S | re.M)
    first = (m.group(1) if m else text).strip().replace("\n", " ")
    sentence = re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0][:240]
    return f"{skill_id}: {sentence}"


def _tool_metadata(tool_id: str, definition: Any) -> str:
    d = definition if isinstance(definition, dict) else {}
    return f"{tool_id}: type={','.join(map(str, d.get('type') or []))} purpose={','.join(map(str, d.get('purpose') or []))}"


def _tool_full(definition: Any) -> str:
    return yaml.safe_dump(definition, sort_keys=True, allow_unicode=True) if definition is not None else ""


def resolve_budget(project: dict | None, risk: str | None = None) -> dict:
    """Manifest ``budgets`` over governance defaults. Returns {"budget", "source", "errors"}."""
    gov = (load_governance_config().get("budgets") or {})
    base = dict(gov.get("default") or {})
    base.update((gov.get("by_risk") or {}).get(risk or "", {}) or {})
    declared = (project or {}).get("budgets") if isinstance(project, dict) else None
    errors: list[str] = []
    source = "governance-default"
    if declared is not None:
        if not isinstance(declared, dict):
            errors.append("budgets must be a mapping")
        else:
            source = "project-manifest"
            for k, v in declared.items():
                if k not in BUDGET_KEYS + ("on_violation",):
                    errors.append(f"unknown budgets key {k!r}")
                elif k == "on_violation":
                    if v not in ON_VIOLATION:
                        errors.append(f"budgets.on_violation must be one of {ON_VIOLATION}")
                    else:
                        base[k] = v
                elif isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                    errors.append(f"budgets.{k} must be a positive number")
                else:
                    base[k] = v
    return {"budget": base, "source": source, "errors": errors}


def build_context_loading(plan: dict, bundle: Any, project: dict | None = None) -> dict:
    """Immediate-vs-deferred loading report for a plan (explainable, estimate-labelled)."""
    items: list[dict] = []
    for sid in plan.get("skills", []):
        res = bundle.skills.get(sid)
        text = getattr(res, "text", "") or ""
        items.append({"kind": "skill", "id": sid, "state": "immediate-metadata",
                      "metadata_tokens": _tok(_skill_metadata(sid, text)), "full_tokens": _tok(text),
                      "why": "selected by routing rules; body loads only when the skill is used (progressive disclosure)",
                      "known": res is not None})
    decisions = {d["tool"]: d for d in plan.get("tool_decisions", []) if isinstance(d, dict) and "tool" in d}
    for tid in sorted(set(plan.get("tools", [])) | set(plan.get("deferred_tools", []))):
        definition = bundle.tools.get(tid)
        deferred = tid in plan.get("deferred_tools", [])
        d = decisions.get(tid, {})
        items.append({"kind": "tool", "id": tid, "state": "deferred" if deferred else "immediate-full",
                      "metadata_tokens": _tok(_tool_metadata(tid, definition)), "full_tokens": _tok(_tool_full(definition)),
                      "why": "; ".join(map(str, d.get("reasons", []))) or d.get("decision", "selected"),
                      "known": definition is not None})
    for it in items:
        if it["state"] == "immediate-metadata":
            it["tokens_now"] = it["metadata_tokens"]
        elif it["state"] == "immediate-full":
            it["tokens_now"] = it["full_tokens"]
        else:
            it["tokens_now"] = 0
    items.sort(key=lambda i: (i["state"] == "deferred", i["kind"], i["id"]))
    run_progressive = run_naive = 0
    for it in items:
        run_progressive += it["tokens_now"]
        run_naive += it["full_tokens"]
        it["cumulative_progressive_now"] = run_progressive
        it["cumulative_naive"] = run_naive
    now = sum(i["tokens_now"] for i in items)
    naive = sum(i["full_tokens"] for i in items)
    worst = now + sum(i["full_tokens"] - i["metadata_tokens"] for i in items if i["kind"] == "skill") \
        + sum(i["full_tokens"] for i in items if i["state"] == "deferred")
    report = {
        "label": LABEL,
        "immediate": [i["id"] for i in items if i["state"] != "deferred"],
        "deferred": [i["id"] for i in items if i["state"] == "deferred"],
        "items": items,
        "totals": {"loaded_now_tokens": now, "naive_all_full_tokens": naive,
                   "worst_case_all_bodies_loaded_tokens": worst,
                   "metadata_only_vs_full_saving_tokens": naive - now,
                   "unknown_resources": [i["id"] for i in items if not i["known"]]},
    }
    report["budget"] = check_budget(report, project, (plan.get("risk")))
    return report


def check_budget(report: dict, project: dict | None, risk: str | None = None) -> dict:
    """PLAN-TIME budget check against estimated loading cost. Violations -> WARN, or BLOCKED when the
    budget says ``on_violation: block`` or the budgets themselves are malformed (fail loudly)."""
    resolved = resolve_budget(project, risk)
    b = resolved["budget"]
    violations: list[str] = list(resolved["errors"])
    t = report["totals"]
    if b.get("max_context_tokens_loaded_now") is not None and t["loaded_now_tokens"] > b["max_context_tokens_loaded_now"]:
        violations.append(f"estimated loaded-now tokens {t['loaded_now_tokens']} exceed max_context_tokens_loaded_now "
                          f"{b['max_context_tokens_loaded_now']}")
    if b.get("max_tokens_per_task") is not None and t["worst_case_all_bodies_loaded_tokens"] > b["max_tokens_per_task"]:
        violations.append(f"estimated worst-case loading {t['worst_case_all_bodies_loaded_tokens']} exceeds max_tokens_per_task "
                          f"{b['max_tokens_per_task']}")
    if resolved["errors"]:
        status = "BLOCKED"
    elif violations:
        status = "BLOCKED" if b.get("on_violation") == "block" else "WARN"
    else:
        status = "OK"
    return {"status": status, "source": resolved["source"], "limits": b, "violations": violations,
            "wall_clock": {"max_wall_clock_seconds": b.get("max_wall_clock_seconds"),
                           "enforcement": "NOT_ENFORCED: declared only; plan time cannot measure time"},
            "enforcement": "PLAN_TIME_ONLY"}


def explain(report: dict) -> str:
    """Human-readable loaded-now vs deferred table with cumulative estimated tokens."""
    lines = [f"[{LABEL}]", f"{'kind':6} {'id':34} {'state':19} {'now':>6} {'full':>7} {'cum-now':>8} {'cum-naive':>9}"]
    for i in report["items"]:
        lines.append(f"{i['kind']:6} {i['id'][:34]:34} {i['state']:19} {i['tokens_now']:>6} {i['full_tokens']:>7} "
                     f"{i['cumulative_progressive_now']:>8} {i['cumulative_naive']:>9}")
        lines.append(f"       why: {i['why']}")
    t = report["totals"]
    lines += [f"loaded now: {t['loaded_now_tokens']} | naive (everything full): {t['naive_all_full_tokens']} | "
              f"worst case if all bodies load: {t['worst_case_all_bodies_loaded_tokens']}",
              f"budget: {report['budget']['status']} ({report['budget']['source']})"]
    lines += [f"  - {v}" for v in report["budget"]["violations"]]
    return "\n".join(lines)


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, default=str)
