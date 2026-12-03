"""CLI for the behavioral suite, cost ledger and shared evidence references. Registered from cli.py via ``register``.

``behavior-eval``            run the behavioral scenarios (offline-fixture; exit 1 on any FAIL)
``cost-ledger add|show|recalc|pressure``   cost ledger and budget-pressure advice (never reads auth files, never purchases)
``evidence put|get|verify|list``           content-addressed, versioned evidence references
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


# ------------------------------------------------------------------ behavior-eval

def cmd_behavior_eval(args) -> int:
    from . import behavior_eval as be
    try:
        rep = be.run_suite(args.dir, only=args.only or None)
    except be.EvalError as exc:
        print(f"REFUSED: {exc}")
        return 1
    if args.json:
        _out(rep)
    else:
        for r in rep["results"]:
            print(f"{r['result']:7} {r['id']:9} [{r['category']}] {r['title']}")
            print(f"        component: {r['component']}\n        observed:  {r['observed']}")
        print(f"\n{rep['pass']} passed, {rep['fail']} failed, {rep['skipped']} skipped of {rep['total']} ({rep['result_type']})")
        print(rep["note"])
    return 0 if rep["all_passed"] else 1


# ------------------------------------------------------------------ cost-ledger

def cmd_cost_ledger(args) -> int:
    from .observability import ledger_cost as lc
    try:
        if args.action == "add":
            if args.capabilities:
                rec = lc.capability_record(model=args.model, speed=args.speed, context_limit_tokens=args.context_limit,
                                           quota_remaining_tokens=args.quota_remaining, quota_reset=args.quota_reset,
                                           credits_usd=args.credits_usd, approved_spend_usd=args.approved_spend_usd,
                                           declared_by=args.declared_by, phase=args.phase)
            else:
                if not args.source:
                    print("REFUSED: usage rows need --source native|estimate (native and estimated counts are never mixed)")
                    return 1
                rec = lc.usage_record(source=args.source, model=args.model, provider=args.provider, phase=args.phase, task_id=args.task,
                                      input_uncached_tokens=args.input_uncached, input_cached_tokens=args.input_cached,
                                      output_tokens=args.output, wall_clock_ms=args.wall_clock_ms, retries=args.retries,
                                      cost_usd=args.cost_usd, units_completed=args.units_completed)
            path = lc.append(rec, args.home)
            _out({"recorded": rec, "ledger": str(path)})
        elif args.action == "show":
            _out(lc.summarize(lc.read(args.home)))
        elif args.action == "recalc":
            _out(lc.recalculate(lc.read(args.home), remaining_units=args.remaining_units))
        elif args.action == "pressure":
            quota, projected = args.quota_remaining, args.projected_remaining
            if quota is None:
                caps = [r for r in lc.read(args.home) if r.get("kind") == "capabilities"]
                quota = caps[-1].get("quota_remaining_tokens") if caps else None
            if projected is None and args.remaining_units is not None:
                projected = lc.recalculate(lc.read(args.home), remaining_units=args.remaining_units).get("projected_remaining_tokens")
            _out(lc.budget_pressure(quota_remaining_tokens=quota, projected_remaining_tokens=projected, parallelism=args.parallelism,
                                    context_tokens=args.context_tokens, current_tier=args.current_tier,
                                    approved_cheaper_tiers=args.approved_tier or [], requested_reductions=args.reduce or []))
    except lc.CostLedgerError as exc:
        print(f"REFUSED: {exc}")
        return 1
    return 0


# ------------------------------------------------------------------ evidence

def cmd_evidence(args) -> int:
    from . import evidence_refs as er
    store = er.EvidenceRefStore(args.home)
    try:
        if args.action == "put":
            data = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
            attest = None
            if getattr(args, "attest", None):
                parts = args.attest.split(":")
                if len(parts) != 3 or not all(parts):
                    print("REFUSED: --attest needs PLAN_ID:TASK_ID:EVIDENCE_NAME")
                    return 1
                attest = {"plan_id": parts[0], "task_id": parts[1], "evidence_name": parts[2], "producer": "operator"}
            rec = store.put(data, kind=args.kind, name=args.name, source_commit=args.source_commit, summary=args.summary,
                            on_secret=args.on_secret, attest=attest)
            _out(rec)
        elif args.action == "get":
            blob, meta = store.get(args.ref)
            if args.meta_only:
                _out(meta)
            else:
                sys.stdout.buffer.write(blob)
        elif args.action == "verify":
            res = store.verify(args.ref)
            _out(res)
            return 0 if res["ok"] else 1
        elif args.action == "list":
            _out(store.list(kind=args.kind, name=args.name))
    except (er.EvidenceRefError, OSError) as exc:
        print(f"REFUSED: {exc}")
        return 1
    return 0


# ------------------------------------------------------------------ registration

def register(sub) -> None:
    x = sub.add_parser("behavior-eval", help="Run the behavioral evaluation suite (real components, temp fixtures; offline-fixture results)")
    x.add_argument("--dir", default=None, help="scenario directory (default: benchmarks/v0.4.0/behavioral)")
    x.add_argument("--only", action="append", help="run only this scenario id (repeatable)")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_behavior_eval)

    x = sub.add_parser("cost-ledger", help="Cost ledger: add/show/recalc/pressure (declared or UNKNOWN; never reads auth files or purchases)")
    x.add_argument("action", choices=["add", "show", "recalc", "pressure"])
    x.add_argument("--home", default=None, help="ledger home (default: SHABI_OBS_HOME or the per-user state dir)")
    x.add_argument("--capabilities", action="store_true", help="add: record declared model/speed/context/quota/credits (omitted => UNKNOWN)")
    x.add_argument("--source", choices=["native", "estimate"], help="add: usage row source")
    x.add_argument("--model", default=None)
    x.add_argument("--provider", default=None)
    x.add_argument("--speed", default=None)
    x.add_argument("--phase", default=None)
    x.add_argument("--task", default=None)
    x.add_argument("--declared-by", default="operator")
    x.add_argument("--context-limit", type=int, default=None)
    x.add_argument("--quota-remaining", type=int, default=None)
    x.add_argument("--quota-reset", default=None)
    x.add_argument("--credits-usd", type=float, default=None)
    x.add_argument("--approved-spend-usd", type=float, default=None)
    x.add_argument("--input-uncached", type=int, default=None)
    x.add_argument("--input-cached", type=int, default=None)
    x.add_argument("--output", type=int, default=None)
    x.add_argument("--wall-clock-ms", type=float, default=None)
    x.add_argument("--retries", type=int, default=0)
    x.add_argument("--cost-usd", type=float, default=None)
    x.add_argument("--units-completed", type=int, default=0, help="add: work units (e.g. verified tasks) this row covers")
    x.add_argument("--remaining-units", type=int, default=None, help="recalc/pressure: work units still to do")
    x.add_argument("--projected-remaining", type=int, default=None, help="pressure: projected remaining tokens")
    x.add_argument("--parallelism", type=int, default=2)
    x.add_argument("--context-tokens", type=int, default=None)
    x.add_argument("--current-tier", default=None)
    x.add_argument("--approved-tier", action="append", help="pressure: operator-approved cheaper tier on the SAME provider (repeatable)")
    x.add_argument("--reduce", action="append", help="pressure: a reduction being considered (mandatory ones are refused)")
    x.set_defaults(func=cmd_cost_ledger)

    x = sub.add_parser("evidence", help="Shared content-addressed evidence references: put/get/verify/list")
    x.add_argument("action", choices=["put", "get", "verify", "list"])
    x.add_argument("ref", nargs="?", help="get/verify: sha256:<hex> or name[@version]")
    x.add_argument("--home", default=None)
    x.add_argument("--file", default="-", help="put: file to store ('-' = stdin)")
    x.add_argument("--kind", default=None, help="put/list: repo-snapshot|diff|log|test-output|file|report|other")
    x.add_argument("--name", default=None, help="put/list: logical name (versions increment on changed content)")
    x.add_argument("--source-commit", default=None)
    x.add_argument("--summary", default=None)
    x.add_argument("--on-secret", choices=["redact", "refuse"], default="redact")
    x.add_argument("--meta-only", action="store_true", help="get: print the metadata record instead of the bytes")
    x.add_argument("--attest", default=None, metavar="PLAN_ID:TASK_ID:EVIDENCE_NAME",
                   help="put: sign an OPERATOR attestation binding this blob to a plan/task/evidence name (the hook completion gate accepts only attested records)")
    x.set_defaults(func=_evidence_dispatch)


def _evidence_dispatch(args) -> int:
    if args.action == "put" and not args.kind:
        args.kind = "other"
    if args.action in ("get", "verify") and not args.ref:
        print("REFUSED: a reference is required (sha256:<hex> or name[@version])")
        return 1
    return cmd_evidence(args)
