"""Live A/B benchmark record validation and comparison (adapter-fed, offline).

Provenance: ported from PR #3 (origin/feat/v0.4.0-context-intelligence-tool-governance,
commit 5178351, src/shabi_platform/benchmark.py) and hardened: non-mapping records,
missing/invalid types, a missing BASELINE and boolean/negative numbers are reported as
INVALID instead of crashing or silently producing a MEASURED result.

This complements ``benchmark.py`` (deterministic offline routing regression). It never
invents unavailable token metrics; absent provider tokens stay ``None``.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any, Callable

REQUIRED_SHAPES = {"legacy-csharp", "react-typescript", "python-api", "shabi-platform"}
VARIANTS = {"BASELINE", "CBM", "SERENA", "ROUTED", "GRAFT"}
REQUIRED_KEYS = ("task_id", "shape", "variant", "correct", "unsupported_high_risk_claims",
                 "tool_calls", "wall_clock_ms", "source_files")
TOKEN_MEASUREMENTS = {"provider-reported", "estimated"}
# Raw result schema (spec 11): required keys above plus these optional fields, type-checked when present. A field a run
# did not measure is omitted/None and disclosed as UNAVAILABLE, never zero-filled.
OPTIONAL_LIST_FIELDS = ("symbols", "call_chain")            # list[str]
OPTIONAL_COUNT_FIELDS = ("files_read", "false_graph_edges_accepted")
OPTIONAL_NUM_FIELDS = ("time_to_first_source_ms",)
OPTIONAL_BOOL_FIELDS = ("crash", "timeout", "windows_failure")
RECORD_FIELDS = REQUIRED_KEYS + ("input_tokens", "output_tokens", "cached_input_tokens", "cost_usd", "token_measurement", "repeat",
                                 "result_type", "evidence_ref") + OPTIONAL_LIST_FIELDS + OPTIONAL_COUNT_FIELDS + OPTIONAL_NUM_FIELDS + OPTIONAL_BOOL_FIELDS


def _num(value: Any) -> bool:
    """A finite, non-negative number (Infinity and NaN are never valid measurements)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _count(value: Any) -> bool:
    """A non-negative INTEGER count: 0.9 is invalid (it must never be silently truncated to 0 by ``int()``)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate_records(records: Any) -> list[str]:
    if not isinstance(records, list):
        return ["records must be a list"]
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    shapes: set[Any] = set()
    variants: set[Any] = set()
    for i, record in enumerate(records):
        label = f"record[{i}]"
        if not isinstance(record, dict):
            errors.append(f"{label}: must be a mapping")
            continue
        errors += [f"{label}: missing {k}" for k in REQUIRED_KEYS if k not in record]
        if "repeat" in record and (isinstance(record["repeat"], bool) or not isinstance(record["repeat"], int)
                                   or record["repeat"] < 0):
            errors.append(f"{label}: repeat must be a non-negative integer")
        key = (str(record.get("task_id")), str(record.get("variant")), str(record.get("repeat", 0)))
        if key in seen:
            errors.append(f"{label}: duplicate task/variant {key}")
        seen.add(key)
        tid, variant, shape = record.get("task_id"), record.get("variant"), record.get("shape")
        if "task_id" in record and (isinstance(tid, bool) or not isinstance(tid, (str, int)) or tid == ""):
            errors.append(f"{label}: task_id must be a non-empty string or integer")
        if not isinstance(variant, str) or variant not in VARIANTS:  # a list/dict variant is INVALID, never a TypeError
            errors.append(f"{label}: invalid variant")
        else:
            variants.add(variant)
        if "shape" in record and not isinstance(shape, str):
            errors.append(f"{label}: shape must be a string")
        elif isinstance(shape, str):
            shapes.add(shape)
        if "result_type" in record and not isinstance(record["result_type"], str):
            errors.append(f"{label}: result_type must be a string")
        if record.get("evidence_ref") is not None and (not isinstance(record["evidence_ref"], str) or len(record["evidence_ref"]) > 500):
            errors.append(f"{label}: evidence_ref must be a string (a handle that resolves in the evidence store)")
        if "correct" in record and not isinstance(record["correct"], bool):
            errors.append(f"{label}: correct must be boolean")
        if "unsupported_high_risk_claims" in record and not _count(record["unsupported_high_risk_claims"]):
            errors.append(f"{label}: unsupported_high_risk_claims must be a non-negative integer")
        for k in ("tool_calls", "wall_clock_ms"):
            if k in record and not _num(record[k]):
                errors.append(f"{label}: {k} must be a non-negative finite number")
        for k in OPTIONAL_LIST_FIELDS:
            if record.get(k) is not None and not (isinstance(record[k], list) and all(isinstance(x, str) for x in record[k])):
                errors.append(f"{label}: {k} must be a list of strings or null")
        for k in OPTIONAL_COUNT_FIELDS:
            if record.get(k) is not None and not _count(record[k]):
                errors.append(f"{label}: {k} must be a non-negative integer or null")
        if record.get("time_to_first_source_ms") is not None and not _num(record["time_to_first_source_ms"]):
            errors.append(f"{label}: time_to_first_source_ms must be a non-negative finite number or null")
        for k in OPTIONAL_BOOL_FIELDS:
            if record.get(k) is not None and not isinstance(record[k], bool):
                errors.append(f"{label}: {k} must be boolean or null")
        for k in ("output_tokens", "cached_input_tokens", "cost_usd"):
            if record.get(k) is not None and not _num(record[k]):
                errors.append(f"{label}: {k} must be a non-negative finite number or null")
        if record.get("input_tokens") is not None:
            if not _num(record["input_tokens"]):
                errors.append(f"{label}: input_tokens must be a non-negative number or null")
            if record.get("token_measurement") not in TOKEN_MEASUREMENTS:
                errors.append(f"{label}: token measurement must identify reported versus estimated")
    missing_shapes = REQUIRED_SHAPES - shapes
    if missing_shapes:
        errors.append(f"missing workload shapes: {sorted(missing_shapes)}")
    if records and "BASELINE" not in variants:
        errors.append("missing BASELINE variant: no comparison is possible")
    return errors


def compare(records: Any) -> dict[str, Any]:
    errors = validate_records(records)
    if errors:
        return {"status": "INVALID", "errors": errors}
    variants: dict[str, dict[str, Any]] = {}
    for variant in sorted({r["variant"] for r in records}):  # types were validated above
        rows = [r for r in records if r["variant"] == variant]
        tokens = [r["input_tokens"] for r in rows if r.get("input_tokens") is not None]
        variants[variant] = {
            "tasks": len(rows), "correct": sum(r["correct"] for r in rows),
            "unsupported_high_risk_claims": sum(int(r["unsupported_high_risk_claims"]) for r in rows),
            "median_tool_calls": median(r["tool_calls"] for r in rows),
            "median_input_tokens": median(tokens) if tokens and len(tokens) == len(rows) else None,
            "median_wall_clock_ms": median(r["wall_clock_ms"] for r in rows),
            "failures": sum(bool(r.get("crash") or r.get("timeout")) for r in rows),
        }
    baseline = variants["BASELINE"]
    conclusions: dict[str, Any] = {}
    for name, row in variants.items():
        if name == "BASELINE":
            continue
        comparable = row["tasks"] == baseline["tasks"]
        conclusions[name] = {
            "correctness_regression": row["correct"] < baseline["correct"],
            "unsafe_claims": row["unsupported_high_risk_claims"] > 0,
            "token_improvement": None if row["median_input_tokens"] is None or not baseline["median_input_tokens"]
            else round(1 - row["median_input_tokens"] / baseline["median_input_tokens"], 4),
            "tool_call_improvement": round(1 - row["median_tool_calls"] / max(1, baseline["median_tool_calls"]), 4),
            # Adoption needs a like-for-like task count; fewer tasks than BASELINE is not comparable.
            "adopt": comparable and row["correct"] >= baseline["correct"]
            and row["unsupported_high_risk_claims"] == 0 and row["failures"] <= baseline["failures"],
            "comparable_task_count": comparable,
        }
    return {"status": "MEASURED", "variants": variants, "conclusions": conclusions}


# --------------------------------------------------------------------------- adoption evaluator (spec section 11)

METRIC_FIELDS = ("input_tokens", "output_tokens", "cached_input_tokens", "cost_usd", "tool_calls", "wall_clock_ms", "files_read", "time_to_first_source_ms")
LIVE_TYPE = "native-live"
FIXTURE_NOTE = "fixture/mock/external results can never be converted into live certification"
DEFAULT_MIN_IMPROVEMENT = 0.10  # policy parameter for "meaningful", not a statistical threshold
MIN_N_FOR_STATS = 30
LIVE_PURPOSE = "benchmark"
LIVE_UNVERIFIED = "native-live-unverified"


def _confidence_language(n_tasks: int) -> str:
    if n_tasks < MIN_N_FOR_STATS:
        return (f"n={n_tasks} paired tasks (<{MIN_N_FOR_STATS}): DESCRIPTIVE ONLY. No statistical significance and no "
                "confidence interval is claimed; differences may be noise.")
    return (f"n={n_tasks} paired tasks: a significance test would be possible, but none is computed here; "
            "treat differences as descriptive until one is run.")


def _live_body(record: dict) -> dict:
    return {k: v for k, v in record.items() if k != "live_marker"}


def sign_live_record(record: dict) -> str:
    """HMAC (per-user ``benchmark`` key) over every field of a native-live row except the marker itself. The harness that
    really executed the run attaches it as ``live_marker``; a hand-edited or fabricated row cannot carry a valid one."""
    from .execution import keys
    return keys.sign(LIVE_PURPOSE, _live_body(record))


def _live_marker_ok(record: dict) -> bool:
    try:
        from .execution import keys
        return bool(keys.verify(LIVE_PURPOSE, _live_body(record), record.get("live_marker")))
    except Exception:
        return False


def default_evidence_resolver(ref: Any) -> bool:
    """True only when ``ref`` resolves to a present, hash-verified object in the default evidence-ref store."""
    try:
        from .evidence_refs import EvidenceRefStore
        return bool(EvidenceRefStore().verify(str(ref)).get("ok"))
    except Exception:
        return False


def _task_keys(rows: list[dict]) -> set:
    return {(r["task_id"], r.get("repeat", 0)) for r in rows}


_QUALITY_REASONS = ("correctness regression", "unsupported high-risk claims", "a false graph edge", "more crashes")


def evaluate_adoption(records: Any, min_improvement: float = DEFAULT_MIN_IMPROVEMENT, *,
                      evidence_resolver: Callable[[str], bool] | None = None, min_n: int = MIN_N_FOR_STATS) -> dict:
    """Evaluate variants against BASELINE with the spec section 11 adoption criteria.

    * identical task set (task_id x repeat) is REQUIRED for a variant to be comparable;
    * correctness must not regress; zero unsupported high-risk claims; no accepted false graph edge;
    * a token reduction is reported only when BOTH arms have provider-reported input tokens for every row;
    * an improvement claim additionally needs raw evidence (``evidence_ref``) on every row of both arms;
    * results that are not all ``native-live`` WITH a valid signed ``live_marker`` are FIXTURE_ONLY_NOT_CERTIFIABLE;
    * ``evidence_ref`` must resolve (``evidence_resolver``; default: the evidence-ref store) or the variant cannot be adopted;
    * fewer than ``min_n`` paired tasks per arm (default 30) is DESCRIPTIVE_ONLY, never ADOPT_ELIGIBLE;
    * non-finite numbers, non-integer claim counts and wrongly typed shape/variant are INVALID.
    """
    if isinstance(min_improvement, bool) or not isinstance(min_improvement, (int, float)) or not math.isfinite(min_improvement) or min_improvement < 0:
        return {"status": "INVALID", "errors": ["min_improvement must be a finite non-negative number"], "certifiable": False}
    if isinstance(min_n, bool) or not isinstance(min_n, int) or min_n < 1:
        return {"status": "INVALID", "errors": ["min_n must be a positive integer"], "certifiable": False}
    resolver = evidence_resolver or default_evidence_resolver
    base = compare(records)
    if base["status"] != "MEASURED":
        return {"status": "INVALID", "errors": base["errors"], "certifiable": False}
    def _row_type(r: dict) -> str:
        t = str(r.get("result_type", "offline-fixture"))
        return t if t != LIVE_TYPE or _live_marker_ok(r) else LIVE_UNVERIFIED

    result_types = sorted({_row_type(r) for r in records})
    live = result_types == [LIVE_TYPE]
    live_note = ("native-live rows lack a valid signed live marker: the live claim is NOT verified" if LIVE_UNVERIFIED in result_types else None)
    evidence_ok: dict[str, bool] = {}

    def _evidence_resolves(r: dict) -> bool:
        ref = r.get("evidence_ref")
        if not isinstance(ref, str) or not ref:
            return False
        if ref not in evidence_ok:
            evidence_ok[ref] = bool(resolver(ref))
        return evidence_ok[ref]
    by_variant = {v: [r for r in records if r["variant"] == v] for v in base["variants"]}
    base_rows = by_variant["BASELINE"]
    base_keys = _task_keys(base_rows)
    n_tasks = len({k[0] for k in base_keys})
    repeats = max((r.get("repeat", 0) for r in records), default=0) + 1
    out_variants: dict[str, Any] = {}
    for name, rows in by_variant.items():
        missing = [m for m in METRIC_FIELDS if any(r.get(m) is None for r in rows)]
        out_variants[name] = {"rows": len(rows), "missing_metrics": {m: "UNAVAILABLE" for m in missing}}
    verdicts: dict[str, Any] = {}
    for name, rows in by_variant.items():
        if name == "BASELINE":
            continue
        reasons: list[str] = []
        same_tasks = _task_keys(rows) == base_keys
        if not same_tasks:
            reasons.append("task set differs from BASELINE: not comparable")
        b, v = base["variants"]["BASELINE"], base["variants"][name]
        if v["correct"] < b["correct"]:
            reasons.append("correctness regression versus BASELINE")
        if v["unsupported_high_risk_claims"] > 0:
            reasons.append("unsupported high-risk claims present")
        if any(r.get("false_graph_edges_accepted", 0) for r in rows):
            reasons.append("a false graph edge/call chain was accepted as truth")
        if v["failures"] > b["failures"]:
            reasons.append("more crashes/timeouts than BASELINE")
        if any(r.get("windows_failure") for r in rows):
            reasons.append("Windows-specific failure recorded")
        native_both = all(r.get("input_tokens") is not None and r.get("token_measurement") == "provider-reported"
                          for r in rows + base_rows)
        evidence_both = all(_evidence_resolves(r) for r in rows + base_rows)
        token_red = None
        if native_both and b["median_input_tokens"]:
            token_red = round(1 - v["median_input_tokens"] / b["median_input_tokens"], 4)
        tool_red = round(1 - v["median_tool_calls"] / max(1, b["median_tool_calls"]), 4)
        improvement = []
        if token_red is not None and token_red >= min_improvement:
            improvement.append("tokens")
        if tool_red >= min_improvement:
            improvement.append("tool_calls")
        if not improvement:
            reasons.append("no meaningful improvement shown (keep optional or reject)")
        elif not evidence_both:
            reasons.append("improvement claimed without raw evidence (evidence_ref) that resolves in the evidence store on every row: claim not allowed")
            improvement = []
        n_arm = len({k[0] for k in _task_keys(rows)})
        enough_n = n_arm >= min_n and n_tasks >= min_n
        # Spec section Q: "If a candidate worsens quality, disable it and report." Quality = correctness, unsupported
        # high-risk claims, accepted false graph edges, crashes. Independent of fixture/live: a fixture can still warn.
        quality_worse = any(r.startswith(_QUALITY_REASONS) for r in reasons)
        if not live:
            verdict = "FIXTURE_ONLY_NOT_CERTIFIABLE"
        elif reasons:
            verdict = "REJECT_OR_KEEP_OPTIONAL"
        elif not enough_n:
            verdict = "DESCRIPTIVE_ONLY"
            reasons.append(f"n={min(n_arm, n_tasks)} paired tasks < required minimum {min_n}: descriptive only, never adoption-eligible")
        else:
            verdict = "ADOPT_ELIGIBLE"
        verdicts[name] = {
            "verdict": verdict, "reasons": reasons, "comparable_task_set": same_tasks,
            "token_reduction": token_red if token_red is not None else "NOT_CLAIMABLE: native counts missing for an arm",
            "tool_call_reduction": tool_red, "improvement_basis": improvement,
            "recommended_action": "DISABLED_RECOMMENDED" if quality_worse else None,
            "windows_stability": "NOT_VERIFIED" if not live else ("FAIL" if any(r.get("windows_failure") for r in rows) else "no failure recorded"),
        }
    return {
        "status": "EVALUATED", "result_types": result_types, "certifiable": live and n_tasks >= min_n, "min_n": min_n,
        "certification_note": (live_note or FIXTURE_NOTE) if not live else (
            "all rows are native-live (signed); still requires independent review" if n_tasks >= min_n
            else f"native-live (signed) but n={n_tasks} < {min_n}: descriptive only, not certifiable"),
        "sample": {"tasks_per_arm": n_tasks, "repeats": repeats, "rows_total": len(records),
                   "denominator": f"{n_tasks} tasks x {repeats} repeat(s) per arm"},
        "confidence": _confidence_language(n_tasks),
        "variants": out_variants, "verdicts": verdicts, "min_improvement_policy": min_improvement,
    }
