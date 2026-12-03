"""Persisted task plan lifecycle (spec D1).

Plans are plain dicts persisted as JSON with atomic writes (temp file +
``os.replace``). Every mutation returns a NEW plan with ``revision + 1`` and
requires the caller's ``expected_revision``; stale revisions are rejected.

``run_plan`` never simulates execution: with no executor it reports
PLAN_ONLY / NOT_CONNECTED and changes nothing. Only an injected executor can
produce evidence, and only a task whose evidence check passes becomes
``verified``. Tasks needing independent review stop at ``review-needed`` until
a reviewer other than the owner approves via ``approve_task``.

Approvals are VERIFIABLE, never merely asserted: an approval must carry an
``approval_token`` (HMAC-SHA256 over plan id, task id, revision-independent task
content hash, reviewer identity and evidence hash) that an injected
``ApprovalAuthority`` (per-reviewer key resolver) verifies. With no authority the
approval is rejected as UNVERIFIED. Approval evidence refs must be
content-addressed (``sha256:<hex>``) or a file inside the plan root whose
sha256 matches. ``allowed_paths`` consumers must use ``resolve_allowed``.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import time
import unicodedata
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping
from shabi_platform.fsutil import replace_retry

SCHEMA_VERSION = 1
STATES = ("planned", "running", "blocked", "failed", "review-needed", "verified", "completed", "cancelled")
TERMINAL = {"completed", "cancelled"}
DONE = {"verified", "completed"}
TRANSITIONS: dict[str, set[str]] = {
    "planned": {"running", "blocked", "cancelled"},
    "running": {"review-needed", "verified", "failed", "blocked", "planned", "cancelled"},
    "blocked": {"planned", "cancelled"},
    "failed": {"planned", "blocked", "cancelled"},
    "review-needed": {"verified", "failed", "cancelled"},
    "verified": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}
RISKS = ("low", "medium", "high", "critical")
# Named resources a task may touch (plan.schema.json ``allowed_resources``) -> conflict-declaration kind used by the
# parallel scheduler's overlap detection (engineering/worktrees.footprint).
RESOURCE_KINDS = {"db": "databases", "port": "ports", "artifact": "artifacts"}
REVIEW_RISKS = {"high", "critical"}
MAX_RETRY_CAP = 5
_REF = re.compile(r"^[A-Za-z0-9_.:/\-]+\Z")


class SignedPlan(dict):
    """A plan that ``PlanStore(sign=True).load()`` returned AFTER verifying its HMAC. Only such a plan (or an explicit
    ``signed=True`` from a caller that did the verification) lets an integration review COUNT: the review chain is derivable from
    public data (owners are in the plan; reviewer names are free text), so an unsigned/hand-edited plan can forge one."""


def _is_signed(plan: Mapping[str, Any], signed: bool | None) -> bool:
    return bool(signed) if signed is not None else isinstance(plan, SignedPlan)


class PlanError(ValueError):
    """Invalid plan, illegal transition or corrupt persisted state."""


class StaleRevisionError(PlanError):
    """Caller acted on an out-of-date plan revision."""


def done_state_claims(plan: Mapping[str, Any]) -> list[str]:
    """Ids of tasks that CLAIM done work: verified/completed, or review-needed carrying evidence."""
    out: list[str] = []
    for t in plan.get("tasks") or []:
        if isinstance(t, Mapping) and (t.get("state") in DONE or (t.get("state") == "review-needed" and t.get("evidence"))):
            out.append(str(t.get("id")))
    return out


def requires_review(task: Mapping[str, Any]) -> bool:
    return bool(task.get("requires_independent_review")) or task.get("risk") in REVIEW_RISKS


def new_plan(plan_id: str, root: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    built = []
    for t in tasks:
        task = {
            "deps": [], "acceptance_criteria": [], "allowed_paths": [], "allowed_resources": [], "test_refs": [],
            "expected_evidence": [], "reviewer": None, "max_retries": 2,
            **copy.deepcopy(t),
            "state": "planned", "attempts": 0, "evidence": {}, "history": [],
        }
        built.append(task)
    plan = {"schema_version": SCHEMA_VERSION, "id": plan_id, "root": str(root), "revision": 1,
            "cancelled": False, "tasks": built}
    errors = validate_plan(plan)
    if errors:
        raise PlanError("; ".join(errors))
    return plan


CAPABILITY_KINDS = ("agent", "skill", "tool", "workflow")


def _registry_index(bundle: Any = None) -> dict[str, set[str]]:
    """Registered capability ids by kind (``agent``/``skill``/``tool``/``workflow``) from the real registries."""
    if bundle is None:
        from .registry import load_bundle
        bundle = load_bundle()
    return {"agent": set(bundle.agents), "skill": set(bundle.skills), "tool": set(bundle.tools),
            "workflow": set(bundle.workflows)}


def capability_problems(plan: Mapping[str, Any], bundle: Any = None) -> list[str]:
    """Capability references (``kind:id`` in a task's ``capabilities``) that are malformed or NOT in the registry.
    The registry is the only authority: a plan cannot declare a capability available."""
    refs = sorted({c for t in plan.get("tasks") or [] if isinstance(t, Mapping)
                   for c in (t.get("capabilities") or []) if isinstance(t.get("capabilities"), list)}, key=str)
    if not refs:
        return []
    index = _registry_index(bundle)
    bad = []
    for ref in refs:
        kind, _, name = str(ref).partition(":")
        if kind not in CAPABILITY_KINDS or not name or name not in index[kind]:
            bad.append(str(ref))
    return bad


def derive_plan_policy(plan: Mapping[str, Any], bundle: Any = None, *, context_estimate_tokens: int | None = None,
                       context_budget_tokens: int | None = None, routing_plan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Production path for the pre-start policy fields: returns a copy of ``plan`` whose ``unavailable_capabilities`` is
    DERIVED from the registries and whose ``context_budget`` is DERIVED either from the REAL routing/conductor budget
    (``routing_plan``: the plan ``routing.build_plan`` produced, whose ``context_loading.budget`` was computed from the
    project/governance budgets and the estimated loading cost) or from an explicit estimate versus a budget (BLOCKED when
    the estimate exceeds the budget). A routing plan whose source verification is BLOCKED is recorded as
    ``source_verification``. ``validate_plan`` then refuses to start a BLOCKED / unavailable plan."""
    new = copy.deepcopy(dict(plan))
    new["unavailable_capabilities"] = capability_problems(new, bundle)
    if routing_plan is not None:
        cl = routing_plan.get("context_loading") if isinstance(routing_plan, Mapping) else None
        b = cl.get("budget") if isinstance(cl, Mapping) else None
        if not isinstance(b, Mapping) or b.get("status") not in ("OK", "WARN", "BLOCKED"):
            # no usable routing budget: fail closed rather than silently skipping the check
            b = {"status": "BLOCKED", "violations": ["routing plan carries no usable context budget"], "limits": {}}
        totals = (cl or {}).get("totals", {}) if isinstance(cl, Mapping) else {}
        prev = new.get("context_budget") if isinstance(new.get("context_budget"), Mapping) else {}
        new["context_budget"] = {"status": b["status"], "source": "routing_plan.context_loading.budget",
                                 "estimate_tokens": totals.get("worst_case_all_bodies_loaded_tokens"),
                                 "budget_tokens": (b.get("limits") or {}).get("max_tokens_per_task"),
                                 "violations": list(b.get("violations") or []),
                                 **({"approved": prev["approved"]} if prev.get("approved") else {})}
        sv = (routing_plan.get("context_policy") or {}).get("source_verification") if isinstance(routing_plan, Mapping) else None
        if isinstance(sv, Mapping):
            new["source_verification"] = {"status": sv.get("status"), "required": sv.get("required"),
                                          "reasons": list(sv.get("reasons") or [])}
    elif context_estimate_tokens is not None and context_budget_tokens is not None:
        est, bud = int(context_estimate_tokens), int(context_budget_tokens)
        status = "BLOCKED" if est > bud else ("WARN" if bud > 0 and est * 100 >= bud * 80 else "OK")
        prev = new.get("context_budget") if isinstance(new.get("context_budget"), Mapping) else {}
        new["context_budget"] = {"status": status, "estimate_tokens": est, "budget_tokens": bud,
                                 **({"approved": prev["approved"]} if prev.get("approved") else {})}
    return new


def bind_routing_policy(plan: Mapping[str, Any], task: str, project_data: Mapping[str, Any], bundle: Any = None) -> dict[str, Any]:
    """Production binding of a lifecycle plan to the routing/conductor plan for ``task``: builds the real routing plan
    (``routing.build_plan``: tool broker, context policy, budget) and derives ``context_budget`` / capability availability /
    ``source_verification`` from it (``derive_plan_policy``). Used by ``shabi run --task``."""
    from . import routing
    from .registry import load_bundle
    bundle = bundle if bundle is not None else load_bundle()
    routing_plan = routing.build_plan(task, dict(project_data), bundle)
    return derive_plan_policy(plan, bundle, routing_plan=routing_plan)


_INDEX_CLAIM_MAX_BYTES = 2_000_000


def index_claim_problems(root: str | os.PathLike, task: Mapping[str, Any]) -> list[str]:
    """Mandatory source-verification gate for a high/critical-risk task (P2-4.5-01 / P1-I-04). A task's ``index_claims`` are
    graph/index/memory claims it relies on (edges: kind, source_file, source_line, target_symbol). Each must be TRUSTED against
    the real source text under the plan root (``context_policy.gate_graph_edges``); otherwise the task cannot start, be approved
    or be consumed. Returns the recorded reasons (empty == nothing unverified)."""
    claims = task.get("index_claims")
    if claims is None or claims == []:
        return []
    from .context_policy import gate_graph_edges, normalize_risk
    if normalize_risk(task.get("risk")) != "high":  # case-insensitive; missing / unknown risk counts as high (same rule as context_policy)
        return []
    if not isinstance(claims, list):
        return [f"{task.get('id')}: index_claims must be a list"]
    files: dict[str, str] = {}
    for c in claims:
        name = c.get("source_file") if isinstance(c, Mapping) else None
        if isinstance(name, str) and name not in files:
            try:
                target = resolve_allowed(root, name)
                if target.is_file() and target.stat().st_size <= _INDEX_CLAIM_MAX_BYTES:
                    files[name] = target.read_text(encoding="utf-8", errors="replace")
            except (PlanError, OSError):
                pass
    gate = gate_graph_edges([dict(c) if isinstance(c, Mapping) else c for c in claims], files)
    if gate["allowed"]:
        return []
    return [f"{task.get('id')}: high-risk task relies on an unverified index/graph/memory claim: {e['status']}: {e['reason']}"
            for e in gate["edges"] if e["trust"] != "TRUSTED"] or [f"{task.get('id')}: no verifiable index claim"]


_RESERVED_DEVICE = re.compile(r"^(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])\Z", re.IGNORECASE)


def _component_problem(part: str) -> str | None:
    """Windows-hostile path component (device name, alternate data stream)."""
    if ":" in part:
        return "alternate data stream / drive syntax"
    stem = part.rstrip(" .").split(".", 1)[0].strip()
    if _RESERVED_DEVICE.match(stem):
        return f"reserved device name {stem!r}"
    return None


def _path_ok(root: str, p: Any) -> str | None:
    if not isinstance(p, str) or not p.strip() or "\x00" in p:
        return f"invalid path {p!r}"
    if os.path.isabs(p) or re.match(r"^[A-Za-z]:", p) or p.startswith(("/", "\\")):
        return f"path {p!r} must be relative to the allowed root"
    for part in re.split(r"[\\/]+", p):
        problem = _component_problem(part) if part else None
        if problem:
            return f"path {p!r} rejected: {problem}"
    base = os.path.normpath(os.path.abspath(root))
    full = os.path.normpath(os.path.join(base, p))
    try:
        inside = os.path.commonpath([base, full]) == base
    except ValueError:
        inside = False
    return None if inside else f"path {p!r} escapes allowed root"


def resolve_allowed(root: str | os.PathLike, p: Any) -> Path:
    """Resolve an ``allowed_paths`` entry for actual use. Rejects lexical escapes,
    reserved Windows device names / ADS syntax AND symlink/junction escapes
    (realpath containment, evaluated at call time). Raises PlanError.
    NOTE: containment is checked at resolution time; callers must open the
    returned path promptly and must not cache it across trust boundaries."""
    msg = _path_ok(str(root), p)
    if msg:
        raise PlanError(msg)
    real_root = os.path.realpath(str(root))
    real_full = os.path.realpath(os.path.join(real_root, p))
    try:
        inside = os.path.commonpath([os.path.normcase(real_root), os.path.normcase(real_full)]) == os.path.normcase(real_root)
    except ValueError:
        inside = False
    if not inside:
        raise PlanError(f"path {p!r} resolves outside the allowed root (symlink/junction escape)")
    return Path(real_full)


def normalize_resources(resources: Any) -> list[tuple[str, str]]:
    """``allowed_resources`` -> [(kind, casefolded name)]. Accepts ``"db:orders"`` strings and
    ``{"kind": "port", "name": 8080}`` objects; raises PlanError on anything else (unknown kind, empty name)."""
    if resources is None:
        return []
    if not isinstance(resources, list):
        raise PlanError("allowed_resources must be a list")
    out: list[tuple[str, str]] = []
    for r in resources:
        if isinstance(r, str):
            kind, sep, name = r.partition(":")
        elif isinstance(r, Mapping) and set(r) == {"kind", "name"}:
            kind, sep, name = r["kind"], ":", r["name"]
        else:
            raise PlanError(f"allowed_resources entry {r!r} must be 'kind:name' or {{kind, name}}")
        if kind not in RESOURCE_KINDS or not sep or isinstance(name, bool) \
                or not isinstance(name, (str, int)) or not str(name).strip():
            raise PlanError(f"allowed_resources entry {r!r}: kind must be one of {sorted(RESOURCE_KINDS)} with a non-empty name")
        out.append((kind, str(name).strip().casefold()))
    return out


def _plan_schema_errors(plan: Mapping[str, Any]) -> list[str]:
    """schemas/plan.schema.json violations as specific, per-task messages."""
    from jsonschema import Draft202012Validator
    from .schemas import load_json_schema
    errs: list[str] = []
    tasks = plan.get("tasks") if isinstance(plan.get("tasks"), list) else []
    for e in Draft202012Validator(load_json_schema("plan.schema.json")).iter_errors(plan):
        path = list(e.absolute_path)
        if len(path) >= 2 and path[0] == "tasks" and isinstance(path[1], int) and path[1] < len(tasks) \
                and isinstance(tasks[path[1]], Mapping):
            tid = tasks[path[1]].get("id") or f"tasks[{path[1]}]"
            if e.validator == "required" and len(path) == 2:
                missing = [f for f in e.validator_value if f not in tasks[path[1]]]
                errs.extend(f"{tid}: missing required field {f!r}" for f in missing)
            elif e.validator in ("if", "then"):
                continue
            else:
                errs.append(f"{tid}: {'.'.join(str(x) for x in path[2:]) or 'task'} invalid: {e.message}")
        elif e.validator == "required":
            errs.extend(f"plan: missing required field {f!r}" for f in e.validator_value if f not in plan)
        elif not path:
            errs.append(f"plan: invalid: {e.message}")
    return errs


def _ident(value: Any) -> str | None:
    """Canonical identity for comparisons: NFKC, trimmed, casefolded ('Bob' == 'bob ')."""
    if not isinstance(value, str) or not value.strip():
        return None
    return unicodedata.normalize("NFKC", value).strip().casefold()


_LIST_FIELDS = ("deps", "acceptance_criteria", "expected_evidence", "allowed_paths", "allowed_resources", "test_refs")


def validate_plan(plan: Mapping[str, Any], *, authority: "ApprovalAuthority | None" = None,
                  strict_approvals: bool = False, evidence_store: Any = None, signed: bool | None = None) -> list[str]:
    """Structural validation. With ``strict_approvals`` (or an ``authority``) every
    done-state task that required review must carry an approval that VERIFIES
    (no authority => UNVERIFIED); a token prefix alone is never trusted there."""
    errs: list[str] = []
    if not isinstance(plan, Mapping):
        return ["plan must be a mapping"]
    if not plan.get("id"):
        errs.append("plan id required")
    if not plan.get("root"):
        errs.append("plan root required")
    if not isinstance(plan.get("revision"), int) or isinstance(plan.get("revision"), bool) or plan["revision"] < 1:
        errs.append("plan revision must be a positive integer")
    # Pre-start policy checks (P1-D1-05): a plan over its context budget, or naming a capability that is not available, never starts.
    budget = plan.get("context_budget")
    if isinstance(budget, Mapping) and str(budget.get("status", "")).upper() == "BLOCKED" and not budget.get("approved"):
        errs.append("plan exceeds its context budget (status BLOCKED) and has no recorded approval")
    sv = plan.get("source_verification")
    if isinstance(sv, Mapping) and str(sv.get("status", "")).upper() == "BLOCKED":
        errs.append("plan source verification BLOCKED (unverified index/graph/memory claims on a high-risk plan): "
                    + "; ".join(str(r) for r in (sv.get("reasons") or [])[:3]))
    unavailable = plan.get("unavailable_capabilities")
    if isinstance(unavailable, list) and unavailable:
        errs.append("plan references unavailable capabilities: " + ", ".join(sorted(str(u) for u in unavailable)))
    tasks = plan.get("tasks")
    if isinstance(tasks, list) and any(isinstance(t, Mapping) and t.get("capabilities") for t in tasks):
        try:
            missing = capability_problems(plan)
        except Exception as exc:  # noqa: BLE001 - an unloadable registry fails closed
            missing = [f"registry unavailable ({type(exc).__name__})"]
        if missing:
            errs.append("plan references capabilities not in the registry: " + ", ".join(missing))
    if not isinstance(tasks, list) or not tasks:
        return errs + ["plan must contain at least one task"]
    if not all(isinstance(t, Mapping) for t in tasks):
        return errs + ["every task must be a mapping"]
    for msg in _plan_schema_errors(plan):
        if msg not in errs:
            errs.append(msg)
    ids: set[str] = set()
    for t in tasks:
        tid = t.get("id")
        if not isinstance(tid, str) or not tid:
            errs.append("task id required")
            continue
        if tid in ids:
            errs.append(f"duplicate task id {tid}")
        ids.add(tid)
    graph: dict[str, list[str]] = {}
    for t in tasks:
        tid = t.get("id")
        if not isinstance(tid, str) or not tid:
            continue
        bad_shape = False
        for field in _LIST_FIELDS:
            value = t.get(field)
            if value is not None and not isinstance(value, list):
                errs.append(f"{tid}: {field} must be a list")
                bad_shape = True
        if bad_shape:
            continue
        deps = t.get("deps") or []
        if not all(isinstance(d, str) for d in deps):
            errs.append(f"{tid}: deps must be task id strings")
            continue
        graph[tid] = list(deps)
        for d in deps:
            if d == tid:
                errs.append(f"{tid}: depends on itself")
            elif d not in ids:
                errs.append(f"{tid}: unknown dependency {d}")
        if t.get("state") not in STATES:
            errs.append(f"{tid}: invalid state {t.get('state')!r}")
        if not t.get("acceptance_criteria"):
            errs.append(f"{tid}: acceptance_criteria required")
        if not t.get("expected_evidence"):
            errs.append(f"{tid}: expected_evidence required")
        if not t.get("owner"):
            errs.append(f"{tid}: owner required")
        if t.get("risk") not in RISKS:
            errs.append(f"{tid}: risk must be one of {RISKS}")
        for ref in t.get("test_refs") or []:
            if not isinstance(ref, str) or not _REF.match(ref):
                errs.append(f"{tid}: test_ref {ref!r} must be a plain reference, not a command")
        for p in t.get("allowed_paths") or []:
            msg = _path_ok(str(plan.get("root", ".")), p)
            if msg:
                errs.append(f"{tid}: {msg}")
        try:
            normalize_resources(t.get("allowed_resources"))
        except PlanError as exc:
            errs.append(f"{tid}: {exc}")
        phase = t.get("phase")
        if phase == "investigate":  # read-only investigation: no write capability of any kind
            if t.get("read_only") is not True or t.get("write_paths") or t.get("mode") == "write":
                errs.append(f"{tid}: investigate phase must be read_only with no write capability")
        elif phase == "edit":
            if t.get("read_only") is True or t.get("mode") == "read_only":
                errs.append(f"{tid}: edit phase cannot be read_only")
            if not (t.get("allowed_paths") or t.get("write_paths")):
                errs.append(f"{tid}: edit phase requires declared allowed_paths")
        mr = t.get("max_retries", 2)
        if not isinstance(mr, int) or isinstance(mr, bool) or not 0 <= mr <= MAX_RETRY_CAP:
            errs.append(f"{tid}: max_retries must be an integer 0..{MAX_RETRY_CAP}")
        reviewer = t.get("reviewer")
        if reviewer and _ident(reviewer) == _ident(t.get("owner")):
            errs.append(f"{tid}: reviewer must differ from owner (no self-approval)")
        if t.get("state") == "completed":
            for problem in integration_review_problems(plan, signed=signed):
                errs.append(f"{tid}: state completed without integration review: {problem}")
        if t.get("state") in ("verified", "completed"):
            # A hand-edited file must not be able to claim a done state without the evidence.
            if not check_evidence(t, t.get("evidence")):
                errs.append(f"{tid}: state {t.get('state')} without passing evidence")
            else:
                # ANY risk: done-state evidence refs must be content-addressed. They must RESOLVE (store / hash-
                # verified file) whenever a store is supplied; without a store a well-formed sha256 ref cannot be
                # judged at load, but a free-form ref ("r") is always rejected.
                resolvable = evidence_store is not None
                for e in verify_evidence_refs(str(plan.get("root", ".")), t.get("evidence"), evidence_store,
                                              require_resolvable=resolvable, bound_files=t.get("evidence_files")):
                    errs.append(f"{tid}: state {t.get('state')} with unresolvable evidence: {e}")
            if requires_review(t):
                approvals = [h for h in (t.get("history") or []) if isinstance(h, Mapping)
                             and h.get("to") == "verified" and h.get("from") == "review-needed"
                             and _ident(h.get("actor")) is not None
                             and _ident(h.get("actor")) == _ident(reviewer)
                             and _ident(h.get("actor")) != _ident(t.get("owner"))
                             and isinstance(h.get("approval_token"), str)
                             and h["approval_token"].startswith(TOKEN_PREFIX)]
                if not approvals:
                    errs.append(f"{tid}: state {t.get('state')} without a recorded independent review approval")
        if requires_review(t) and not reviewer:
            errs.append(f"{tid}: independent reviewer required")
        errs.extend(_commands_errors(tid, t))
        errs.extend(index_claim_problems(str(plan.get("root", ".")), t))
    if plan.get("integration_review") is not None and _is_signed(plan, signed):
        errs.extend(f"integration_review: {m}" for m in integration_review_verify(plan, signed=signed))
    if strict_approvals or authority is not None:
        errs.extend(verify_plan_approvals(plan, authority, evidence_store=evidence_store))
    # cycle detection (iterative DFS)
    color: dict[str, int] = {}
    for start in graph:
        if color.get(start):
            continue
        stack = [(start, iter(graph[start]))]
        color[start] = 1
        while stack:
            node, it = stack[-1]
            for nxt in it:
                if nxt not in graph:
                    continue
                if color.get(nxt) == 1:
                    errs.append(f"dependency cycle involving {node} -> {nxt}")
                elif not color.get(nxt):
                    color[nxt] = 1
                    stack.append((nxt, iter(graph[nxt])))
                    break
            else:
                color[node] = 2
                stack.pop()
    return errs


_EXPECTS = ("zero", "nonzero", "any")
_TDD_PHASES = ("RED", "GREEN", "REFACTOR", "BROADER")


def _commands_errors(tid: str, t: Mapping[str, Any]) -> list[str]:
    """Declared commands are the execution allowlist: argv ARRAYS only, never shell strings."""
    cmds = t.get("commands")
    if cmds is None:
        return []
    if not isinstance(cmds, list):
        return [f"{tid}: commands must be a list"]
    errs: list[str] = []
    names: set[str] = set()
    for i, c in enumerate(cmds):
        if not isinstance(c, Mapping):
            errs.append(f"{tid}: commands[{i}] must be a mapping")
            continue
        argv = c.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a and "\x00" not in a for a in argv):
            errs.append(f"{tid}: commands[{i}].argv must be a non-empty list of strings (shell strings are not accepted)")
        if c.get("expect", "zero") not in _EXPECTS:
            errs.append(f"{tid}: commands[{i}].expect must be one of {_EXPECTS}")
        if c.get("tdd_phase") is not None and c.get("tdd_phase") not in _TDD_PHASES:
            errs.append(f"{tid}: commands[{i}].tdd_phase must be one of {_TDD_PHASES}")
        if c.get("tdd_phase") and not (isinstance(c.get("test_id"), str) and c["test_id"].strip()):
            errs.append(f"{tid}: commands[{i}] with tdd_phase needs a test_id")
        ev = c.get("evidence")
        if ev is not None and ev not in (t.get("expected_evidence") or []):
            errs.append(f"{tid}: commands[{i}].evidence {ev!r} is not in expected_evidence")
        name = c.get("name")
        if name is not None:
            if not isinstance(name, str) or name in names:
                errs.append(f"{tid}: commands[{i}].name must be a unique string")
            names.add(str(name))
    return errs


# ------------------------------------------------------------ approvals ----

TOKEN_PREFIX = "hmac-sha256:"
_SHA_REF = re.compile(r"^sha256:[0-9a-f]{64}\Z")
_HEX64 = re.compile(r"^[0-9a-f]{64}\Z")
MIN_KEY_BYTES = 16
# Everything a reviewer approves is the task DEFINITION: every key except the
# volatile execution bookkeeping below (new_plan accepts arbitrary extra keys, so
# a fixed whitelist would let unreviewed keys change after approval).
_VOLATILE_FIELDS = ("state", "attempts", "evidence", "history")


def _canon_hash(value: Any) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def task_content_hash(task: Mapping[str, Any]) -> str:
    """Revision-independent hash of what a reviewer is approving: ALL task keys
    except state, attempts, evidence and history (never the plan revision)."""
    return _canon_hash({k: v for k, v in task.items() if k not in _VOLATILE_FIELDS})


def evidence_hash(evidence: Mapping[str, Any] | None) -> str:
    return _canon_hash(evidence if isinstance(evidence, Mapping) else None)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_rel(p: str) -> str:
    return os.path.normpath(p.replace("\\", "/")).replace("\\", "/").casefold()


def _store_knows_hash(evidence_store: Any, digest: str) -> bool:
    try:
        return bool(evidence_store.exists("sha256:" + digest))
    except Exception:  # noqa: BLE001 - an unreadable store cannot vouch for the hash
        return False


def verify_evidence_refs(root: str, evidence: Mapping[str, Any] | None, evidence_store: Any = None,
                         *, require_resolvable: bool = False, bound_files: Any = None) -> list[str]:
    """Approval evidence must be content-addressed. Each item's ``ref`` is either
    ``sha256:<64 hex>`` or a path to a file INSIDE the plan root (resolved with
    ``resolve_allowed``) accompanied by a matching ``sha256`` field (re-hashed on
    every call). A ``sha256:`` ref must resolve to an existing, hash-verified object
    in ``evidence_store`` when one is supplied; with ``require_resolvable`` and no
    store it is rejected as unverifiable. A FILE ref must also be listed in ``bound_files`` (the task's ``evidence_files``
    binding): a matching hash of 'some file in the root' is not evidence for this task. Returns errors."""
    errs: list[str] = []
    if not isinstance(evidence, Mapping) or not evidence:
        return ["no evidence to approve"]
    for name, item in sorted(evidence.items()):
        ref = item.get("ref") if isinstance(item, Mapping) else None
        if not isinstance(ref, str) or not ref:
            errs.append(f"evidence {name!r}: missing ref")
        elif _SHA_REF.match(ref):
            if evidence_store is not None:
                if not evidence_store.exists(ref):
                    errs.append(f"evidence {name!r}: {ref} does not resolve to a verified object in the evidence store")
            elif require_resolvable:
                errs.append(f"evidence {name!r}: {ref} is unverifiable (no evidence store to resolve it)")
        elif ref.startswith("sha256:"):
            errs.append(f"evidence {name!r}: malformed content address {ref!r}")
        else:
            expected = item.get("sha256")
            if not isinstance(expected, str) or not _HEX64.match(expected):
                errs.append(f"evidence {name!r}: ref {ref!r} is not content-addressed (need sha256:<hex> or file ref with sha256)")
                continue
            listed = {_norm_rel(b) for b in bound_files or [] if isinstance(b, str)}
            if _norm_rel(ref) not in listed:
                errs.append(f"evidence {name!r}: file {ref!r} is not listed in the task's evidence binding (evidence_files)")
                continue
            try:
                target = resolve_allowed(root, ref)
            except PlanError as exc:
                errs.append(f"evidence {name!r}: {exc}")
                continue
            if not target.is_file():
                errs.append(f"evidence {name!r}: file {ref!r} does not exist inside the plan root")
            elif _sha256_file(target) != expected:
                errs.append(f"evidence {name!r}: file {ref!r} hash does not match recorded sha256")
            elif evidence_store is not None and not _store_knows_hash(evidence_store, expected):
                # ``evidence_files`` is SELF-ATTESTED (the task lists its own files). When an evidence store is present the file's
                # hash must also appear in the store's (signed) evidence record, otherwise a self-listed file is not evidence.
                errs.append(f"evidence {name!r}: file {ref!r} hash is not recorded in the evidence store (evidence_files is self-attested)")
    return errs


class ApprovalAuthority:
    """Verifies reviewer approvals. ``key_resolver(reviewer_identity) -> bytes|str|None``
    supplies a per-reviewer secret; the platform never stores or generates keys.
    A missing/short key, a resolver failure or any mismatch means UNVERIFIED.

    ``require_run`` defaults to True (P1-D1-07): an approval token alone is NOT enough on any production approval path
    (plan approve, factory promote, radar approve/activate, skill hub approve); it must come with a platform-signed
    reviewer-run record (``plan_approval_run_record``) bound to plan id, task content, evidence and reviewer. The explicit,
    documented opt-out is ``ApprovalAuthority.token_only_for_tests(resolver)`` (or ``require_run=False``) and is for tests only.
    HONEST LIMIT: the run record is signed with the same-OS-user platform key, so it is tamper evidence, NOT separation of
    duty: code running as the same user can mint one. Signing from a separate account/host is external work (B5)."""

    def __init__(self, key_resolver: Callable[[str], Any], *, require_run: bool = True):
        if not callable(key_resolver):
            raise PlanError("key_resolver must be callable")
        self._resolve = key_resolver
        self.require_run = bool(require_run)

    @classmethod
    def token_only_for_tests(cls, key_resolver: Callable[[str], Any]) -> "ApprovalAuthority":
        """EXPLICIT OPT-OUT of the reviewer-run requirement. Tests only: never construct this on a production path."""
        return cls(key_resolver, require_run=False)

    def verify_approval(self, token: Any, plan_id: str, task: Mapping[str, Any], reviewer: str,
                        evidence: Mapping[str, Any] | None, run: Any = None) -> bool:
        """The single approval check every production approval path uses: the reviewer token verifies AND (unless this
        authority opted out) a platform-signed reviewer-run record bound to the same plan/task/evidence/reviewer verifies."""
        if not self.verify(token, plan_id, task, reviewer, evidence):
            return False
        return (not self.require_run) or self.verify_run(run, plan_id, task, reviewer, evidence)

    def verify_run(self, run: Any, plan_id: str, task: Mapping[str, Any], reviewer: str,
                   evidence: Mapping[str, Any] | None) -> bool:
        """True when ``run`` is a record signed by the platform key (purpose ``review-run``) for exactly this plan, task
        content, evidence and reviewer. A record a caller wrote without the key never verifies."""
        from .execution import keys as _keys
        from .review_roles import RUN_KEY_NAME
        if not isinstance(run, Mapping) or not run.get("run_id") or not _keys.verify_record(RUN_KEY_NAME, dict(run)):
            return False
        return (run.get("role") == "plan-approval" and run.get("plan_id") == str(plan_id) and run.get("task_id") == task.get("id")
                and _ident(run.get("reviewer_id")) == _ident(reviewer)
                and run.get("head_sha") == task_content_hash(task) and run.get("diff_hash") == evidence_hash(evidence))

    def knows(self, reviewer: str) -> bool:
        """True when a usable approval key resolves for this reviewer identity (suitable as an ``approver_check``)."""
        return self._key(reviewer) is not None

    def _key(self, reviewer: str) -> bytes | None:
        ident = _ident(reviewer)
        if ident is None:
            return None
        try:
            key = self._resolve(ident)
        except Exception:
            return None
        if isinstance(key, str):
            key = key.encode("utf-8")
        if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
            return None
        return bytes(key)

    @staticmethod
    def message(plan_id: str, task_id: str, content_hash: str, reviewer: str, evid_hash: str) -> bytes:
        return json.dumps([str(plan_id), str(task_id), content_hash, _ident(reviewer), evid_hash],
                          separators=(",", ":"), ensure_ascii=True).encode("ascii")

    def sign(self, plan_id: str, task: Mapping[str, Any], reviewer: str, evidence: Mapping[str, Any] | None) -> str:
        """Reviewer-side helper (tests / reviewer tooling): produce the token."""
        key = self._key(reviewer)
        if key is None:
            raise PlanError("no usable key for reviewer")
        msg = self.message(plan_id, task["id"], task_content_hash(task), reviewer, evidence_hash(evidence))
        return TOKEN_PREFIX + hmac.new(key, msg, hashlib.sha256).hexdigest()

    def verify(self, token: Any, plan_id: str, task: Mapping[str, Any], reviewer: str,
               evidence: Mapping[str, Any] | None) -> bool:
        if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX):
            return False
        key = self._key(reviewer)
        if key is None:
            return False
        msg = self.message(plan_id, task["id"], task_content_hash(task), reviewer, evidence_hash(evidence))
        expected = TOKEN_PREFIX + hmac.new(key, msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(token.encode("ascii", "replace"), expected.encode("ascii"))


def load_reviewer_run(path: str | os.PathLike | None) -> dict[str, Any] | None:
    """Read a reviewer-run record (JSON object) written by ``shabi approval-run``; None when no file was given."""
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise PlanError("reviewer-run file must hold a JSON object")
    return data


def plan_approval_run_record(plan_id: str, task: Mapping[str, Any], reviewer: str, evidence: Mapping[str, Any] | None,
                             run_id: str) -> dict[str, Any]:
    """Reviewer-run attestation for a plan approval, signed with the per-user platform key and bound to the plan id, the task
    content hash (``head_sha``), the evidence hash and the reviewer. Produced by the reviewer tooling that actually ran the
    review; verified by ``ApprovalAuthority.verify_run``."""
    from .execution import keys as _keys
    from .review_roles import RUN_KEY_NAME
    if not isinstance(run_id, str) or not run_id.strip():
        raise PlanError("run_id required")
    rec = {"role": "plan-approval", "plan_id": str(plan_id), "task_id": task.get("id"), "reviewer_id": reviewer,
           "run_id": run_id, "head_sha": task_content_hash(task), "diff_hash": evidence_hash(evidence)}
    return _keys.sign_record(RUN_KEY_NAME, rec)


def verify_plan_approvals(plan: Mapping[str, Any], authority: "ApprovalAuthority | None",
                          evidence_store: Any = None) -> list[str]:
    """Re-verify every recorded review approval against the CURRENT task content and
    evidence (detects post-approval tampering, including mutation of file-ref
    evidence, which is re-hashed here). With no authority every approval is
    UNVERIFIED. ``sha256:`` refs must resolve in ``evidence_store``; without a store
    they are unverifiable. Returns problems (empty == all approvals verified)."""
    problems: list[str] = []
    for t in plan.get("tasks") or []:
        if not isinstance(t, Mapping) or not requires_review(t) or t.get("state") not in DONE:
            continue
        approvals = [h for h in (t.get("history") or []) if isinstance(h, Mapping)
                     and h.get("to") == "verified" and h.get("from") == "review-needed"]
        ok = authority is not None and any(
            authority.verify(h.get("approval_token"), str(plan.get("id")), t, str(h.get("actor") or ""), t.get("evidence"))
            and (not authority.require_run or authority.verify_run(h.get("run"), str(plan.get("id")), t,
                                                                   str(h.get("actor") or ""), t.get("evidence")))
            for h in approvals)
        if not ok:
            problems.append(f"{t.get('id')}: approval UNVERIFIED")
            continue
        ref_errors = verify_evidence_refs(str(plan.get("root", ".")), t.get("evidence"), evidence_store,
                                          require_resolvable=True, bound_files=t.get("evidence_files"))
        if ref_errors:
            problems.append(f"{t.get('id')}: approval UNVERIFIED: " + "; ".join(ref_errors))
    return problems


def _derived_chain_fields(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Chain fields the PLAN determines (a caller can never supply them): implementer/authors = the task owners, risk =
    the highest task risk, cross_task, and a binding to every task's content hash."""
    tasks = [t for t in plan.get("tasks") or [] if isinstance(t, Mapping)]
    owners = [str(t.get("owner")) for t in tasks]
    risk = max((t.get("risk") for t in tasks if t.get("risk") in RISKS), key=RISKS.index, default="high")
    return {"task": {"id": f"{plan.get('id')}:integration", "risk": risk, "cross_task": True},
            "implementer": owners[0] if owners else "", "authors": owners,
            "plan_binding": {"plan_id": str(plan.get("id")),
                             "tasks": {str(t.get("id")): task_content_hash(t) for t in tasks}}}


def integration_review_verify(plan: Mapping[str, Any], *, signed: bool | None = None) -> list[str]:
    """Re-verify a recorded integration review (at every load/validate). Reported UNVERIFIED (and therefore never counted) unless
    the plan was loaded through a signed PlanStore (``SignedPlan``) or the caller states ``signed=True``: everything in the record
    is derivable from public data, so only the plan's HMAC makes it trustworthy. Then: chain hash recomputed, derived fields recomputed from
    the CURRENT plan (so a task edited after the review invalidates it), the chain re-validated, and the recorded reviewer must
    be an approving integrator of that chain who owns no task. Returns problems."""
    from . import review_roles as rr
    rec = plan.get("integration_review")
    if rec is None:
        return []
    if not _is_signed(plan, signed):
        return ["UNVERIFIED: an integration review is only honoured for a plan loaded through a signed PlanStore (sign=True); "
                "in an unsigned store or verification context the record could have been forged from public data"]
    if not isinstance(rec, Mapping) or not isinstance(rec.get("chain"), Mapping):
        return ["record carries no review chain to re-verify (hand-written or legacy record)"]
    chain = dict(rec["chain"])
    if rec.get("chain_hash") != _canon_hash(chain):
        return ["chain hash does not match the recorded chain (edited after review)"]
    derived = _derived_chain_fields(plan)
    for k, v in derived.items():
        if chain.get(k) != v:
            return [f"chain field {k!r} does not match the plan (the plan changed after the review, or the chain was forged)"]
    try:
        res = rr.validate_review_chain(chain, plan=dict(plan))
    except Exception as exc:  # noqa: BLE001 - an unverifiable chain is a problem, not a pass
        return [f"chain cannot be validated: {exc}"]
    if res["status"] != rr.APPROVED:
        return ["chain is not APPROVED on re-validation: " + res["status"]]
    approving = [r for r in chain.get("reviews") or [] if isinstance(r, Mapping) and r.get("role") == "integrator"
                 and r.get("verdict") == "approved"]
    if not approving or _ident(rec.get("reviewer")) != _ident(approving[-1].get("reviewer")):
        return ["recorded reviewer is not the approving integrator of the chain"]
    if rec.get("status") != "APPROVED" or rec.get("role") != "integrator" or rec.get("head_sha") != chain.get("head_sha"):
        return ["record fields disagree with the chain"]
    if _ident(rec.get("reviewer")) in {_ident(t.get("owner")) for t in plan.get("tasks") or []}:
        return ["integrator review was given by a task owner: not independent"]
    return []


def integration_review_problems(plan: Mapping[str, Any], *, signed: bool | None = None) -> list[str]:
    """A plan with more than one task (cross-task) may not COMPLETE without a recorded, APPROVED integrator review
    (``plan['integration_review']``, written only by ``record_integration_review`` and RE-VERIFIED here from its chain)."""
    from .review_roles import plan_cross_task
    if not plan_cross_task(dict(plan)):
        return []
    rec = plan.get("integration_review")
    if not isinstance(rec, Mapping) or rec.get("status") != "APPROVED" or rec.get("role") != "integrator" \
            or _ident(rec.get("reviewer")) is None:
        return ["cross-task plan (more than one task) needs an approved independent integrator review record before completion"]
    barred = {_ident(t.get("owner")) for t in plan.get("tasks") or []}
    if _ident(rec.get("reviewer")) in barred:
        return ["integrator review was given by a task owner: not independent"]
    return [f"integrator review record does not verify: {m}" for m in integration_review_verify(plan, signed=signed)]


def record_integration_review(plan: Mapping[str, Any], chain: Mapping[str, Any], *, expected_revision: int,
                              policy: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Record an integrator review. Only the caller's ``reviews`` (plus ``head_sha``/``diff_hash``) are taken from ``chain``:
    implementer, authors, risk, cross-task flag and the plan binding are COMPUTED here from the plan itself, so a caller cannot
    declare owners away or supply a chain that is not about this plan. The record stores the built chain and its hash and is
    re-verified at every load (``integration_review_verify``)."""
    from . import review_roles as rr
    new = _begin(plan, expected_revision)
    caller = dict(chain) if isinstance(chain, Mapping) else {}
    built = {"head_sha": caller.get("head_sha"), "diff_hash": caller.get("diff_hash"),
             "reviews": copy.deepcopy(caller.get("reviews") if isinstance(caller.get("reviews"), list) else []),
             **_derived_chain_fields(new)}
    res = rr.validate_review_chain(dict(built), plan=dict(new), policy=policy)
    if res["status"] != rr.APPROVED:
        raise PlanError("integration review not recorded: chain status " + res["status"] + " " + json.dumps(res["reasons"]))
    mine = [r for r in built["reviews"] if isinstance(r, Mapping) and r.get("role") == "integrator"
            and r.get("verdict") == "approved"]
    if "integrator" not in res["required_roles"] or not mine:
        raise PlanError("integration review not recorded: no approving integrator review in the chain")
    reviewer = mine[-1].get("reviewer")
    if _ident(reviewer) in {_ident(t.get("owner")) for t in new["tasks"]}:
        raise PlanError("integration review not recorded: the integrator owns a task of this plan (not independent)")
    new["integration_review"] = {"role": "integrator", "status": "APPROVED", "reviewer": reviewer,
                                 "head_sha": built.get("head_sha"), "chain_hash": _canon_hash(built),
                                 "required_roles": list(res["required_roles"]), "chain": built}
    return new


def _task(plan: Mapping[str, Any], task_id: str) -> dict[str, Any]:
    for t in plan["tasks"]:
        if t["id"] == task_id:
            return t
    raise PlanError(f"unknown task {task_id}")


def check_evidence(task: Mapping[str, Any], evidence: Mapping[str, Any] | None) -> bool:
    """Every expected evidence item must be present with passed=True and a ref."""
    if not isinstance(evidence, Mapping):
        return False
    for name in task.get("expected_evidence") or []:
        item = evidence.get(name)
        if not isinstance(item, Mapping) or item.get("passed") is not True or not item.get("ref"):
            return False
    return bool(task.get("expected_evidence"))


def _begin(plan: Mapping[str, Any], expected_revision: int) -> dict[str, Any]:
    if plan.get("revision") != expected_revision:
        raise StaleRevisionError(f"stale revision: plan is at {plan.get('revision')}, caller had {expected_revision}")
    new = copy.deepcopy(plan)
    new["revision"] = expected_revision + 1
    return new


def transition_task(plan: Mapping[str, Any], task_id: str, to_state: str, *, expected_revision: int,
                    actor: str | None = None, evidence: Mapping[str, Any] | None = None,
                    reason: str | None = None, approval_token: str | None = None,
                    authority: "ApprovalAuthority | None" = None, evidence_store: Any = None,
                    signed: bool | None = None, reviewer_run: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if to_state not in STATES:
        raise PlanError(f"unknown state {to_state}")
    new = _begin(plan, expected_revision)
    task = _task(new, task_id)
    frm = task["state"]
    if new.get("cancelled") and to_state != "cancelled":
        raise PlanError("plan is cancelled")
    if to_state not in TRANSITIONS[frm]:
        raise PlanError(f"illegal transition {frm} -> {to_state} for {task_id}")
    if to_state == "completed":
        gate = integration_review_problems(new, signed=signed if signed is not None else isinstance(plan, SignedPlan))
        if gate:
            raise PlanError(f"{task_id}: cannot complete: " + "; ".join(gate))
    states = {t["id"]: t["state"] for t in new["tasks"]}
    approval: dict[str, Any] = {}
    if to_state == "running":
        pending = [d for d in task["deps"] if states[d] not in DONE]
        if pending:
            raise PlanError(f"{task_id}: dependencies not verified: {pending}")
        task["attempts"] += 1
    elif to_state == "planned" and frm == "failed":
        if task["attempts"] > task["max_retries"]:
            raise PlanError(f"{task_id}: retries exhausted ({task['attempts']} attempts)")
    elif to_state == "blocked" and frm == "failed":
        # escalation record: the failure cause that repeated, so a human/other approach takes over (never a silent loop)
        cause = _last_failure_cause(task)
        task["escalation"] = {"cause": cause, "same_cause_failures": _same_cause_failures(task, cause),
                              "attempts": task["attempts"], "revision": new["revision"]}
    elif to_state in ("review-needed", "verified"):
        claim_errors = index_claim_problems(new["root"], task)
        if claim_errors:
            raise PlanError(f"{task_id}: source verification gate: cannot move to {to_state}: " + "; ".join(claim_errors))
        ev = evidence if evidence is not None else task.get("evidence")
        if not check_evidence(task, ev):
            raise PlanError(f"{task_id}: evidence check failed; cannot move to {to_state}")
        # ANY risk: the evidence refs must resolve (sha256 in an evidence store, or a hash-verified file) NOW.
        ref_errors = verify_evidence_refs(new["root"], ev, evidence_store, require_resolvable=True,
                                          bound_files=task.get("evidence_files"))
        if ref_errors:
            raise PlanError(f"{task_id}: evidence refs do not resolve; cannot move to {to_state}: " + "; ".join(ref_errors))
        task["evidence"] = copy.deepcopy(dict(ev))
        if to_state == "review-needed" and not requires_review(task):
            raise PlanError(f"{task_id}: review not required; go to verified")
        if to_state == "verified":
            if requires_review(task):
                if frm != "review-needed":
                    raise PlanError(f"{task_id}: independent review required before verification")
                if _ident(actor) is None or _ident(actor) != _ident(task.get("reviewer")):
                    raise PlanError(f"{task_id}: only the designated reviewer may approve")
                if _ident(actor) == _ident(task.get("owner")):
                    raise PlanError(f"{task_id}: self-approval rejected")
                if authority is None:
                    raise PlanError(f"{task_id}: approval UNVERIFIED: no ApprovalAuthority supplied (caller-asserted approvals are rejected)")
                if not authority.verify(approval_token, str(new["id"]), task, actor, task["evidence"]):
                    raise PlanError(f"{task_id}: approval UNVERIFIED: approval_token does not verify for this reviewer, task content and evidence")
                if authority.require_run and not authority.verify_run(reviewer_run, str(new["id"]), task, actor, task["evidence"]):
                    raise PlanError(f"{task_id}: approval UNVERIFIED: no platform-signed reviewer-run record bound to this "
                                    "plan, task content, evidence and reviewer")
                approval = {"approval_token": approval_token, "evidence_hash": evidence_hash(task["evidence"]),
                            "content_hash": task_content_hash(task)}
                if reviewer_run is not None:
                    approval["run"] = dict(reviewer_run)
    task["state"] = to_state
    entry = {"from": frm, "to": to_state, "actor": actor, "reason": reason, "revision": new["revision"]}
    entry.update(approval)
    task["history"].append(entry)
    return new


def _last_failure_cause(task: Mapping[str, Any]) -> str:
    for h in reversed(task.get("history") or []):
        if isinstance(h, Mapping) and h.get("to") == "failed":
            return str(h.get("reason") or "")
    return ""


def _same_cause_failures(task: Mapping[str, Any], cause: str) -> int:
    return sum(1 for h in (task.get("history") or []) if isinstance(h, Mapping) and h.get("to") == "failed"
               and str(h.get("reason") or "") == cause)


SAME_CAUSE_LIMIT = 2


def approve_task(plan, task_id, reviewer, *, expected_revision, evidence=None,
                 approval_token=None, authority=None, evidence_store=None, reviewer_run=None):
    """Independent-review approval. Requires an ``ApprovalAuthority`` and a valid
    ``approval_token``; otherwise the approval is rejected as UNVERIFIED."""
    return transition_task(plan, task_id, "verified", expected_revision=expected_revision,
                           actor=reviewer, evidence=evidence, reason="review approved",
                           approval_token=approval_token, authority=authority, evidence_store=evidence_store,
                           reviewer_run=reviewer_run)


def recover_interrupted(plan: Mapping[str, Any], *, expected_revision: int) -> dict[str, Any]:
    """Any task left ``running`` was interrupted: replan it, or fail if retries are spent."""
    new = _begin(plan, expected_revision)
    for t in new["tasks"]:
        if t["state"] == "running":
            to = "planned" if t["attempts"] <= t["max_retries"] else "failed"
            t["history"].append({"from": "running", "to": to, "actor": None,
                                 "reason": "recovered interrupted run", "revision": new["revision"]})
            t["state"] = to
    return new


def cancel_plan(plan: Mapping[str, Any], *, expected_revision: int, reason: str | None = None) -> dict[str, Any]:
    new = _begin(plan, expected_revision)
    new["cancelled"] = True
    for t in new["tasks"]:
        if t["state"] not in TERMINAL:
            t["history"].append({"from": t["state"], "to": "cancelled", "actor": None,
                                 "reason": reason or "plan cancelled", "revision": new["revision"]})
            t["state"] = "cancelled"
    return new


def atomic_write_json(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        replace_retry(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _came_from_transitions(task: Mapping[str, Any]) -> bool:
    """Structural trace of ``transition_task``: at least one attempt, a ``running`` entry, and a final history entry that
    moved the task into its current done state."""
    hist = [h for h in (task.get("history") or []) if isinstance(h, Mapping)]
    if not hist or not isinstance(task.get("attempts"), int) or task["attempts"] < 1:
        return False
    return any(h.get("to") == "running" for h in hist) and hist[-1].get("to") in DONE | {"review-needed"}         and hist[-1].get("to") == task.get("state") or (
            task.get("state") == "completed" and any(h.get("to") == "completed" for h in hist))


class PlanStore:
    """File-backed plan persistence with optimistic revision checking."""

    def __init__(self, path: Path | str, *, authority: "ApprovalAuthority | None" = None,
                 strict_approvals: bool = False, evidence_store: Any = None, sign: bool = False):
        self.path = Path(path)
        self.sign = sign  # HMAC every saved revision (purpose key "plan"); load() then REQUIRES a valid signature
        self.authority = authority
        self.strict_approvals = strict_approvals
        self.evidence_store = evidence_store

    def load(self) -> dict[str, Any]:
        try:
            plan = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PlanError(f"cannot load plan {self.path}: {exc}") from exc
        if not isinstance(plan, dict) or plan.get("schema_version") != SCHEMA_VERSION:
            raise PlanError("unsupported or corrupt plan file")
        sig = plan.pop("_sig", None)
        if self.sign:
            from .execution import keys as _keys
            if not _keys.verify("plan", plan, sig):
                raise PlanError("plan signature invalid or missing: the persisted plan was edited outside the runner")
        self._require_trust_basis(plan)
        errs = validate_plan(plan, authority=self.authority, strict_approvals=self.strict_approvals,
                             evidence_store=self.evidence_store, signed=self.sign)
        if errs:
            raise PlanError("invalid persisted plan: " + "; ".join(errs))
        return SignedPlan(plan) if self.sign else plan

    def _require_trust_basis(self, plan: Mapping[str, Any]) -> None:
        """A plan claiming done work can only be loaded/saved when its evidence can be RESOLVED (an evidence store is
        supplied) or the file is SIGNED and the signature verifies (``sign=True``; load verifies it above). Otherwise any
        hand-written file could claim 'verified' with a well-formed but unchecked sha256."""
        claims = done_state_claims(plan)
        if claims and self.evidence_store is None and not self.sign:
            raise PlanError(f"plan claims done-state tasks {claims} but this PlanStore has neither an evidence store nor "
                            "signing enabled: supply evidence_store=... or sign=True (done-state claims are never trusted unverified)")

    LOCK_STALE_SECONDS = 300

    def _acquire(self, lock: Path) -> tuple[int, str]:
        """Create the lock exclusively, recording ``pid nonce timestamp``; returns
        (fd, nonce). A lock older than LOCK_STALE_SECONDS (a crashed writer) is
        removed once and retried, only if its content is unchanged between the age
        check and the unlink; a fresh lock is never broken."""
        nonce = secrets.token_hex(16)
        for attempt in (0, 1):
            try:
                fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {nonce} {time.time()}".encode("ascii"))
                return fd, nonce
            except FileExistsError as exc:
                try:
                    age = time.time() - lock.stat().st_mtime
                    seen = lock.read_bytes()
                except OSError:
                    age, seen = 0.0, None
                if attempt == 0 and age > self.LOCK_STALE_SECONDS and seen is not None:
                    try:
                        if lock.read_bytes() == seen:  # still the same stale owner
                            os.unlink(lock)
                    except OSError:
                        pass
                    continue
                raise PlanError(f"plan is locked by another writer: {lock}") from exc
        raise PlanError(f"plan is locked by another writer: {lock}")

    @staticmethod
    def _release(lock: Path, nonce: str) -> None:
        """Unlink only a lock that still carries OUR pid and nonce (never a successor's)."""
        # Retry briefly: on Windows a concurrent reader can make the delete fail transiently, and
        # silently giving up would leak the lock until it is declared stale.
        deadline = time.monotonic() + 10.0
        while True:
            try:
                parts = lock.read_text(encoding="ascii").split()
            except FileNotFoundError:
                return
            except (OSError, ValueError):
                if time.monotonic() > deadline:
                    return
                time.sleep(0.02)
                continue
            if not (len(parts) >= 2 and parts[0] == str(os.getpid()) and hmac.compare_digest(parts[1], nonce)):
                return
            try:
                os.unlink(lock)
                return
            except FileNotFoundError:
                return
            except OSError:
                if time.monotonic() > deadline:
                    return
                time.sleep(0.02)

    def save(self, plan: Mapping[str, Any], *, expected_revision: int | None) -> None:
        """Persist ``plan``; disk must be at ``expected_revision`` (None = no file yet)."""
        errs = validate_plan(plan, evidence_store=self.evidence_store, signed=self.sign)
        if errs:
            raise PlanError("refusing to persist invalid plan: " + "; ".join(errs))
        self._require_trust_basis(plan)
        if self.sign and self.evidence_store is None:
            # Signing authenticates WHO wrote the file, not that a dict is honest: a done-state task that did not come out of
            # transition_task (no running -> done history, no attempt) is refused rather than blessed with a signature.
            unattested = [t["id"] for t in plan.get("tasks") or [] if isinstance(t, Mapping) and t.get("state") in DONE
                          and not _came_from_transitions(t)]
            if unattested:
                raise PlanError(f"refusing to sign done-state tasks {unattested} that carry no transition history "
                                "(a signature is not proof; use transition_task/run_plan or supply an evidence_store)")
        lock = self.path.with_name(self.path.name + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, nonce = self._acquire(lock)
        try:
            os.close(fd)
            if self.path.exists():
                on_disk = self.load()["revision"]
                if expected_revision != on_disk:
                    raise StaleRevisionError(f"stale revision: disk at {on_disk}, caller expected {expected_revision}")
            elif expected_revision is not None:
                raise StaleRevisionError("plan file missing but a revision was expected")
            payload = dict(plan)
            if self.sign:
                from .execution import keys as _keys
                payload.pop("_sig", None)
                payload["_sig"] = _keys.sign("plan", {k: v for k, v in payload.items()})
            atomic_write_json(self.path, payload)
        finally:
            self._release(lock, nonce)


Executor = Callable[[dict[str, Any]], Mapping[str, Any]]


def run_plan(plan: Mapping[str, Any], executor: Executor | None = None, *,
             store: PlanStore | None = None, authority: "ApprovalAuthority | None" = None,
             evidence_store: Any = None) -> dict[str, Any]:
    """Run tasks in dependency order via an injected executor.

    The executor receives a copy of the task and returns ``{"evidence": {...}}``.
    Without an executor nothing runs and nothing is marked verified.
    """
    errs = validate_plan(plan, authority=authority)  # an authority => approvals are re-verified, not assumed
    if errs:
        return {"status": "INVALID", "connection": None, "errors": errs, "plan": copy.deepcopy(dict(plan))}
    current = copy.deepcopy(dict(plan))
    if executor is None:
        return {"status": "PLAN_ONLY", "connection": "NOT_CONNECTED", "errors": [], "plan": current,
                "message": "No execution provider connected; no task was executed or verified."}

    def step(p, tid, to, **kw):
        nxt = transition_task(p, tid, to, expected_revision=p["revision"], evidence_store=evidence_store, **kw)
        if store is not None:
            store.save(nxt, expected_revision=p["revision"])
        return nxt

    recovered = recover_interrupted(current, expected_revision=current["revision"])
    if any(t["state"] == "running" for t in current["tasks"]):
        current = recovered
        if store is not None:
            store.save(current, expected_revision=current["revision"] - 1)

    order = _topological(current)
    for tid in order:
        while True:
            task = _task(current, tid)
            if task["state"] != "planned":
                break
            states = {t["id"]: t["state"] for t in current["tasks"]}
            if any(states[d] not in DONE and states[d] != "review-needed" for d in task["deps"]) or \
                    any(states[d] == "review-needed" for d in task["deps"]):
                current = step(current, tid, "blocked", reason="dependency not verified")
                break
            current = step(current, tid, "running", actor=task["owner"])
            try:
                result = executor(copy.deepcopy(_task(current, tid)))
                evidence = (result or {}).get("evidence") if isinstance(result, Mapping) else None
                error = None
            except Exception as exc:  # executor failure is recorded, never swallowed silently
                evidence, error = None, f"{type(exc).__name__}: {exc}"
            task = _task(current, tid)
            if evidence is not None and check_evidence(task, evidence) and not verify_evidence_refs(
                    current["root"], evidence, evidence_store, require_resolvable=True,
                    bound_files=task.get("evidence_files")):
                to = "review-needed" if requires_review(task) else "verified"
                current = step(current, tid, to, evidence=evidence, reason="evidence check passed")
                break
            current = step(current, tid, "failed", reason=error or "evidence check failed")
            task = _task(current, tid)
            # The escalation threshold never exceeds the retry budget: with max_retries 0/1 the same cause can only repeat
            # max_retries+1 times, and that exhaustion is still an escalation (blocked + record), never a silent FAILED.
            limit = max(1, min(SAME_CAUSE_LIMIT, int(task["max_retries"]) + 1))
            if _same_cause_failures(task, _last_failure_cause(task)) >= limit:
                current = step(current, tid, "blocked", reason="escalation: same failure cause repeated")
                break
            if task["attempts"] > task["max_retries"]:
                break
            current = step(current, tid, "planned", reason="bounded retry")
    states = [t["state"] for t in current["tasks"]]
    if all(s in DONE for s in states):
        status = "ALL_VERIFIED"
    elif "failed" in states:
        status = "FAILED"
    elif "review-needed" in states:
        status = "REVIEW_NEEDED"
    else:
        status = "INCOMPLETE"
    return {"status": status, "connection": "CONNECTED", "errors": [], "plan": current}


def _topological(plan: Mapping[str, Any]) -> list[str]:
    deps = {t["id"]: list(t["deps"]) for t in plan["tasks"]}
    out: list[str] = []
    seen: set[str] = set()

    def visit(n: str) -> None:
        if n in seen:
            return
        seen.add(n)
        for d in deps[n]:
            visit(d)
        out.append(n)

    for n in deps:
        visit(n)
    return out
