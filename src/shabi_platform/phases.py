"""Read-only investigation vs edit phases for plan tasks (spec D1 / D3).

``split_phases(plan_tasks, root=...)`` is plan_lifecycle-agnostic: it takes and returns plain task dicts (the same
shape ``plan_lifecycle.new_plan`` accepts) and never mutates its input. It does NOT replace task decomposition; it
post-processes the tasks a decomposition already produced:

* a task is an EDIT task unless it says ``mode: read_only``; its ``allowed_paths`` are its WRITE scope (the execution
  boundary treats them as writable), so an edit task must depend on a read-only investigation task. If none of its
  (transitive) dependencies is one, an investigation task ``<id>-investigate`` is inserted and added to ``deps``;
* a READ-ONLY (investigation) task may declare ``read_paths`` but never write paths: ``allowed_paths`` and
  ``write_paths`` must be empty, otherwise ``PhaseError`` is raised. Because the execution boundary refuses writes
  for a task without ``allowed_paths``, "read only" is also enforced at runtime, not just labelled;
* a generated investigation task is low risk, has no reviewer requirement and reads exactly the union of the paths
  its edit task may write.

The profile-level phase list (``investigate`` -> ``edit``) comes from ``config/execution-profiles.yaml`` through
``profiles.build_phases``; this module only applies it to concrete task lists.
"""
from __future__ import annotations

import copy
from typing import Any, Mapping, Sequence

READ_ONLY = "read_only"
WRITE = "write"
SUFFIX = "-investigate"


class PhaseError(ValueError):
    pass


def _is_read_only(t: Mapping[str, Any]) -> bool:
    return t.get("mode") == READ_ONLY


def _check_path(root: Any, p: Any) -> None:
    if root is None:
        return
    from .plan_lifecycle import PlanError, resolve_allowed
    try:
        resolve_allowed(root, p)
    except PlanError as exc:
        raise PhaseError(str(exc)) from None


def _validate_read_only(t: Mapping[str, Any], root: Any) -> None:
    tid = t.get("id")
    if t.get("allowed_paths"):
        raise PhaseError(f"{tid}: a read-only investigation task must not declare allowed_paths (write scope); use read_paths")
    if t.get("write_paths"):
        raise PhaseError(f"{tid}: a read-only investigation task must not declare write_paths")
    if t.get("mode") not in (None, READ_ONLY):
        raise PhaseError(f"{tid}: invalid mode {t.get('mode')!r}")
    for p in t.get("read_paths") or []:
        _check_path(root, p)


def _ancestors_have_investigation(tid: str, by_id: Mapping[str, Mapping[str, Any]], seen: set[str] | None = None) -> bool:
    seen = seen if seen is not None else set()
    for d in by_id[tid].get("deps") or []:
        if d in seen or d not in by_id:
            continue
        seen.add(d)
        if _is_read_only(by_id[d]) or _ancestors_have_investigation(d, by_id, seen):
            return True
    return False


def split_phases(plan_tasks: Sequence[Mapping[str, Any]], *, root: Any = None) -> list[dict[str, Any]]:
    """Return a new task list in which every edit task depends on a read-only investigation task."""
    if not isinstance(plan_tasks, (list, tuple)) or not all(isinstance(t, Mapping) for t in plan_tasks):
        raise PhaseError("plan_tasks must be a list of task mappings")
    tasks = [copy.deepcopy(dict(t)) for t in plan_tasks]
    ids = [t.get("id") for t in tasks]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise PhaseError("every task needs a unique string id")
    for t in tasks:
        if _is_read_only(t):
            _validate_read_only(t, root)
        elif t.get("mode") not in (None, WRITE):
            raise PhaseError(f"{t['id']}: invalid mode {t.get('mode')!r}")
    by_id = {t["id"]: t for t in tasks}
    out: list[dict[str, Any]] = []
    for t in tasks:
        if _is_read_only(t):
            t.setdefault("read_paths", [])
            out.append(t)
            continue
        t["mode"] = WRITE
        if not _ancestors_have_investigation(t["id"], by_id):
            inv_id = t["id"] + SUFFIX
            if inv_id in by_id:
                raise PhaseError(f"{t['id']}: cannot add investigation task, id {inv_id!r} already exists and is not an ancestor")
            inv = {"id": inv_id, "mode": READ_ONLY, "owner": t.get("owner"), "risk": "low", "deps": [], "reviewer": None,
                   "title": f"Read-only investigation for {t['id']}",
                   "acceptance_criteria": [f"Findings recorded for {t['id']}: affected files, dependencies, risks and a scoped edit proposal; nothing was modified"],
                   "expected_evidence": ["investigation_report"], "allowed_paths": [], "write_paths": [],
                   "read_paths": list(t.get("allowed_paths") or []), "test_refs": []}
            for p in inv["read_paths"]:
                _check_path(root, p)
            by_id[inv_id] = inv
            out.append(inv)
            t["deps"] = list(t.get("deps") or []) + [inv_id]
        out.append(t)
    return out


def validate_phases(plan_tasks: Sequence[Mapping[str, Any]], *, root: Any = None) -> list[str]:
    """Problems (empty == phase rules hold) without modifying anything."""
    errors: list[str] = []
    try:
        by_id = {t["id"]: t for t in plan_tasks}
    except (KeyError, TypeError):
        return ["every task needs an id"]
    for t in plan_tasks:
        try:
            if _is_read_only(t):
                _validate_read_only(t, root)
            elif not _ancestors_have_investigation(t["id"], by_id):
                errors.append(f"{t['id']}: edit task has no read-only investigation task among its dependencies")
        except PhaseError as exc:
            errors.append(str(exc))
    return errors
