"""Review reports: machine-readable (JSON) and human-readable (Markdown, English).

Proposed changes are PATCH PROPOSALS (text only). This module writes no platform file and applies nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterable, Mapping

from .discovery import sha256_hex

REPORT_SCHEMA = "radar-report/1"
GUARANTEES = ("NO AUTOMATIC INSTALLATION. NO AUTOMATIC PROMOTION. No recommendation in this report is active. "
              "A benchmark and an independent approval (reviewer different from the proposer, verified by the ApprovalAuthority) "
              "are required before any activation. Proposed changes below are text only and were NOT applied.")


def patch_proposals(records: Iterable[Mapping[str, Any]], findings: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in sorted(records, key=lambda r: r["id"]):
        if r["recommended_status"] == "PROPOSE_INTAKE":
            out.append({"proposal_id": "PP-" + r["id"][6:14], "kind": "NEW_INTAKE_ENTRY", "applied": False, "record_id": r["id"],
                        "target": "docs/release/v0.4.0/intake/upstream-sources.yaml (new entry) and a candidate tool/skill definition with trust_tier EXPERIMENTAL",
                        "proposal": f"Add intake entry for {r['source']['ident']} @ {r['ref']} (licence {r['license']['spdx']}); disposition evaluate-only until benchmarked.",
                        "requires": ["A/B benchmark", "independent approval", "intake report (shabi intake)"]})
    for f in sorted(findings, key=lambda f: (f["source_id"], f["type"])):
        if f["severity"] in ("HIGH", "MEDIUM"):
            out.append({"proposal_id": "PP-" + sha256_hex([f["source_id"], f["type"], str(f["observed_value"])])[:8], "kind": "DISPOSITION_REVIEW", "applied": False,
                        "target": "docs/release/v0.4.0/intake/upstream-sources.yaml entry for " + f["source_id"],
                        "proposal": f"{f['type']}: {f['message']}. Update the recorded disposition only after human review.",
                        "requires": ["human review of the upstream change"]})
    return out


def build_report(scan: Mapping[str, Any], records: list[Mapping[str, Any]], findings: list[Mapping[str, Any]], gaps: Mapping[str, Any],
                 audit: Mapping[str, Any] | None, store_status: Mapping[str, Any] | None = None) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    for r in records:
        by_status[r["recommended_status"]] = by_status.get(r["recommended_status"], 0) + 1
    body: dict[str, Any] = {
        "schema": REPORT_SCHEMA, "guarantees": GUARANTEES, "data_label": scan.get("label"), "mode": scan.get("mode"),
        "counts": {"observations": len(scan.get("observations") or []), "stale": scan.get("stale_count", 0), "errors": len(scan.get("errors") or []),
                   "records": len(records), "drift_findings": len(findings), "by_recommended_status": dict(sorted(by_status.items()))},
        "errors": list(scan.get("errors") or []), "records": sorted(records, key=lambda r: r["id"]),
        "drift_findings": list(findings), "gap_report": gaps, "source_audit": audit, "store": store_status,
        "patch_proposals": patch_proposals(records, findings),
        "not_verified": sorted({n for r in records for n in r["not_verified"]}),
    }
    body["report_sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    return body


_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()<>#+!|~&$@:-])")
_CTRL = re.compile("[" + "".join(chr(c) for c in list(range(0, 32)) + list(range(127, 160))) + "]")


def md_escape(v: Any, limit: int = 300) -> str:
    """Escape an UPSTREAM-SUPPLIED string for Markdown (headings, links, images, tables, HTML, autolinks, emphasis).
    Control characters/newlines/ANSI escapes are replaced by spaces first, so a value can never start a new line or block."""
    t = _CTRL.sub(" ", str(v))[:limit]
    return _MD_SPECIAL.sub(lambda m: "\\" + m.group(1), t).strip()


def md_code(v: Any, limit: int = 120) -> str:
    """Inline code span that the content cannot break out of."""
    t = _CTRL.sub(" ", str(v))[:limit].replace("`", "'")
    return "`" + t + "`"


def _cell(v: Any) -> str:
    return md_escape(v if v not in (None, "") else "NOT_VERIFIED")


def render_markdown(rep: Mapping[str, Any]) -> str:
    """Human-readable report. EVERY value that may originate from upstream data goes through ``md_escape``/``md_code``."""
    e, code = md_escape, md_code
    c = rep["counts"]
    L = ["# Capability Radar review report", "", f"> {rep['guarantees']}", "",
         f"- Data: **{e(rep['data_label'])}**", f"- Observations: {c['observations']} (STALE: {c['stale']}), errors: {c['errors']}, records: {c['records']}, drift findings: {c['drift_findings']}",
         f"- Recommended status counts: {e(c['by_recommended_status'] or 'none')}", f"- Report hash: `{rep['report_sha256'][:16]}`", ""]
    if c["stale"]:
        L += [f"**WARNING: {c['stale']} observation(s) are STALE (older than the configured threshold); refresh online before acting on them.**", ""]
    if rep["mode"] == "offline":
        L += ["**Offline snapshot data: recorded facts from a past date, not live upstream state.**", ""]
    L += ["## Candidate records", "", "| Source | Ref | Version | Licence | Recommended | Evidence | New gaps |", "|---|---|---|---|---|---|---|"]
    for r in rep["records"]:
        L.append(f"| {_cell(r['source']['ident'])} | {_cell(r['ref'][:12] if r['commit_sha'] else r['ref'])} | {_cell(r['version'])} | {_cell(r['license']['spdx'])} ({_cell(r['license']['status'])}) | "
                 f"**{_cell(r['recommended_status'])}** | {_cell(r['evidence_quality'])}{' (STALE)' if r['freshness']['stale'] else ''} | {_cell(', '.join(r['new_gaps']) or 'none')} |")
    L += ["", "## Drift and deprecation findings", ""]
    L += [f"- [{e(f['severity'])}] {code(f['source_id'])} {e(f['type'])}: {e(f['message'])} ({e(f['data_label'])})" for f in rep["drift_findings"]] or ["- none detected against the recorded dispositions"]
    g = rep["gap_report"]
    L += ["", "## Capability gap report", "", f"Areas: {g['summary']['areas']}, COVERED {g['summary']['COVERED']}, PARTIAL {g['summary']['PARTIAL']}, GAP {g['summary']['GAP']}. "
          "Matching is heuristic keyword matching and needs human review.", "", "| Area | Status | Candidates |", "|---|---|---|"]
    for a in g["areas"]:
        L.append(f"| {_cell(a['area'])} | {_cell(a['status'])} | {_cell(', '.join(sorted({x['source_id'] for x in a['candidate_links']})) or 'none')} |")
    au = rep.get("source_audit")
    if au:
        L += ["", "## Upstream source coverage (spec section N)", "", f"{au['complete']} of {au['total']} sources have a disposition, evidence and a pinned commit SHA."]
        L += [f"- NOT_VERIFIED: {code(x['source'])} lacks {e(', '.join(x['missing']))}" for x in au["lacking"]]
    if rep["errors"]:
        L += ["", "## Fetch errors", ""] + [f"- {code(x['source_id'])} {e(x['code'])}: {e(x['message'])}" for x in rep["errors"]]
    L += ["", "## Proposed changes (PATCH PROPOSALS, not applied)", ""]
    L += [f"- {code(p['proposal_id'])} {e(p['kind'])}: {e(p['proposal'])} Requires: {e(', '.join(p['requires']))}." for p in rep["patch_proposals"]] or ["- none"]
    L += ["", "## NOT_VERIFIED across records", ""] + [f"- {e(n)}" for n in rep["not_verified"]]
    L += ["", "---", rep["guarantees"], ""]
    return "\n".join(L)
