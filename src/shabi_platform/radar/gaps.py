"""Registry index and the machine-readable CAPABILITY GAP REPORT (spec Part II section 20).

Deterministic: the same registries, configuration and records always give the same report (no wall-clock data).
Nothing here activates anything; every recommendation is a candidate-only suggestion.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml
from jsonschema import Draft202012Validator

from ..capability_scout import capability_gap
from ..registry import load_bundle, platform_root
from ..schemas import load_json_schema
from .sources import RadarConfig

CANDIDATE_TIERS = {"EXPERIMENTAL", "BLOCKED", "DENY", "DEFERRED"}
REPORT_SCHEMA = "radar-gap-report/1"


def _low(*parts: Any) -> str:
    return " ".join(str(p) for p in parts if p).lower()


def registry_index(root: Path | None = None) -> list[dict[str, Any]]:
    """Flat, sorted list of registry items: {kind, id, strong, weak, candidate_only}. ``strong`` is the text of
    identifying fields (id, purpose, capability), ``weak`` the descriptive prose."""
    root = Path(root) if root else platform_root()
    bundle = load_bundle(root)
    items: list[dict[str, Any]] = []
    for aid, a in bundle.agents.items():
        d = a.data
        items.append({"kind": "agents", "id": aid, "strong": _low(aid), "weak": _low(d.get("description"), d.get("mission")), "candidate_only": False})
    for sid, s in bundle.skills.items():
        items.append({"kind": "skills", "id": sid, "strong": _low(sid), "weak": _low(s.text[:700]), "candidate_only": False})
    for tid, t in bundle.tools.items():
        t = t if isinstance(t, dict) else {}
        gov = t.get("governance") if isinstance(t.get("governance"), dict) else {}
        items.append({"kind": "tools", "id": tid, "strong": _low(tid, gov.get("capability"), " ".join(map(str, t.get("purpose") or []))),
                      "weak": _low(gov.get("maturity")), "candidate_only": gov.get("trust_tier") in CANDIDATE_TIERS})
    for name in sorted((bundle.adapters.get("adapters") or {}) if isinstance(bundle.adapters, dict) else {}):
        items.append({"kind": "adapters", "id": str(name), "strong": _low("harness adapter", name), "weak": "", "candidate_only": False})
    pdir = root / "packs"
    for f in sorted(pdir.glob("*.yaml")) if pdir.is_dir() else []:
        try:
            p = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        tags = ((p.get("triggers") or {}).get("tags") or [])
        items.append({"kind": "packs", "id": str(p.get("id") or f.stem), "strong": _low(p.get("id") or f.stem, " ".join(map(str, tags))),
                      "weak": _low(p.get("summary")), "candidate_only": False})
    items.sort(key=lambda i: (i["kind"], i["id"]))
    return items


def area_coverage(cfg: RadarConfig, index: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {a: [] for a in sorted(cfg.areas)}
    for area, kws in sorted(cfg.areas.items()):
        for it in index:
            strength = "strong" if any(k in it["strong"] for k in kws) else ("weak" if any(k in it["weak"] for k in kws) else None)
            if strength:
                out[area].append({"kind": it["kind"], "id": it["id"], "strength": strength, "candidate_only": bool(it["candidate_only"])})
    return out


def area_status(matches: list[Mapping[str, Any]]) -> str:
    if any(m["strength"] == "strong" and not m["candidate_only"] for m in matches):
        return "COVERED"
    return "PARTIAL" if matches else "GAP"


def existing_by_kind(coverage: Mapping[str, list[Mapping[str, Any]]]) -> dict[str, set[str]]:
    """{registry kind: areas covered (strongly, by non-candidate items)} for ``capability_scout.capability_gap``."""
    out: dict[str, set[str]] = {"agents": set(), "skills": set(), "tools": set(), "packs": set(), "adapters": set()}
    for area, ms in coverage.items():
        for m in ms:
            if m["strength"] == "strong" and not m["candidate_only"]:
                out[m["kind"]].add(area)
    return out


def upstream_comparison(record: Mapping[str, Any], existing: Mapping[str, set[str]]) -> dict[str, Any]:
    """Spec section 20 shape for one record, via the existing scout comparison."""
    res = capability_gap({"upstream_source": record["source"]["id"], "upstream_item": record["source"]["ident"],
                          "license": record["license"]["spdx"] if record["license"]["status"] in ("KNOWN", "RESTRICTED") else None,
                          "detected_capabilities": list(record["overlap"]["areas"]), "conflicts": []}, dict(existing))
    rec = res["recommendation"]
    if rec != "BLOCK_LICENSE" and record["license"]["status"] == "RESTRICTED":
        rec = "BLOCK_LICENSE"
    if rec == "NEEDS_REVIEW":  # not one of the seven spec values: fall back to the conservative reading
        rec = "BLOCK_LICENSE" if record["license"]["status"] in ("UNKNOWN", "RESTRICTED") else "EXTEND_EXISTING"
    if rec in ("EXTEND_EXISTING", "NEW_SKILL_CANDIDATE") and ((record.get("baseline") or {}).get("disposition") == "adopt-concept"):
        rec = "MERGE_CONCEPT"  # the recorded disposition already says: take the concept, not the artifact
    return {"upstream_source": res["upstream_source"], "upstream_item": res["upstream_item"], "license": record["license"]["spdx"],
            "detected_capabilities": sorted(res.get("detected_capabilities") or []), "existing_shabi_matches": res["existing_shabi_matches"],
            "overlap_score": res["overlap_score"], "novel_capabilities": res["novel_capabilities"], "conflicts": res["conflicts"],
            "recommendation": rec, "activation": "CANDIDATE_ONLY"}


def gap_report(cfg: RadarConfig, index: list[Mapping[str, Any]], records: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    recs = sorted(records, key=lambda r: (r["source"]["id"], str(r.get("version")), r["id"]))
    coverage = area_coverage(cfg, index)
    existing = existing_by_kind(coverage)
    areas = []
    for area in sorted(coverage):
        ms = coverage[area]
        links = [{"record_id": r["id"], "source_id": r["source"]["id"], "recommended_status": r["recommended_status"]}
                 for r in recs if area in r["overlap"]["areas"]]
        status = area_status(ms)
        areas.append({"area": area, "status": status, "evidence": ms, "candidate_links": links,
                      "note": {"GAP": "no registry item matches this area (keyword match; NOT a proof of absence)",
                               "PARTIAL": "only candidate/experimental tools or descriptive-text matches exist; not an active capability",
                               "COVERED": "at least one active registry item matches by identifier or capability"}[status]})
    body = {"schema": REPORT_SCHEMA, "areas": areas,
            "upstream_comparison": [upstream_comparison(r, existing) for r in recs],
            "summary": {"areas": len(areas), **{s: sum(1 for a in areas if a["status"] == s) for s in ("COVERED", "PARTIAL", "GAP")}},
            "method": "keyword match of configured capability areas against agents, skills, tools, packs and adapters registries; "
                      "matching is heuristic and every result needs human review",
            "activation": "NONE: no recommendation becomes active automatically"}
    body["report_sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    validate_gap_report(body)
    return body


def validate_gap_report(body: Any) -> None:
    """Validate against ``schemas/radar-gap-report.schema.json`` (recommendation restricted to the seven spec values)."""
    errs = sorted(Draft202012Validator(load_json_schema("radar-gap-report.schema.json")).iter_errors(body), key=lambda e: list(e.path))
    if errs:
        raise ValueError("gap report invalid: " + "; ".join(f"{'/'.join(map(str, e.path))}: {e.message}" for e in errs[:5]))
