"""CLI for the release gate assessment and the final report. Registered from cli.py via ``register``.

``release-gate [--json]``      preliminary readiness assessment; exit 1 unless CANDIDATE_FOR_GATE (never a verdict)
``final-report --markdown``    section 49 report generated strictly from repository data
``evidence-summary``           suite-wide test counts evidence (--run runs the WHOLE suite, ~10 min; --from-junit ingests a junit file)
``qa-report``                  generated QA report from the review dispositions + evidence files (--write updates QA_REPORT.md)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _write(text: str) -> None:
    sys.stdout.buffer.write(text.encode("utf-8"))


def cmd_release_gate(args) -> int:
    from . import release_gate as rg
    result = rg.evaluate_release(Path(args.repo), ci_provider=rg.GitHubCLIProvider())
    if args.json:
        _write(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n")
    else:
        _write(rg.render_text(result) + "\n")
    return 0 if result["status"] == rg.CANDIDATE else 1


def cmd_final_report(args) -> int:
    from . import final_report as fr
    from . import release_gate as rg
    report = fr.build_report(Path(args.repo), ci_provider=rg.GitHubCLIProvider())
    if args.json:
        _write(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n")
    else:
        _write(fr.render_markdown(report) + "\n")
    return 0


def cmd_evidence_summary(args) -> int:
    from . import evidence_summary as es
    root = Path(args.repo).resolve()
    try:
        if args.run and args.from_junit:
            print("error: use either --run or --from-junit, not both", file=sys.stderr)
            return 2
        if args.run:
            print("Running the WHOLE test suite with --junitxml (about 10 minutes); this is the only command that does so.", file=sys.stderr)
            doc = es.run_suite(root, list(args.pytest_args or []))
        elif args.from_junit:
            doc = es.from_junit(root, args.from_junit)
        else:
            from . import release_gate as rg
            _, head = rg._git(root, "rev-parse", "HEAD")
            res = es.read_summary(root, head.strip() or None)
            _write((json.dumps(res, indent=2, ensure_ascii=False) + "\n") if args.json else
                   f"{res['state']}: passed {res['passed']}, failed {res['failed']}, skipped {res['skipped']}, total {res['total']} ({res['reason']})\n")
            return 0 if res["state"] in ("CURRENT", "CURRENT_DIRTY") and not res.get("failed") else 1  # a recorded run with failures never reads as success
    except es.EvidenceSummaryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    s = doc["summary"]
    _write((json.dumps(doc, indent=2, ensure_ascii=False) + "\n") if args.json else
           f"wrote {es.SUMMARY_RELPATH}: passed {s['passed']}, failed {s['failed']}, skipped {s['skipped']}, total {s['total']} (head {str(doc['head_sha'])[:12]})\n")
    return 0 if s["failed"] == 0 else 1


def cmd_qa_report(args) -> int:
    from . import final_report as fr
    if args.write:
        path = fr.write_qa_report(Path(args.repo))
        print(f"wrote {path}")
    else:
        _write(fr.build_qa_report(Path(args.repo)) + "\n")
    return 0


def register(subparsers) -> None:
    x = subparsers.add_parser("release-gate", help="Preliminary release readiness assessment (never GO; exit 1 unless CANDIDATE_FOR_GATE)")
    x.add_argument("--repo", default=".", help="repository root (default: current directory)")
    x.add_argument("--json", action="store_true", help="machine-readable output")
    x.set_defaults(func=cmd_release_gate)
    x = subparsers.add_parser("final-report", help="Generate the section 49 final report strictly from repository data")
    x.add_argument("--repo", default=".", help="repository root (default: current directory)")
    x.add_argument("--markdown", action="store_true", help="Markdown output (default)")
    x.add_argument("--json", action="store_true", help="structured output instead of Markdown")
    x.set_defaults(func=cmd_final_report)
    x = subparsers.add_parser("evidence-summary", help="Record suite-wide test counts: --run (WHOLE suite, ~10 min, explicit only) or --from-junit FILE; no flag = show current state")
    x.add_argument("--repo", default=".", help="repository root (default: current directory)")
    x.add_argument("--run", action="store_true", help="run the whole pytest suite with --junitxml (about 10 minutes) and write the evidence file")
    x.add_argument("--from-junit", metavar="FILE", help="ingest an existing pytest junit XML instead of running")
    x.add_argument("--json", action="store_true", help="machine-readable output")
    x.add_argument("pytest_args", nargs="*", help="extra pytest arguments for --run (e.g. --ignore=tests/browser)")
    x.set_defaults(func=cmd_evidence_summary)
    x = subparsers.add_parser("qa-report", help="Generate the QA report from review dispositions + evidence files (stdout, or --write docs/release/v0.4.0/QA_REPORT.md)")
    x.add_argument("--repo", default=".", help="repository root (default: current directory)")
    x.add_argument("--write", action="store_true", help="write docs/release/v0.4.0/QA_REPORT.md")
    x.set_defaults(func=cmd_qa_report)
