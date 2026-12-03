"""``shabi artifact ...`` and ``shabi browser ...`` subcommands (registered from cli.py via ``register(subparsers)``).

Exit codes: 0 PASS; 1 FAIL (checks ran and failed); 2 usage/input error; 3 NOT_AVAILABLE / NOT_VERIFIED / PARTIAL (nothing failed, but the
claim could not be fully verified - never reported as success)."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

MAX_SPEC_FILE = 5_000_000


def _load_doc(path: str) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"file not found: {path}")
    if p.stat().st_size > MAX_SPEC_FILE:
        raise ValueError(f"input file too large (> {MAX_SPEC_FILE} bytes): {path}")
    raw = p.read_text(encoding="utf-8")
    data = json.loads(raw) if p.suffix.lower() == ".json" else yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    return data


def _emit(args, payload: dict, text: str) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False) if getattr(args, "json", False) else text)


def _brief(report: dict) -> str:
    lines = []
    for c in report.get("checks", []):
        mark = {"PASS": "ok  ", "FAIL": "FAIL", "NOT_VERIFIED": "n/v ", "NOT_AVAILABLE": "n/a "}.get(c["status"], c["status"])
        lines.append(f"  [{mark}] {c['name']}")
        for f in c["findings"]:
            if f["severity"] != "info" or c["status"] == "NOT_VERIFIED":
                lines.append(f"         {f['severity']}: {f['code']}: {f['message']}")
    return "\n".join(lines)


def _code(status: str) -> int:
    return {"PASS": 0, "FAIL": 1}.get(status, 3)


# ---------------------------------------------------------------- artifact
def cmd_new(args) -> int:
    from .artifacts import ArtifactError, create_artifact
    spec = _load_doc(args.spec)
    created = datetime.fromisoformat(args.created.replace("Z", "+00:00")) if args.created else None
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    expect = _load_doc(args.expect) if args.expect else None
    try:
        res = create_artifact(kind=args.kind, fmt=args.format, spec=spec, out_root=args.out, name=args.name, template=args.template, overwrite=args.overwrite, created=created, expect=expect)
    except ArtifactError as exc:
        print(f"ERROR: {exc}")
        return 2
    d = res.to_dict()
    text = f"{res.status}: {res.message}\n"
    if res.path:
        text += f"  file: {res.path}\n  sha256: {res.checksum}\n"
        for f in res.files[1:]:
            text += f"  companion: {f['path']} sha256 {f['checksum']}\n"
        text += "  visual validation: NOT_VERIFIED (use 'shabi artifact render-check' for HTML/SVG)\n" + _brief(res.validation or {})
    _emit(args, d, text.rstrip())
    return _code(res.status)


def cmd_validate(args) -> int:
    from .artifacts import validate_artifact
    from .artifacts.config import load_config
    from .artifacts.spec import normalize_graph
    expect = _load_doc(args.expect) if args.expect else None
    graph = normalize_graph(_load_doc(args.spec), load_config()["limits"]) if args.spec else None
    rep = validate_artifact(args.path, expect, graph)
    _emit(args, rep, f"{rep['status']}: {args.path}\n{_brief(rep)}\n  visual validation: NOT_VERIFIED (structural validation only)")
    return _code(rep["status"])


def cmd_list_templates(args) -> int:
    from .artifacts import discover_templates
    t = discover_templates()
    if args.json:
        print(json.dumps(list(t.values()), indent=2, ensure_ascii=False))
    else:
        for tid, d in t.items():
            print(f"{tid:18} {d['kind']:17} {','.join(d['formats']):22} {d['title']}")
    return 0


def cmd_inspect(args) -> int:
    from .artifacts import inspect_artifact
    info = inspect_artifact(args.path)
    ok = info.get("ok", False)
    text = f"{'PASS' if ok else 'FAIL'}: {args.path}"
    if "meta" in info:
        m = info["meta"]
        text += f"\n  kind={m.get('kind')} format={m.get('format')} template={m.get('template')} version={m.get('version')} language={m.get('language')} sha256={m.get('checksum', {}).get('value')}"
        text += f"\n  generator={m.get('provenance', {}).get('generator')} created={m.get('provenance', {}).get('created')}"
    for pr in info["problems"]:
        text += f"\n  problem: {pr}"
    _emit(args, info, text)
    return 0 if ok else 1


def cmd_render_check(args) -> int:
    from .artifacts.render_check import render_check
    res = render_check(args.path, out_dir=args.out)
    text = f"{res['status']}: {res['path']}\n  {res.get('reason') or res.get('claim') or ''}"
    for r in res.get("results", []):
        text += f"\n  {r['browser']}/{r['viewport']}: {r['status']} " + ", ".join(f"{k}={v['status']}" for k, v in r.get("checks", {}).items())
    if res.get("evidence_dir"):
        text += f"\n  evidence: {res['evidence_dir']}"
    _emit(args, res, text)
    return _code(res["status"])


def cmd_egress_check(args) -> int:
    from .artifacts.egress import check_upload
    ov = getattr(args, "allow_unverified", None)
    res = check_upload(args.path, destination=args.dest, classification=args.classification, allow_unverified_provenance=bool(ov), override_reason=ov)
    text = f"{'ALLOWED' if res['allowed'] else 'BLOCKED'}: {args.path} -> {res['destination']}"
    for r in res["reasons"]:
        text += f"\n  reason: {r}"
    text += "\n  (decision only; nothing is uploaded)"
    _emit(args, res, text)
    return 0 if res["allowed"] else 1


# ---------------------------------------------------------------- browser
def _scenario(args):
    from .browser import load_scenario
    return load_scenario(args.scenario)


def _default_baseline(sc: dict, given: str | None) -> Path:
    return Path(given) if given else Path(sc["_path"]).parent / "baselines"


def cmd_browser_run(args) -> int:
    from .browser.runner import report_markdown, run_scenario
    sc = _scenario(args)
    out = Path(args.out) if args.out else Path(".shabi-browser-evidence") / sc["id"]
    ev = run_scenario(sc, evidence_dir=out, baseline_root=_default_baseline(sc, args.baseline_dir))
    ev.pop("_shots", None)
    _emit(args, ev, report_markdown(ev) + f"\nEvidence written to {out / 'evidence.json'}")
    if ev["status"] == "FAIL":
        return 1
    if ev["status"] == "PARTIAL":
        return 1 if args.strict else 3
    return 0


def cmd_browser_baseline(args) -> int:
    from .browser.runner import update_baselines
    from .browser.visual import BaselineError
    sc = _scenario(args)
    out = Path(args.out) if args.out else Path(".shabi-browser-evidence") / (sc["id"] + "-baseline")
    try:
        res = update_baselines(sc, baseline_root=_default_baseline(sc, args.baseline_dir), evidence_dir=out, reason=args.reason, reviewer=args.reviewer,
                              actor=args.actor, confirm=args.confirm)
    except BaselineError as exc:
        print(f"ERROR: {exc}")
        return 2
    res.pop("evidence", None)
    _emit(args, res, f"Baselines recorded in {res['baseline_dir']}: {', '.join(res['keys'])}\nReview the images and commit baseline.json together with them.")
    return 0


def cmd_browser_report(args) -> int:
    from .browser.runner import report_markdown
    p = Path(args.evidence)
    if p.is_dir():
        p = p / "evidence.json"
    ev = json.loads(p.read_text(encoding="utf-8"))
    if ev.get("schema") != "shabi-browser-evidence/1":
        print("ERROR: not a shabi browser evidence file")
        return 2
    print(report_markdown(ev))
    return {"PASS": 0, "FAIL": 1}.get(ev["status"], 3)


def cmd_browser_ab(args) -> int:
    from .browser.ab import status
    print(json.dumps(status(), indent=2))
    return 3


def register(sub) -> None:
    a = sub.add_parser("artifact", help="Typed Artifact Engine: produce and validate real DOCX/PDF/XLSX/PPTX/MD/HTML/SVG files")
    asub = a.add_subparsers(dest="artifact_cmd", required=True)

    x = asub.add_parser("new", help="Create an artifact file from a YAML/JSON spec, then validate it")
    x.add_argument("--kind", required=True)
    x.add_argument("--format", required=True)
    x.add_argument("--spec", required=True, help="YAML/JSON spec file")
    x.add_argument("--template")
    x.add_argument("--out", required=True, help="approved output root (nothing is written outside it)")
    x.add_argument("--name", help="relative file name under --out (default: slug of the title)")
    x.add_argument("--overwrite", action="store_true")
    x.add_argument("--created", help="ISO timestamp recorded as provenance (default: now)")
    x.add_argument("--expect", help="YAML/JSON expectations for validation")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_new)

    x = asub.add_parser("validate", help="Validate an existing artifact file (and its provenance sidecar when present)")
    x.add_argument("path")
    x.add_argument("--expect")
    x.add_argument("--spec", help="graph spec to compare an SVG/Mermaid diagram against")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_validate)

    x = asub.add_parser("list-templates", help="List validated templates")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_list_templates)

    x = asub.add_parser("inspect", help="Show provenance and verify the checksum against the file")
    x.add_argument("path")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_inspect)

    x = asub.add_parser("render-check", help="Render HTML/SVG in Chromium (other formats report NOT_VERIFIED)")
    x.add_argument("path")
    x.add_argument("--out", help="evidence directory")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_render_check)

    x = asub.add_parser("egress-check", help="Decide whether an artifact may be uploaded to an external destination (default deny; performs no upload)")
    x.add_argument("path")
    x.add_argument("--dest", required=True, help="https URL of the intended destination")
    x.add_argument("--classification", help="declared classification (public|internal|confidential|...); undeclared is treated as confidential")
    x.add_argument("--allow-unverified", metavar="REASON", help="operator override: allow an artifact WITHOUT a provenance sidecar; the reason is recorded in the result")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_egress_check)

    b = sub.add_parser("browser", help="Browser Intelligence: typed Playwright scenarios with redacted evidence and reviewed visual baselines")
    bsub = b.add_subparsers(dest="browser_cmd", required=True)
    x = bsub.add_parser("run", help="Run a scenario (never updates baselines)")
    x.add_argument("scenario")
    x.add_argument("--out")
    x.add_argument("--baseline-dir")
    x.add_argument("--strict", action="store_true", help="treat PARTIAL (browsers not installed) as failure")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_browser_run)

    x = bsub.add_parser("baseline", help="Explicitly (re)generate reviewed baselines; requires --reason and --reviewer")
    x.add_argument("scenario")
    x.add_argument("--reason", required=True)
    x.add_argument("--reviewer", required=True, help="identity that reviewed the screenshots; must differ from --actor unless --confirm")
    x.add_argument("--actor", help="label of the invoking actor (default: the OS user)")
    x.add_argument("--confirm", action="store_true", help="explicit non-interactive acknowledgement that the reviewer IS the actor (recorded in the history)")
    x.add_argument("--out")
    x.add_argument("--baseline-dir")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_browser_baseline)

    x = bsub.add_parser("report", help="Print a Markdown report for an evidence.json")
    x.add_argument("evidence")
    x.set_defaults(func=cmd_browser_report)

    x = bsub.add_parser("ab-status", help="CLI-vs-MCP comparison harness status (NOT_CONNECTED) and protocol")
    x.set_defaults(func=cmd_browser_ab)
