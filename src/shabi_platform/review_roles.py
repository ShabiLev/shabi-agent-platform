"""Review-chain validator (spec D3 review-role rules).

Pure and deterministic: it checks a supplied review chain, it never performs
reviews, runs commands or modifies code. Role order, gates, round bound and
consolidation limits come from `config/review-roles.yaml`; the required roles
for a profile come from the gates in `config/execution-profiles.yaml` (read
only).

Statuses: APPROVED / CHANGES_REQUESTED / INVALIDATED / ESCALATE / INCOMPLETE.
Precedence: ESCALATE > INVALIDATED > CHANGES_REQUESTED > INCOMPLETE > APPROVED.

Chain shape:
{
  "task": {"id": "T1", "risk": "low|medium|high", "cross_task": bool},
  "implementer": "agent-a", "authors": ["agent-b"],        # authors optional
  "head_sha": "...", "diff_hash": "...",                    # current state
  "reviews": [ {role, reviewer, verdict, head_sha, diff_hash,
                feedback: [{id, status, rationale, evidence}]}, ... ]  # chronological
}
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .registry import load_yaml, platform_root

APPROVED = "APPROVED"
CHANGES_REQUESTED = "CHANGES_REQUESTED"
INVALIDATED = "INVALIDATED"
ESCALATE = "ESCALATE"
INCOMPLETE = "INCOMPLETE"

_PRECEDENCE = (ESCALATE, INVALIDATED, CHANGES_REQUESTED, INCOMPLETE)
_CONFIG_KEYS = ("roles", "verdicts", "feedback_statuses", "feedback_closed_statuses",
                "max_review_rounds", "non_consolidatable_roles", "consolidation_allowed_risks")


class ReviewConfigError(ValueError):
    pass


def load_config(root=None) -> dict:
    base = Path(root) if root is not None else platform_root()
    return _check_config(load_yaml(base / "config" / "review-roles.yaml"))


def load_profiles(root=None) -> dict:
    base = Path(root) if root is not None else platform_root()
    return load_yaml(base / "config" / "execution-profiles.yaml")


def _check_config(cfg):
    for k in _CONFIG_KEYS:
        if k not in cfg:
            raise ReviewConfigError(f"review-roles config missing key: {k}")
    return cfg


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _blank(v):
    return not isinstance(v, str) or not v.strip()


def _ident(v):
    return v.strip().casefold() if isinstance(v, str) else ""


def plan_cross_task(plan) -> bool:
    """A plan with more than one task is ALWAYS cross-task: integration of the parts needs an independent integrator
    review. The flag is DERIVED from the plan; a caller cannot declare it away."""
    tasks = plan.get("tasks") if isinstance(plan, dict) else None
    return isinstance(tasks, list) and len(tasks) > 1


def required_roles(cfg, profiles, profile=None, cross_task=False):
    """Roles whose gate is in the profile's required_gates, in chain order. A ``when: cross_task`` role (the
    integrator) is required for EVERY profile once the work is cross-task (more than one task)."""
    pname = profile or cfg.get("default_profile")
    table = profiles.get("profiles", {})
    if pname not in table:  # unknown profile fails safe to the declared fallback
        pname = profiles.get("unknown_risk_profile") or cfg.get("default_profile")
    gates = set(table.get(pname, {}).get("required_gates", []))
    roles = []
    for r in cfg["roles"]:
        if r.get("when") == "cross_task":
            if cross_task:
                roles.append(r["name"])
            continue
        if r["gate"] not in gates:
            continue
        roles.append(r["name"])
    return pname, roles


_SHA256 = re.compile(r"^[0-9a-f]{64}\Z")


def diff_sha256(diff_text) -> str:
    """sha256 of the reviewed diff text: the value review proofs are bound to in strict (``require_runs``) mode."""
    return hashlib.sha256(diff_text.encode("utf-8") if isinstance(diff_text, str) else bytes(diff_text)).hexdigest()


def verdict_hash(role, reviewer, verdict, head_sha, diff_hash) -> str:
    body = json.dumps({"role": role, "reviewer": _ident(reviewer), "verdict": verdict, "head_sha": head_sha,
                       "diff_hash": diff_hash}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


RUN_KEY_NAME = "review-run"


def reviewer_run_record(role, reviewer, verdict, head_sha, diff_hash, run_id) -> dict:
    """Record that a distinct reviewer RUN produced this verdict (reviewer id, run id, SHA, diff, verdict hash), signed with the
    per-user platform key (``execution/keys.py``, purpose ``review-run``). Strict mode accepts only records whose signature
    verifies: caller-supplied reviewer ids or unkeyed hashes are not proof. Honest scope: the key protects against edited or
    fabricated records, not against code running as the same OS user."""
    from .execution import keys as _keys
    rec = {"reviewer_id": reviewer, "run_id": run_id, "head_sha": head_sha, "role": role, "diff_hash": diff_hash,
           "verdict_hash": verdict_hash(role, reviewer, verdict, head_sha, diff_hash)}
    return _keys.sign_record(RUN_KEY_NAME, rec)  # HMAC attestation by the platform key: an unkeyed hash is not proof


def _run_problem(rv, seen_runs):
    run = rv.get("run")
    if not isinstance(run, dict) or _blank(run.get("run_id")) or _blank(run.get("reviewer_id")):
        return "no reviewer-run record (reviewer_id, run_id, head_sha, verdict_hash)"
    if _ident(run.get("reviewer_id")) != _ident(rv.get("reviewer")):
        return "run record reviewer_id does not match the reviewer"
    if run.get("head_sha") != rv.get("head_sha"):
        return "run record head_sha does not match the review"
    from .execution import keys as _keys
    if not _keys.verify_record(RUN_KEY_NAME, run):
        return "run record is not signed by the platform key (unauthenticated: a caller-supplied record is not proof)"
    if run.get("role") != rv.get("role") or run.get("diff_hash") != rv.get("diff_hash"):
        return "run record is not bound to this review's role/diff"
    if run.get("verdict_hash") != verdict_hash(rv.get("role"), rv.get("reviewer"), rv.get("verdict"), rv.get("head_sha"), rv.get("diff_hash")):
        return "run record verdict_hash does not match the verdict"
    if run["run_id"] in seen_runs:
        return "run_id reused by another review (reviews must come from distinct runs)"
    seen_runs.add(run["run_id"])
    return None


def _issue(code, message, role=None):
    d = {"code": code, "message": message}
    if role:
        d["role"] = role
    return d


def _permitted_groups(policy, risk, cfg):
    if risk not in cfg["consolidation_allowed_risks"]:
        return []
    groups = ((policy or {}).get("consolidation") or {}).get(risk) or []
    out = []
    for g in groups:
        names = set(g) if isinstance(g, (list, tuple, set)) else set()
        if len(names) >= 2 and not names & set(cfg["non_consolidatable_roles"]):
            out.append(names)
    return out


def validate_review_chain(chain, *, policy=None, config=None, profiles=None,
                          profile=None, max_rounds=None, plan=None, require_runs=False) -> dict:
    """``require_runs``: strict mode. Every review must carry a reviewer-run record that matches its verdict, runs must be
    distinct, and the chain's diff_hash must be a sha256 (so proofs bind to the real diff). Default off for callers that
    have no reviewer-run producer; without delegation the gate then reports NOT VERIFIED rather than approving."""
    cfg = _check_config(config) if config is not None else load_config()
    profs = profiles if profiles is not None else load_profiles()
    if not isinstance(chain, dict):
        return _result(INCOMPLETE, [_issue("BAD_CHAIN", "review chain must be a mapping")], [], None)
    task = chain.get("task") if isinstance(chain.get("task"), dict) else {}
    risk = task.get("risk") if isinstance(task.get("risk"), str) else "high"
    cross = bool(task.get("cross_task")) or plan_cross_task(plan) or plan_cross_task(chain.get("plan"))
    pname, roles = required_roles(cfg, profs, profile, cross)
    limit = max_rounds if max_rounds is not None else (policy or {}).get("max_review_rounds", cfg["max_review_rounds"])
    if not _is_int(limit) or limit < 1:
        raise ReviewConfigError("max review rounds must be a positive int")

    issues = {k: [] for k in _PRECEDENCE}
    reviews = chain.get("reviews")
    reviews = reviews if isinstance(reviews, list) else []

    implementer = _ident(chain.get("implementer"))
    if not implementer:
        issues[INVALIDATED].append(_issue("NO_IMPLEMENTER", "implementer identity is required to prove independence"))
    barred = {implementer} | {_ident(a) for a in chain.get("authors", []) if isinstance(a, str)}
    barred.discard("")
    head, diff = chain.get("head_sha"), chain.get("diff_hash")
    if _blank(head):
        issues[INVALIDATED].append(_issue("NO_HEAD", "current head_sha is required to bind review proofs"))

    if require_runs and not (isinstance(diff, str) and _SHA256.match(diff)):
        issues[INVALIDATED].append(_issue("BAD_DIFF_HASH", "strict mode: diff_hash must be the sha256 of the reviewed diff"))
    seen_runs: set = set()
    valid_verdicts = set(cfg["verdicts"])
    closed = set(cfg["feedback_closed_statuses"])
    fb_statuses = set(cfg["feedback_statuses"])
    known_roles = {r["name"] for r in cfg["roles"]}

    by_role, identities = {}, {}
    for i, rv in enumerate(reviews):
        if not isinstance(rv, dict):
            issues[INVALIDATED].append(_issue("BAD_REVIEW", f"review #{i} must be a mapping"))
            continue
        role = rv.get("role")
        if role not in known_roles:
            issues[INVALIDATED].append(_issue("UNKNOWN_ROLE", f"review #{i} has unknown role {role!r}"))
            continue
        if _ident(rv.get("reviewer")) == "":
            issues[INVALIDATED].append(_issue("NO_REVIEWER", f"review #{i} has no reviewer identity", role))
            continue
        if rv.get("verdict") not in valid_verdicts:
            issues[INVALIDATED].append(_issue("BAD_VERDICT", f"review #{i} verdict {rv.get('verdict')!r} invalid", role))
            continue
        who = _ident(rv["reviewer"])
        if who in barred:
            issues[INVALIDATED].append(_issue(
                "SELF_APPROVAL", f"{role} reviewer is the implementer/author: no self-approval", role))
            continue
        if require_runs:
            problem = _run_problem(rv, seen_runs)
            if problem:
                issues[INVALIDATED].append(_issue("NO_REVIEWER_RUN", f"review #{i}: {problem}", role))
                continue
        stale = _blank(rv.get("head_sha")) or rv.get("head_sha") != head \
            or (not _blank(diff) and rv.get("diff_hash") != diff)
        rv = dict(rv, _idx=i, _stale=stale, _who=who)
        by_role.setdefault(role, []).append(rv)
        identities.setdefault(who, set()).add(role)

        for j, fb in enumerate(rv.get("feedback") or []):
            if not isinstance(fb, dict) or _blank(fb.get("id")):
                issues[CHANGES_REQUESTED].append(_issue("BAD_FEEDBACK", f"{role} feedback #{j} needs an id", role))
                continue
            st = fb.get("status", "OPEN")
            if st not in fb_statuses:
                issues[CHANGES_REQUESTED].append(_issue("BAD_FEEDBACK", f"feedback {fb['id']} has unknown status {st!r}", role))
            elif st not in closed:
                issues[CHANGES_REQUESTED].append(_issue("UNRESOLVED_FEEDBACK", f"feedback {fb['id']} is not triaged", role))
            elif _blank(fb.get("rationale")) or _blank(fb.get("evidence")):
                issues[CHANGES_REQUESTED].append(_issue(
                    "UNRESOLVED_FEEDBACK", f"feedback {fb['id']} {st} needs rationale and evidence", role))

    groups = _permitted_groups(policy, risk, cfg)
    for who, rset in identities.items():
        if len(rset) > 1 and not any(rset <= g for g in groups):
            issues[INVALIDATED].append(_issue(
                "ROLE_CONSOLIDATION_NOT_PERMITTED",
                f"identity {who!r} holds roles {sorted(rset)}; consolidation not permitted for risk {risk!r}"))

    last_ok_idx = -1
    for role in roles:
        rvs = by_role.get(role, [])
        if not rvs:
            issues[INCOMPLETE].append(_issue("MISSING_ROLE", f"no review from {role}", role))
            continue
        rejected = sum(1 for r in rvs if r["verdict"] == "changes_requested")
        latest = rvs[-1]
        if latest["verdict"] == "changes_requested" and rejected >= limit:
            issues[ESCALATE].append(_issue(
                "REVIEW_LOOP_EXCEEDED", f"{role} requested changes {rejected} times (limit {limit}): escalate", role))
            continue
        if latest["_stale"]:
            issues[INVALIDATED].append(_issue(
                "STALE_REVIEW", f"{role} review does not match the current head/diff; re-review required", role))
            continue
        if latest["verdict"] == "changes_requested":
            issues[CHANGES_REQUESTED].append(_issue("CHANGES_REQUESTED", f"{role} requested changes", role))
            continue
        if latest["_idx"] < last_ok_idx:
            issues[INVALIDATED].append(_issue("OUT_OF_ORDER", f"{role} approved before its predecessor in the chain", role))
        last_ok_idx = max(last_ok_idx, latest["_idx"])

    for role, rvs in by_role.items():
        if role not in roles and rvs[-1]["verdict"] == "changes_requested" \
                and sum(1 for r in rvs if r["verdict"] == "changes_requested") >= limit:
            issues[ESCALATE].append(_issue("REVIEW_LOOP_EXCEEDED", f"{role} exceeded {limit} rounds", role))

    for status in _PRECEDENCE:
        if issues[status]:
            return _result(status, issues[status], roles, pname)
    return _result(APPROVED, [], roles, pname)


def _result(status, reasons, roles, profile):
    return {"status": status, "reasons": reasons, "required_roles": list(roles), "profile": profile}
