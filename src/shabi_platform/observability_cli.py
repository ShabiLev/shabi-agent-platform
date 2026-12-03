"""Observability commands (W4b), registered from cli.py via ``register(subparsers)``:

``token-report``, ``token-ingest``, ``context-budget``, ``compress``, ``benchmark-ab``,
``benchmark-baseline``, ``route-check``. Offline only; nothing here calls a provider or a model.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .observability import baseline as bl
from .observability import compression as comp
from .observability import context_loading as cl
from .observability import tokens as tk


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _project(args) -> dict:
    from .core import load_manifest
    from .registry import load_yaml
    if getattr(args, "project", None):
        data = load_yaml(Path(args.project))
    else:
        _, data = load_manifest()
    return data if isinstance(data, dict) else {}


def _load_records(path: str) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(data, dict):
        data = data.get("records", [])
    if not isinstance(data, list):
        raise ValueError("records file must be a JSON list, {records: [...]} or JSONL")
    return data


# ------------------------------------------------------------------ token-report

def _print_sections(rep: dict) -> None:
    for group, sections in rep["aggregation"]["groups"].items():
        print(f"\n== {rep['aggregation']['group_by']}: {group} ==")
        for src in ("native", "estimate", "unavailable"):
            sec = sections[src]
            if not sec["records"]:
                continue
            head = {"native": "NATIVE (provider/harness reported)",
                    "estimate": "ESTIMATE (local guess; separate from native)",
                    "unavailable": "UNAVAILABLE (nobody reported)"}[src]
            print(f"-- {head}: {sec['records']} record(s)")
            for m, v in sec["metrics"].items():
                print(f"   {m:22} {v['value']}  (reporting: {v['records_reporting']})")
            print(f"   {'total_tokens':22} {sec['total_tokens']['value']}")


def cmd_token_report(args) -> int:
    records: list[dict] = []
    ledger_info = None
    if args.records:
        records = [tk.normalize_record(r) for r in _load_records(args.records)]
    else:
        led = tk.TokenLedger(args.ledger_home).read()
        records = led["records"]
        ledger_info = {"chain_ok": led["chain_ok"], "broken_at_line": led["broken_at_line"], "corrupt_lines": led["corrupt_lines"]}
    rep = tk.build_report(records, args.by, ledger_info)
    if args.json:
        _out(rep)
    else:
        print("Token report (offline; metrics nobody reported are UNAVAILABLE, never zero)")
        if ledger_info:
            print("Ledger chain:", "OK" if ledger_info["chain_ok"] else f"BROKEN at line {ledger_info['broken_at_line']}")
        if not records:
            print("No records: all metrics UNAVAILABLE.")
        _print_sections(rep)
    return 0 if not ledger_info or ledger_info["chain_ok"] else 1


# ------------------------------------------------------------------ token-ingest

def cmd_token_ingest(args) -> int:
    paths = list(args.files)
    if args.discover:
        home = Path.home()
        root = home / (".claude/projects" if args.format == "claude-code" else ".codex/sessions")
        found = sorted(root.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:args.limit] if root.is_dir() else []
        paths += [str(p) for p in found]
    if not paths:
        print("ERROR: give FILE(s) or --discover")
        return 2
    print(f"Format {args.format}: {tk.FORMAT_STATUS[args.format]}")
    records: list[dict] = []
    for p in paths:
        try:
            records += tk.ingest_log(args.format, p)
        except tk.TokenError as exc:
            print(f"SKIPPED {Path(p).name}: {exc}")
    res = tk.TokenLedger(args.ledger_home).append(records)
    summary = {"files": len(paths), "records_parsed": len(records), "ledger": res, "native_only": True}
    if args.mission_control_project:
        summary["mission_control"] = tk.feed_mission_control(records, args.mission_control_project, args.mc_home)
    _out(summary)
    return 0


# ------------------------------------------------------------------ context-budget

def cmd_context_budget(args) -> int:
    from .core import build_plan
    plan = build_plan(args.task, _project(args))
    rep = plan["context_loading"]
    if args.json:
        _out(rep)
    else:
        print(cl.explain(rep))
    return 1 if rep["budget"]["status"] == "BLOCKED" else 0


# ------------------------------------------------------------------ compress

def cmd_compress(args) -> int:
    text = Path(args.file).read_text(encoding="utf-8", errors="strict")
    project = _project(args) if args.project else {}
    if args.assume_lossless_project:
        project = {"context": {"compression": {"mode": "lossless"}}}
        print("NOTE: --assume-lossless-project: simulating a project that opted in to lossless (platform default is OFF)", file=sys.stderr)
    res = comp.compress(text, args.payload_class, args.mode, project)
    if args.out and res["applied"]:
        Path(args.out).write_text(res["output"], encoding="utf-8", newline="")
    summary = {k: v for k, v in res.items() if k != "output"}
    _out(summary)
    return 0 if res["status"] in ("COMPRESSED", "NO_GAIN", "BYPASSED") else 1


# ------------------------------------------------------------------ benchmark-ab

def cmd_benchmark_ab(args) -> int:
    from .benchmark_ab import evaluate_adoption
    records = _load_records(args.file)
    rep = evaluate_adoption(records, args.min_improvement, min_n=args.min_n)
    if args.json:
        _out(rep)
    else:
        print(f"Benchmark A/B: status {rep['status']}  certifiable={rep['certifiable']}")
        if rep["status"] == "INVALID":
            [print("  -", e) for e in rep["errors"]]
        else:
            print(rep["certification_note"])
            print("Sample:", rep["sample"]["denominator"])
            print(rep["confidence"])
            for v, row in rep["verdicts"].items():
                print(f"  {v}: {row['verdict']}  token_reduction={row['token_reduction']}  tool_call_reduction={row['tool_call_reduction']}")
                [print("      -", r) for r in row["reasons"]]
            for v, row in rep["variants"].items():
                if row["missing_metrics"]:
                    print(f"  {v}: missing metrics {sorted(row['missing_metrics'])} (UNAVAILABLE)")
    if rep["status"] == "INVALID":
        return 1
    if args.require_live and not rep["certifiable"]:
        print("REFUSED: --require-live but results are not all native-live; fixture results are never live certification")
        return 1
    return 0


# ------------------------------------------------------------------ benchmark-baseline

def cmd_benchmark_baseline(args) -> int:
    rep = bl.run_baseline()
    if args.write:
        dest = Path(args.write)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(rep, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print("wrote", dest)
    if args.json or not args.write:
        _out(rep)
    else:
        t = rep["totals"]
        print(f"Offline baseline ({rep['result_type']}) at {rep['baseline_sha']}: naive {t['naive_estimated_tokens']} est. tokens "
              f"vs progressive {t['progressive_estimated_tokens']} est. tokens over {t['categories_without_problems']} categories")
    return 0 if all(not c["problems"] for c in rep["categories"]) else 1


# ------------------------------------------------------------------ route-check

def cmd_route_check(args) -> int:
    from .context_policy import model_policy_decision
    project = _project(args) if (args.project or not args.no_project) else {}
    request = {"provider": args.provider, "provider_kind": args.kind, "model_tier": args.tier,
               "risk": args.risk, "data_classification": args.data_classification}
    dec = model_policy_decision(request, project)
    dec["actual_model_verified"] = False
    dec["gateway"] = "NOT_CONNECTED"
    dec["note"] = ("Policy decision only. No model gateway exists in this repository; the model that would really serve a "
                   "request is not verified (actual_model_verified: false).")
    if args.json:
        _out(dec)
    else:
        print(f"{dec['decision']}: provider={dec['provider']} tier={dec['requested_tier']} actual_model_verified=false gateway=NOT_CONNECTED")
        [print("  -", r) for r in dec["reasons"]]
    return 0 if dec["decision"] == "ALLOW" else 1


# ------------------------------------------------------------------ tokview / graph-verify (P2-10.1-01, P2-8.1-04)

def cmd_tokview(args) -> int:
    """``shabi tokview status|check``: validate the EXPERIMENTAL adapter config. Never starts TokView; a failure is
    reported (UNAVAILABLE) and never raises into the shabi run."""
    from . import tokview_adapter as tv
    if getattr(args, "config", None):
        def _run():
            import yaml
            return tv.validate_config(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")))
        res = tv.isolated(_run)
        out = ({"status": "UNAVAILABLE", "problems": [res["reason"]], "live": False} if res["status"] != "OK"
               else {"status": "REFUSED" if res["value"] else "VALID_DISABLED", "problems": res["value"], "live": False})
    else:
        out = tv.check()
    out["note"] = "TokView is EXPERIMENTAL and disabled; this command only validates config and never starts or calls it."
    if args.json:
        _out(out)
    else:
        print(f"TokView adapter: {out['status']} (live=False)")
        [print("  -", p) for p in out["problems"]]
    return 1 if out["status"] == "REFUSED" else 0


def cmd_graph_verify(args) -> int:
    """``shabi graph-verify EDGES.json --root DIR``: label each code-graph edge TRUSTED / NOT_TRUSTED against real source."""
    from .context_policy import gate_graph_edges
    root = Path(args.root).resolve()
    try:
        data = json.loads(Path(args.edges).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read edges file: {exc}")
        return 2
    edges = data.get("edges") if isinstance(data, dict) else data
    if not isinstance(edges, list):
        print("ERROR: edges file must be a JSON list (or {\"edges\": [...]})")
        return 2
    files: dict[str, str] = {}
    for e in edges:
        rel = e.get("source_file") if isinstance(e, dict) else None
        if isinstance(rel, str) and rel not in files:
            target = (root / rel).resolve()
            try:
                target.relative_to(root)
                files[rel] = target.read_text(encoding="utf-8")
            except (ValueError, OSError):
                pass  # outside root / unreadable: the edge stays NOT_VERIFIED -> NOT_TRUSTED
    res = gate_graph_edges(edges, files, tolerance=args.tolerance)
    if args.json:
        _out(res)
    else:
        for e in res["edges"]:
            print(f"{e['trust']}: {e['status']}: {e['reason']}")
        print(f"gate: {'ALLOWED' if res['allowed'] else 'BLOCKED'} ({res['trusted']} trusted, {res['not_trusted']} not trusted)")
    return 0 if res["allowed"] else 1


def cmd_intake_verify(args) -> int:
    """``shabi intake-verify TOOL [--artifact F | --digest D] [--signature B64 --public-key PEMFILE]``: digest pin + signature
    evidence check for a registered tool. Offline; exit 0 only for PIN_EVIDENCE_VERIFIED."""
    from .intake import verify_pin_evidence
    from .registry import load_bundle
    bundle = load_bundle()
    tool = bundle.tools.get(args.tool)
    if tool is None:
        print(f"ERROR: unknown tool {args.tool!r}")
        return 2
    gov = tool.get("governance") if isinstance(tool.get("governance"), dict) else {}
    try:
        key = Path(args.public_key).read_text(encoding="utf-8") if args.public_key else None
    except OSError as exc:
        print(f"ERROR: cannot read public key: {type(exc).__name__}")
        return 2
    res = verify_pin_evidence(gov.get("integrity_digest"), artifact_path=args.artifact, supplied_digest=args.digest,
                              signature_b64=args.signature, public_key_pem=key)
    res["tool"] = args.tool
    res["trust_tier"] = gov.get("trust_tier")
    if args.json:
        _out(res)
    else:
        print(f"{args.tool}: {res['status']} (digest={res['digest']['status']}, signature={res['signature']['status']}, trust_tier={res['trust_tier']} unchanged)")
    return 0 if res["status"] == "PIN_EVIDENCE_VERIFIED" else 1


# ------------------------------------------------------------------ registration

def register(sub) -> None:
    x = sub.add_parser("token-report", help="Token usage report from the ledger or a records file (native vs estimate vs UNAVAILABLE)")
    x.add_argument("--records", help="JSON/JSONL file of usage records (default: the local ledger)")
    x.add_argument("--ledger-home")
    x.add_argument("--by", choices=["task_id", "session_id", "agent", "provider", "model"])
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_token_report)

    x = sub.add_parser("token-ingest", help="Ingest native token counts from local Claude Code / Codex logs (numbers only)")
    x.add_argument("--format", required=True, choices=sorted(tk.ADAPTERS))
    x.add_argument("files", nargs="*")
    x.add_argument("--discover", action="store_true", help="also scan the default local log directory (read-only)")
    x.add_argument("--limit", type=int, default=20)
    x.add_argument("--ledger-home")
    x.add_argument("--mission-control-project", help="also feed Mission Control (public ingest) under this project id")
    x.add_argument("--mc-home")
    x.set_defaults(func=cmd_token_ingest)

    x = sub.add_parser("context-budget", help="Show loaded-now vs deferred capabilities with estimated tokens and the budget check")
    x.add_argument("task")
    x.add_argument("--project", help="project manifest (default: .shabi/project.yaml)")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_context_budget)

    x = sub.add_parser("compress", help="Policy-gated lossless-safe compression with automatic exactness probes (lossy NOT_CONNECTED)")
    x.add_argument("file")
    x.add_argument("--class", dest="payload_class", required=True)
    x.add_argument("--mode", default="lossless", choices=["off", "lossless", "lossy_low_risk"])
    x.add_argument("--project")
    x.add_argument("--assume-lossless-project", action="store_true")
    x.add_argument("--out")
    x.set_defaults(func=cmd_compress)

    x = sub.add_parser("benchmark-ab", help="Evaluate A/B benchmark records against the section 11 adoption criteria")
    x.add_argument("file")
    x.add_argument("--min-improvement", type=float, default=0.10)
    x.add_argument("--min-n", type=int, default=30, help="minimum paired tasks per arm for a certifiable verdict (default 30)")
    x.add_argument("--require-live", action="store_true")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_benchmark_ab)

    x = sub.add_parser("benchmark-baseline", help="Offline whole-file vs progressive loading estimate over this repository")
    x.add_argument("--write", help="write the JSON evidence file here")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_benchmark_baseline)

    x = sub.add_parser("route-check", help="Model routing policy decision (gateway NOT_CONNECTED; actual model never verified)")
    x.add_argument("--provider", required=True)
    x.add_argument("--kind", required=True, help="provider kind: api|local|self_hosted|gateway|web_cookie|unknown")
    x.add_argument("--tier", required=True)
    x.add_argument("--data-classification", dest="data_classification")
    x.add_argument("--risk", default="high")
    x.add_argument("--project")
    x.add_argument("--no-project", action="store_true", help="evaluate against an empty manifest")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_route_check)

    x = sub.add_parser("tokview", help="Validate the EXPERIMENTAL TokView adapter config (never starts TokView; failures never break shabi)")
    x.add_argument("action", choices=["status", "check"])
    x.add_argument("--config", help="validate this config file instead of config/tokview-adapter.yaml")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_tokview)

    x = sub.add_parser("graph-verify", help="Verify code-graph edges against real source lines; unverified edges are NOT_TRUSTED")
    x.add_argument("edges", help="JSON list of edges {kind, source_file, source_line, target_symbol}")
    x.add_argument("--root", default=".", help="repository root the edge source files are read from (default .)")
    x.add_argument("--tolerance", type=int, default=0)
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_graph_verify)

    x = sub.add_parser("intake-verify", help="Digest pin + signature evidence check for a registered tool (offline; NOT_VERIFIED when evidence is absent)")
    x.add_argument("tool")
    x.add_argument("--artifact", help="local artifact whose digest is compared with the recorded integrity_digest")
    x.add_argument("--digest", help="separately supplied digest to compare (sha256:<hex> or sha512:<hex>)")
    x.add_argument("--signature", help="base64 Ed25519 signature over the recorded digest text")
    x.add_argument("--public-key", help="PEM file with the Ed25519 public key")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_intake_verify)
