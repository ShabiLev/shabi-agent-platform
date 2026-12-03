"""Mission Control read model.

Derived from existing runtime stores (plan/run state, evidence index, runtime hook events, checkpoints, backlog)
plus the Mission Control ingestion log. Nothing here executes anything or writes to those stores. Every number is
computed from data actually present; missing data is reported as unavailable, never estimated.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .. import plan_lifecycle as pl
from ..execution import keys
from ..execution.evidence import EvidenceStore
from ..redaction import md_escape
from .config import McError, McRedactor, home_dir, load_config, valid_project_id
from .eventlog import EventLog, ReadResult
from shabi_platform.fsutil import replace_retry

TASK_STATES = pl.STATES
MAX_RUNTIME_EVENTS = 2000
MAX_RECENT = 40


def parse_ts(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def iso(ts: float | None) -> str | None:
    return None if ts is None else datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    replace_retry(tmp, path)


# ------------------------------------------------------------------ registry

class ProjectRegistry:
    """``<home>/projects.json``: which projects exist and where their local runtime state lives."""
    FIELDS = ("name", "repo", "plan", "state_root", "namespace", "checkpoints", "backlog")

    def __init__(self, home: Path, max_projects: int | None = None, known: Any = None):
        self.path = home / "projects.json"
        self.max_projects = max_projects
        self.known = known  # callable returning every project id that exists in this home (registered OR ingested)

    def load(self) -> dict[str, dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
            return {}
        return {k: v for k, v in data["projects"].items() if valid_project_id(k) and isinstance(v, dict)}

    def register(self, project_id: str, **fields: Any) -> dict:
        if not valid_project_id(project_id):
            raise McError(f"invalid project id {project_id!r} (lowercase letters, digits, . _ -; max 64)")
        unknown = set(fields) - set(self.FIELDS)
        if unknown:
            raise McError(f"unknown registration fields: {sorted(unknown)}")
        projects = self.load()
        existing = set(projects) | (set(self.known()) if self.known else set())
        if self.max_projects is not None and project_id not in existing and len(existing) >= self.max_projects:
            raise McError(f"project limit reached ({self.max_projects} per home; eventlog.max_projects)")
        entry = {**projects.get(project_id, {}), **{k: (str(v) if v is not None else None) for k, v in fields.items() if v is not None}}
        entry.setdefault("name", project_id)
        projects[project_id] = entry
        _atomic_write(self.path, {"schema_version": 1, "projects": projects})
        return entry


def project_id_for_repo(repo: str | os.PathLike) -> str:
    from ..runtime.service import derive_project_namespace
    ns = derive_project_namespace(repo)
    slug, _, digest = ns.rpartition("-")
    return f"{slug[:40].strip('-') or 'project'}-{digest}"


# ------------------------------------------------------------------ sources

@dataclass
class SourceData:
    project_id: str
    name: str
    mode: str = "LIVE"                       # LIVE | DEMO
    events: list[dict] = field(default_factory=list)
    log: dict = field(default_factory=dict)  # ReadResult.counts() + quarantine sample
    plan: dict | None = None
    plan_status: str = "absent"              # ok | absent | invalid | unreadable
    plan_error: str | None = None
    plan_signature: str = "absent"           # valid | invalid | absent
    plan_mtime: float | None = None
    plan_dir: Path | None = None
    run: dict | None = None
    runtime_events: list[dict] = field(default_factory=list)
    runtime_status: str = "absent"
    checkpoints: list[dict] = field(default_factory=list)
    checkpoints_status: str = "absent"
    backlog: dict | None = None
    backlog_status: str = "absent"
    baseline: dict | None = None
    sources: dict = field(default_factory=dict)
    signature: tuple = ()


def _stat_sig(p: Path | None) -> tuple:
    if p is None:
        return ()
    try:
        st = p.stat()
        return (str(p), st.st_size, st.st_mtime_ns)
    except OSError:
        return (str(p), None)


def _dir_sig(p: Path | None) -> tuple:
    if p is None:
        return ()
    try:
        return (str(p), p.stat().st_mtime_ns, len(os.listdir(p)))
    except OSError:
        return (str(p), None)


def _files_sig(p: Path, limit: int = 20) -> tuple:
    """Per-file (size, mtime) of the newest ``limit`` files: editing a file in place does not change the directory mtime."""
    try:
        names = sorted(n for n in os.listdir(p) if n[:1] == "0")[-limit:]
        out = []
        for n in names:
            st = (p / n).stat()
            out.append((n, st.st_size, st.st_mtime_ns))
        return (str(p), tuple(out))
    except OSError:
        return (str(p), None)


def _runtime_dir(entry: Mapping[str, Any]) -> Path | None:
    root, ns = entry.get("state_root"), entry.get("namespace")
    if not root or not ns or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", str(ns)):
        return None
    return Path(root) / "projects" / str(ns) / "events"


def source_signature(home: Path, pid: str, entry: Mapping[str, Any], cfg: Mapping[str, Any]) -> tuple:
    plan = Path(entry["plan"]) if entry.get("plan") else None
    return (EventLog(home, pid, cfg).signature(), _stat_sig(plan),
            _stat_sig(plan.parent / "run.json") if plan else (), _dir_sig(plan.parent / "evidence") if plan else (),
            _dir_sig(_runtime_dir(entry)), _files_sig(Path(entry["checkpoints"])) if entry.get("checkpoints") else (),
            _stat_sig(Path(entry["backlog"])) if entry.get("backlog") else ())


def load_source(home: Path, pid: str, entry: Mapping[str, Any], cfg: Mapping[str, Any]) -> SourceData:
    red = McRedactor(cfg)
    src = SourceData(project_id=pid, name=str(entry.get("name") or pid))
    log = EventLog(home, pid, cfg)
    res: ReadResult = log.read()
    src.events = res.events
    src.log = {**res.counts(), "quarantine_sample": res.quarantined[:20], "last_write": iso(res.last_write)}
    src.sources["events"] = ("ok" if res.events else ("empty" if res.segments or not log.dir.exists() else "empty"))
    # plan ---------------------------------------------------------------
    if entry.get("plan"):
        path = Path(entry["plan"])
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            src.plan_mtime = path.stat().st_mtime
            if not isinstance(raw, dict):
                raise ValueError("plan is not an object")
            sig = raw.pop("_sig", None)
            src.plan_signature = "absent" if sig is None else ("valid" if keys.verify("plan", raw, sig) else "invalid")
            errs = pl.validate_plan(raw)
            if raw.get("schema_version") != pl.SCHEMA_VERSION:
                errs = ["unsupported plan schema_version"] + errs
            if errs:
                src.plan_status, src.plan_error = "invalid", red.text("; ".join(errs)[:400])
            else:
                src.plan, src.plan_status, src.plan_dir = raw, "ok", path.parent
        except FileNotFoundError:
            src.plan_status, src.plan_error = "absent", "plan file not found"
        except (OSError, ValueError) as exc:
            src.plan_status, src.plan_error = "unreadable", red.text(str(exc)[:200])
        if src.plan_dir is None:
            src.plan_dir = path.parent
        runp = path.parent / "run.json"
        try:
            run = json.loads(runp.read_text(encoding="utf-8"))
            if isinstance(run, dict):
                ok = keys.verify_record("run", run)
                src.run = {"signature": "valid" if ok else "invalid", "run_id": run.get("run_id") if ok else None,
                           "base_sha": run.get("base_sha") if ok else None}
        except (OSError, ValueError):
            pass
        src.sources["plan"] = src.plan_status
    else:
        src.sources["plan"] = "not-configured"
    # runtime (hook / runtime event store) -------------------------------
    rdir = _runtime_dir(entry)
    if rdir is not None:
        try:
            files = sorted((p for p in rdir.glob("*.json") if p.is_file() and not p.is_symlink()),
                           key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_RUNTIME_EVENTS]
            bad = 0
            for p in files:
                try:
                    d = json.loads(p.read_text(encoding="utf-8"))
                    if not isinstance(d, dict) or not isinstance(d.get("timestamp"), str):
                        raise ValueError
                    src.runtime_events.append({
                        "event_id": str(d.get("event_id"))[:128], "ts": d["timestamp"], "session_id": str(d.get("session_id") or "unknown")[:128],
                        "task_id": str(d.get("task_id") or "unspecified")[:128], "type": "runtime",
                        "attributes": {"event_type": red.text(str(d.get("event_type"))[:100]), "status": red.text(str(d.get("status"))[:60]),
                                       "harness": red.text(str(d.get("harness"))[:60])}})
                except (OSError, ValueError):
                    bad += 1
            src.runtime_status = "ok" if src.runtime_events else ("corrupt" if bad else "empty")
            if bad:
                src.log["runtime_unreadable"] = bad
        except OSError:
            src.runtime_status = "absent"
        src.sources["runtime"] = src.runtime_status
    else:
        src.sources["runtime"] = "not-configured"
    # checkpoints --------------------------------------------------------
    if entry.get("checkpoints"):
        from ..engineering.checkpoint import CheckpointError, load_checkpoint
        cdir = Path(entry["checkpoints"])
        try:
            files = sorted(cdir.glob("0*-*.json"))[-20:]
            for p in files:
                try:
                    cp = load_checkpoint(p)
                    src.checkpoints.append({
                        "id": str(cp.get("id")), "created": iso(cp.get("created")), "label": red.text(str(cp.get("label") or "")),
                        "branch": red.text(str(cp.get("branch") or "")), "current_sha": cp.get("current_sha"),
                        "plan": cp.get("plan"), "gates": cp.get("gates") or {}, "next_action": red.text(str(cp.get("next_action") or "")),
                        "evidence": [{"task": e.get("task"), "name": e.get("name"), "ref": e.get("ref"), "verified": e.get("verified"),
                                      "executed_sha": e.get("executed_sha")} for e in (cp.get("evidence") or [])][:200],
                        "integrity": "verified"})
                except CheckpointError as exc:
                    src.checkpoints.append({"id": p.name, "integrity": "failed", "error": red.text(str(exc)[:160])})
            src.checkpoints_status = "ok" if src.checkpoints else "empty"
        except OSError:
            src.checkpoints_status = "absent"
        src.sources["checkpoints"] = src.checkpoints_status
    else:
        src.sources["checkpoints"] = "not-configured"
    # backlog ------------------------------------------------------------
    if entry.get("backlog"):
        from .. import backlog as bl
        try:
            data = bl.load_backlog(entry["backlog"])
            states = bl.requirement_states(data)
            src.backlog = {"summary": bl.summary(data), "items": [
                {"id": r["id"], "title": red.text(str(r["title"]))[:200], "status": r["status"], "owner": r["owner"],
                 "review_status": r.get("review_status"), "state": states.get(r["id"]),
                 "evidence_count": len(r.get("evidence") or [])} for r in data["requirements"]]}
            src.backlog_status = "ok"
        except (OSError, ValueError, KeyError) as exc:
            src.backlog_status = "unreadable"
            src.backlog = {"error": red.text(str(exc)[:200])}
        src.sources["backlog"] = src.backlog_status
    else:
        src.sources["backlog"] = "not-configured"
    # plan-changed baseline ------------------------------------------------
    bpath = home / "projects" / pid / "plan-baseline.json"
    plan = src.plan
    if plan is not None:
        fingerprint = _plan_fingerprint(plan)
        try:
            base = json.loads(bpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            base = None
        if not isinstance(base, dict) or "fingerprint" not in base:
            base = None
        if base is None:
            base = {"plan_id": plan["id"], "revision": plan["revision"], "fingerprint": fingerprint,
                    "task_count": len(plan["tasks"]), "first_seen": iso(time.time())}
            try:
                _atomic_write(bpath, base)
            except OSError:
                pass
        src.baseline = base
    return src


def _plan_fingerprint(plan: Mapping[str, Any]) -> str:
    items = sorted((t["id"], pl.task_content_hash(t)) for t in plan["tasks"])
    return hashlib.sha256(json.dumps([plan["id"], items], separators=(",", ":")).encode()).hexdigest()


# ------------------------------------------------------------------ model

def _new_usage() -> dict:
    return {"known": {"tokens_input": 0, "tokens_output": 0, "cost_usd": 0.0, "events": 0},
            "estimated": {"tokens_input": 0, "tokens_output": 0, "cost_usd": 0.0, "events": 0},
            "unavailable_events": 0}


def _add_usage(u: dict, attrs: Mapping[str, Any]) -> None:
    st = attrs.get("usage_status")
    if st in ("known", "estimated"):
        b = u[st]
        b["events"] += 1
        b["tokens_input"] += int(attrs.get("tokens_input") or 0)
        b["tokens_output"] += int(attrs.get("tokens_output") or 0)
        b["cost_usd"] = round(b["cost_usd"] + float(attrs.get("cost_usd") or 0), 8)
    else:
        u["unavailable_events"] += 1


def usage_label(u: Mapping[str, Any]) -> str:
    if u["known"]["events"]:
        return "known" if not u["estimated"]["events"] else "known+estimated"
    if u["estimated"]["events"]:
        return "estimated"
    return "unavailable"


class Model:
    """Folded, query-ready state for one project (immutable after build)."""

    def __init__(self, src: SourceData, cfg: Mapping[str, Any]):
        self.src, self.cfg = src, cfg
        self.red = McRedactor(cfg)
        self.tasks: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.usage = _new_usage()
        self.hook_counts: dict[str, int] = {}
        self.newest_ts: float | None = None
        self._fold()

    # ---------------------------------------------------------------- fold
    def _task(self, tid: str) -> dict:
        t = self.tasks.get(tid)
        if t is None:
            t = self.tasks[tid] = {
                "id": tid, "title": None, "state": None, "state_source": None, "reported_state": None, "owner": None,
                "reviewer": None, "agents": [], "deps": [], "profile": None, "risk": None, "current_action": None,
                "first_ts": None, "last_ts": None, "started_ts": None, "attempts": None, "max_retries": None,
                "tool_calls": {"total": 0, "by_name": {}}, "errors": 0, "retries": 0, "approvals": [], "blockers": [],
                "checkpoints": [], "review": {"required": None, "reviewer": None, "status": "unknown"}, "evidence": [],
                "vcs": None, "artifacts": [], "usage": _new_usage(), "sessions": [], "events": 0,
                "recent": collections.deque(maxlen=MAX_RECENT), "sources": []}
        return t

    def _fold(self) -> None:
        src = self.src
        plan = src.plan
        if plan:
            for pt in plan["tasks"]:
                t = self._task(pt["id"])
                t.update({"title": pt.get("title") or pt.get("name") or pt["id"], "state": pt["state"], "state_source": "plan",
                          "owner": pt.get("owner"), "reviewer": pt.get("reviewer"), "deps": list(pt.get("deps") or []),
                          "profile": pt.get("execution_profile") or pt.get("profile") or plan.get("execution_profile"),
                          "risk": pt.get("risk"), "attempts": pt.get("attempts"), "max_retries": pt.get("max_retries")})
                t["sources"].append("plan")
                req = pl.requires_review(pt)
                hist = pt.get("history") or []
                approved = [h for h in hist if h.get("to") == "verified" and h.get("approval_token")]
                t["review"] = {"required": req, "reviewer": pt.get("reviewer"),
                               "status": ("not-required" if not req else "approved" if approved and pt["state"] in pl.DONE
                                          else "pending" if pt["state"] == "review-needed" else "not-reached")}
                t["approvals"] = [{"reviewer": h.get("actor"), "source": "plan", "revision": h.get("revision"),
                                   "token_present": True} for h in approved]
                if pt["state"] == "blocked":
                    reason = next((h.get("reason") for h in reversed(hist) if h.get("to") == "blocked" and h.get("reason")), None)
                    t["blockers"].append({"source": "plan", "message": self.red.text(str(reason or "blocked (no reason recorded)"))})
                if pt.get("attempts"):
                    t["retries"] = max(0, int(pt["attempts"]) - 1)
                t["evidence"] = [{"name": n, "ref": (v.get("ref") if isinstance(v, Mapping) else None), "status": "unchecked",
                                  "source": "plan"} for n, v in sorted((pt.get("evidence") or {}).items())]
        all_events = list(src.events) + list(src.runtime_events)
        all_events.sort(key=lambda e: (parse_ts(e.get("ts")) or 0, e.get("_seq", 0)))
        for ev in all_events:
            ts = parse_ts(ev.get("ts"))
            sid = ev["session_id"]
            s = self.sessions.setdefault(sid, {"id": sid, "first_ts": ts, "last_ts": ts, "events": 0, "errors": 0,
                                               "tasks": set(), "ended": False, "usage": _new_usage(), "runtime_events": 0})
            s["events"] += 1
            s["first_ts"] = ts if s["first_ts"] is None else min(s["first_ts"], ts) if ts else s["first_ts"]
            s["last_ts"] = ts if s["last_ts"] is None else max(s["last_ts"], ts) if ts else s["last_ts"]
            if ts and (self.newest_ts is None or ts > self.newest_ts):
                self.newest_ts = ts
            typ, attrs = ev["type"], ev.get("attributes") or {}
            if typ == "runtime":
                s["runtime_events"] += 1
                k = attrs.get("event_type", "unknown")
                self.hook_counts[k] = self.hook_counts.get(k, 0) + 1
            if typ == "session.end":
                s["ended"] = True
            if typ == "error":
                s["errors"] += 1
            if typ == "usage":
                _add_usage(self.usage, attrs)
                _add_usage(s["usage"], attrs)
            tid = ev.get("task_id")
            if not tid or tid == "unspecified":
                continue
            s["tasks"].add(tid)
            if typ == "runtime" and tid not in self.tasks:
                continue  # hook events never invent tasks
            t = self._task(tid)
            if "events" not in t["sources"]:
                t["sources"].append("events")
            t["events"] += 1
            if sid not in t["sessions"]:
                t["sessions"].append(sid)
            if ts:
                t["first_ts"] = ts if t["first_ts"] is None else min(t["first_ts"], ts)
                t["last_ts"] = ts if t["last_ts"] is None else max(t["last_ts"], ts)
            t["recent"].append({"ts": ev.get("ts"), "type": typ, "session_id": sid, "summary": self._summary(typ, attrs)})
            self._apply(t, typ, attrs, ts, sid)
        for t in self.tasks.values():
            t["recent"] = list(t["recent"])
            if t["state"] is None:
                t["state"] = t["reported_state"] or "unknown"
                t["state_source"] = "reported" if t["reported_state"] else None
            if t["title"] is None:
                t["title"] = t["id"]
            t["agents"] = sorted({a for a in t["agents"] + [t["owner"], t["reviewer"]] if a})

    @staticmethod
    def _summary(typ: str, a: Mapping[str, Any]) -> str:
        pick = {"task.state": "state", "task.action": "action", "tool.call": "tool_name", "error": "message", "retry": "message",
                "approval": "approver", "blocker": "blocker", "checkpoint": "checkpoint_id", "review": "verdict",
                "evidence": "evidence_ref", "artifact": "artifact", "usage": "usage_status", "vcs": "sha",
                "runtime": "event_type"}.get(typ)
        v = a.get(pick) if pick else None
        return str(v)[:200] if v is not None else ""

    def _apply(self, t: dict, typ: str, a: Mapping[str, Any], ts: float | None, sid: str) -> None:
        if a.get("title") and t["state_source"] != "plan":
            t["title"] = a["title"]
        for key in ("owner", "reviewer", "profile"):
            if a.get(key) and not t[key]:
                t[key] = a[key]
        if a.get("agent"):
            t["agents"].append(a["agent"])
        if a.get("deps") and not t["deps"]:
            t["deps"] = list(a["deps"])
        if typ == "task.state" and a.get("state"):
            t["reported_state"] = a["state"]
            if a["state"] == "running" and t["started_ts"] is None:
                t["started_ts"] = ts
            if a["state"] != "running":
                t["current_action"] = None if t["state_source"] != "plan" or t["state"] != "running" else t["current_action"]
        elif typ == "task.action":
            t["current_action"] = a.get("action")
        elif typ == "tool.call":
            t["tool_calls"]["total"] += 1
            n = str(a.get("tool_name") or "unknown")
            t["tool_calls"]["by_name"][n] = t["tool_calls"]["by_name"].get(n, 0) + 1
            if a.get("error_class"):
                t["errors"] += 1
        elif typ == "error":
            t["errors"] += 1
        elif typ == "retry":
            t["retries"] += 1
        elif typ == "approval":
            t["approvals"].append({"reviewer": a.get("approver"), "source": "event", "verdict": a.get("verdict"), "ts": iso(ts),
                                   "verified": False})
        elif typ == "blocker":
            t["blockers"].append({"source": "event", "message": a.get("blocker") or a.get("message"), "ts": iso(ts)})
        elif typ == "checkpoint":
            if a.get("checkpoint_id") and a["checkpoint_id"] not in t["checkpoints"]:
                t["checkpoints"].append(a["checkpoint_id"])
        elif typ == "review":
            t["review"] = {**t["review"], "reported_verdict": a.get("verdict"), "reported_by": a.get("reviewer")}
        elif typ == "evidence":
            t["evidence"].append({"name": a.get("evidence_ref") or "reported", "ref": a.get("evidence_ref"),
                                  "sha256": a.get("evidence_sha256"), "status": "reported", "source": "event"})
        elif typ == "artifact":
            if a.get("artifact"):
                t["artifacts"].append(a["artifact"])
        elif typ == "vcs":
            t["vcs"] = {k: a.get(k) for k in ("sha", "pr", "ci") if a.get(k)} or t["vcs"]
        elif typ == "usage":
            _add_usage(t["usage"], a)

    # ------------------------------------------------------------ outputs
    def freshness(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        if self.src.mode == "DEMO":
            return {"status": "DEMO", "reason": "built-in fixture data, not read from any runtime store", "newest": None, "age_seconds": None,
                    "sources": self.src.sources}
        stamps = [x for x in (self.newest_ts, self.src.plan_mtime, parse_ts((self.src.checkpoints[-1].get("created") if self.src.checkpoints else None)),
                              parse_ts(self.src.log.get("last_write"))) if x]
        readable = bool(self.src.events or self.src.runtime_events or self.src.plan or self.src.checkpoints or self.src.backlog)
        if not readable and not self.src.log.get("quarantined"):
            return {"status": "UNAVAILABLE", "reason": "no events recorded and no readable plan/runtime/checkpoint source", "newest": None,
                    "age_seconds": None, "sources": self.src.sources}
        if not stamps:
            return {"status": "STALE", "reason": "data present but carries no usable timestamps", "newest": None, "age_seconds": None,
                    "sources": self.src.sources}
        newest = max(stamps)
        age = max(0.0, now - newest)
        live = age <= float(self.cfg["freshness"]["live_window_seconds"])
        return {"status": "LIVE" if live else "STALE", "newest": iso(newest), "age_seconds": round(age, 1),
                "reason": "newest recorded activity within the live window" if live else
                f"no recorded activity for {int(age)}s (window {self.cfg['freshness']['live_window_seconds']}s)",
                "sources": self.src.sources}

    def progress(self) -> dict:
        plan = self.src.plan
        if plan is None:
            return {"basis": "none", "note": "no readable plan: progress is not estimated", "plan_status": self.src.plan_status}
        tasks = [t for t in plan["tasks"] if t["state"] != "cancelled"]
        verified = sum(1 for t in tasks if t["state"] in pl.DONE)
        base = self.src.baseline or {}
        changed = bool(base) and (base.get("fingerprint") != _plan_fingerprint(plan))
        return {"basis": "plan", "verified": verified, "planned": len(tasks), "cancelled": len(plan["tasks"]) - len(tasks),
                "percent": round(100.0 * verified / len(tasks), 1) if tasks else 0.0, "plan_id": plan["id"],
                "plan_revision": plan["revision"], "plan_changed": changed, "baseline_revision": base.get("revision"),
                "baseline_task_count": base.get("task_count"), "baseline_first_seen": base.get("first_seen"),
                "plan_cancelled": bool(plan.get("cancelled")), "signature": self.src.plan_signature}

    def summary(self, now: float | None = None) -> dict:
        by_state: dict[str, int] = {}
        for t in self.tasks.values():
            by_state[t["state"]] = by_state.get(t["state"], 0) + 1
        s = self.src
        return {"project_id": s.project_id, "name": s.name, "mode": s.mode, "freshness": self.freshness(now), "progress": self.progress(),
                "tasks": {"total": len(self.tasks), "by_state": by_state}, "sessions": len(self.sessions),
                "usage": {**self.usage, "label": usage_label(self.usage),
                          "note": "known and estimated figures are never added together; unavailable means no figure was reported"},
                "integrity": {k: s.log.get(k) for k in ("events", "quarantined", "quarantine_reasons", "chain_gaps", "partial_tail", "segments",
                                                         "last_write")} | {"quarantine_sample": s.log.get("quarantine_sample", []),
                                                                            "runtime_unreadable": s.log.get("runtime_unreadable", 0)},
                "plan": {"status": s.plan_status, "error": s.plan_error, "signature": s.plan_signature},
                "run": s.run, "hook_events": dict(sorted(self.hook_counts.items())), "checkpoints": s.checkpoints[-10:],
                "checkpoints_status": s.checkpoints_status,
                "backlog": ({"summary": s.backlog.get("summary"), "error": s.backlog.get("error")} if s.backlog else None)}

    def _slim(self, t: Mapping[str, Any], now: float, live: bool | None = None) -> dict:
        if live is None:
            live = self.freshness(now)["status"] in ("LIVE", "DEMO")
        end = now if t["state"] == "running" and live else t["last_ts"]
        start = t["started_ts"] or t["first_ts"]
        elapsed = None if start is None or end is None else round(max(0.0, end - start), 1)
        return {"id": t["id"], "title": t["title"], "state": t["state"], "state_source": t["state_source"], "owner": t["owner"],
                "current_action": t["current_action"], "deps": t["deps"], "attempts": t["attempts"], "tool_calls": t["tool_calls"]["total"],
                "errors": t["errors"], "retries": t["retries"], "elapsed_seconds": elapsed,
                "elapsed_basis": None if elapsed is None else ("now" if end == now else "last_event"),
                "last_ts": iso(t["last_ts"]), "review_status": t["review"].get("status"), "sessions": t["sessions"],
                "usage_label": usage_label(t["usage"]), "evidence_count": len(t["evidence"]), "sources": t["sources"]}

    def list_tasks(self, *, session: str | None = None, status: str | None = None, q: str | None = None,
                   limit: int = 50, offset: int = 0, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        needle = q.casefold() if q else None
        rows = []
        for t in self.tasks.values():
            if status and t["state"] != status:
                continue
            if session and session not in t["sessions"]:
                continue
            if needle and not any(needle in str(x or "").casefold() for x in (t["id"], t["title"], t["owner"], t["state"], t["current_action"])):
                continue
            rows.append(t)
        rows.sort(key=lambda t: t["id"])
        page = rows[offset: offset + limit]
        live = self.freshness(now)["status"] in ("LIVE", "DEMO")
        return {"total": len(rows), "limit": limit, "offset": offset, "items": [self._slim(t, now, live) for t in page]}

    def list_sessions(self, *, limit: int = 50, offset: int = 0, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        live = float(self.cfg["freshness"]["live_window_seconds"])
        rows = sorted(self.sessions.values(), key=lambda s: -(s["last_ts"] or 0))
        out = []
        for s in rows[offset: offset + limit]:
            stale = s["last_ts"] is None or now - s["last_ts"] > live
            status = "ended" if s["ended"] else ("stale" if stale else "active")
            if self.src.mode == "DEMO":
                status = "ended" if s["ended"] else "demo"
            out.append({"id": s["id"], "status": status, "first_ts": iso(s["first_ts"]), "last_ts": iso(s["last_ts"]), "events": s["events"],
                        "errors": s["errors"], "tasks": sorted(s["tasks"])[:200], "runtime_events": s["runtime_events"],
                        "usage_label": usage_label(s["usage"])})
        return {"total": len(rows), "limit": limit, "offset": offset, "items": out}

    def list_events(self, *, limit: int = 50, before_seq: int | None = None, task: str | None = None, session: str | None = None,
                    type_: str | None = None) -> dict:
        evs = [e for e in self.src.events
               if (before_seq is None or e.get("_seq", 0) < before_seq) and (not task or e.get("task_id") == task)
               and (not session or e["session_id"] == session) and (not type_ or e["type"] == type_)]
        page = evs[-limit:][::-1]
        nxt = page[-1].get("_seq") if len(evs) > limit and page else None
        return {"total": len(evs), "limit": limit, "next_before_seq": nxt,
                "items": [{"seq": e.get("_seq"), "event_id": e["event_id"], "ts": e["ts"], "session_id": e["session_id"],
                           "task_id": e.get("task_id"), "type": e["type"], "source": e.get("source"),
                           "attributes": e.get("attributes") or {}} for e in page]}

    def task_detail(self, tid: str, now: float | None = None) -> dict | None:
        now = time.time() if now is None else now
        t = self.tasks.get(tid)
        if t is None:
            return None
        d = self._slim(t, now)
        evidence = []
        estore = EvidenceStore(self.src.plan_dir / "evidence") if self.src.plan_dir and self.src.mode == "LIVE" else None
        for e in t["evidence"]:
            e = dict(e)
            if e.get("source") == "plan" and e.get("ref") and estore is not None:
                try:
                    obj = estore.get(e["ref"])
                    e["status"] = "verified"
                    e["sha256"] = e["ref"].split(":", 1)[1]
                    if isinstance(obj, dict):
                        for k in ("executed_sha", "trust"):
                            if obj.get(k):
                                e[k] = obj[k]
                        if obj.get("executed_sha") and not t["vcs"]:
                            t["vcs"] = {"sha": obj["executed_sha"]}
                except FileNotFoundError:
                    e["status"] = "missing"
                except (OSError, ValueError):
                    e["status"] = "corrupt"
            elif e.get("source") == "plan" and self.src.mode == "DEMO":
                e["status"] = "demo-fixture"
            evidence.append(e)
        cps = [c for c in self.src.checkpoints if any(t["id"] in ids for ids in (c.get("plan") or {}).get("tasks", {}).values())]
        d.update({"reported_state": t["reported_state"], "reviewer": t["reviewer"], "agents": t["agents"], "profile": t["profile"],
                  "risk": t["risk"], "max_retries": t["max_retries"], "tool_calls": t["tool_calls"], "approvals": t["approvals"],
                  "blockers": t["blockers"], "review": t["review"], "evidence": evidence, "vcs": t["vcs"], "artifacts": t["artifacts"][:50],
                  "usage": {**t["usage"], "label": usage_label(t["usage"])}, "first_ts": iso(t["first_ts"]),
                  "started_ts": iso(t["started_ts"]), "recent_events": t["recent"], "events": t["events"],
                  "checkpoints": [{"id": i, "source": "event"} for i in t["checkpoints"]] +
                                 [{"id": c["id"], "source": "checkpoint-store", "integrity": c.get("integrity"), "created": c.get("created")} for c in cps],
                  "dependency_graph": self.graph_for(tid), "mode": self.src.mode})
        return d

    def graph_for(self, tid: str) -> dict:
        """Dependency neighbourhood of one task (ancestors + direct dependents), bounded."""
        keep, frontier = {tid}, [tid]
        while frontier and len(keep) < 60:
            cur = frontier.pop()
            for dep in self.tasks.get(cur, {}).get("deps", []):
                if dep not in keep:
                    keep.add(dep)
                    frontier.append(dep)
        for other in self.tasks.values():
            if tid in other["deps"]:
                keep.add(other["id"])
        nodes = [{"id": i, "title": self.tasks[i]["title"] if i in self.tasks else i, "state": self.tasks[i]["state"] if i in self.tasks else "unknown"}
                 for i in sorted(keep)][:60]
        ids = {n["id"] for n in nodes}
        edges = [{"from": d, "to": i} for i in sorted(ids) if i in self.tasks for d in self.tasks[i]["deps"] if d in ids]
        return {"focus": tid, "nodes": nodes, "edges": edges}

    def report(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        rep = {"schema": "shabi-mission-control-report/1", "generated_at": iso(now), "mode": self.src.mode,
               "notice": "DEMO fixture data - not a real project" if self.src.mode == "DEMO" else
               "Redacted export: no prompts, tool payloads, secrets or PII are included.",
               "summary": self.summary(now), "tasks": [self.task_detail(t, now) for t in sorted(self.tasks)][:500],
               "sessions": self.list_sessions(limit=200, now=now)["items"]}
        for t in rep["tasks"]:
            t.pop("recent_events", None)
        return self.red.value(rep)


def report_markdown(rep: Mapping[str, Any]) -> str:
    s = rep["summary"]
    p, f, u = s["progress"], s["freshness"], s["usage"]
    L = [f"# Mission Control report: {md_escape(s['name'])}", "", f"- Mode: **{md_escape(rep['mode'])}**",
         f"- Generated: {md_escape(rep['generated_at'])}", f"- Freshness: **{md_escape(f['status'])}** ({md_escape(f.get('reason'))})"]
    if p["basis"] == "plan":
        L.append(f"- Progress (verified/planned tasks): {p['verified']}/{p['planned']} ({p['percent']}%), plan revision {p['plan_revision']}"
                 + (" - PLAN CHANGED since first observed" if p["plan_changed"] else ""))
    else:
        L.append(f"- Progress: unavailable ({md_escape(p['note'])})")
    L.append(f"- Tokens/cost: {md_escape(u['label'])}")
    k, e = u["known"], u["estimated"]
    L.append(f"  - known: in={k['tokens_input']} out={k['tokens_output']} cost_usd={k['cost_usd']} ({k['events']} events)")
    L.append(f"  - estimated: in={e['tokens_input']} out={e['tokens_output']} cost_usd={e['cost_usd']} ({e['events']} events)")
    L.append(f"  - unavailable events: {u['unavailable_events']}")
    i = s["integrity"]
    L += ["", f"- Event log: {i.get('events')} events, {i.get('quarantined')} quarantined, {i.get('chain_gaps')} chain gaps", "",
          "## Tasks", "", "| id | state | owner | review | errors | tool calls | evidence |", "|---|---|---|---|---|---|---|"]
    for t in rep["tasks"]:
        L.append("| {} | {} | {} | {} | {} | {} | {} |".format(*[md_escape(x)
                                                              for x in (t["id"], t["state"], t["owner"], t["review_status"], t["errors"], t["tool_calls"]["total"] if isinstance(t["tool_calls"], dict) else t["tool_calls"], len(t["evidence"]))]))
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ store

class MissionControlStore:
    def __init__(self, home: str | os.PathLike | None = None, *, demo: bool = False, config: Mapping[str, Any] | None = None):
        self.home = home_dir(home)
        self.cfg = dict(config) if config else load_config()
        self.demo = demo
        self.registry = ProjectRegistry(self.home, int(self.cfg["eventlog"].get("max_projects", 200)), known=self.project_ids)
        self._cache: dict[str, tuple[tuple, Model]] = {}
        self._lock = threading.Lock()

    def project_ids(self) -> list[str]:
        ids = set(self.registry.load())
        proj = self.home / "projects"
        try:
            for p in proj.iterdir():
                if p.is_dir() and valid_project_id(p.name) and not p.is_symlink():
                    ids.add(p.name)
        except OSError:
            pass
        return sorted(ids)

    def model(self, project_id: str) -> Model | None:
        if not valid_project_id(project_id):
            return None
        if self.demo and project_id == "demo":
            from .demo import demo_source
            with self._lock:
                hit = self._cache.get("demo")
                if hit is None:
                    hit = self._cache["demo"] = ((), Model(demo_source(), self.cfg))
                return hit[1]
        if project_id not in self.project_ids():
            return None
        entry = self.registry.load().get(project_id, {"name": project_id})
        sig = source_signature(self.home, project_id, entry, self.cfg)
        with self._lock:
            hit = self._cache.get(project_id)
            if hit and hit[0] == sig:
                return hit[1]
        model = Model(load_source(self.home, project_id, entry, self.cfg), self.cfg)
        with self._lock:
            self._cache[project_id] = (sig, model)
            if len(self._cache) > 64:
                self._cache.pop(next(iter(self._cache)))
        return model

    def projects(self, now: float | None = None) -> list[dict]:
        out = []
        if self.demo:
            m = self.model("demo")
            out.append({"id": "demo", "name": m.src.name, "mode": "DEMO", "freshness": m.freshness(now)["status"],
                        "tasks": len(m.tasks), "progress": m.progress()})
        for pid in self.project_ids():
            m = self.model(pid)
            if m is None:
                continue
            out.append({"id": pid, "name": m.src.name, "mode": "LIVE", "freshness": m.freshness(now)["status"], "tasks": len(m.tasks),
                        "progress": m.progress(), "quarantined": m.src.log.get("quarantined", 0)})
        return out

    def ingest(self, project_id: str, events: Iterable[Mapping[str, Any]]) -> dict:
        if self.demo and project_id == "demo":
            raise McError("the demo project is read-only fixture data")
        limit = int(self.cfg["eventlog"].get("max_projects", 200))
        known = self.project_ids()
        if project_id not in known and len(known) >= limit:
            raise McError(f"project limit reached ({limit} per home; eventlog.max_projects)")
        return EventLog(self.home, project_id, self.cfg).append(events)
