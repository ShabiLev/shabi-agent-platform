"""``shabi radar scan|drift|gaps|report|import|stage|approve|activate|activation-payload|reject|approval-payload|schedule|status`` (registered from cli.py).

Offline by default (approved snapshot, labelled STALE where old). ``--online`` reads only unauthenticated public
metadata from allowlisted hosts. Nothing here installs, schedules, enables or promotes anything. Reviewer keys for
``approve`` come from ``SHABI_REVIEWER_KEY_<IDENTITY>`` (never stored), like ``shabi factory``.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .radar import approval as appr
from .radar import discovery, drift, gaps, records, report
from .radar.sources import RadarConfigError, load_config


def _out(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _home(args) -> Path:
    return Path(args.home) if getattr(args, "home", None) else Path.home() / ".shabi" / "radar"


def _store(args) -> records.RadarStore:
    return records.RadarStore(Path(args.store) if getattr(args, "store", None) else _home(args) / "records.jsonl")


def _authority():
    from .plan_lifecycle import ApprovalAuthority

    def resolve(ident: str):
        return os.environ.get("SHABI_REVIEWER_KEY_" + re.sub(r"[^A-Za-z0-9]", "_", ident).upper())

    return ApprovalAuthority(resolve)


def _snapshot(cfg) -> dict | None:
    try:
        return discovery.load_snapshot(cfg.snapshot_path, cfg.snapshot_sha256 or None)
    except discovery.FetchError:
        return None


def _scan_all(args, *, persist: bool) -> dict[str, Any]:
    cfg = load_config()
    snap = _snapshot(cfg)
    online = bool(getattr(args, "online", False))
    if online:
        fetcher: Any = discovery.HttpFetcher(cfg, cache_dir=_home(args) / "cache")
    else:
        if snap is None:
            raise RadarConfigError(f"offline snapshot missing or failed integrity check: {cfg.snapshot_path}")
        fetcher = discovery.OfflineSnapshotFetcher(snap, cfg)
    only = list(getattr(args, "only", None) or [])
    scan = discovery.scan(cfg, fetcher, only=only or None)
    baselines = drift.load_baselines(cfg, snapshot=snap)
    ctx = records.make_context(cfg, baselines)
    recs = [records.build_record(o, cfg.source(o["source_id"]), ctx) for o in scan["observations"]]
    findings = drift.detect_all(cfg, scan["observations"], baselines)
    audit = None
    intake = drift.load_intake(cfg.root)
    if intake is not None:
        audit = drift.audit_sources(intake[0])
    res = {"cfg": cfg, "scan": scan, "records": recs, "findings": findings, "audit": audit, "ctx": ctx, "snapshot": snap}
    if persist:
        h = _home(args)
        h.mkdir(parents=True, exist_ok=True)
        (h / "last-scan.json").write_text(json.dumps({"scan": scan}, default=str), encoding="utf-8")
    return res


def cmd_scan(args) -> int:
    try:
        r = _scan_all(args, persist=not args.no_store)
    except (RadarConfigError, discovery.FetchError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    scan = r["scan"]
    added = None
    if not args.no_store:
        added = _store(args).add_many(r["records"])
    print(f"Capability Radar scan: {scan['label']}")
    print(f"observations={len(scan['observations'])} stale={scan['stale_count']} errors={len(scan['errors'])} requests={scan['requests_made']} cache_hits={scan['cache_hits']}")
    if scan["mode"] == "offline":
        print("NOTE: offline snapshot facts are recorded past data, not live; use --online to refresh (public, unauthenticated only).")
    counts: dict[str, int] = {}
    for rec in r["records"]:
        counts[rec["recommended_status"]] = counts.get(rec["recommended_status"], 0) + 1
    print("recommended (advice only, nothing is activated): " + json.dumps(counts, sort_keys=True))
    if added is not None:
        print(f"store {_store(args).path}: added={added['ADDED']} duplicates={added['DUPLICATE']}")
    for e in scan["errors"]:
        print(f"  {e['code']}: {e['source_id']}: {e['message']}")
    if args.json:
        _out({"scan": {k: v for k, v in scan.items() if k != "observations"}, "records": r["records"]})
    return 0


def cmd_drift(args) -> int:
    try:
        r = _scan_all(args, persist=False)
    except (RadarConfigError, discovery.FetchError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    _out({"label": r["scan"]["label"], "stale_count": r["scan"]["stale_count"], "findings": r["findings"],
          "note": "advisory only; dispositions are never changed automatically"})
    return 1 if args.fail_on_high and any(f["severity"] == "HIGH" for f in r["findings"]) else 0


def cmd_gaps(args) -> int:
    try:
        r = _scan_all(args, persist=False)
    except (RadarConfigError, discovery.FetchError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    _out({"label": r["scan"]["label"], **gaps.gap_report(r["cfg"], r["ctx"].index, r["records"])})
    return 0


def cmd_report(args) -> int:
    try:
        r = _scan_all(args, persist=False)
    except (RadarConfigError, discovery.FetchError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    st = _store(args)
    store_status = {"path": str(st.path), "exists": st.path.is_file(), "chain_problems": st.verify()}
    rep = report.build_report(r["scan"], r["records"], r["findings"], gaps.gap_report(r["cfg"], r["ctx"].index, r["records"]), r["audit"], store_status)
    text = json.dumps(rep, indent=2, ensure_ascii=False, default=str) if args.format == "json" else report.render_markdown(rep)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out} (report only; no platform file was changed)")
    else:
        print(text)
    return 0


def cmd_stage(args) -> int:
    try:
        e = appr.stage(_store(args), args.record, args.proposer)
    except records.RadarRecordError as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(f"staged {args.record} as PROPOSED by {e['actor']} (not approved, not active)")
    return 0


def cmd_approve(args) -> int:
    try:
        from .plan_lifecycle import load_reviewer_run
        e = appr.approve(_store(args), args.record, args.reviewer, args.token, _authority(),
                         reviewer_run=load_reviewer_run(getattr(args, "reviewer_run_file", None)))
    except (records.RadarRecordError, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(f"{args.record} INTAKE_APPROVED by {e['actor']}. {appr.NEXT_STEP}")
    return 0


def _adoption(path: str) -> dict:
    from .benchmark_ab import evaluate_adoption
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("records", [])
    return evaluate_adoption(data)


def cmd_activation_payload(args) -> int:
    try:
        plan_id, task, evidence = appr.activation_payload(_store(args).get(args.record), args.variant, args.evidence,
                                                          args.license_disposition, args.security_disposition)
    except records.RadarRecordError as exc:
        print(f"ERROR: {exc}")
        return 2
    _out({"plan_id": plan_id, "task": task, "evidence": evidence, "sign_with": "ApprovalAuthority.sign(plan_id, task, reviewer, evidence)"})
    return 0


def cmd_activate(args) -> int:
    """Record an activation decision. Refused unless the activation gate (INTAKE_APPROVED + certifiable ADOPT_ELIGIBLE benchmark),
    reviewer != proposer, evidence, license and security dispositions and a verified token all hold. Installs nothing."""
    try:
        from .plan_lifecycle import load_reviewer_run
        adoption = _adoption(args.benchmark)
        e = appr.activate(_store(args), args.record, args.reviewer, args.token, _authority(), adoption=adoption, variant=args.variant,
                          evidence=args.evidence, license_disposition=args.license_disposition,
                          security_disposition=args.security_disposition,
                          reviewer_run=load_reviewer_run(getattr(args, "reviewer_run_file", None)))
    except (records.RadarRecordError, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(f"{args.record} ACTIVATION_APPROVED by {e['actor']}. {appr.ACTIVATION_NOTE}")
    return 0


def cmd_reject(args) -> int:
    try:
        appr.reject(_store(args), args.record, args.actor, args.reason)
    except records.RadarRecordError as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(f"{args.record} REJECTED")
    return 0


def cmd_payload(args) -> int:
    try:
        plan_id, task, evidence = appr.approval_payload(_store(args).get(args.record))
    except records.RadarRecordError as exc:
        print(f"ERROR: {exc}")
        return 2
    _out({"plan_id": plan_id, "task": task, "evidence": evidence, "sign_with": "ApprovalAuthority.sign(plan_id, task, reviewer, evidence)"})
    return 0


def cmd_import(args) -> int:
    try:
        res = records.import_records(_store(args), Path(args.file), cfg=load_config())
    except (records.RadarRecordError, OSError) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(f"imported: added={res['ADDED']} duplicates={res['DUPLICATE']} rejected={len(res['REJECTED'])} (records enter as DISCOVERED; nothing is activated)")
    for r in res["REJECTED"]:
        print(f"  REJECTED #{r['index']}: {r['reason']}")
    return 0 if not res["REJECTED"] else 1


def cmd_schedule(args) -> int:
    if not args.print_only:
        print("ERROR: only --print is supported; this command never installs or schedules anything.")
        return 2
    try:
        plan = discovery.schedule_plan(load_config(), cadence=args.cadence)
    except (RadarConfigError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(plan["notice"] + "\n")
    for k in ("cron", "task_scheduler", "github_actions"):
        print(f"--- {k} ---\n{plan[k]}")
    return 0


def cmd_status(args) -> int:
    try:
        cfg = load_config()
    except RadarConfigError as exc:
        print(f"ERROR: {exc}")
        return 2
    snap = _snapshot(cfg)
    st = _store(args)
    info: dict[str, Any] = {"sources": len(cfg.sources), "allowed_hosts": list(cfg.allowed_hosts), "default_mode": "offline",
                            "snapshot": {"path": str(cfg.snapshot_path), "ok": snap is not None}}
    if snap is not None:
        o = [discovery.apply_freshness({"observed_at": snap.get("retrieved")}, datetime.now(timezone.utc), cfg.defaults["stale_after_days"])][0]
        info["snapshot"].update({"retrieved": snap.get("retrieved"), "age_days": o["age_days"], "label": "STALE" if o["stale"] else "RECENT (still a snapshot, not live)"})
    problems = st.verify()
    info["store"] = {"path": str(st.path), "exists": st.path.is_file(), "chain_ok": not problems, "problems": problems,
                     "records": len(st.records()) if not problems else None}
    if not problems and st.path.is_file():
        states: dict[str, int] = {}
        for rec in st.records():
            states[st.state(rec["id"])] = states.get(st.state(rec["id"]), 0) + 1
        info["store"]["states"] = states
    _out(info)
    return 0 if not problems else 1


def register(sub) -> None:
    p = sub.add_parser("radar", help="Continuous Capability Radar: discover, compare and report upstream capabilities (candidate-only)")
    rs = p.add_subparsers(dest="radar_cmd", required=True)

    def common(x, scan=True):
        x.add_argument("--home", help="radar state directory (default ~/.shabi/radar)")
        x.add_argument("--store", help="records JSONL path (default <home>/records.jsonl)")
        if scan:
            g = x.add_mutually_exclusive_group()
            g.add_argument("--offline", action="store_true", default=True, help="use the approved offline snapshot (default)")
            g.add_argument("--online", action="store_true", help="fetch public, unauthenticated metadata from allowlisted hosts")
            x.add_argument("--only", action="append", metavar="SOURCE_ID", help="limit to a source id (repeatable)")

    x = rs.add_parser("scan", help="Observe allowlisted sources and append candidate records (never installs or promotes)")
    common(x)
    x.add_argument("--no-store", action="store_true", help="do not write records or last-scan state")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_scan)

    x = rs.add_parser("drift", help="Detect upstream drift/deprecations against recorded dispositions")
    common(x)
    x.add_argument("--fail-on-high", action="store_true")
    x.set_defaults(func=cmd_drift)

    x = rs.add_parser("gaps", help="Machine-readable capability gap report (JSON)")
    common(x)
    x.set_defaults(func=cmd_gaps)

    x = rs.add_parser("report", help="Human-readable (md) or machine-readable (json) review report with patch proposals")
    common(x)
    x.add_argument("--format", choices=["md", "json"], default="md")
    x.add_argument("--out")
    x.set_defaults(func=cmd_report)

    x = rs.add_parser("stage", help="Stage a PROPOSE_INTAKE record as PROPOSED")
    common(x, scan=False)
    x.add_argument("record")
    x.add_argument("--proposer", required=True)
    x.set_defaults(func=cmd_stage)

    x = rs.add_parser("approve", help="Approve a PROPOSED record for INTAKE (verified reviewer token, reviewer != proposer; no activation)")
    common(x, scan=False)
    x.add_argument("record")
    x.add_argument("--reviewer", required=True)
    x.add_argument("--token", required=True, help="ApprovalAuthority token over `radar approval-payload`")
    x.add_argument("--reviewer-run-file", default=None, help="JSON file holding the platform-signed reviewer-run record (`shabi approval-run`); required on production approval paths")
    x.set_defaults(func=cmd_approve)

    def activation_args(x, token):
        x.add_argument("record")
        x.add_argument("--variant", required=True, help="benchmark variant being activated")
        x.add_argument("--evidence", action="append", required=True, metavar="REF", help="evidence reference (repeatable, at least one)")
        x.add_argument("--license-disposition", required=True, help="must be APPROVED")
        x.add_argument("--security-disposition", required=True, help="must be APPROVED")
        if token:
            x.add_argument("--reviewer", required=True)
            x.add_argument("--token", required=True, help="ApprovalAuthority token over `radar activation-payload`")
            x.add_argument("--reviewer-run-file", default=None, help="JSON file holding the platform-signed reviewer-run record (`shabi approval-run`); required on production approval paths")
            x.add_argument("--benchmark", required=True, help="A/B benchmark records (JSON) evaluated by benchmark-ab adoption criteria")

    x = rs.add_parser("activate", help="Record an ACTIVATION decision (gate: INTAKE_APPROVED + ADOPT_ELIGIBLE benchmark, reviewer != proposer, evidence, license+security disposition; installs nothing)")
    common(x, scan=False)
    activation_args(x, True)
    x.set_defaults(func=cmd_activate)

    x = rs.add_parser("activation-payload", help="Print what a reviewer signs to approve activation")
    common(x, scan=False)
    activation_args(x, False)
    x.set_defaults(func=cmd_activation_payload)

    x = rs.add_parser("reject", help="Reject a record with a reason")
    common(x, scan=False)
    x.add_argument("record")
    x.add_argument("--actor", required=True)
    x.add_argument("--reason", required=True)
    x.set_defaults(func=cmd_reject)

    x = rs.add_parser("approval-payload", help="Print what a reviewer signs to approve a record")
    common(x, scan=False)
    x.add_argument("record")
    x.set_defaults(func=cmd_payload)

    x = rs.add_parser("import", help="Import reviewed candidate records (JSON array or JSONL) produced by any other process")
    common(x, scan=False)
    x.add_argument("file")
    x.set_defaults(func=cmd_import)

    x = rs.add_parser("schedule", help="Print a reviewable cron/Task Scheduler/GitHub Actions snippet (never installs)")
    x.add_argument("--print", dest="print_only", action="store_true")
    x.add_argument("--cadence", choices=["daily", "weekly"], default="weekly")
    x.set_defaults(func=cmd_schedule)

    x = rs.add_parser("status", help="Snapshot age, store integrity and record states")
    common(x, scan=False)
    x.set_defaults(func=cmd_status)
