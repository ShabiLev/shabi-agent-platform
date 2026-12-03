"""Cost ledger and budget-pressure policy (spec Part I section P).

* The ledger records what the harness/operator DECLARES about model, speed, context limit, quota, reset and
  credits; anything not declared is the literal ``UNKNOWN``. Nothing here reads auth/credential files or calls
  a provider/account endpoint: values arrive only as explicit arguments.
* Usage rows keep native counts and estimates apart (never summed), and cached / uncached / output tokens apart.
* ``recalculate`` projects remaining cost from OBSERVED usage per completed work unit, never from a fixed guess.
* ``budget_pressure`` returns advisory actions (reduce parallelism/context, move to an operator-approved cheaper
  tier). It never drops mandatory tests/reviews/gates, never purchases, and never switches provider/account.

Offline, stdlib only. Label of every output: ``offline-fixture`` unless the rows are native-declared (self-reported, never verified live).
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..redaction import looks_secret
from .tokens import ledger_home

UNKNOWN = "UNKNOWN"
SOURCES = ("native", "estimate")
# A "native" row is what the caller DECLARES the provider reported; the ledger cannot verify that. It is therefore labelled
# native-declared (self-reported), never native-live: only benchmark_ab's signed live marker can establish a live run.
NATIVE_DECLARED = "native-declared"
LEDGER_FILE = "cost-ledger.jsonl"
CAPABILITY_FIELDS = ("model", "speed", "context_limit_tokens", "quota_remaining_tokens", "quota_reset", "credits_usd",
                     "approved_spend_usd")
NUMERIC_CAPABILITY = ("context_limit_tokens", "quota_remaining_tokens", "credits_usd", "approved_spend_usd")
USAGE_COUNTS = ("input_uncached_tokens", "input_cached_tokens", "output_tokens")
MANDATORY = ("tests", "review", "gates", "evidence", "security_review", "independent_qa")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")
_SECRETISH = re.compile(r"(sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|bearer\s+\S{12,}|eyJ[A-Za-z0-9_-]{10,}\.)", re.I)
_AUTH_PATH = re.compile(r"(auth|credential|secret|token|cookie|\.netrc|id_rsa|\.aws)", re.I)

DEFAULT_POLICY: dict[str, Any] = {
    "tight_ratio": 0.8,       # projected / quota at or above this: tight
    "exhausted_ratio": 1.0,   # at or above this: stop optional work, checkpoint
    "min_parallelism": 1,
    "context_reduction": 0.5,  # advisory factor
    "min_units_for_confidence": 3,
}


class CostLedgerError(ValueError):
    pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ledger_path(home: str | os.PathLike | None = None) -> Path:
    return ledger_home(home) / LEDGER_FILE


def _num(v: Any, name: str, *, integer: bool = False) -> int | float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0 or v in (math.inf,):
        raise CostLedgerError(f"{name} must be a non-negative number or UNKNOWN")
    if integer and int(v) != v:
        raise CostLedgerError(f"{name} must be an integer")
    return int(v) if integer else v


def _text(v: Any, name: str, limit: int = 120) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise CostLedgerError(f"{name} must be a non-empty string of at most {limit} characters")
    if _SECRETISH.search(v) or looks_secret(v):
        raise CostLedgerError(f"{name} looks like a credential and was refused")
    if _AUTH_PATH.search(v) and ("/" in v or "\\" in v):
        raise CostLedgerError(f"{name} looks like an auth/credential file path; the ledger never reads those")
    return v.strip()


# ------------------------------------------------------------ record builders

def capability_record(**declared: Any) -> dict:
    """Declared harness/operator facts. Missing or UNKNOWN => the literal UNKNOWN (never guessed)."""
    extra = set(declared) - set(CAPABILITY_FIELDS) - {"declared_by", "task_id", "phase"}
    if extra:
        raise CostLedgerError(f"unknown capability fields: {sorted(extra)}")
    rec: dict[str, Any] = {"kind": "capabilities", "ts": _now(), "label": "offline-fixture"}
    for f in CAPABILITY_FIELDS:
        v = declared.get(f)
        if v is None or (isinstance(v, str) and v.strip().upper() == UNKNOWN):
            rec[f] = UNKNOWN
        elif f in NUMERIC_CAPABILITY:
            rec[f] = _num(v, f, integer=f.endswith("tokens"))
        else:
            rec[f] = _text(v, f)
    rec["declared_by"] = _text(declared.get("declared_by") or "operator", "declared_by", 60)
    if declared.get("phase"):
        rec["phase"] = _text(declared["phase"], "phase", 60)
    return rec


def usage_record(*, source: str, model: str | None = None, phase: str | None = None, task_id: str | None = None,
                 input_uncached_tokens: Any = None, input_cached_tokens: Any = None, output_tokens: Any = None,
                 wall_clock_ms: Any = None, retries: Any = 0, cost_usd: Any = None, provider: str | None = None,
                 units_completed: Any = 0) -> dict:
    if source not in SOURCES:
        raise CostLedgerError(f"source must be one of {SOURCES}: native counts and estimates are never mixed")
    rec: dict[str, Any] = {"kind": "usage", "ts": _now(), "source": source,
                           "label": NATIVE_DECLARED if source == "native" else "offline-fixture"}
    rec["model"] = _text(model, "model") if model else UNKNOWN
    rec["provider"] = _text(provider, "provider") if provider else UNKNOWN
    for name, v in (("phase", phase), ("task_id", task_id)):
        if v:
            if not _ID.match(v):
                raise CostLedgerError(f"{name} must be a plain identifier")
            rec[name] = v
    given = False
    for f, v in (("input_uncached_tokens", input_uncached_tokens), ("input_cached_tokens", input_cached_tokens),
                 ("output_tokens", output_tokens)):
        if v is None:
            rec[f] = UNKNOWN
        else:
            rec[f] = _num(v, f, integer=True)
            given = True
    rec["wall_clock_ms"] = UNKNOWN if wall_clock_ms is None else _num(wall_clock_ms, "wall_clock_ms")
    rec["retries"] = _num(retries, "retries", integer=True)
    rec["cost_usd"] = UNKNOWN if cost_usd is None else _num(cost_usd, "cost_usd")
    rec["units_completed"] = _num(units_completed, "units_completed", integer=True)
    if not given and rec["cost_usd"] == UNKNOWN and rec["wall_clock_ms"] == UNKNOWN:
        raise CostLedgerError("a usage record needs at least one observed metric")
    return rec


# ------------------------------------------------------------ persistence

def append(record: Mapping[str, Any], home: str | os.PathLike | None = None) -> Path:
    path = ledger_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise CostLedgerError("ledger file must not be a symbolic link")
    line = json.dumps(dict(record), sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    with open(path, "ab") as fh:  # O_APPEND: one write per record
        fh.write(line.encode("ascii"))
        fh.flush()
        os.fsync(fh.fileno())
    return path


def read(home: str | os.PathLike | None = None) -> list[dict]:
    path = ledger_path(home)
    out: list[dict] = []
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(raw)
        except ValueError:
            continue  # a torn/garbled line is skipped, never guessed at
        if isinstance(rec, dict) and rec.get("kind") in ("capabilities", "usage"):
            out.append(rec)
    return out


# ------------------------------------------------------------ aggregation

def _sum(rows: Iterable[Mapping[str, Any]], key: str) -> dict:
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float)) and not isinstance(r.get(key), bool)]
    return {"value": sum(vals) if vals else UNKNOWN, "records_reporting": len(vals)}


def summarize(records: Iterable[Mapping[str, Any]]) -> dict:
    recs = list(records)
    usage = [r for r in recs if r.get("kind") == "usage"]
    caps = [r for r in recs if r.get("kind") == "capabilities"]
    sections: dict[str, Any] = {}
    for src in SOURCES:
        rows = [r for r in usage if r.get("source") == src]
        sections[src] = {"records": len(rows),
                         **{k: _sum(rows, k) for k in USAGE_COUNTS + ("wall_clock_ms", "retries", "cost_usd")}}
    unknown_rows = [r for r in usage if r.get("source") not in SOURCES]
    if unknown_rows:
        sections["unknown"] = {"records": len(unknown_rows), "note": "usage rows without a valid source field: not counted as native or estimate"}
    return {"result_type": "offline-fixture" if not any(r.get("source") == "native" for r in usage) else "native-declared-ledger",
            "capabilities": caps[-1] if caps else {f: UNKNOWN for f in CAPABILITY_FIELDS},
            "usage": sections, "by_model": _by(usage, "model"),
            "note": "native and estimated figures are reported separately and never added together; UNKNOWN means nobody reported it"}


def _by(usage: list[Mapping[str, Any]], key: str) -> dict:
    out: dict[str, Any] = {}
    for r in usage:
        g = out.setdefault(str(r.get(key, UNKNOWN)), {"records": 0, "native_tokens": 0, "estimated_tokens": 0, "unknown_source_tokens": 0})
        g["records"] += 1
        tok = sum(r[k] for k in USAGE_COUNTS if isinstance(r.get(k), int))
        # a row with no/invalid source is neither native nor an estimate: it is reported as unknown, never as native
        bucket = {"native": "native_tokens", "estimate": "estimated_tokens"}.get(r.get("source"), "unknown_source_tokens")
        g[bucket] += tok
    return out


def _tokens(r: Mapping[str, Any]) -> int:
    return sum(r[k] for k in USAGE_COUNTS if isinstance(r.get(k), int) and not isinstance(r.get(k), bool))


def recalculate(records: Iterable[Mapping[str, Any]], *, remaining_units: int, policy: Mapping[str, Any] | None = None) -> dict:
    """Remaining cost projected from observed usage per completed work unit. No observation => UNKNOWN."""
    pol = {**DEFAULT_POLICY, **(policy or {})}
    if isinstance(remaining_units, bool) or not isinstance(remaining_units, int) or remaining_units < 0:
        raise CostLedgerError("remaining_units must be a non-negative integer")
    usage = [r for r in records if r.get("kind") == "usage"]
    native = [r for r in usage if r.get("source") == "native"]
    est = [r for r in usage if r.get("source") == "estimate"]
    basis_rows, basis = (native, "native") if any(_tokens(r) for r in native) else (est, "estimate")
    units = sum(r.get("units_completed", 0) for r in basis_rows if isinstance(r.get("units_completed"), int))
    tokens = sum(_tokens(r) for r in basis_rows)
    out: dict[str, Any] = {"result_type": "offline-fixture", "remaining_units": remaining_units, "basis": basis if basis_rows else None,
                           "observed_tokens": tokens if basis_rows else UNKNOWN, "units_completed": units}
    if not basis_rows or units <= 0 or tokens <= 0:
        out.update(status=UNKNOWN, projected_remaining_tokens=UNKNOWN, per_unit_tokens=UNKNOWN,
                   reason="no observed usage with completed work units yet; a fixed guess is never substituted")
        return out
    per_unit = tokens / units
    retried = sum(r.get("retries", 0) for r in basis_rows if isinstance(r.get("retries"), int))
    out.update(status="PROJECTED", per_unit_tokens=round(per_unit, 2), projected_remaining_tokens=int(math.ceil(per_unit * remaining_units)),
               retries_observed=retried,
               confidence="LOW" if units < int(pol["min_units_for_confidence"]) else "MODERATE",
               method="observed tokens / completed units x remaining units",
               caveat="estimate-based projection" if basis == "estimate" else "projection from native counts; later work may differ")
    costs = [r["cost_usd"] for r in basis_rows if isinstance(r.get("cost_usd"), (int, float)) and not isinstance(r.get("cost_usd"), bool)]
    if costs and len(costs) == len(basis_rows):
        out["projected_remaining_cost_usd"] = round(sum(costs) / units * remaining_units, 4)
    else:
        out["projected_remaining_cost_usd"] = UNKNOWN
    return out


# ------------------------------------------------------------ budget pressure

def budget_pressure(*, quota_remaining_tokens: Any, projected_remaining_tokens: Any, parallelism: int = 2, context_tokens: int | None = None,
                    current_tier: str | None = None, approved_cheaper_tiers: Iterable[str] = (), requested_reductions: Iterable[str] = (),
                    policy: Mapping[str, Any] | None = None) -> dict:
    """Advisory budget-pressure decision. Mandatory tests/reviews/gates/evidence are NEVER dropped; no purchase and no
    provider/account switch is ever proposed (a cheaper tier must be pre-approved by the operator and is only advised)."""
    pol = {**DEFAULT_POLICY, **(policy or {})}
    if isinstance(parallelism, bool) or not isinstance(parallelism, int) or parallelism < 1:
        raise CostLedgerError("parallelism must be a positive integer")
    mandatory = {m: "KEPT" for m in MANDATORY}
    refused = [{"requested": r, "reason": "mandatory test/review/gate/evidence is never reduced for cost"}
               for r in requested_reductions if str(r).lower() in MANDATORY]
    tiers = [t for t in approved_cheaper_tiers if isinstance(t, str) and t.strip()]
    result: dict[str, Any] = {"result_type": "offline-fixture", "mandatory": mandatory, "refused_reductions": refused,
                              "purchase": "NEVER", "provider_switch": "NEVER", "actions": []}

    def known(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0

    if not known(quota_remaining_tokens) or not known(projected_remaining_tokens):
        result.update(status=UNKNOWN, ratio=UNKNOWN,
                      reason="quota or projected usage is UNKNOWN; no pressure is assumed and no fixed guess is used")
        result["actions"] = [{"action": "record_unknowns", "detail": "declare quota/model via 'cost-ledger add --capabilities' when the harness exposes them"}]
        return result
    ratio = float("inf") if quota_remaining_tokens == 0 and projected_remaining_tokens > 0 else (
        0.0 if projected_remaining_tokens == 0 else projected_remaining_tokens / quota_remaining_tokens)
    result["ratio"] = round(ratio, 4) if ratio != float("inf") else "inf"
    if ratio >= float(pol["exhausted_ratio"]):
        result["status"] = "EXHAUSTED"
        result["actions"] = [
            {"action": "checkpoint_and_stop_optional_work", "detail": "persist a checkpoint and a redacted handoff; keep all mandatory gates pending"},
            {"action": "reduce_parallelism", "from": parallelism, "to": int(pol["min_parallelism"])},
            {"action": "request_operator_decision", "detail": "authorized quota/spend is insufficient; do not purchase, bypass or switch provider/account"}]
    elif ratio >= float(pol["tight_ratio"]):
        result["status"] = "TIGHT"
        result["actions"].append({"action": "reduce_parallelism", "from": parallelism, "to": max(int(pol["min_parallelism"]), parallelism - 1)})
        if known(context_tokens) and context_tokens:
            result["actions"].append({"action": "reduce_context", "from": context_tokens,
                                      "to": int(context_tokens * float(pol["context_reduction"])),
                                      "how": "progressive disclosure / evidence references; critical evidence stays uncompressed"})
        else:
            result["actions"].append({"action": "reduce_context", "how": "progressive disclosure / evidence references"})
        if tiers:
            result["actions"].append({"action": "advise_cheaper_approved_tier", "from": current_tier or UNKNOWN, "to": tiers[0],
                                      "condition": "operator-approved tier on the SAME provider/account; routine work only"})
        else:
            result["actions"].append({"action": "no_approved_cheaper_tier", "detail": "none declared; staying on the current model"})
    else:
        result["status"] = "OK"
    return result
