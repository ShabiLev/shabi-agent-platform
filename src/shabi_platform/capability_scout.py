"""External capability gap analysis (scout). Candidate-only: never activates anything.

Provenance: ported from PR #3 (commit 5178351, ``governance.capability_gap``) as a new module and
hardened: an unknown license always wins (BLOCK_LICENSE) before duplicate detection, an item with no
detected capabilities is NEEDS_REVIEW (not NEW_SKILL_CANDIDATE), and malformed input fails closed.
"""
from __future__ import annotations

from typing import Any

_BAD_LICENSES = {None, "", "UNKNOWN", "NOASSERTION", "unknown"}


def capability_gap(upstream: dict[str, Any], existing: dict[str, set[str]]) -> dict[str, Any]:
    if not isinstance(upstream, dict) or not isinstance(existing, dict):
        return {"recommendation": "NEEDS_REVIEW", "activation": "CANDIDATE_ONLY",
                "reason": "malformed input fails closed"}
    caps = upstream.get("detected_capabilities")
    capabilities = set(caps) if isinstance(caps, (list, set, tuple)) and all(isinstance(c, str) for c in caps) else set()
    matches = {k: sorted(capabilities & set(v)) for k, v in existing.items() if capabilities & set(v)}
    covered = set().union(*(set(v) for v in matches.values())) if matches else set()
    overlap = len(covered) / len(capabilities) if capabilities else 0.0
    if upstream.get("license") in _BAD_LICENSES:
        recommendation = "BLOCK_LICENSE"
    elif not capabilities:
        recommendation = "NEEDS_REVIEW"
    elif overlap == 1:
        recommendation = "IGNORE_DUPLICATE"
    elif matches:
        recommendation = "EXTEND_EXISTING"
    else:
        recommendation = "NEW_SKILL_CANDIDATE"
    return {**upstream, "existing_shabi_matches": matches, "overlap_score": round(overlap, 4),
            "novel_capabilities": sorted(capabilities - covered),
            "conflicts": upstream.get("conflicts") or [], "recommendation": recommendation,
            "activation": "CANDIDATE_ONLY"}
