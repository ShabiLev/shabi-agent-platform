"""Subagent dispatch with bounded task briefs and reviewer-identity separation (spec D3).

Briefs
    ``build_brief`` turns ONE plan task into a scoped worker brief (task id, acceptance criteria,
    source refs, permitted paths, required evidence, forbidden actions, budget). ``validate_brief``
    rejects an unbounded or malformed brief. A brief carries a content hash; tampering is detected.

Dispatch
    Evidence (P1-I-02): a brief carries shared, versioned evidence REFERENCES (``evidence_refs``: ``{ref, sha256}`` resolved against an
    ``evidence_refs.EvidenceRefStore`` at build time and re-resolved by ``validate_brief``) instead of raw logs/diffs in
    ``source_refs``; a ``source_refs`` entry that is multi-line or longer than ``max_source_ref_chars`` is refused.
    Budget (P1-I-03): ``build_brief(parent_budget=...)`` caps the brief budget at what its parent has left and records
    ``budget.parent_limits``; ``validate_brief`` refuses a brief that exceeds them; ``Dispatcher(runtime_budget=...)`` charges every
    brief against a ``RuntimeBudget`` and DENIES + RECORDS (runs nothing further) once it is exhausted.

    ``Dispatcher`` hands validated briefs to an execution provider. Native delegation is used ONLY
    when the provider's ``capabilities().delegation`` is true AND it exposes a real
    ``dispatch_briefs`` entry point; otherwise the work runs sequentially and the result is labelled
    SEQUENTIAL_FALLBACK. A provider that is not CONNECTED runs nothing (NOT_CONNECTED).

Reviews
    ``plan_reviews`` assigns the review chain (spec reviewer -> code-quality reviewer -> independent
    QA -> integrator, per ``review_roles``) to DISTINCT eligible identities and emits review-request
    briefs that name the exact head SHA and diff hash. It never assigns a review to the implementer
    or an author, never uses a deterministic runner as a reviewer, and never impersonates a
    reviewer: when too few independent identities exist it returns INDEPENDENCE_UNAVAILABLE and
    approval stays blocked. ``invalidate_prior_proofs`` reuses ``review_roles`` staleness rules when
    the head SHA or diff changes.
"""
from __future__ import annotations

import copy
import hashlib
import os
from typing import Any, Callable, Iterable, Mapping

from .. import plan_lifecycle as pl
from .. import review_roles as rr
from ..execution.provider import CONNECTED, TaskBrief
from .common import EngineeringError, canonical_hash, load_config
from .runtime_budget import RuntimeBudget

BRIEF_SCHEMA = "shabi-worker-brief/1"
REVIEW_SCHEMA = "shabi-review-request/1"
NATIVE_DELEGATION = "NATIVE_DELEGATION"
SEQUENTIAL_FALLBACK = "SEQUENTIAL_FALLBACK"
NOT_CONNECTED = "NOT_CONNECTED"
INDEPENDENCE_UNAVAILABLE = "INDEPENDENCE_UNAVAILABLE"
READY = "READY"


class DispatchError(EngineeringError):
    pass


class ReviewIndependenceError(DispatchError):
    pass


def _cfg(config: Mapping[str, Any] | None) -> dict:
    return dict(config) if config is not None else load_config("engineering.yaml", "dispatch")


def _ident(v: Any) -> str:
    return v.strip().casefold() if isinstance(v, str) else ""


def _blank(v: Any) -> bool:
    return not isinstance(v, str) or not v.strip()


# ------------------------------------------------------------------ briefs

def brief_hash(brief: Mapping[str, Any]) -> str:
    return canonical_hash({k: v for k, v in brief.items() if k != "brief_hash"})


def build_brief(plan: Mapping[str, Any], task_id: str, *, source_refs: Iterable[str] | None = None,
                budget: Mapping[str, Any] | None = None, extra_forbidden: Iterable[str] = (),
                config: Mapping[str, Any] | None = None, execution_limits: Mapping[str, Any] | None = None,
                evidence_refs: Iterable[str] | None = None, evidence_store: Any = None,
                parent_budget: Mapping[str, Any] | RuntimeBudget | None = None) -> dict:
    cfg = _cfg(config)
    task = pl._task(plan, task_id)
    pinned: list[dict] = []
    for handle in evidence_refs or []:
        if evidence_store is None:
            raise DispatchError("evidence_refs need an evidence_store to resolve and pin them (a brief carries id+hash, not logs)")
        res = evidence_store.verify(handle)
        if not res.get("ok"):
            raise DispatchError(f"evidence ref {handle!r} does not resolve: {'; '.join(res.get('problems') or ['unknown'])}")
        entry = {"ref": str(handle), "sha256": str(res["ref"]).split(":", 1)[-1]}
        if entry not in pinned:
            pinned.append(entry)
    refs: list[str] = []
    for r in list(source_refs or []) + list(task.get("source_refs") or []) + list(task.get("test_refs") or []) \
            + list(task.get("requirement_ids") or []):
        if isinstance(r, str) and r not in refs:
            refs.append(r)
    if execution_limits is None:
        from ..execution.provider import load_execution_config
        execution_limits = load_execution_config()["limits"]
    bud = {"timeout_seconds": task.get("timeout_seconds") or execution_limits["task_timeout_seconds"],
           "max_actions": execution_limits["max_actions"], "max_retries": task.get("max_retries", 2)}
    bud.update(dict(budget or {}))
    if parent_budget is not None:
        caps = parent_budget.snapshot()["remaining"] if isinstance(parent_budget, RuntimeBudget) else dict(parent_budget)
        parent_limits = {}
        for k in ("timeout_seconds", "max_actions", "max_tokens_per_task"):
            cap = caps.get(k)
            if isinstance(cap, (int, float)) and not isinstance(cap, bool):
                parent_limits[k] = cap
                if k in bud:
                    bud[k] = min(bud[k], cap)
                elif k == "max_tokens_per_task":
                    bud[k] = cap  # a delegated brief inherits the parent's remaining token allowance
        bud["parent_limits"] = parent_limits
    forbidden = list(cfg["mandatory_forbidden_actions"]) + [f for f in extra_forbidden if f not in cfg["mandatory_forbidden_actions"]]
    brief = {
        "schema": BRIEF_SCHEMA, "plan_id": str(plan["id"]), "plan_revision": plan.get("revision"), "task_id": task_id,
        "goal": str(task.get("goal") or task.get("title") or task_id),
        "acceptance_criteria": list(task.get("acceptance_criteria") or []),
        "source_refs": refs, "evidence_refs": pinned, "permitted_paths": list(task.get("allowed_paths") or []),
        "required_evidence": list(task.get("expected_evidence") or []),
        "declared_commands": [{"name": c.get("name"), "evidence": c.get("evidence"), "expect": c.get("expect", "zero")}
                              for c in (task.get("commands") or []) if isinstance(c, Mapping)],
        "forbidden_actions": forbidden, "budget": bud, "risk": task.get("risk", "high"),
        "implementer": task.get("owner"), "requires_independent_review": pl.requires_review(task),
    }
    brief["brief_hash"] = brief_hash(brief)
    return brief


_SHA = __import__("re").compile(r"^[0-9a-f]{64}\Z")


def validate_brief(brief: Any, *, config: Mapping[str, Any] | None = None, evidence_store: Any = None) -> list[str]:
    cfg = _cfg(config)
    if not isinstance(brief, Mapping):
        return ["brief must be a mapping"]
    errs: list[str] = []
    if brief.get("schema") != BRIEF_SCHEMA:
        errs.append(f"unsupported brief schema {brief.get('schema')!r}")
    for f in ("plan_id", "task_id", "goal", "implementer"):
        if _blank(brief.get(f)):
            errs.append(f"{f} required")
    crit = brief.get("acceptance_criteria")
    if not isinstance(crit, list) or not crit or not all(isinstance(c, str) and c.strip() for c in crit):
        errs.append("acceptance_criteria must be a non-empty list of non-empty strings")
    elif len(crit) > cfg["max_criteria"]:
        errs.append(f"too many acceptance criteria (max {cfg['max_criteria']})")
    paths = brief.get("permitted_paths")
    if not isinstance(paths, list) or not paths:
        errs.append("permitted_paths must be a non-empty list (an unscoped brief is refused)")
    else:
        if len(paths) > cfg["max_permitted_paths"]:
            errs.append(f"too many permitted paths (max {cfg['max_permitted_paths']})")
        for p in paths:
            msg = pl._path_ok(os.getcwd(), p)
            if msg:
                errs.append(msg)
            elif str(p).replace("\\", "/").strip("/") in ("", "."):
                errs.append("permitted path must not be the whole repository")
    ev = brief.get("required_evidence")
    if not isinstance(ev, list) or not ev or not all(isinstance(e, str) and e.strip() for e in ev):
        errs.append("required_evidence must be a non-empty list")
    if not isinstance(brief.get("source_refs"), list):
        errs.append("source_refs must be a list")
    else:
        limit = int(cfg.get("max_source_ref_chars", 300))
        for r in brief["source_refs"]:
            if not isinstance(r, str) or "\n" in r or len(r) > limit:
                errs.append("source_refs entries must be short single-line references: pass evidence_refs (id+hash) instead of raw logs/diffs")
                break
    erefs = brief.get("evidence_refs", [])
    if not isinstance(erefs, list):
        errs.append("evidence_refs must be a list")
    else:
        for e in erefs:
            if not (isinstance(e, Mapping) and isinstance(e.get("ref"), str) and isinstance(e.get("sha256"), str)
                    and _SHA.match(e["sha256"])):
                errs.append("evidence_refs entries must be {ref, sha256 (64 hex)}")
                break
            if evidence_store is not None:
                res = evidence_store.verify(e["ref"])
                if not res.get("ok") or str(res.get("ref", "")).split(":", 1)[-1] != e["sha256"]:
                    errs.append(f"evidence ref {e['ref']!r} does not resolve to the pinned sha256")
    forb = brief.get("forbidden_actions")
    if not isinstance(forb, list):
        errs.append("forbidden_actions must be a list")
    else:
        missing = [a for a in cfg["mandatory_forbidden_actions"] if a not in forb]
        if missing:
            errs.append(f"forbidden_actions is missing mandatory entries: {missing}")
    bud = brief.get("budget")
    if not isinstance(bud, Mapping):
        errs.append("budget required")
    else:
        t, a = bud.get("timeout_seconds"), bud.get("max_actions")
        if not isinstance(t, (int, float)) or isinstance(t, bool) or not 0 < t <= cfg["max_task_timeout_seconds"]:
            errs.append(f"budget.timeout_seconds must be in (0, {cfg['max_task_timeout_seconds']}]")
        if not isinstance(a, int) or isinstance(a, bool) or not 0 < a <= cfg["max_actions_cap"]:
            errs.append(f"budget.max_actions must be in (0, {cfg['max_actions_cap']}]")
        parent = bud.get("parent_limits")
        if parent is not None:
            if not isinstance(parent, Mapping):
                errs.append("budget.parent_limits must be a mapping")
            else:
                for k, cap in parent.items():
                    v = bud.get(k)
                    if isinstance(cap, (int, float)) and isinstance(v, (int, float)) and v > cap:
                        errs.append(f"budget.{k} {v} exceeds the parent budget {cap} it must inherit")
    if not errs and brief.get("brief_hash") != brief_hash(brief):
        errs.append("brief_hash does not match the content (brief was altered)")
    return errs


def to_task_brief(brief: Mapping[str, Any], plan: Mapping[str, Any], *, classification: str | None = None) -> TaskBrief:
    """Adapt a validated worker brief to the provider execution interface."""
    errs = validate_brief(brief)
    if errs:
        raise DispatchError("invalid brief: " + "; ".join(errs))
    task = copy.deepcopy(pl._task(plan, brief["task_id"]))
    return TaskBrief(plan_id=str(brief["plan_id"]), task_id=brief["task_id"], goal=brief["goal"],
                     acceptance_criteria=list(brief["acceptance_criteria"]), allowed_paths=list(brief["permitted_paths"]),
                     commands=[dict(c) for c in task.get("commands") or []], risk=brief["risk"],
                     data_classification=classification or plan.get("data_classification") or "CONFIDENTIAL", task=task)


# ------------------------------------------------------------------ dispatch

class Dispatcher:
    def __init__(self, provider, *, config: Mapping[str, Any] | None = None, evidence_store: Any = None,
                 runtime_budget: RuntimeBudget | None = None):
        self.provider = provider
        self.cfg = _cfg(config)
        self.evidence_store = evidence_store
        self.runtime_budget = runtime_budget

    def mode(self) -> dict:
        st = self.provider.status()
        if st.status != CONNECTED:
            return {"mode": NOT_CONNECTED, "reason": f"provider {self.provider.name} is {st.status}: {st.reason}"}
        caps = self.provider.capabilities()
        entry = getattr(self.provider, "dispatch_briefs", None)
        if caps.delegation and callable(entry):
            return {"mode": NATIVE_DELEGATION, "reason": "provider declares delegation and exposes dispatch_briefs"}
        if caps.delegation:
            why = "provider declares delegation but exposes no dispatch_briefs entry point; not claiming native delegation"
        else:
            why = "provider does not support native delegation"
        return {"mode": SEQUENTIAL_FALLBACK, "reason": why}

    def dispatch(self, briefs: list[Mapping[str, Any]], execute: Callable[[Mapping[str, Any]], Any] | None = None) -> dict:
        problems = {b.get("task_id", f"#{i}") if isinstance(b, Mapping) else f"#{i}":
                    validate_brief(b, config=self.cfg, evidence_store=self.evidence_store)
                    for i, b in enumerate(briefs)}
        problems = {k: v for k, v in problems.items() if v}
        if problems:
            return {"status": "INVALID", "mode": None, "label": None, "errors": problems, "results": [], "ran": False}
        m = self.mode()
        if m["mode"] == NOT_CONNECTED:
            return {"status": NOT_CONNECTED, "mode": NOT_CONNECTED, "label": NOT_CONNECTED, "reason": m["reason"],
                    "results": [], "ran": False, "errors": {}}
        if self.runtime_budget is not None:  # runtime deny + record: every brief reserves its declared actions up front
            for b in briefs:
                d = self.runtime_budget.charge("max_actions", b["budget"]["max_actions"], subject=f"brief:{b['task_id']}")
                if d["decision"] == "DENY":
                    return {"status": "BUDGET_DENIED", "mode": None, "label": None, "reason": d["reason"], "results": [],
                            "ran": False, "errors": {}, "decisions": list(self.runtime_budget.decisions)}
        if m["mode"] == NATIVE_DELEGATION:
            res = self.provider.dispatch_briefs([dict(b) for b in briefs])
            return {"status": "COMPLETED", "mode": NATIVE_DELEGATION, "label": NATIVE_DELEGATION, "reason": m["reason"],
                    "results": res, "ran": True, "errors": {}}
        if execute is None:
            raise DispatchError("sequential fallback needs an execute callable for each brief")
        results = []
        for b in briefs:  # strictly sequential, in the order given
            results.append({"task_id": b["task_id"], "result": execute(b)})
        return {"status": "COMPLETED", "mode": SEQUENTIAL_FALLBACK, "label": SEQUENTIAL_FALLBACK, "reason": m["reason"],
                "results": results, "ran": True, "errors": {}}


# ------------------------------------------------------------------ reviews

def compute_diff_hash(patch: bytes | str) -> str:
    data = patch if isinstance(patch, bytes) else patch.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _norm_identity(entry: Any) -> dict:
    if isinstance(entry, Mapping):
        return {"id": entry.get("id"), "kind": entry.get("kind") or "unspecified"}
    return {"id": entry, "kind": "unspecified"}


def build_review_request(role: str, reviewer: Mapping[str, Any] | str, *, task_id: str, implementer: str,
                         authors: Iterable[str] = (), head_sha: str, diff_hash: str, prior_rounds: int = 0,
                         config: Mapping[str, Any] | None = None, review_config: Mapping[str, Any] | None = None) -> dict:
    cfg = _cfg(config)
    rcfg = review_config if review_config is not None else rr.load_config()
    ident = _norm_identity(reviewer)
    if role not in {r["name"] for r in rcfg["roles"]}:
        raise ReviewIndependenceError(f"unknown review role {role!r}")
    if _blank(ident["id"]):
        raise ReviewIndependenceError("reviewer identity required")
    barred = {_ident(implementer)} | {_ident(a) for a in authors}
    barred.discard("")
    if not barred:
        raise ReviewIndependenceError("implementer identity required to prove independence")
    if _ident(ident["id"]) in barred:
        raise ReviewIndependenceError(f"refusing to assign {role} to the implementer/author {ident['id']!r}")
    if ident["kind"] not in cfg["reviewer_kinds"]:
        raise ReviewIndependenceError(f"identity kind {ident['kind']!r} cannot review (allowed: {cfg['reviewer_kinds']})")
    if _blank(head_sha) or _blank(diff_hash):
        raise ReviewIndependenceError("a review request must name the exact head SHA and diff hash")
    req = {"schema": REVIEW_SCHEMA, "task_id": task_id, "role": role, "reviewer": ident["id"],
           "reviewer_kind": ident["kind"], "implementer": implementer, "head_sha": head_sha, "diff_hash": diff_hash,
           "focus": cfg["role_focus"].get(role, ""), "prior_rounds": prior_rounds,
           "max_rounds": rcfg["max_review_rounds"],
           "instructions": ["Review exactly the diff identified by head_sha and diff_hash; any other diff is not covered.",
                            "Record verdict approved or changes_requested together with this head_sha and diff_hash.",
                            "Every feedback item must be triaged RESOLVED or REJECTED with rationale and evidence.",
                            "You may not approve work you implemented or authored."]}
    req["request_hash"] = canonical_hash({k: v for k, v in req.items() if k != "request_hash"})
    return req


def plan_reviews(task: Mapping[str, Any], *, implementer: str, authors: Iterable[str] = (),
                 identities: Iterable[Any], head_sha: str, diff_hash: str, profile: str | None = None,
                 policy: Mapping[str, Any] | None = None, cross_task: bool | None = None,
                 config: Mapping[str, Any] | None = None, review_config: Mapping[str, Any] | None = None,
                 profiles: Mapping[str, Any] | None = None, plan: Mapping[str, Any] | None = None) -> dict:
    cfg = _cfg(config)
    rcfg = review_config if review_config is not None else rr.load_config()
    profs = profiles if profiles is not None else rr.load_profiles()
    cross = bool(task.get("cross_task")) if cross_task is None else cross_task
    cross = cross or rr.plan_cross_task(dict(plan) if plan is not None else None)  # derived from the plan; cannot be declared away
    pname, roles = rr.required_roles(rcfg, profs, profile, cross)
    risk = task.get("risk") if isinstance(task.get("risk"), str) else "high"
    groups = rr._permitted_groups(policy, risk, rcfg)
    barred = {_ident(implementer)} | {_ident(a) for a in authors}
    barred.discard("")
    pool = []
    seen = set()
    for raw in identities:
        e = _norm_identity(raw)
        k = _ident(e["id"])
        if k and k not in seen:
            seen.add(k)
            pool.append(e)
    eligible = [e for e in pool if e["kind"] in cfg["reviewer_kinds"] and _ident(e["id"]) not in barred]
    held: dict[str, set[str]] = {}
    assignments, unassignable = [], []
    for idx, role in enumerate(roles):
        unused = [e for e in eligible if _ident(e["id"]) not in held]
        pick = None
        if len(unused) < len(roles) - idx:  # scarce: consolidate where policy permits BOTH roles
            for e in eligible:
                cur = held.get(_ident(e["id"]), set())
                if cur and any((cur | {role}) <= g for g in groups):
                    pick = e
                    break
        if pick is None and unused:
            pick = unused[0]
        if pick is None:
            unassignable.append(role)
            continue
        held.setdefault(_ident(pick["id"]), set()).add(role)
        assignments.append({"role": role, "reviewer": pick["id"],
                            "request": build_review_request(role, pick, task_id=str(task.get("id")), implementer=implementer,
                                                            authors=authors, head_sha=head_sha, diff_hash=diff_hash,
                                                            config=cfg, review_config=rcfg)})
    status = INDEPENDENCE_UNAVAILABLE if unassignable else READY
    return {"status": status, "profile": pname, "required_roles": roles, "assignments": assignments,
            "unassignable_roles": unassignable, "approval_blocked": bool(unassignable),
            "eligible_identities": [e["id"] for e in eligible], "excluded_identities": sorted(
                e["id"] for e in pool if e not in eligible),
            "reason": ("independent reviewers are unavailable for: " + ", ".join(unassignable)
                       + "; approval is blocked and no reviewer is being impersonated") if unassignable else "all roles assigned"}


def evaluate_chain(chain: Mapping[str, Any], **kw) -> dict:
    res = rr.validate_review_chain(chain, **kw)
    res["can_approve"] = res["status"] == rr.APPROVED
    return res


def record_review(chain: Mapping[str, Any], role: str, reviewer: str, verdict: str, *, head_sha: str, diff_hash: str,
                  feedback: list | None = None, run_id: str | None = None) -> dict:
    """Append a review to a chain copy; refuses self-review and reviews bound to a different head. With ``run_id`` the
    review carries a reviewer-run record (reviewer id, run id, SHA, verdict hash) that strict evaluation requires."""
    new = copy.deepcopy(dict(chain))
    barred = {_ident(new.get("implementer"))} | {_ident(a) for a in new.get("authors", [])}
    barred.discard("")
    if _ident(reviewer) in barred or not barred:
        raise ReviewIndependenceError(f"{reviewer!r} cannot review: implementer/author or unknown implementer")
    if head_sha != new.get("head_sha") or (new.get("diff_hash") and diff_hash != new.get("diff_hash")):
        raise ReviewIndependenceError("review is bound to a head/diff that is not the chain's current head/diff")
    entry = {"role": role, "reviewer": reviewer, "verdict": verdict, "head_sha": head_sha,
             "diff_hash": diff_hash, "feedback": list(feedback or [])}
    if run_id:
        entry["run"] = rr.reviewer_run_record(role, reviewer, verdict, head_sha, diff_hash, run_id)
    new.setdefault("reviews", []).append(entry)
    return new


def invalidate_prior_proofs(chain: Mapping[str, Any], new_head_sha: str, new_diff_hash: str, **kw) -> dict:
    """Move the chain to a new head/diff. Earlier reviews stay on record but are stale: the
    validator reports INVALIDATED until each role re-reviews the new head."""
    new = copy.deepcopy(dict(chain))
    stale = sorted({rv.get("role") for rv in new.get("reviews", []) if isinstance(rv, dict)
                    and (rv.get("head_sha") != new_head_sha or rv.get("diff_hash") != new_diff_hash)})
    new["head_sha"], new["diff_hash"] = new_head_sha, new_diff_hash
    result = evaluate_chain(new, **kw)
    return {"chain": new, "invalidated_roles": stale, "result": result}
