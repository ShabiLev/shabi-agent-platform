"""Generate ``docs/release/v0.4.0/TRACEABILITY.md`` from ``backlog.yaml`` (``shabi backlog report --markdown``).

The committed file must equal :func:`render_markdown` output (enforced by ``tests/test_backlog_report.py``), so the
matrix can never drift from the backlog. The output is deterministic: no dates, no SHAs other than the backlog's own
``baseline_head``, no environment data. It makes no verdict: the release gate verdict text below is a fixed honest
statement that only a NEW independent gate run (a human/reviewer action recorded elsewhere) may change.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

import yaml

from . import backlog as bk

REPORT_RELPATH = "docs/release/v0.4.0/TRACEABILITY.md"
STATUS_ORDER = ("IMPLEMENTED_AND_VERIFIED", "IMPLEMENTED_NOT_VERIFIED", "PARTIAL", "NOT_STARTED",
                "BLOCKED", "BLOCKED_EXTERNAL", "CANDIDATE_DISABLED", "NOT_APPLICABLE")
SHORT = {"IMPLEMENTED_AND_VERIFIED": "Verified", "IMPLEMENTED_NOT_VERIFIED": "Impl. not verified", "PARTIAL": "Partial",
         "NOT_STARTED": "Not started", "BLOCKED": "Blocked", "BLOCKED_EXTERNAL": "Blocked external",
         "CANDIDATE_DISABLED": "Candidate disabled", "NOT_APPLICABLE": "N/A"}

PREAMBLE = """\
> **Release gate verdict: CANNOT CONFIRM.** No independent Release Quality Gate has run against the current tree, so
> no GO exists and nothing here may be read as one. The last recorded gate verdict (at an earlier head) was also
> CANNOT CONFIRM; a new gate must run after the remaining work, and only its recorded result can change this line.
> `IMPLEMENTED_NOT_VERIFIED` means code and tests exist but no independent review/evidence run has verified it.
> Requirements that need something outside the repository (container engine, paid live sessions, a third harness,
> owner decisions) are listed in [`BLOCKED_EXTERNAL.md`](BLOCKED_EXTERNAL.md).
>
> This file is GENERATED: `shabi backlog report --markdown > docs/release/v0.4.0/TRACEABILITY.md`.
> Edit `backlog.yaml` (through `shabi_platform.backlog.mark`), never this file. Review history: [`REVIEW_DISPOSITIONS.md`](REVIEW_DISPOSITIONS.md)."""


def _esc(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


# Phase graph 0-7 (specification section C): mandatory outcome, exit proof, owning workstreams and the evidence paths that record it.
PHASES = (
    (0, "Repository reality, threat model, baseline, traceability, safe branch", "Baseline captured", ("W0",),
     ("docs/release/v0.4.0/PHASE0_BASELINE.md", "docs/release/v0.4.0/evidence/baseline-pre-change.json", "docs/release/v0.4.0/PR3_RECONCILIATION.md")),
    (1, "Core contracts, portable skill/plugin intake, policies, project adapter, onboarding",
     "Schema, backward compatibility and fail-closed tests", ("W5",),
     ("tests/test_schema.py", "tests/test_skillhub.py", "tests/test_skillhub_store.py", "tests/test_w3_onboarding.py")),
    (2, "Engineering execution: TDD, plan execution, hooks, worktrees, review, recovery",
     "Adversarial gate tests and native harness pilot", ("W1", "W2"),
     ("tests/test_engineering_hooks.py", "tests/test_execution_e2e.py", "tests/native/claude/evidence.yaml")),
    (3, "Tool broker, codebase intelligence, model gateway, context/token optimization",
     "Pinned intake, measured A/B, negative tests", ("W4",),
     ("tests/test_governance.py", "tests/test_benchmark.py", "docs/release/v0.4.0/evidence/benchmark-baseline.json")),
    (4, "Factory, Domain Packs, Artifact Engine, browser and business capabilities",
     "Validated packages and end-to-end examples", ("W6", "W7"),
     ("tests/test_packs.py", "tests/test_agent_factory.py", "tests/test_artifacts_engine.py")),
    (5, "Runtime observability, Mission Control, Capability Radar",
     "Real event ingestion, privacy and cross-project isolation", ("W8", "W9"),
     ("tests/test_mission_control.py", "tests/test_radar.py", "docs/release/v0.4.0/evidence/mission-control-browser.json")),
    (6, "Public-product readiness, packaging, docs, cross-harness compatibility",
     "Clean install, usability, security/license checks", ("W3", "W10"),
     ("tests/test_clean_install.py", "docs/release/v0.4.0/evidence/clean-install-windows.json", "tests/test_readiness.py")),
    (7, "Integrated regression, independent review, QA, exact-head CI, release",
     "Evidence-bound GO and post-release verification", ("W11",),
     ("tests/test_release_gate.py", "tests/test_final_report.py", "docs/release/v0.4.0/RELEASE_RECORD.md")),
)


def render_phase_exit_proofs(data: Mapping[str, Any]) -> list[str]:
    """Per-phase exit-proof table. Evidence files are checked for existence at generation time; the open count is derived from the
    backlog (requirements of the phase's workstreams that are not IMPLEMENTED_AND_VERIFIED), so a phase is never shown as proven."""
    root = bk.platform_root()
    reqs = data.get("requirements", [])
    L = ["Phase graph from the specification (section C). A recorded exit proof is evidence that exists; it is NOT a verdict: a phase is "
         "complete only when its open requirements reach `IMPLEMENTED_AND_VERIFIED`.", "",
         "| Phase | Mandatory outcome | Exit proof | Workstreams | Open requirements | Evidence paths |", "|---|---|---|---|---|---|"]
    for num, outcome, proof, wss, paths in PHASES:
        open_n = sum(1 for r in reqs if r.get("owner") in wss and r.get("status") != "IMPLEMENTED_AND_VERIFIED")
        shown = ", ".join(f"`{x}`" if (root / x).exists() else f"`{x}` (MISSING)" for x in paths)
        L.append(f"| {num} | {_esc(outcome)} | {_esc(proof)} | {', '.join(wss)} | {open_n} | {shown} |")
    return L


GAP_MATRIX_RELPATH = "docs/release/v0.4.0/GAP_MATRIX.yaml"


def render_gap_matrix(data: Mapping[str, Any]) -> str:
    """Machine-readable gap matrix derived from the backlog: every requirement not yet IMPLEMENTED_AND_VERIFIED, with its status, owner,
    blocker category and next action. Deterministic (sorted by id); checked for drift by tests/test_backlog_report.py."""
    gaps = []
    for r in sorted(data["requirements"], key=lambda x: x["id"]):
        if r["status"] == "IMPLEMENTED_AND_VERIFIED":
            continue
        gaps.append({"id": r["id"], "owner": r["owner"], "status": r["status"], "review_status": r.get("review_status", "NONE"),
                     "blocker_category": category_of(r), "next_action": " ".join(str(r.get("next_action") or "").split())})
    head = ("# GENERATED from backlog.yaml by `python -m shabi_platform.backlog_report --gap-matrix` (checked by tests/test_backlog_report.py)."+"\n"
            "# Do not edit; change the backlog through shabi_platform.backlog.mark.\n")
    body = yaml.safe_dump({"schema": 1, "release": data.get("release"), "baseline_head": data.get("baseline_head"), "gaps": gaps},
                          sort_keys=False, allow_unicode=True, width=1000)
    return head + body


def render_markdown(data: Mapping[str, Any]) -> str:
    summ = bk.summary(data)
    names = {w["id"]: w["name"] for w in data.get("workstreams", []) if isinstance(w, Mapping)}
    L = [f"# {data.get('release', 'v0.4.0')} Requirement Traceability Matrix (generated)", "", PREAMBLE, "",
         f"Backlog: `docs/release/v0.4.0/backlog.yaml` (schema {data.get('schema')}, baseline head `{data.get('baseline_head')}`). "
         f"Specification: `{data.get('spec')}`. Requirements: {summ['total']}.", "",
         "## Status totals", "", "| Status | Count |", "|---|---|"]
    L += [f"| {s} | {summ['by_status'].get(s, 0)} |" for s in STATUS_ORDER]
    L += ["", "## Per-workstream summary", "",
          "Implemented = `IMPLEMENTED_AND_VERIFIED` + `IMPLEMENTED_NOT_VERIFIED`; Verified = `IMPLEMENTED_AND_VERIFIED` only "
          "(needs evidence + an independent review round); External-blocked = `BLOCKED_EXTERNAL` + `BLOCKED`.", "",
          "| Workstream | Name | Total | Implemented | Verified | Partial | Not started | External-blocked | Candidate disabled / N/A |",
          "|---|---|---|---|---|---|---|---|---|"]
    tot = {k: 0 for k in ("total", "impl", "ver", "part", "ns", "blk", "other")}
    for ws, c in summ["by_workstream"].items():
        row = {"total": c["total"], "impl": c["IMPLEMENTED_AND_VERIFIED"] + c["IMPLEMENTED_NOT_VERIFIED"],
               "ver": c["IMPLEMENTED_AND_VERIFIED"], "part": c["PARTIAL"], "ns": c["NOT_STARTED"],
               "blk": c["BLOCKED"] + c["BLOCKED_EXTERNAL"], "other": c["CANDIDATE_DISABLED"] + c["NOT_APPLICABLE"]}
        for k, v in row.items():
            tot[k] += v
        L.append(f"| {ws} | {_esc(names.get(ws, ''))} | {row['total']} | {row['impl']} | {row['ver']} | {row['part']} | "
                 f"{row['ns']} | {row['blk']} | {row['other']} |")
    L.append(f"| **All** | | {tot['total']} | {tot['impl']} | {tot['ver']} | {tot['part']} | {tot['ns']} | {tot['blk']} | {tot['other']} |")
    st = summ.get("by_state")
    if st:
        L += ["", "Dependency states: " + ", ".join(f"{k}={v}" for k, v in st.items()) + "."]
    ext = [r for r in data["requirements"] if r["status"] in bk.BLOCKED_STATUSES]
    L += ["", "## Blocked requirements", ""]
    if ext:
        L += ["| Id | Status | Title | Blocker |", "|---|---|---|---|"]
        L += [f"| {r['id']} | {r['status']} | {_esc(r['title'])[:90]} | {_esc(r.get('blocker'))[:160]} |" for r in ext]
    else:
        L.append("None.")
    L += ["", "## Phase exit proofs", ""] + render_phase_exit_proofs(data)
    L += ["", "## Requirements by workstream"]
    by_ws: dict[str, list] = {}
    for r in data["requirements"]:
        by_ws.setdefault(r["owner"], []).append(r)
    for ws in summ["by_workstream"]:
        rows = by_ws.get(ws, [])
        if not rows:
            continue
        L += ["", f"### {ws} {_esc(names.get(ws, ''))}", "", "| Id | Section | Requirement | Status | Review | Evidence files |", "|---|---|---|---|---|---|"]
        for r in rows:
            ev = r.get("evidence") or []
            L.append(f"| {r['id']} | {r['section']} | {_esc(r['title'])[:110]} | {r['status']} | {r.get('review_status', 'NONE')} | {len(ev)} |")
    return "\n".join(L) + "\n"


def run(args) -> int:
    """Entry for ``shabi backlog report``; Markdown only (``--markdown``), printed to stdout."""
    data = bk.load_backlog()
    errors = bk.validate_backlog(data)
    if errors:
        [print("  -", e) for e in errors]
        print("FAIL: backlog invalid; refusing to render a matrix from it")
        return 1
    import sys
    sys.stdout.buffer.write(render_markdown(data).encode("utf-8"))
    return 0


# ---------------------------------------------------------- BLOCKED_EXTERNAL index
INDEX_RELPATH = "docs/release/v0.4.0/BLOCKED_EXTERNAL_INDEX.md"
CATEGORY_RE = re.compile(r"^\[(B[1-6])\]")
CATEGORY_TITLES = {
    "B1": "Isolation backend (container engine or WSL2)",
    "B2": "Live harness sessions (paid model usage) and a third harness",
    "B3": "Model gateway pilot (credentials, spend, isolation)",
    "B4": "Owner authorizations (not implementation work)",
    "B5": "Operator/independent review required",
    "B6": "Hosted CI execution (GitHub Actions billing / spending limit)",
}
B5_TEXT = (
    "B5. Operator/independent review required: the remaining acceptance is a review or verdict that only a distinct "
    "independent reviewer (never the implementer) or the owner can produce, normally at the release-candidate SHA. "
    "Commission the reviewer with a fresh brief, record the reviewer identity and SHA, then mark the requirement "
    "through `shabi_platform.backlog.mark` with the matching `INDEPENDENT_ROUND_n` review status."
)

EXTERNAL_PREAMBLE = """\
# v0.4.0 BLOCKED_EXTERNAL index (generated)

GENERATED from `backlog.yaml` by `python -m shabi_platform.backlog_report --external` (checked by `tests/test_backlog_external.py`).
Do not edit; change the backlog through `shabi_platform.backlog.mark`. Section wording for B1-B4 is in
[`BLOCKED_EXTERNAL.md`](BLOCKED_EXTERNAL.md); each row's full record (prerequisite, security impact, verification
command, resume procedure) is the `external` block of the requirement in `backlog.yaml`."""


def category_of(req: Mapping[str, Any]) -> str | None:
    ext = req.get("external")
    if not isinstance(ext, Mapping):
        return None
    m = CATEGORY_RE.match(str(ext.get("prerequisite", "")))
    return m.group(1) if m else None


def render_external_index(data: Mapping[str, Any]) -> str:
    rows = [r for r in data["requirements"] if r["status"] == "BLOCKED_EXTERNAL"]
    L = [EXTERNAL_PREAMBLE, "", "## Categories", "", "| Category | Meaning | Requirements |", "|---|---|---|"]
    for cat, title in CATEGORY_TITLES.items():
        n = sum(1 for r in rows if category_of(r) == cat)
        L.append(f"| {cat} | {title} | {n} |")
    L += ["", f"{B5_TEXT}", "", "## Requirements", "",
          "| Requirement | Category | Title | Operator action |", "|---|---|---|---|"]
    order = {c: i for i, c in enumerate(CATEGORY_TITLES)}
    for r in sorted(rows, key=lambda r: (order.get(category_of(r) or "", 99), r["id"])):
        cat = category_of(r) or "UNCATEGORISED"
        L.append(f"| {r['id']} | {cat} | {_esc(r['title'])[:80]} | {_esc(r['external']['operator_action'])[:300]} |")
    return "\n".join(L) + "\n"


def external_main() -> int:
    """``python -m shabi_platform.backlog_report --external`` prints the BLOCKED_EXTERNAL index to stdout."""
    import sys
    data = bk.load_backlog()
    errors = bk.validate_backlog(data)
    if errors:
        [print("  -", e, file=sys.stderr) for e in errors]
        return 1
    sys.stdout.buffer.write(render_external_index(data).encode("utf-8"))
    return 0


def gap_matrix_main() -> int:
    import sys
    data = bk.load_backlog()
    errors = bk.validate_backlog(data)
    if errors:
        [print("  -", e, file=sys.stderr) for e in errors]
        return 1
    sys.stdout.buffer.write(render_gap_matrix(data).encode("utf-8"))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(external_main() if "--external" in sys.argv[1:] else gap_matrix_main() if "--gap-matrix" in sys.argv[1:] else 2)
