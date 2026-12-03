"""Deterministic offline benchmark harness (Part I section Q, Part II 31/40).

Scenarios live in `benchmarks/v0.4.0/scenarios/*.yaml`. Each scenario states a
task, a named project fixture and expected routing outputs. The expectations are
verified against the REAL `build_plan` (and therefore the Tool Broker); only
stable fields are asserted (agents, skills, tools, workflow, risk, tags, gates).

Honesty rules enforced here:
* every deterministic run is labelled `offline-fixture`; it is never presented
  as live certification, and live A/B fields are reported as NOT VERIFIED;
* `token_report` reports only supplied native counts; absent metrics are
  UNAVAILABLE, estimates are kept in a separate section, and cached input,
  uncached input and output are never summed into one another (reasoning
  tokens are a subset of output and are not added again).
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .registry import load_bundle, load_yaml, platform_root
from .routing import build_plan

RESULT_TYPES = ("mock", "offline-fixture", "native-live", "external")
DETERMINISTIC_RESULT_TYPE = "offline-fixture"
NOT_VERIFIED = "NOT VERIFIED"
UNAVAILABLE = "UNAVAILABLE"
BENCH_DIR = Path("benchmarks") / "v0.4.0"

REQUIRED_DOMAINS = ("coding", "debugging", "review", "sql-mongo", "browser",
                    "document", "onboarding", "multi-agent")
KINDS = ("regular", "adversarial")
MIN_REGULAR = 20
MIN_ADVERSARIAL = 5

# expectation key -> (plan field, mode)
_LIST_EXPECT = {
    "agents_include": ("agents", "include"), "agents_exclude": ("agents", "exclude"),
    "skills_include": ("skills", "include"), "skills_exclude": ("skills", "exclude"),
    "tools_include": ("tools", "include"), "tools_exclude": ("tools", "exclude"),
    "denied_tools_include": ("denied_tools", "include"),
    "classification_include": ("classification", "include"),
    "classification_exclude": ("classification", "exclude"),
    "gates_include": ("gates", "include"),
}
_SCALAR_EXPECT = {"workflow": "workflow", "risk": "risk"}
_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
VALID_EXPECT_KEYS = set(_LIST_EXPECT) | set(_SCALAR_EXPECT) | {"risk_at_least"}
REQUIRED_SCENARIO_KEYS = ("id", "domain", "kind", "task", "project", "expect")


# --------------------------------------------------------------------------- loading

def _bench_root(root) -> Path:
    base = Path(root) if root is not None else platform_root()
    return base / BENCH_DIR


def load_projects(root=None) -> dict[str, dict]:
    pdir = _bench_root(root) / "projects"
    return {p.stem: load_yaml(p) for p in sorted(pdir.glob("*.yaml"))}


def load_scenarios(root=None) -> tuple[list[dict], list[str]]:
    """Returns (scenarios, load_errors). Errors are loud, never dropped."""
    sdir = _bench_root(root) / "scenarios"
    scenarios: list[dict] = []
    errors: list[str] = []
    seen: set[str] = set()
    for path in sorted(sdir.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, OSError) as exc:
            errors.append(f"{path.name}: unreadable ({exc})")
            continue
        items = data.get("scenarios") if isinstance(data, dict) and "scenarios" in data else data
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            errors.append(f"{path.name}: expected a scenario mapping or a list")
            continue
        for item in items:
            problems = validate_scenario(item)
            sid = item.get("id") if isinstance(item, dict) else None
            if sid in seen:
                problems.append(f"duplicate scenario id {sid!r}")
            if problems:
                errors.extend(f"{path.name}:{sid or '?'}: {p}" for p in problems)
                continue
            seen.add(sid)
            item = dict(item)
            item["_file"] = path.name
            scenarios.append(item)
    return scenarios, errors


def validate_scenario(item) -> list[str]:
    if not isinstance(item, dict):
        return ["scenario must be a mapping"]
    problems = [f"missing key {k!r}" for k in REQUIRED_SCENARIO_KEYS if k not in item]
    if problems:
        return problems
    if item["kind"] not in KINDS:
        problems.append(f"kind must be one of {KINDS}")
    if item["domain"] not in REQUIRED_DOMAINS:
        problems.append(f"domain must be one of {REQUIRED_DOMAINS}")
    if not isinstance(item["task"], str) or not item["task"].strip():
        problems.append("task must be non-empty text")
    exp = item["expect"]
    if not isinstance(exp, dict) or not exp:
        problems.append("expect must be a non-empty mapping")
    else:
        for key, val in exp.items():
            if key not in VALID_EXPECT_KEYS:
                problems.append(f"unknown expectation {key!r} (only stable fields may be asserted)")
            elif key in _LIST_EXPECT and not (isinstance(val, list) and all(isinstance(v, str) for v in val)):
                problems.append(f"{key} must be a list of strings")
            elif key in _SCALAR_EXPECT and not isinstance(val, str):
                problems.append(f"{key} must be a string")
            elif key == "risk_at_least" and val not in _RISK_ORDER:
                problems.append("risk_at_least must be low|medium|high")
    return problems


# --------------------------------------------------------------------------- evaluation

def _observed(plan: dict) -> dict:
    return {
        "agents": list(plan["agents"]), "skills": list(plan["skills"]),
        "tools": list(plan["tools"]), "denied_tools": list(plan["denied_tools"]),
        "classification": list(plan["classification"]), "gates": list(plan["gates"]),
        "workflow": plan["workflow"], "risk": plan["risk"],
    }


def evaluate_scenario(scenario: dict, projects: dict, bundle) -> dict:
    sid = scenario["id"]
    result = {"id": sid, "domain": scenario["domain"], "kind": scenario["kind"],
              "result_type": DETERMINISTIC_RESULT_TYPE, "passed": False, "failures": []}
    project = projects.get(scenario["project"])
    if project is None:
        result["failures"].append(f"unknown project fixture {scenario['project']!r}")
        return result
    try:
        plan = build_plan(scenario["task"], project, bundle)
    except Exception as exc:  # a crash is a failure, never silently skipped
        result["failures"].append(f"build_plan raised {type(exc).__name__}: {exc}")
        return result
    obs = _observed(plan)
    result["observed"] = obs
    for key, want in scenario["expect"].items():
        if key in _LIST_EXPECT:
            field, mode = _LIST_EXPECT[key]
            have = set(obs[field])
            if mode == "include" and not set(want) <= have:
                result["failures"].append(f"{key}: missing {sorted(set(want) - have)}")
            if mode == "exclude" and set(want) & have:
                result["failures"].append(f"{key}: unexpectedly present {sorted(set(want) & have)}")
        elif key in _SCALAR_EXPECT:
            if obs[_SCALAR_EXPECT[key]] != want:
                result["failures"].append(f"{key}: expected {want!r}, observed {obs[_SCALAR_EXPECT[key]]!r}")
        elif key == "risk_at_least":
            if _RISK_ORDER.get(obs["risk"], -1) < _RISK_ORDER[want]:
                result["failures"].append(f"risk_at_least: expected >= {want}, observed {obs['risk']}")
    result["passed"] = not result["failures"]
    return result


def _count(results: list[dict]) -> dict:
    return {"total": len(results), "passed": sum(r["passed"] for r in results),
            "failed": sum(not r["passed"] for r in results)}


def coverage_report(scenarios: list[dict]) -> dict:
    regular = [s for s in scenarios if s["kind"] == "regular"]
    adversarial = [s for s in scenarios if s["kind"] == "adversarial"]
    domains = sorted({s["domain"] for s in regular})
    missing = [d for d in REQUIRED_DOMAINS if d not in domains]
    return {
        "regular": len(regular), "adversarial": len(adversarial),
        "domains_covered": domains, "domains_missing": missing,
        "meets_minimums": len(regular) >= MIN_REGULAR and len(adversarial) >= MIN_ADVERSARIAL and not missing,
    }


def run_benchmark(root=None, bundle=None) -> dict:
    """Run every scenario against the real routing engine. Deterministic, offline."""
    scenarios, load_errors = load_scenarios(root)
    projects = load_projects(root)
    bundle = bundle or load_bundle()
    results = [evaluate_scenario(s, projects, bundle) for s in scenarios]
    regular = [r for r in results if r["kind"] == "regular"]
    adversarial = [r for r in results if r["kind"] == "adversarial"]
    cov = coverage_report(scenarios)
    all_pass = bool(results) and not load_errors and all(r["passed"] for r in results)
    return {
        "result_type": DETERMINISTIC_RESULT_TYPE,
        "claim": ("Deterministic routing regression against fixtures. This is NOT live "
                  "certification and does not measure model correctness, tokens, cost or latency."),
        "scenarios": results,
        "load_errors": load_errors,
        "counts": {"all": _count(results), "regular": _count(regular), "adversarial": _count(adversarial)},
        "denominators": {"scenarios_loaded": len(results), "scenario_files_with_errors": len(load_errors)},
        "coverage": cov,
        "mandatory_regression_pass": all_pass and cov["meets_minimums"],
        "live_ab": {
            "status": NOT_VERIFIED,
            "sample_size": NOT_VERIFIED, "repeat_runs": NOT_VERIFIED,
            "tokens_native": NOT_VERIFIED, "cost": NOT_VERIFIED, "latency": NOT_VERIFIED,
            "user_intervention": NOT_VERIFIED, "statistical_significance": NOT_VERIFIED,
            "note": "Live A/B (>=3 repeats per variant when budget permits) has not been run.",
        },
        "baseline_sha": NOT_VERIFIED,
    }


# --------------------------------------------------------------------------- token report

_TOKEN_METRICS = ("input_tokens", "cached_input_tokens", "output_tokens")
_OTHER_METRICS = ("reasoning_tokens", "tool_calls", "latency_ms", "cost_usd")
_ALL_METRICS = _TOKEN_METRICS + _OTHER_METRICS
_SOURCES = ("native", "estimate")


def _valid_number(value, metric: str) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if value < 0 or value != value:
        return False
    if metric not in ("cost_usd", "latency_ms") and not float(value).is_integer():
        return False
    return True


def _aggregate(records: list[dict]) -> dict:
    out: dict = {"records": len(records), "metrics": {}}
    for metric in _ALL_METRICS:
        vals = [r[metric] for r in records if metric in r and r[metric] is not None]
        if not vals:
            out["metrics"][metric] = {"value": UNAVAILABLE, "records_reporting": 0}
        else:
            out["metrics"][metric] = {"value": sum(vals), "records_reporting": len(vals)}
    # Total only over records carrying all three disjoint token classes.
    full = [r for r in records if all(r.get(m) is not None for m in _TOKEN_METRICS)]
    if full:
        out["total_tokens"] = {
            "value": sum(r[m] for r in full for m in _TOKEN_METRICS),
            "records_counted": len(full),
            "composition": "input(uncached) + cached_input + output; reasoning is a subset of output and is not added",
        }
    else:
        out["total_tokens"] = {"value": UNAVAILABLE, "records_counted": 0}
    # Reasoning is a subset of output: flag impossible data instead of double counting.
    out["inconsistent_records"] = [
        r.get("id", i) for i, r in enumerate(records)
        if r.get("reasoning_tokens") is not None and r.get("output_tokens") is not None
        and r["reasoning_tokens"] > r["output_tokens"]
    ]
    return out


def token_report(records, result_type: str = DETERMINISTIC_RESULT_TYPE) -> dict:
    """Aggregate token metrics from supplied counts only.

    Each record is a mapping with optional `source` ('native' default or
    'estimate'), optional `variant`, and any of: input_tokens (uncached),
    cached_input_tokens, output_tokens, reasoning_tokens (subset of output),
    tool_calls, latency_ms, cost_usd. Nothing is ever inferred or estimated here.
    """
    if result_type not in RESULT_TYPES:
        raise ValueError(f"result_type must be one of {RESULT_TYPES}")
    native: list[dict] = []
    estimated: list[dict] = []
    rejected: list[dict] = []
    for index, rec in enumerate(records or []):
        if not isinstance(rec, dict):
            rejected.append({"index": index, "reason": "record is not a mapping"})
            continue
        source = rec.get("source", "native")
        if source not in _SOURCES:
            rejected.append({"index": index, "reason": f"unknown source {source!r}"})
            continue
        bad = [m for m in _ALL_METRICS if m in rec and rec[m] is not None and not _valid_number(rec[m], m)]
        if bad:
            rejected.append({"index": index, "reason": f"invalid values for {bad}"})
            continue
        (native if source == "native" else estimated).append(rec)

    def by_variant(recs: list[dict]) -> dict:
        groups: dict[str, list[dict]] = {}
        for r in recs:
            groups.setdefault(str(r.get("variant", "default")), []).append(r)
        return {v: _aggregate(g) for v, g in sorted(groups.items())}

    return {
        "result_type": result_type,
        "native": _aggregate(native),
        "native_by_variant": by_variant(native),
        "estimated": {
            "label": "ESTIMATE - not native telemetry; never mixed into native totals",
            **_aggregate(estimated),
        },
        "rejected": rejected,
        "notes": [
            "Metrics with no native counts are UNAVAILABLE, not zero.",
            "Cached input, uncached input and output are separate classes.",
        ],
    }
