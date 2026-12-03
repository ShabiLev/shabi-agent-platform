"""Machine-readable platform health report behind ``shabi doctor`` (spec section 30).

The report only READS and reuses existing, already-gated machinery:

* tool rows come from ``tool_runtime.status_report`` (the execution gate decides whether a tool's
  commands may run at all; a governed, unverified, stale, blocked or project-disabled tool is never
  executed by the doctor);
* the execution-gate summary is computed with ``tool_runtime.execution_gate_detail`` and spawns nothing;
* provider/isolation status comes from the execution layer's own ``status()`` methods;
* host facts come from ``engineering.host.discover_host`` (safe ``--version`` probes only).

No category is ``READY`` merely because an executable exists: that is decided by the tool runtime.
"""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Any

SCHEMA = "shabi-doctor/1"

# spec section 30 categories
CATEGORIES = (
    "INSTALLED", "NOT INSTALLED", "NOT REQUIRED", "DISABLED BY PROJECT", "BLOCKED BY POLICY",
    "VERSION MISMATCH", "UNVERIFIED", "STALE VERIFICATION", "READY", "DEGRADED",
)

_STATE_TO_CATEGORY = {
    "READY": "READY",
    "DEGRADED": "DEGRADED",
    "INSTALLED": "INSTALLED",
    "NOT_INSTALLED": "NOT INSTALLED",
    "NOT_VERIFIED": "UNVERIFIED",
    "BLOCKED": "BLOCKED BY POLICY",
    "UNAUTHORIZED": "BLOCKED BY POLICY",
    "MISCONFIGURED": "DEGRADED",
    "FAILED": "DEGRADED",
    "UNKNOWN": "UNVERIFIED",
    "DECLARED": "NOT INSTALLED",
}


def tool_category(row: dict, tool_def: dict, project_loaded: bool, enabled_tool_ids: set[str],
                  denied_tool_ids: set[str]) -> tuple[str, str]:
    """Map one tool-runtime row to a section-30 category plus a short reason."""
    from .governance import verification_status
    tid = row["id"]
    governed = "governance" in tool_def
    tier = (tool_def.get("governance") or {}).get("trust_tier", "CORE") if governed else "CORE"
    if tid in denied_tool_ids:
        return "BLOCKED BY POLICY", "listed in the project's tool_policy.denied_tools"
    if tier == "BLOCKED":
        return "BLOCKED BY POLICY", "trust tier BLOCKED"
    state = row["state"]
    if not row["relevant"]:
        return "NOT REQUIRED", "not relevant to this project"
    if governed and tier != "CORE" and project_loaded and tid not in enabled_tool_ids:
        return "DISABLED BY PROJECT", "governed tool not enabled in .shabi/project.yaml"
    if governed and tier != "CORE" and verification_status(tool_def) == "STALE":
        return "STALE VERIFICATION", "definition drifted from the verified fingerprint; commands are not executed"
    checks = row.get("checks") or {}
    if state == "MISCONFIGURED" and checks.get("version") == "FAIL":
        return "VERSION MISMATCH", "installed version is outside the declared minimum/maximum"
    if state == "DEGRADED" and checks.get("installed") == "PASS" and checks.get("health") == "N/A":
        # an executable exists but the tool declares no health probe: presence is known, health is not
        return "INSTALLED", "executable found; no health probe is declared, so it is not READY"
    cat = _STATE_TO_CATEGORY.get(state, "UNVERIFIED")
    reason = {"READY": "installed and checks passed",
              "NOT_VERIFIED": "governed tool never verified; commands are not executed"}.get(state, f"runtime state {state}")
    return cat, reason


def _project_context() -> tuple[dict, Path | None, dict | None, list[str]]:
    from .core import find_project_manifest, load_yaml, manifest_schema_errors
    path = find_project_manifest()
    if path is None:
        return {"status": "NONE", "path": None, "schemaVersion": None, "errors": [],
                "next_step": "run `shabi init` to create .shabi/project.yaml"}, None, None, []
    try:
        data = load_yaml(path)
    except (OSError, ValueError) as exc:
        return {"status": "UNREADABLE", "path": str(path), "schemaVersion": None, "errors": [str(exc)[:200]],
                "next_step": "fix the YAML syntax"}, path, None, [str(exc)]
    errors = manifest_schema_errors(data)
    version = data.get("schemaVersion") if isinstance(data, dict) else None
    status = "VALID" if not errors else "INVALID"
    step = None
    if version in (1, 2):
        step = "run `shabi migrate` (dry run), then `shabi migrate --apply`"
    elif errors:
        step = "run `shabi validate` and fix the reported errors"
    return {"status": status, "path": str(path), "schemaVersion": version, "errors": errors[:10],
            "next_step": step, "migration_needed": version in (1, 2)}, path, data, errors


def _tools_section(bundle, project: dict | None) -> tuple[list[dict], dict]:
    from . import tool_runtime
    from .classify import enabled_map
    enabled_tools: set[str] = set()
    tags: set[str] = set()
    denied: set[str] = set()
    if project is not None:
        enabled_tools = set(enabled_map(project, "tools"))
        tags = set(enabled_map(project, "capabilities"))
        pol = project.get("tool_policy")
        if isinstance(pol, dict) and isinstance(pol.get("denied_tools"), list):
            denied = {str(x) for x in pol["denied_tools"]}
    rows = tool_runtime.status_report(bundle.tools, enabled_tools, tags)
    out = []
    gate = {"run_allowed": 0, "NOT_VERIFIED": 0, "BLOCKED": 0}
    for row in rows:
        tdef = bundle.tools[row["id"]]
        cat, reason = tool_category(row, tdef, project is not None, enabled_tools, denied)
        g = tool_runtime.execution_gate_detail(tdef, enabled_tools)
        gate_state = g[0] if g else "ALLOWED"
        gate["run_allowed" if g is None else g[0]] = gate.get("run_allowed" if g is None else g[0], 0) + 1
        out.append({"id": row["id"], "category": cat, "reason": reason, "status": row["status"], "state": row["state"],
                    "command": row["command"], "required": row["platform_required"], "relevant": row["relevant"],
                    "execution_gate": gate_state})
    return out, gate


def _execution_section() -> dict:
    result: dict[str, Any] = {"providers": [], "isolation": [], "paid_model_usage_allowed": False}
    try:
        from .execution.provider import load_execution_config, list_providers
        cfg = load_execution_config()
        result["providers"] = [{"name": p["name"], "kind": p["kind"], "enabled": p["enabled"],
                                "status": p["status"], "reason": str(p["reason"])[:200]}
                               for p in list_providers(cfg)]
        from .execution.isolation import build_isolation
        for name in sorted(cfg.get("isolation") or {}):
            st = build_isolation(name, cfg).status()
            result["isolation"].append({"name": name, "status": st.status, "reason": str(st.reason)[:200]})
    except Exception as exc:  # report, never crash the doctor
        result["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return result


def _host_section(probe: bool) -> dict:
    try:
        from .engineering.host import discover_host
        facts = discover_host(probe=probe)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    harnesses = {}
    for name, h in (facts.get("harnesses") or {}).items():
        harnesses[name] = {"status": h.get("status"), "version": h.get("version"),
                           "reason": h.get("reason"), "native_hooks": (h.get("native_hooks") or {}).get("status"),
                           "native_delegation": (h.get("native_delegation") or {}).get("status")}
    return {"os": facts.get("os"), "python": {"version": (facts.get("python") or {}).get("version")},
            "git": {k: (facts.get("git") or {}).get(k) for k in ("status", "version")},
            "worktrees": (facts.get("worktrees") or {}).get("status"), "harnesses": harnesses,
            "secrets_read": facts.get("secrets_read", False)}


def _native_section() -> dict:
    try:
        from .readiness import harness_matrix
        m = harness_matrix()
        return {"verified_count": m["native_verified_count"],
                "partial_config_only": sorted(r["id"] for r in m["harnesses"] if r.get("native_verification") == "PARTIAL_CONFIG_ONLY"),
                "public_launch_claim_allowed": m["public_launch_claim_allowed"]}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def build_report(*, probe_host: bool = True) -> dict:
    from .registry import platform_root, platform_root_mode
    from .core import load_bundle, audit
    report: dict[str, Any] = {"schema": SCHEMA}
    root = platform_root()
    try:
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        version = None
    report["platform"] = {"version": version, "root_mode": platform_root_mode(),
                          "python": platform.python_version(), "os": platform.system(),
                          "executable": os.path.realpath(sys.executable)}
    project_info, _, project_data, _ = _project_context()
    report["project"] = project_info
    bundle = load_bundle()
    aud = audit(bundle)
    report["registry"] = {"status": aud["status"], "errors": aud["errors"][:10],
                          "counts": {k: aud[k] for k in ("agents", "skills", "tools", "workflows", "packs")}}
    tools, gate = _tools_section(bundle, project_data)
    report["tools"] = tools
    report["tool_categories"] = {c: sum(1 for t in tools if t["category"] == c) for c in CATEGORIES}
    report["execution_gate"] = {"summary": gate,
                                "rule": "governed tools run only when project-enabled AND verified; the doctor never runs gated tools"}
    report["execution"] = _execution_section()
    report["host"] = _host_section(probe_host)
    report["native_verification"] = _native_section()
    failures: list[str] = []
    warnings: list[str] = []
    if aud["status"] != "PASS":
        failures.append("registry audit failed")
    if project_info["status"] in ("INVALID", "UNREADABLE"):
        failures.append(f"project manifest {project_info['status'].lower()}")
    for t in tools:
        if t["required"] and t["status"] == "FAIL":
            failures.append(f"required tool {t['id']}: {t['category']}")
        elif t["status"] == "FAIL":
            failures.append(f"relevant tool {t['id']}: {t['category']}")
        elif t["status"] == "WARN":
            warnings.append(f"tool {t['id']}: {t['category']}")
    if project_info.get("migration_needed"):
        warnings.append("project manifest uses an older schema; run `shabi migrate`")
    if project_info["status"] == "NONE":
        warnings.append("no .shabi/project.yaml found; run `shabi init`")
    if "error" in report["execution"]:
        warnings.append("execution layer status unavailable")
    overall = "NOT READY" if failures else ("READY WITH WARNINGS" if warnings else "READY")
    report["overall"] = overall
    report["failures"] = failures
    report["warnings"] = warnings
    report["exit_code"] = 1 if failures else 0
    return report


def exit_code(report: dict, strict: bool = False) -> int:
    if report["failures"]:
        return 1
    if strict and report["warnings"]:
        return 1
    return 0
