"""Staging and approval of radar candidates (DISCOVERED -> PROPOSED -> INTAKE_APPROVED).

* Only a PROPOSE_INTAKE record can be staged.
* Approval needs an ``ApprovalAuthority``-verified token from a reviewer who is NOT the proposer. A caller-asserted
  approval, a missing authority or a bad token is refused (fail closed).
* INTAKE_APPROVED means "allowed to enter intake and be benchmarked". It is NOT an activation: discovery and
  approval never grant execution permission, install anything or change a registry.
"""
from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Any, Mapping

from ..plan_lifecycle import ApprovalAuthority
from .records import RadarRecordError, RadarStore

PLAN_PREFIX = "radar-intake:"
NEXT_STEP = ("INTAKE_APPROVED only admits the candidate to intake. Activation still requires an A/B benchmark, an independent "
             "activation review and a separate registry change; none of that has happened.")


class ApprovalError(RadarRecordError):
    pass


def _ident(value: Any) -> str:
    s = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    if not s or len(s) > 128 or any(unicodedata.category(c).startswith("C") for c in s):
        raise ApprovalError("invalid actor identity")
    return s


def approval_payload(record: Mapping[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(plan_id, task, evidence) that a reviewer signs with ``ApprovalAuthority.sign``. Binds the record content hash,
    so any change to the record after review invalidates the token."""
    return (PLAN_PREFIX + str(record["id"]),
            {"id": "intake-" + str(record["id"]), "kind": "radar-intake", "record_id": record["id"], "content_hash": record["content_hash"],
             "source": record["source"]["id"], "version": record["version"]},
            {"record_content_hash": record["content_hash"]})


def stage(store: RadarStore, record_id: str, proposer: str, *, at: datetime | None = None) -> dict[str, Any]:
    rec = store.get(record_id)
    actor = _ident(proposer)
    if store.state(record_id) != "DISCOVERED":
        raise ApprovalError(f"record is {store.state(record_id)}, only DISCOVERED records can be staged")
    if rec["recommended_status"] != "PROPOSE_INTAKE":
        raise ApprovalError(f"only PROPOSE_INTAKE records can be staged (this one is {rec['recommended_status']}: "
                            f"{'; '.join(rec['recommendation_reasons'])})")
    return store.transition(record_id, "PROPOSED", actor, at=at, detail={"proposer": actor})


def approve(store: RadarStore, record_id: str, reviewer: str, token: Any, authority: ApprovalAuthority | None, *, at: datetime | None = None,
            reviewer_run: Any = None) -> dict[str, Any]:
    if not isinstance(authority, ApprovalAuthority):
        raise ApprovalError("approval UNVERIFIED: an ApprovalAuthority is required (caller-asserted approvals are rejected)")
    rec = store.get(record_id)
    who = _ident(reviewer)
    if store.state(record_id) != "PROPOSED":
        raise ApprovalError(f"record is {store.state(record_id)}, only PROPOSED records can be approved")
    proposer = next((t["actor"] for t in reversed(store.transitions(record_id)) if t["to"] == "PROPOSED"), None)
    if proposer is None or who == proposer:
        raise ApprovalError("reviewer must differ from the proposer (independent approval)")
    plan_id, task, evidence = approval_payload(rec)
    if not authority.verify_approval(token, plan_id, task, reviewer, evidence, reviewer_run):
        raise ApprovalError("approval UNVERIFIED: token (and reviewer-run record) does not verify for this reviewer and record content")
    return store.transition(record_id, "INTAKE_APPROVED", who, at=at, detail={"reviewer": who, "proposer": proposer, "activation": "NONE", "next": NEXT_STEP})


def reject(store: RadarStore, record_id: str, actor: str, reason: str, *, at: datetime | None = None) -> dict[str, Any]:
    if not str(reason or "").strip():
        raise ApprovalError("a rejection needs a reason")
    if store.state(record_id) not in ("DISCOVERED", "PROPOSED"):
        raise ApprovalError("only DISCOVERED or PROPOSED records can be rejected")
    return store.transition(record_id, "REJECTED", _ident(actor), at=at, detail={"reason": str(reason)[:500]})


def activation_gate(state: str, adoption: Mapping[str, Any] | None, variant: str) -> dict[str, Any]:
    """Pure check (no side effect, grants nothing): activation needs INTAKE_APPROVED AND a certifiable benchmark verdict
    ADOPT_ELIGIBLE for ``variant`` from ``benchmark_ab.evaluate_adoption``. Anything else is refused with reasons."""
    reasons: list[str] = []
    if state != "INTAKE_APPROVED":
        reasons.append(f"no approval record: state is {state}, not INTAKE_APPROVED")
    verdict = ((adoption or {}).get("verdicts") or {}).get(variant) if isinstance(adoption, Mapping) else None
    if not isinstance(verdict, Mapping):
        reasons.append("no benchmark record for this candidate")
    else:
        if verdict.get("verdict") != "ADOPT_ELIGIBLE":
            reasons.append(f"benchmark verdict is {verdict.get('verdict')}, not ADOPT_ELIGIBLE")
        if not (adoption or {}).get("certifiable"):
            reasons.append("benchmark is not certifiable")
    return {"allowed": not reasons, "reasons": reasons, "note": "a pass still needs an independent activation review and a separate registry change"}


# ---------------------------------------------------------------- activation (P1-M-07)
ACTIVATION_PREFIX = "radar-activation:"
DISPOSITION_OK = "APPROVED"
ACTIVATION_NOTE = ("ACTIVATION_APPROVED records the independent activation decision only. It installs nothing and changes no "
                   "registry; a separate reviewed registry change is still required.")


def _evidence_refs(evidence: Any) -> list[str]:
    if not isinstance(evidence, (list, tuple)) or not evidence:
        raise ApprovalError("activation needs evidence: at least one evidence reference")
    refs = [str(e).strip() for e in evidence]
    if any(not r or len(r) > 500 for r in refs):
        raise ApprovalError("activation evidence references must be non-empty strings (max 500 chars)")
    return refs


def activation_payload(record: Mapping[str, Any], variant: str, evidence: Any, license_disposition: str,
                       security_disposition: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(plan_id, task, evidence) a reviewer signs to approve ACTIVATION. Binds record content hash, variant, evidence
    references and both dispositions, so changing any of them after review invalidates the token."""
    import hashlib
    refs = _evidence_refs(evidence)
    ev_hash = hashlib.sha256("\n".join(sorted(refs)).encode("utf-8")).hexdigest()
    return (ACTIVATION_PREFIX + str(record["id"]),
            {"id": "activate-" + str(record["id"]), "kind": "radar-activation", "record_id": record["id"],
             "content_hash": record["content_hash"], "variant": str(variant), "license_disposition": str(license_disposition),
             "security_disposition": str(security_disposition), "evidence_hash": ev_hash},
            {"record_content_hash": record["content_hash"], "evidence_hash": ev_hash})


def activate(store: RadarStore, record_id: str, reviewer: str, token: Any, authority: ApprovalAuthority | None, *,
             adoption: Mapping[str, Any] | None, variant: str, evidence: Any, license_disposition: str,
             security_disposition: str, at: datetime | None = None, reviewer_run: Any = None) -> dict[str, Any]:
    """The ONLY activation path. Fail closed unless ALL hold: INTAKE_APPROVED + certifiable ADOPT_ELIGIBLE benchmark verdict
    (``activation_gate``), reviewer != proposer, evidence references, an APPROVED license disposition and an APPROVED security
    disposition, and an ``ApprovalAuthority``-verified token over ``activation_payload``."""
    if not isinstance(authority, ApprovalAuthority):
        raise ApprovalError("activation UNVERIFIED: an ApprovalAuthority is required (caller-asserted approvals are rejected)")
    rec = store.get(record_id)
    who = _ident(reviewer)
    gate = activation_gate(store.state(record_id), adoption, variant)
    if not gate["allowed"]:
        raise ApprovalError("activation gate refused: " + "; ".join(gate["reasons"]))
    proposer = next((t["actor"] for t in reversed(store.transitions(record_id)) if t["to"] == "PROPOSED"), None)
    if proposer is None or who == proposer:
        raise ApprovalError("activation reviewer must differ from the proposer (independent review)")
    refs = _evidence_refs(evidence)
    if str(license_disposition) != DISPOSITION_OK or rec["license"]["status"] != "KNOWN":
        raise ApprovalError("license disposition must be APPROVED and the recorded licence status KNOWN")
    if str(security_disposition) != DISPOSITION_OK:
        raise ApprovalError("security disposition must be APPROVED")
    plan_id, task, ev = activation_payload(rec, variant, refs, license_disposition, security_disposition)
    if not authority.verify_approval(token, plan_id, task, reviewer, ev, reviewer_run):
        raise ApprovalError("activation UNVERIFIED: token does not verify for this reviewer and activation payload")
    return store.transition(record_id, "ACTIVATION_APPROVED", who, at=at,
                            detail={"reviewer": who, "proposer": proposer, "variant": str(variant), "evidence": refs,
                                    "license_disposition": DISPOSITION_OK, "security_disposition": DISPOSITION_OK,
                                    "registry_change": "NONE", "next": ACTIVATION_NOTE})
