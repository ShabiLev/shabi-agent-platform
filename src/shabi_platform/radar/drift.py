"""Drift and deprecation detection against the RECORDED intake dispositions, plus the source-coverage audit.

Baselines come from ``docs/release/v0.4.0/intake/{upstream-sources,dispositions}.yaml`` (or, in an installed
package without ``docs/``, from the approved snapshot). Drift findings are advice only; a finding never
changes a disposition, unblocks anything or touches the platform.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from .discovery import classify_license, make_observation, snapshot_hash
from .sources import RadarConfig, Source

INTAKE_DIR = Path("docs") / "release" / "v0.4.0" / "intake"
SHA40 = re.compile(r"\b[0-9a-f]{40}\b")
VERSION = re.compile(r"\bv?\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.]+)?")
RENAME = re.compile(r"->\s*https://github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)")
SEVERITIES = ("HIGH", "MEDIUM", "LOW", "INFO")
DISPOSITIONS = {"adopt-with-license", "adopt-concept", "evaluate-only", "blocked"}


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping")
    return data


def _ident_from_url(url: str) -> str | None:
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+?)/?$", str(url))
    return m.group(1) if m else None


def baseline_from_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    ref = str(entry.get("current_ref") or "")
    vm = VERSION.search(ref)
    sha = SHA40.search(str(entry.get("commit_sha") or ""))
    rn = RENAME.search(str(entry.get("url_status") or ""))
    return {"intake_source": entry.get("source"), "url": entry.get("url"), "ident": _ident_from_url(str(entry.get("url"))),
            "url_status": entry.get("url_status"), "known_renamed_to": rn.group(1) if rn else None,
            "version": vm.group(0) if vm else None, "commit_sha": sha.group(0) if sha else None,
            "license_spdx": entry.get("license_spdx"), "disposition": entry.get("disposition"),
            "retrieved": str(entry.get("retrieved") or ""), "gaps": list(entry.get("gaps") or []),
            "evidence": list(entry.get("evidence") or [])}


def load_intake(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    d = Path(root) / INTAKE_DIR
    src, disp = d / "upstream-sources.yaml", d / "dispositions.yaml"
    if not src.is_file():
        return None
    sources = _load(src).get("sources") or []
    tools = (_load(disp).get("tools") or []) if disp.is_file() else []
    return list(sources), list(tools)


def load_baselines(cfg: RadarConfig, root: Path | None = None, snapshot: Mapping[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """{source_id: baseline}. Prefer the intake YAML in the repo; fall back to baselines carried by the snapshot."""
    root = Path(root) if root else cfg.root
    loaded = load_intake(root)
    if loaded is None:
        return {k: dict(v) for k, v in (snapshot or {}).get("baselines", {}).items()}
    sources, tools = loaded
    by_name = {s.get("source"): baseline_from_entry(s) for s in sources if isinstance(s, dict)}
    tool_by_ident: dict[str, dict[str, Any]] = {}
    for t in tools:
        i = _ident_from_url(str(t.get("repo_url")))
        if i:
            tool_by_ident[i.lower()] = t
    out: dict[str, dict[str, Any]] = {}
    for s in cfg.sources:
        b = by_name.get(s.intake_source)
        if b is None:
            continue
        b = dict(b)
        t = tool_by_ident.get((b.get("known_renamed_to") or s.ident).lower()) or tool_by_ident.get(s.ident.lower())
        b["tool_disposition"] = t.get("disposition") if t else None
        out[s.id] = b
    return out


# ------------------------------------------------------------------ drift

def _finding(obs: Mapping[str, Any], ftype: str, severity: str, message: str, baseline_value: Any, observed_value: Any) -> dict[str, Any]:
    return {"source_id": obs["source_id"], "type": ftype, "severity": severity, "message": message,
            "baseline_value": baseline_value, "observed_value": observed_value,
            "data_label": f"{obs.get('origin')}{' STALE' if obs.get('stale') else ''} (age {obs.get('age_days')}d)",
            "action": "advisory only: a human reviews and updates the recorded disposition; nothing is changed automatically"}


def _norm(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _major(v: str | None) -> int | None:
    m = re.match(r"v?(\d+)\.", v or "")
    return int(m.group(1)) if m else None


def detect_drift(obs: Mapping[str, Any], baseline: Mapping[str, Any] | None, cfg: RadarConfig) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not obs.get("exists", True):
        out.append(_finding(obs, "NOT_FOUND", "HIGH", "upstream no longer resolves; it must not silently become a different project",
                            (baseline or {}).get("url"), None))
    if obs.get("archived"):
        out.append(_finding(obs, "ARCHIVED", "HIGH", "upstream is archived (read-only); plan a replacement or freeze", False, True))
    if obs.get("deprecated"):
        out.append(_finding(obs, "DEPRECATED", "HIGH", "upstream is marked deprecated/inactive/disabled", False, True))
    known = (baseline or {}).get("known_renamed_to")
    renamed = obs.get("renamed_to")
    if renamed and _norm(renamed) != _norm(known):
        out.append(_finding(obs, "RENAMED_OR_REDIRECTED", "HIGH",
                            f"{obs.get('requested_ident')} now redirects to {renamed}; verify it is the same project before trusting it",
                            known or obs.get("requested_ident"), renamed))
    if obs.get("advisories_mentioned"):
        out.append(_finding(obs, "ADVISORY_MENTIONED", "MEDIUM",
                            "release notes mention an advisory/CVE/vulnerability; which one and whether it affects us is NOT_VERIFIED", None, True))
    if baseline:
        b_ver, o_ver = baseline.get("version"), obs.get("version")
        if b_ver and o_ver and _norm(b_ver).lstrip("v") != _norm(o_ver).lstrip("v"):
            bm, om = _major(b_ver), _major(o_ver)
            out.append(_finding(obs, "VERSION_CHANGE", "MEDIUM" if bm is not None and om is not None and om != bm else "LOW",
                                f"version changed {b_ver} -> {o_ver}" + (" (major)" if bm is not None and om is not None and om != bm else ""), b_ver, o_ver))
        elif not b_ver and baseline.get("commit_sha") and obs.get("commit_sha") and obs["commit_sha"] != baseline["commit_sha"]:
            out.append(_finding(obs, "COMMIT_MOVED", "LOW", "default branch moved past the recorded pinned commit (no release tags)",
                                baseline["commit_sha"], obs["commit_sha"]))
        b_lic, o_lic = baseline.get("license_spdx"), obs.get("license_spdx")
        if _norm(b_lic) != _norm(o_lic) and (b_lic is not None or o_lic is not None):
            bs, os_ = classify_license(b_lic, cfg.restrictive_markers), classify_license(o_lic, cfg.restrictive_markers)
            worse = os_["status"] in ("RESTRICTED", "UNKNOWN") and bs["status"] not in ("RESTRICTED", "UNKNOWN")
            out.append(_finding(obs, "LICENSE_CHANGE", "HIGH" if worse else "MEDIUM",
                                f"licence changed {b_lic!s} -> {o_lic!s}" + ("; now RESTRICTIVE or unknown: stop adoption and re-review" if worse else "; re-verify terms"),
                                b_lic, o_lic))
        disp = str(baseline.get("disposition") or "")
        blocked = disp == "blocked" or str(baseline.get("tool_disposition")) == "BLOCKED"
        if blocked and classify_license(o_lic, cfg.restrictive_markers)["status"] == "KNOWN" and _norm(b_lic) != _norm(o_lic):
            out.append(_finding(obs, "BLOCKER_MAY_BE_RESOLVED", "INFO",
                                "recorded as blocked but the observed licence now looks permissive; re-review (never unblocked automatically)", disp, o_lic))
        if disp.startswith("adopt") and classify_license(o_lic, cfg.restrictive_markers)["status"] == "RESTRICTED":
            out.append(_finding(obs, "DISPOSITION_CONFLICT", "HIGH", f"disposition '{disp}' conflicts with the observed restrictive licence", disp, o_lic))
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(out, key=lambda f: (order[f["severity"]], f["type"]))


def detect_all(cfg: RadarConfig, observations: list[Mapping[str, Any]], baselines: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for o in observations:
        out.extend(detect_drift(o, baselines.get(o["source_id"]), cfg))
    return out


# ------------------------------------------------------------------ section N audit

def audit_sources(entries: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Every upstream source needs a disposition, evidence and a pinned ref (a 40-hex commit SHA)."""
    rows, lacking = [], []
    for e in entries:
        missing = []
        if str(e.get("disposition")) not in DISPOSITIONS:
            missing.append("disposition")
        if not e.get("evidence"):
            missing.append("evidence")
        if not SHA40.search(str(e.get("commit_sha") or "")):
            missing.append("pinned_ref")
        sha = SHA40.search(str(e.get("commit_sha") or ""))
        rows.append({"source": e.get("source"), "disposition": e.get("disposition"), "has_evidence": bool(e.get("evidence")),
                     "pinned_ref": sha.group(0) if sha else "NOT_VERIFIED", "missing": missing})
        if missing:
            lacking.append({"source": e.get("source"), "missing": missing})
    return {"total": len(rows), "complete": len(rows) - len(lacking), "lacking": lacking, "rows": rows}


# ------------------------------------------------------------------ approved snapshot builder

def build_snapshot(cfg: RadarConfig, root: Path | None = None, *, retrieved: str | None = None) -> dict[str, Any]:
    """Seed an offline snapshot ONLY from facts already recorded in the intake files (no network)."""
    root = Path(root) if root else cfg.root
    loaded = load_intake(root)
    if loaded is None:
        raise FileNotFoundError(f"no intake data under {root / INTAKE_DIR}")
    meta = _load(root / INTAKE_DIR / "upstream-sources.yaml")
    stamp = retrieved or str(meta.get("retrieved"))
    baselines = load_baselines(cfg, root)
    observations: list[dict[str, Any]] = []
    for s in cfg.sources:
        b = baselines.get(s.id)
        if b is None or s.kind != "github":
            continue  # registry/doc sources have no recorded facts: honest absence, not invention
        status = str(b.get("url_status") or "")
        observations.append(make_observation(
            s, resolved_ident=b["known_renamed_to"] or s.ident, renamed_to=b["known_renamed_to"], exists=status.startswith(("exists", "RENAMED")),
            version=b["version"], commit_sha=b["commit_sha"], license_spdx=None if b["license_spdx"] is None else str(b["license_spdx"]),
            archived=False, deprecated=False, description=str(b.get("url_status") or ""), observed_at=str(b["retrieved"] or stamp),
            origin="OFFLINE_SNAPSHOT", notes=["recorded intake fact, not live-verified: " + n for n in (b["gaps"] or [])[:3]]))
    base = {k: {kk: vv for kk, vv in v.items() if kk in ("intake_source", "url", "ident", "url_status", "known_renamed_to", "version", "commit_sha", "license_spdx", "disposition", "tool_disposition", "retrieved")}
            for k, v in sorted(baselines.items())}
    snap = {"schema": "radar-snapshot/1", "retrieved": stamp,
            "method": "Seeded from the already-collected v0.4.0 intake files (docs/release/v0.4.0/intake/*); no network access was used to build it. "
                      "It is a recorded point-in-time snapshot, NOT live data.",
            "generated_from": ["docs/release/v0.4.0/intake/upstream-sources.yaml", "docs/release/v0.4.0/intake/dispositions.yaml"],
            "baselines": base, "observations": observations, "content_sha256": None}
    snap["content_sha256"] = snapshot_hash(snap)
    return snap
