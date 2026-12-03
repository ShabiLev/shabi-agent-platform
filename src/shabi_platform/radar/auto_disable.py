"""Auto-disable rule (P1-Q-07): "if a candidate worsens quality, disable it and report".

``benchmark_ab.evaluate_adoption`` only RECOMMENDS (``recommended_action == "DISABLED_RECOMMENDED"``). This module is the code path
that ACTS on it: ``auto_disable`` appends a ``CANDIDATE_DISABLED`` transition to the hash-chained radar store, after which
``activation_gate`` refuses the record (it requires INTAKE_APPROVED) so the candidate cannot be activated or stay activated. The rule
needs no reviewer token because it only ever REMOVES capability; re-enabling is impossible from this state (a new record and a fresh
approval chain are required), so the rule can never be used to grant anything.
"""
from __future__ import annotations

from typing import Any, Mapping

from .records import RadarRecordError, RadarStore

ACTOR = "auto-disable-rule"
DISABLEABLE_STATES = ("PROPOSED", "INTAKE_APPROVED", "ACTIVATION_APPROVED")
DISABLED = "CANDIDATE_DISABLED"


def auto_disable(store: RadarStore, record_id: str, adoption: Mapping[str, Any] | None, variant: str) -> dict[str, Any]:
    """Flip ``record_id`` to CANDIDATE_DISABLED when the benchmark evaluation recommends it for ``variant``.

    Returns ``{"disabled": bool, "reason": str, "entry": <transition or None>}``. No recommendation, an unknown variant, a record that is
    not in a disableable state, or an already disabled record is a no-op that explains why (never an exception for the benign cases)."""
    state = store.state(record_id)  # raises RadarRecordError for an unknown record
    verdict = ((adoption or {}).get("verdicts") or {}).get(variant) if isinstance(adoption, Mapping) else None
    if not isinstance(verdict, Mapping):
        return {"disabled": False, "reason": "no benchmark verdict for this variant", "entry": None}
    if state == DISABLED:
        return {"disabled": False, "reason": "already disabled", "entry": None}
    if verdict.get("recommended_action") != "DISABLED_RECOMMENDED":
        return {"disabled": False, "reason": "benchmark does not recommend disabling (quality not worse)", "entry": None}
    if state not in DISABLEABLE_STATES:
        return {"disabled": False, "reason": f"record is {state}; only {', '.join(DISABLEABLE_STATES)} can be disabled", "entry": None}
    reasons = [str(r) for r in (verdict.get("reasons") or [])][:10]
    entry = store.transition(record_id, DISABLED, ACTOR, detail={"variant": str(variant), "reasons": reasons, "from_state": state,
                                                                "report": "candidate worsened quality versus BASELINE and was disabled"})
    return {"disabled": True, "reason": "; ".join(reasons), "entry": entry}


def is_disabled(store: RadarStore, record_id: str) -> bool:
    try:
        return store.state(record_id) == DISABLED
    except RadarRecordError:
        return False
