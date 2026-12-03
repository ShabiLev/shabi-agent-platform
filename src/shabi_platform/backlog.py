"""Persistent, dependency-aware completion backlog (release traceability driver).

The backlog (``docs/release/v0.4.0/backlog.yaml``) lists every requirement of the
release specification with its owner workstream, acceptance checks, evidence and
status. This module only loads, validates, selects and updates that data; it
contains no tool- or vendor-specific logic.

Honesty rules enforced here:

* ``IMPLEMENTED_AND_VERIFIED`` needs non-empty evidence paths that exist in the
  repository AND a ``review_status`` other than ``NONE``.
* Evidence paths must be repository-relative and may not escape the repository.
* ``BLOCKED`` needs a ``blocker`` reason; no other status may carry one.
* Dependencies must reference known ids and form an acyclic graph.

Selection (``next_executable``): the first *ready* requirement ordered by
workstream order, then dependency (topological) order. A requirement is ready
when it is not complete/blocked and every dependency is complete. Requirements
whose dependencies are blocked (directly or transitively) are ``waiting``;
independent work continues.
"""
from __future__ import annotations

import copy
import os
import re
import tempfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable, Mapping

import yaml

from .registry import load_yaml, platform_root
from shabi_platform.fsutil import replace_retry

IMPLEMENTED_AND_VERIFIED = "IMPLEMENTED_AND_VERIFIED"
VALID_STATUSES = (
    IMPLEMENTED_AND_VERIFIED,
    "IMPLEMENTED_NOT_VERIFIED",
    "PARTIAL",
    "NOT_STARTED",
    "BLOCKED",
    "BLOCKED_EXTERNAL",
    "CANDIDATE_DISABLED",
    "NOT_APPLICABLE",
)
# BLOCKED_EXTERNAL: a confirmed external prerequisite (infrastructure, operator authorization,
# paid usage, credentials) is missing. It must carry a structured `external` record so the
# blocker is actionable and is never re-investigated in a loop.
EXTERNAL_FIELDS = ("prerequisite", "security_impact", "operator_action", "verification_command", "resume_procedure")
BLOCKED_STATUSES = frozenset({"BLOCKED", "BLOCKED_EXTERNAL"})
# Statuses that need no further work and satisfy dependents.
COMPLETE_STATUSES = frozenset({IMPLEMENTED_AND_VERIFIED, "NOT_APPLICABLE", "CANDIDATE_DISABLED"})
VALID_VERIFICATION = frozenset(
    {"unit", "integration", "e2e", "live-pilot", "independent-review", "CI", "manual"}
)
DEFAULT_WORKSTREAMS = tuple(f"W{i}" for i in range(12))
REVIEW_RE = re.compile(r"^(NONE|SELF|INDEPENDENT_ROUND_[1-9][0-9]*)\Z")
REQUIRED_FIELDS = (
    "id", "section", "title", "acceptance", "depends_on", "owner",
    "verification", "evidence", "review_status", "status", "next_action", "blocker",
)
STATES = ("complete", "blocked", "ready", "waiting", "pending")
DEFAULT_BACKLOG_RELPATH = Path("docs") / "release" / "v0.4.0" / "backlog.yaml"


class BacklogError(ValueError):
    """Raised for unreadable backlogs or refused updates."""


def default_required_sections() -> list[str]:
    """Spec section ids ("P1:<letter/sub>" for Part I, "P2:<number>" for Part II)."""
    part1 = ["A", "A1", "B", "C", "D", "D1", "D2", "D3", "D4", "D5"] + list("EFGHIJKLMNOPQRS")
    part2 = [str(n) for n in range(0, 51)]
    part2 += ["4.1", "4.2", "4.3", "4.4", "4.5", "4.6", "4.7", "8.1", "8.2", "8.3", "8.4", "10.1", "12.1"]
    return [f"P1:{s}" for s in part1] + [f"P2:{s}" for s in part2]


def default_backlog_path() -> Path:
    return platform_root() / DEFAULT_BACKLOG_RELPATH


def load_backlog(path: str | os.PathLike | None = None) -> dict[str, Any]:
    """Load the backlog mapping; structural validation is done by ``validate_backlog``."""
    p = Path(path) if path is not None else default_backlog_path()
    data = load_yaml(p)
    if not isinstance(data.get("requirements"), list):
        raise BacklogError(f"{p}: 'requirements' must be a list")
    return data


# ---------------------------------------------------------------- validation
def _evidence_problem(rel: Any, repo_root: Path) -> str | None:
    if not isinstance(rel, str) or not rel.strip():
        return "evidence entry must be a non-empty string"
    if PurePosixPath(rel).is_absolute() or PureWindowsPath(rel).is_absolute() or PureWindowsPath(rel).drive:
        return f"evidence path must be repository-relative: {rel}"
    if ".." in PurePosixPath(rel.replace("\\", "/")).parts:
        return f"evidence path may not contain '..': {rel}"
    try:
        target = (repo_root / rel).resolve()
        root = repo_root.resolve()
    except (OSError, ValueError) as exc:
        return f"evidence path unresolvable: {rel} ({exc})"
    if root != target and root not in target.parents:
        return f"evidence path escapes repository: {rel}"
    if not target.exists():
        return f"evidence path does not exist: {rel}"
    return None


def _find_cycle(graph: Mapping[str, list[str]]) -> list[str] | None:
    WHITE, GREY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}
    for start in graph:
        if color[start] != WHITE:
            continue
        stack = [(start, iter(graph[start]))]
        path = [start]
        color[start] = GREY
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                color[node] = BLACK
                stack.pop()
                path.pop()
                continue
            if nxt not in color:
                continue
            if color[nxt] == GREY:
                return path[path.index(nxt):] + [nxt]
            if color[nxt] == WHITE:
                color[nxt] = GREY
                path.append(nxt)
                stack.append((nxt, iter(graph[nxt])))
    return None


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def validate_backlog(
    backlog: Mapping[str, Any],
    repo_root: str | os.PathLike | None = None,
    required_sections: Iterable[str] | None = None,
) -> list[str]:
    """Return a list of human-readable errors (empty list means valid). Never raises."""
    errors: list[str] = []
    root = Path(repo_root) if repo_root is not None else platform_root()
    if not isinstance(backlog, Mapping):
        return ["backlog must be a mapping"]
    reqs = backlog.get("requirements")
    if not isinstance(reqs, list):
        return ["'requirements' must be a list"]

    ws_decl = backlog.get("workstreams")
    if ws_decl is None:
        workstreams = set(DEFAULT_WORKSTREAMS)
    else:
        ids = [w.get("id") if isinstance(w, Mapping) else w for w in ws_decl] if isinstance(ws_decl, list) else None
        if ids is None or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            errors.append("'workstreams' must be a list of unique ids")
            workstreams = set(DEFAULT_WORKSTREAMS)
        else:
            workstreams = set(ids)

    seen: dict[str, int] = {}
    for idx, r in enumerate(reqs):
        if not isinstance(r, Mapping):
            errors.append(f"requirement #{idx} is not a mapping")
            continue
        rid = r.get("id")
        if not isinstance(rid, str) or not rid.strip():
            errors.append(f"requirement #{idx} has no valid id")
            continue
        if rid in seen:
            errors.append(f"duplicate id: {rid}")
        seen[rid] = idx
    by_id = {r["id"]: r for r in reqs if isinstance(r, Mapping) and isinstance(r.get("id"), str)}

    graph: dict[str, list[str]] = {}
    sections: set[str] = set()
    for rid, r in by_id.items():
        for f in REQUIRED_FIELDS:
            if f not in r:
                errors.append(f"{rid}: missing field '{f}'")
        status = r.get("status")
        if status not in VALID_STATUSES:
            errors.append(f"{rid}: invalid status {status!r}")
        if not isinstance(r.get("section"), str) or not r.get("section"):
            errors.append(f"{rid}: section must be a non-empty string")
        else:
            sections.add(r["section"])
        if not isinstance(r.get("title"), str) or not r.get("title", "").strip():
            errors.append(f"{rid}: title must be a non-empty string")
        acc = r.get("acceptance")
        if not _str_list(acc) or not acc:
            errors.append(f"{rid}: acceptance must be a non-empty list of strings")
        if r.get("owner") not in workstreams:
            errors.append(f"{rid}: unknown owner workstream {r.get('owner')!r}")
        ver = r.get("verification")
        if not _str_list(ver) or not ver or not set(ver) <= VALID_VERIFICATION:
            errors.append(f"{rid}: verification must be a non-empty subset of {sorted(VALID_VERIFICATION)}")
        rs = r.get("review_status")
        if not isinstance(rs, str) or not REVIEW_RE.match(rs):
            errors.append(f"{rid}: invalid review_status {rs!r}")
        for opt in ("review_refs", "artifacts", "notes"):
            if opt in r and not _str_list(r[opt]):
                errors.append(f"{rid}: {opt} must be a list of strings")
        if not isinstance(r.get("next_action"), str):
            errors.append(f"{rid}: next_action must be a string")

        deps = r.get("depends_on")
        if not _str_list(deps):
            errors.append(f"{rid}: depends_on must be a list of ids")
            deps = []
        graph[rid] = []
        for d in deps:
            if d == rid:
                errors.append(f"{rid}: depends on itself")
            elif d not in by_id:
                errors.append(f"{rid}: unknown dependency {d}")
            else:
                graph[rid].append(d)

        ev = r.get("evidence")
        if not _str_list(ev):
            errors.append(f"{rid}: evidence must be a list of repository paths")
            ev = []
        for e in ev:
            problem = _evidence_problem(e, root)
            if problem:
                errors.append(f"{rid}: {problem}")
        if status == IMPLEMENTED_AND_VERIFIED:
            if not ev:
                errors.append(f"{rid}: IMPLEMENTED_AND_VERIFIED requires non-empty evidence")
            if not isinstance(rs, str) or not rs.startswith("INDEPENDENT_ROUND_"):
                errors.append(f"{rid}: IMPLEMENTED_AND_VERIFIED requires an independent review (no self-approval)")
        blocker = r.get("blocker")
        if status in BLOCKED_STATUSES:
            if not isinstance(blocker, str) or not blocker.strip():
                errors.append(f"{rid}: {status} requires a blocker reason")
        elif blocker is not None:
            errors.append(f"{rid}: blocker must be null unless status is BLOCKED or BLOCKED_EXTERNAL")
        ext = r.get("external")
        if status == "BLOCKED_EXTERNAL":
            if not isinstance(ext, dict) or any(not isinstance(ext.get(k), str) or not ext.get(k).strip() for k in EXTERNAL_FIELDS):
                errors.append(f"{rid}: BLOCKED_EXTERNAL requires an external record with {', '.join(EXTERNAL_FIELDS)}")
        elif ext is not None:
            errors.append(f"{rid}: external record is only allowed on BLOCKED_EXTERNAL")

    cycle = _find_cycle(graph)
    if cycle:
        errors.append("dependency cycle: " + " -> ".join(cycle))

    req_secs = list(required_sections) if required_sections is not None else (
        backlog.get("required_sections") if isinstance(backlog.get("required_sections"), list)
        else default_required_sections()
    )
    for sec in req_secs:
        if sec not in sections:
            errors.append(f"uncovered section: {sec}")
    return errors


def assert_valid(backlog: Mapping[str, Any], **kw: Any) -> None:
    errors = validate_backlog(backlog, **kw)
    if errors:
        raise BacklogError("invalid backlog:\n  " + "\n  ".join(errors))


# ---------------------------------------------------------------- selection
def _index(backlog: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {r["id"]: r for r in backlog["requirements"]}


def topological_order(backlog: Mapping[str, Any]) -> list[str]:
    """Stable topological order (dependencies first; ties keep file order). Raises on cycle/unknown dep."""
    reqs = backlog["requirements"]
    order = {r["id"]: i for i, r in enumerate(reqs)}
    graph = {r["id"]: list(r.get("depends_on") or []) for r in reqs}
    for rid, deps in graph.items():
        for d in deps:
            if d not in graph:
                raise BacklogError(f"{rid}: unknown dependency {d}")
    cyc = _find_cycle(graph)
    if cyc:
        raise BacklogError("dependency cycle: " + " -> ".join(cyc))
    indeg = {rid: len(deps) for rid, deps in graph.items()}
    dependents: dict[str, list[str]] = {rid: [] for rid in graph}
    for rid, deps in graph.items():
        for d in deps:
            dependents[d].append(rid)
    ready = sorted([r for r, n in indeg.items() if n == 0], key=order.get)
    out: list[str] = []
    import heapq

    heap = [(order[r], r) for r in ready]
    heapq.heapify(heap)
    while heap:
        _, rid = heapq.heappop(heap)
        out.append(rid)
        for dep in dependents[rid]:
            indeg[dep] -= 1
            if indeg[dep] == 0:
                heapq.heappush(heap, (order[dep], dep))
    return out


def requirement_states(backlog: Mapping[str, Any]) -> dict[str, str]:
    """Classify each requirement: complete | blocked | ready | waiting | pending."""
    idx = _index(backlog)
    states: dict[str, str] = {}
    for rid in topological_order(backlog):
        r = idx[rid]
        st = r.get("status")
        if st in COMPLETE_STATUSES:
            states[rid] = "complete"
        elif st in BLOCKED_STATUSES:
            states[rid] = "blocked"
        else:
            dep_states = [states[d] for d in (r.get("depends_on") or [])]
            if all(s == "complete" for s in dep_states):
                states[rid] = "ready"
            elif any(s in ("blocked", "waiting") for s in dep_states):
                states[rid] = "waiting"
            else:
                states[rid] = "pending"
    return states


def executable_requirements(
    backlog: Mapping[str, Any], workstream_order: Iterable[str] | None = None, limit: int | None = None
) -> list[Mapping[str, Any]]:
    """Ready requirements ordered by workstream order, then dependency order."""
    wso = list(workstream_order) if workstream_order is not None else _declared_workstreams(backlog)
    rank = {w: i for i, w in enumerate(wso)}
    topo = {rid: i for i, rid in enumerate(topological_order(backlog))}
    states = requirement_states(backlog)
    idx = _index(backlog)
    ready = [idx[rid] for rid, s in states.items() if s == "ready"]
    ready.sort(key=lambda r: (rank.get(r.get("owner"), len(rank)), topo[r["id"]]))
    return ready[:limit] if limit is not None else ready


def next_executable(
    backlog: Mapping[str, Any], workstream_order: Iterable[str] | None = None
) -> Mapping[str, Any] | None:
    """Conductor selection: the first ready requirement, or None when nothing can proceed."""
    got = executable_requirements(backlog, workstream_order, limit=1)
    return got[0] if got else None


def _declared_workstreams(backlog: Mapping[str, Any]) -> list[str]:
    decl = backlog.get("workstreams")
    if isinstance(decl, list) and decl:
        return [w.get("id") if isinstance(w, Mapping) else w for w in decl]
    return list(DEFAULT_WORKSTREAMS)


# ---------------------------------------------------------------- summary
def summary(backlog: Mapping[str, Any]) -> dict[str, Any]:
    reqs = backlog["requirements"]
    by_status = {s: 0 for s in VALID_STATUSES}
    by_ws: dict[str, dict[str, int]] = {w: {s: 0 for s in VALID_STATUSES} for w in _declared_workstreams(backlog)}
    for r in reqs:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        w = by_ws.setdefault(r["owner"], {s: 0 for s in VALID_STATUSES})
        w[r["status"]] = w.get(r["status"], 0) + 1
    for w, counts in by_ws.items():
        counts["total"] = sum(counts[s] for s in VALID_STATUSES)
    out: dict[str, Any] = {"total": len(reqs), "by_status": by_status, "by_workstream": by_ws}
    try:
        st = requirement_states(backlog)
        out["by_state"] = {s: sum(1 for v in st.values() if v == s) for s in STATES}
    except BacklogError:
        out["by_state"] = None
    return out


# ---------------------------------------------------------------- persistence
def save_backlog(backlog: Mapping[str, Any], path: str | os.PathLike | None = None) -> Path:
    """Atomically write the backlog (temp file in the same directory, fsync, os.replace)."""
    p = Path(path) if path is not None else default_backlog_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(dict(backlog), sort_keys=False, allow_unicode=True, width=110, default_flow_style=False)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        replace_retry(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return p


def mark(
    backlog: dict[str, Any],
    req_id: str,
    status: str,
    evidence: Iterable[str] | None = None,
    review_status: str | None = None,
    note: str | None = None,
    blocker: str | None = None,
    external: dict[str, str] | None = None,
    path: str | os.PathLike | None = None,
    repo_root: str | os.PathLike | None = None,
) -> dict[str, Any]:
    """Update one requirement. Refuses unverifiable completion; persists atomically if ``path`` given.

    The backlog is mutated only after every check passes; on refusal it is untouched.
    """
    if status not in VALID_STATUSES:
        raise BacklogError(f"invalid status {status!r}")
    idx = {r["id"]: r for r in backlog["requirements"]}
    if req_id not in idx:
        raise BacklogError(f"unknown requirement id: {req_id}")
    cur = idx[req_id]
    new_ev = list(evidence) if evidence is not None else list(cur.get("evidence") or [])
    new_rs = review_status if review_status is not None else cur.get("review_status", "NONE")
    if not isinstance(new_rs, str) or not REVIEW_RE.match(new_rs):
        raise BacklogError(f"invalid review_status {new_rs!r}")
    root = Path(repo_root) if repo_root is not None else platform_root()
    for e in new_ev:
        problem = _evidence_problem(e, root)
        if problem:
            raise BacklogError(f"{req_id}: {problem}")
    if status == IMPLEMENTED_AND_VERIFIED:
        if not new_ev:
            raise BacklogError(f"{req_id}: refusing IMPLEMENTED_AND_VERIFIED without evidence")
        if not str(new_rs).startswith("INDEPENDENT_ROUND_"):
            raise BacklogError(f"{req_id}: refusing IMPLEMENTED_AND_VERIFIED without an independent review (got {new_rs})")
    if status in BLOCKED_STATUSES:
        if not blocker or not str(blocker).strip():
            raise BacklogError(f"{req_id}: {status} requires a blocker reason")
    if status == "BLOCKED_EXTERNAL":
        if not isinstance(external, dict) or any(not str(external.get(k, "")).strip() for k in EXTERNAL_FIELDS):
            raise BacklogError(f"{req_id}: BLOCKED_EXTERNAL requires an external record with {', '.join(EXTERNAL_FIELDS)}")
    cur["status"] = status
    cur["evidence"] = new_ev
    cur["review_status"] = new_rs
    cur["blocker"] = blocker if status in BLOCKED_STATUSES else None
    if status == "BLOCKED_EXTERNAL":
        cur["external"] = {k: str(external[k]) for k in EXTERNAL_FIELDS}
        if external.get("affected"):
            cur["external"]["affected"] = str(external["affected"])
    else:
        cur.pop("external", None)
    if note:
        cur.setdefault("notes", []).append(str(note))
    if path is not None:
        save_backlog(backlog, path)
    return cur


def copy_backlog(backlog: Mapping[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(dict(backlog))


# ---------------------------------------------------------------- append-only journal / decision log

JOURNAL_FILES = {"journal": "JOURNAL.md", "decision": "DECISIONS.md"}
_JOURNAL_ROW = re.compile(r"^\| (\d+) \| (\S+) \| ([^|]*) \| (.*) \| ([0-9a-f]{16}) \|$")
_JOURNAL_HEADER = (
    "# {title} (append-only)", "",
    "Entries are added with `shabi backlog journal` / `shabi backlog decision` and chained by hash: each row's last cell",
    "covers the previous row, so editing or deleting an earlier row is detected by `shabi backlog journal --verify`.", "",
    "| # | when (UTC) | actor | entry | chain |", "|---|---|---|---|---|")


def _chain(prev: str, n: int, when: str, actor: str, text: str) -> str:
    import hashlib
    return hashlib.sha256(f"{prev}|{n}|{when}|{actor}|{text}".encode("utf-8")).hexdigest()[:16]


def journal_path(kind: str, repo_root: str | os.PathLike | None = None) -> Path:
    if kind not in JOURNAL_FILES:
        raise BacklogError(f"unknown journal kind {kind!r}")
    return (Path(repo_root) if repo_root is not None else platform_root()) / "docs" / "release" / "v0.4.0" / JOURNAL_FILES[kind]


def verify_journal(path: str | os.PathLike) -> list[str]:
    """Problems with the chain (empty list = intact). A missing file is a problem; an empty journal is intact."""
    p = Path(path)
    if not p.is_file():
        return [f"{p.name}: missing"]
    problems: list[str] = []
    prev, expect = "", 1
    for line in p.read_text(encoding="utf-8").splitlines():
        m = _JOURNAL_ROW.match(line)
        if not m:
            if line.startswith("| ") and not line.startswith(("| #", "|---")):
                problems.append(f"{p.name}: malformed row {line[:60]!r}")
            continue
        n, when, actor, text, digest = int(m[1]), m[2], m[3].strip(), m[4], m[5]
        if n != expect:
            problems.append(f"{p.name}: row {n} out of sequence (expected {expect})")
        if digest != _chain(prev, n, when, actor, text):
            problems.append(f"{p.name}: row {n} does not match its hash chain (an earlier row was edited or removed)")
        prev, expect = digest, n + 1
    return problems


def append_journal(kind: str, text: str, *, actor: str = "operator", repo_root: str | os.PathLike | None = None, now: str | None = None) -> dict[str, Any]:
    """Append ONE row. Refuses when the existing chain is broken, so history can only grow. Newlines and pipes are flattened."""
    import datetime as _dt
    p = journal_path(kind, repo_root)
    clean = " ".join(str(text).replace("|", "/").split())
    who = " ".join(str(actor).replace("|", "/").split()) or "operator"
    if not clean:
        raise BacklogError("journal entry text is empty")
    if p.exists():
        problems = verify_journal(p)
        if problems:
            raise BacklogError("refusing to append to a broken journal: " + "; ".join(problems[:3]))
        existing = p.read_text(encoding="utf-8")
    else:
        existing = "\n".join(h.format(title=JOURNAL_FILES[kind][:-3].title()) for h in _JOURNAL_HEADER) + "\n"
    rows = [m for m in (_JOURNAL_ROW.match(ln) for ln in existing.splitlines()) if m]
    n = len(rows) + 1
    prev = rows[-1][5] if rows else ""
    when = now or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = f"| {n} | {when} | {who} | {clean} | {_chain(prev, n, when, who, clean)} |"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a" if p.exists() else "w", encoding="utf-8", newline="\n") as fh:  # append only; never rewrites earlier bytes
        fh.write(("" if p.exists() else existing) + row + "\n")
    return {"file": str(p), "row": n, "chain": row.rsplit(" | ", 1)[1].rstrip(" |")}
