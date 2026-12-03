"""Candidate records (``schemas/radar-record.schema.json``) and the hash-chained JSONL store.

A record is a REVIEWABLE CLAIM about an upstream, never a grant: ``activation`` is always ``NONE`` and
``recommended_status`` is advice (PROPOSE_INTAKE / WATCH / REJECT / DEPRECATED / BLOCKED). Records are
deduplicated by (source, version, content hash). The store is append-only with a hash chain, so edits,
deletions and reordering are detected by ``verify``.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator

from ..registry import load_bundle, platform_root
from ..schemas import load_json_schema
from . import _sign
from .discovery import classify_license, clean_value, make_observation, sha256_hex
from .gaps import area_coverage, area_status, existing_by_kind, registry_index, upstream_comparison
from .sources import RadarConfig, Source

GENESIS = "0" * 64
LIFECYCLE = ("DISCOVERED", "PROPOSED", "INTAKE_APPROVED", "ACTIVATION_APPROVED", "REJECTED", "CANDIDATE_DISABLED")
BENCH_PLAN = [
    "Pin the exact ref recorded above and verify its integrity before any run (NOT_VERIFIED unless a 40-hex commit is recorded).",
    "Run only in the isolated execution profile: read-only target repository, no credentials, no network unless explicitly approved.",
    "Compare against the BASELINE variant with the A/B benchmark (shabi_platform.benchmark_ab) on the required project shapes.",
    "Record evidence; an independent reviewer (not the proposer) approves with a verified ApprovalAuthority token before ANY activation.",
]


class RadarRecordError(ValueError):
    pass


@dataclass
class RecordContext:
    cfg: RadarConfig
    index: list[dict[str, Any]]
    coverage: dict[str, list[dict[str, Any]]]
    existing: dict[str, set[str]]
    tool_perms: dict[str, str] = field(default_factory=dict)
    tool_ids: dict[str, str] = field(default_factory=dict)
    baselines: dict[str, dict[str, Any]] = field(default_factory=dict)


def make_context(cfg: RadarConfig, baselines: Mapping[str, Mapping[str, Any]] | None = None, root: Path | None = None) -> RecordContext:
    root = Path(root) if root else platform_root()
    index = registry_index(root)
    cov = area_coverage(cfg, index)
    perms: dict[str, str] = {}
    tool_ids: dict[str, str] = {}
    for tid, t in load_bundle(root).tools.items():
        gov = (t or {}).get("governance") or {}
        repo = re.sub(r"^https://github\.com/", "", str(gov.get("source_repository") or "")).strip("/").lower()
        if repo:
            tool_ids[repo] = str(tid)
            p = (t or {}).get("permissions") or {}
            perms[repo] = (f"registry tool '{tid}': filesystem={p.get('filesystem')}, network={p.get('network')}, "
                           f"external_write={p.get('external_write')}, risk={((t or {}).get('risk') or {}).get('level')}, trust_tier={gov.get('trust_tier')}")
    return RecordContext(cfg, index, cov, existing_by_kind(cov), perms, tool_ids, {k: dict(v) for k, v in (baselines or {}).items()})


def _maturity(obs: Mapping[str, Any]) -> dict[str, str]:
    v = obs.get("version")
    if obs.get("archived"):
        return {"level": "ARCHIVED", "basis": "upstream marked archived"}
    if obs.get("deprecated"):
        return {"level": "DEPRECATED", "basis": "upstream marked deprecated/inactive/disabled"}
    m = re.match(r"v?(\d+)\.", str(v or ""))
    if m:
        return {"level": "EARLY" if m.group(1) == "0" else "RELEASED", "basis": f"latest release {v}"}
    return {"level": "UNVERIFIED", "basis": "no release version recorded"}


def recommend(obs: Mapping[str, Any], lic: Mapping[str, str], baseline: Mapping[str, Any] | None, gaps: list[str],
              stale: bool, covered_all: bool, registered_tool: str | None = None) -> tuple[str, list[str]]:
    """Rule-based advice. Order matters: safety/licence outcomes always win over opportunity."""
    reasons: list[str] = []
    if not obs.get("exists", True):
        return "BLOCKED", ["upstream not found; it is never silently replaced by a different project"]
    if obs.get("archived") or obs.get("deprecated"):
        return "DEPRECATED", ["upstream is archived/deprecated"]
    if lic["status"] == "RESTRICTED":
        return "BLOCKED", [f"restrictive licence ({lic['spdx']}): do not copy; implement independently or pick a compatible replacement"]
    if baseline and (baseline.get("disposition") == "blocked" or baseline.get("tool_disposition") == "BLOCKED"):
        return "BLOCKED", ["recorded intake disposition is blocked; only a human re-review can change that"]
    if lic["status"] == "UNKNOWN":
        return "BLOCKED", ["licence unknown/unverified: blocks corporate use until reviewed"]
    if lic["status"] == "PER_ITEM":
        return "WATCH", ["licence is per item; verify each item before any ingestion"]
    if obs.get("renamed_to") and not (baseline or {}).get("known_renamed_to"):
        return "WATCH", [f"upstream redirects to {obs['renamed_to']}; confirm it is the same project before any intake"]
    if registered_tool:
        return "WATCH", [f"already registered as candidate tool '{registered_tool}'; it advances through the existing intake/benchmark path, not as a new proposal"]
    if covered_all:
        if baseline is None:
            return "REJECT", ["all capability areas are already covered by active registry items (duplicate)"]
        return "WATCH", ["areas already covered; keep watching for upstream changes"]
    if stale:
        return "WATCH", ["evidence is STALE: refresh online before proposing intake"]
    if not obs.get("commit_sha"):
        return "WATCH", ["no pinned commit SHA recorded: cannot propose intake on an unpinned ref"]
    reasons.append("fills uncovered capability area(s): " + ", ".join(gaps))
    reasons.append("licence verified; pinned ref recorded; still requires benchmark and independent approval")
    return "PROPOSE_INTAKE", reasons


def _core(rec: Mapping[str, Any]) -> dict[str, Any]:
    """Time-independent facts used for the content hash (a refresh with unchanged facts deduplicates)."""
    return {"source": rec["source"]["id"], "version": rec["version"], "commit_sha": rec["commit_sha"], "license": rec["license"]["spdx"],
            "license_status": rec["license"]["status"], "maturity": rec["maturity"]["level"], "gaps": rec["new_gaps"],
            "matches": rec["overlap"]["matches"], "status": rec["recommended_status"], "security": rec["security"]["advisories_mentioned"],
            "resolved": rec["source"]["ident"]}


def build_record(obs: Mapping[str, Any], src: Source, ctx: RecordContext) -> dict[str, Any]:
    cfg = ctx.cfg
    lic = classify_license(obs.get("license_spdx"), cfg.restrictive_markers)
    baseline = ctx.baselines.get(src.id)
    areas = sorted(src.areas)
    status_by_area = {a: area_status(ctx.coverage.get(a, [])) for a in areas}
    gaps = [a for a in areas if status_by_area[a] != "COVERED"]
    matches: dict[str, list[str]] = {}
    for a in areas:
        for m in ctx.coverage.get(a, []):
            if m["strength"] == "strong":
                matches.setdefault(m["kind"], [])
                if m["id"] not in matches[m["kind"]]:
                    matches[m["kind"]].append(m["id"])
    matches = {k: sorted(v) for k, v in sorted(matches.items())}
    scout = upstream_comparison({"source": {"id": src.id, "ident": src.ident}, "license": lic, "overlap": {"areas": areas}}, ctx.existing)
    origin, stale = obs.get("origin"), bool(obs.get("stale"))
    quality = {"ONLINE": "LIVE_PRIMARY", "CACHE": "CACHED_PRIMARY"}.get(origin) or ("SNAPSHOT_STALE" if stale else "SNAPSHOT_RECENT")
    sha = obs.get("commit_sha") if isinstance(obs.get("commit_sha"), str) and re.fullmatch(r"[0-9a-f]{40}", obs.get("commit_sha") or "") else None
    ident = str(obs.get("resolved_ident") or src.ident)
    registered = ctx.tool_ids.get(ident.lower()) or ctx.tool_ids.get(src.ident.lower())
    status, reasons = recommend(obs, lic, baseline, gaps, stale, covered_all=not gaps, registered_tool=registered)
    perms = ctx.tool_perms.get(ident.lower()) or ctx.tool_perms.get(src.ident.lower()) or "NOT_VERIFIED: no registered tool definition; nothing was fetched or executed"
    not_verified = ["security review (no upstream code was fetched, installed or executed)", "projected benefit (no benchmark run)",
                    "compatibility with the Windows/Linux isolation profiles"]
    if sha is None:
        not_verified.append("pinned commit SHA")
    if lic["status"] in ("UNKNOWN", "PER_ITEM"):
        not_verified.append("licence")
    if stale:
        not_verified.append(f"freshness: data is STALE (age {obs.get('age_days')}d)")
    if origin == "OFFLINE_SNAPSHOT":
        not_verified.append("live upstream state (offline snapshot only)")
    rec: dict[str, Any] = {
        "schemaVersion": 1, "id": "radar-pending",
        "source": {"id": src.id, "kind": src.kind, "ident": ident, "url": src.public_url if ident == src.ident else f"https://github.com/{ident}",
                   "intake_source": src.intake_source},
        "ref": sha or obs.get("version") or "NOT_VERIFIED", "date": str(obs.get("observed_at"))[:10], "version": obs.get("version"), "commit_sha": sha,
        "license": lic, "maturity": _maturity(obs),
        "overlap": {"areas": areas, "matches": matches, "overlap_score": scout["overlap_score"], "scout_recommendation": scout["recommendation"]},
        "new_gaps": gaps,
        "security": {"permissions": perms, "advisories_mentioned": bool(obs.get("advisories_mentioned")),
                     "notes": ["release notes mention an advisory/CVE: review manually"] if obs.get("advisories_mentioned") else []},
        "evidence_quality": quality, "freshness": {"origin": origin, "stale": stale, "age_days": obs.get("age_days")},
        "projected_benefit": (f"Would address uncovered area(s): {', '.join(gaps)}. Magnitude is NOT_VERIFIED until benchmarked." if gaps else
                              "No uncovered area; benefit over existing capabilities is NOT_VERIFIED and likely marginal."),
        "test_benchmark_plan": list(BENCH_PLAN),
        "alternatives": sorted(s.id for s in cfg.sources if s.id != src.id and set(s.areas) & set(areas))[:8],
        "compatibility": ("licence " + lic["status"] + ("; permissive terms still need per-file notice preservation" if lic["status"] == "KNOWN" else "; not usable until resolved")
                          + "; platform/OS compatibility NOT_VERIFIED"),
        "recommended_status": status, "recommendation_reasons": reasons,
        "baseline": ({k: baseline.get(k) for k in ("disposition", "tool_disposition", "license_spdx", "version", "commit_sha", "known_renamed_to")} if baseline else None),
        "not_verified": sorted(set(not_verified)), "content_hash": "0" * 64, "activation": "NONE"}
    rec["content_hash"] = sha256_hex(_core(rec))
    rec["id"] = "radar-" + sha256_hex([src.id, rec["version"], rec["content_hash"]])[:16]
    validate_record(rec)
    return rec


_VALIDATOR: Draft202012Validator | None = None


def validate_record(rec: Any) -> None:
    global _VALIDATOR
    if _VALIDATOR is None:
        _VALIDATOR = Draft202012Validator(load_json_schema("radar-record.schema.json"))
    errs = sorted(_VALIDATOR.iter_errors(rec), key=lambda e: list(e.path))
    if errs:
        raise RadarRecordError("; ".join(f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errs[:5]))
    if rec["recommended_status"] == "PROPOSE_INTAKE" and (rec["license"]["status"] != "KNOWN" or not rec["commit_sha"]):
        raise RadarRecordError("PROPOSE_INTAKE requires a known licence and a pinned commit SHA")


def _observation_from_claim(rec: Mapping[str, Any], src: Source) -> dict[str, Any]:
    """Re-derive the facts of an observation from a record's validated factual fields only (never its advice)."""
    lvl = rec["maturity"]["level"]
    return make_observation(
        src, resolved_ident=src.ident, exists=True, version=rec["version"], commit_sha=rec["commit_sha"], license_spdx=rec["license"]["spdx"],
        archived=lvl == "ARCHIVED", deprecated=lvl == "DEPRECATED", advisories_mentioned=bool(rec["security"]["advisories_mentioned"]),
        observed_at=rec["date"], origin=rec["freshness"]["origin"], age_days=rec["freshness"]["age_days"], stale=bool(rec["freshness"]["stale"]))


def import_records(store: "RadarStore", path: Path, *, max_bytes: int = 5_000_000, cfg: RadarConfig | None = None,
                   ctx: RecordContext | None = None) -> dict[str, Any]:
    """Consume candidate records produced elsewhere (JSON array or JSONL; any tool, no vendor-specific format).

    Imported data is untrusted. Each record must pass the schema (unknown fields are rejected), name a ``source.id`` that is in
    the radar config, carry the configured ``public_url`` of that source and ``activation: NONE``, and be self-consistent
    (hash/id recompute from its own facts). The stored record is then REBUILT locally from its factual fields: the claimed
    ``recommended_status``, reasons, overlap, hashes and id are ignored and recomputed with the local registry view, so a forged
    ``PROPOSE_INTAKE`` for an unknown licence is stored as the BLOCKED it really is. Records enter as DISCOVERED."""
    from .sources import load_config
    cfg = cfg or load_config()
    ctx = ctx or make_context(cfg)
    p = Path(path)
    if p.stat().st_size > max_bytes:
        raise RadarRecordError(f"{p}: file larger than {max_bytes} bytes")
    text = p.read_text(encoding="utf-8").strip()
    try:
        items = json.loads(text) if text.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]
    except ValueError as exc:
        raise RadarRecordError(f"{p}: not valid JSON/JSONL") from exc
    res: dict[str, Any] = {"ADDED": 0, "DUPLICATE": 0, "REJECTED": [], "RECOMPUTED": 0}
    for i, rec in enumerate(items):
        try:
            validate_record(rec)  # schema has additionalProperties:false everywhere: unknown fields are rejected here
            if rec["content_hash"] != sha256_hex(_core(rec)):
                raise RadarRecordError("content_hash does not match the record's facts")
            if rec["id"] != "radar-" + sha256_hex([rec["source"]["id"], rec["version"], rec["content_hash"]])[:16]:
                raise RadarRecordError("id does not match the record's identity")
            try:
                src = cfg.source(rec["source"]["id"])
            except Exception:
                raise RadarRecordError(f"source.id {str(rec['source']['id'])[:40]!r} is not in the radar source config") from None
            if rec["source"]["url"] != src.public_url or rec["source"]["ident"] != src.ident or rec["source"]["kind"] != src.kind:
                raise RadarRecordError("source url/ident/kind must equal the configured public source for that id")
            local = build_record(_observation_from_claim(rec, src), src, ctx)
            if local["recommended_status"] != rec["recommended_status"]:
                res["RECOMPUTED"] += 1
            res[store.add(local)] += 1
        except (RadarRecordError, KeyError, TypeError, ValueError) as exc:
            res["REJECTED"].append({"index": i, "reason": str(exc)[:200]})
    return res


# ------------------------------------------------------------------ store

def _entry_hash(prev: str, body: Mapping[str, Any]) -> str:
    return sha256_hex({"prev": prev, "body": body})


def _entry_mac(e: Mapping[str, Any]) -> str:
    """HMAC (per-user key) over the whole entry except the MAC: a forger who merely recomputes the hash chain cannot produce it."""
    return _sign.sign("radar-store", {k: v for k, v in e.items() if k != "mac"})


class RadarStore:
    """Append-only JSONL, hash-chained. Single local writer (no concurrent-writer lock)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    # -- reading
    def entries(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        out = []
        for i, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except ValueError as exc:
                raise RadarRecordError(f"{self.path}:{i}: not valid JSON") from exc
            if not isinstance(e, dict):
                raise RadarRecordError(f"{self.path}:{i}: entry is not an object")
            out.append(e)
        return out

    def verify(self) -> list[str]:
        problems, prev = [], GENESIS
        try:
            entries = self.entries()
        except RadarRecordError as exc:
            return [str(exc)]
        for n, e in enumerate(entries, 1):
            body = {k: v for k, v in e.items() if k not in ("hash",)}
            if e.get("seq") != n:
                problems.append(f"entry {n}: sequence break (seq={e.get('seq')})")
            if e.get("prev") != prev:
                problems.append(f"entry {n}: prev hash mismatch (chain broken)")
            body.pop("mac", None)
            if e.get("hash") != _entry_hash(e.get("prev", ""), {k: v for k, v in body.items() if k != "prev"}):
                problems.append(f"entry {n}: entry hash mismatch (modified)")
            if not _sign.verify("radar-store", {k: v for k, v in e.items() if k != "mac"}, e.get("mac")):
                problems.append(f"entry {n}: HMAC missing or invalid (entry not written by this user's radar, or re-chained)")
            if e.get("type") == "record":
                try:
                    validate_record(e.get("record"))
                except RadarRecordError as exc:
                    problems.append(f"entry {n}: invalid record: {exc}")
            elif e.get("type") != "transition":
                problems.append(f"entry {n}: unknown type {e.get('type')!r}")
            prev = e.get("hash") if isinstance(e.get("hash"), str) else prev
        return problems

    def records(self) -> list[dict[str, Any]]:
        return [e["record"] for e in self.entries() if e.get("type") == "record"]

    def get(self, record_id: str) -> dict[str, Any]:
        for r in self.records():
            if r["id"] == record_id:
                return r
        raise RadarRecordError(f"unknown record: {record_id}")

    def transitions(self, record_id: str) -> list[dict[str, Any]]:
        return [e for e in self.entries() if e.get("type") == "transition" and e.get("record_id") == record_id]

    def state(self, record_id: str) -> str:
        self.get(record_id)
        st = "DISCOVERED"
        for t in self.transitions(record_id):
            st = t["to"]
        return st

    # -- writing
    def _append(self, body: dict[str, Any]) -> dict[str, Any]:
        problems = self.verify()
        if problems:
            raise RadarRecordError("refusing to append to a store whose chain does not verify: " + problems[0])
        entries = self.entries()
        prev = entries[-1]["hash"] if entries else GENESIS
        e = {"seq": len(entries) + 1, "prev": prev, **body}
        e["hash"] = _entry_hash(prev, {k: v for k, v in e.items() if k not in ("prev", "hash")})
        e["mac"] = _entry_mac(e)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(e, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return e

    @staticmethod
    def dedup_key(rec: Mapping[str, Any]) -> tuple[str, Any, str]:
        return (rec["source"]["id"], rec["version"], rec["content_hash"])

    def add(self, rec: dict[str, Any]) -> str:
        """Append a record; returns 'ADDED' or 'DUPLICATE' (same source, version and content hash)."""
        validate_record(rec)
        if any(self.dedup_key(r) == self.dedup_key(rec) for r in self.records()):
            return "DUPLICATE"
        self._append({"type": "record", "record": rec})
        return "ADDED"

    def add_many(self, recs: Iterable[dict[str, Any]]) -> dict[str, int]:
        c = {"ADDED": 0, "DUPLICATE": 0}
        for r in recs:
            c[self.add(r)] += 1
        return c

    def transition(self, record_id: str, to: str, actor: str, *, at: datetime | None = None, detail: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if to not in LIFECYCLE or to == "DISCOVERED":
            raise RadarRecordError(f"invalid target state {to!r}")
        self.get(record_id)
        return self._append({"type": "transition", "record_id": record_id, "from": self.state(record_id), "to": to, "actor": str(actor),
                             "at": (at or datetime.now(timezone.utc)).isoformat(), "detail": dict(detail or {})})
