"""Deterministic Lifecycle Hooks Engine.

Evaluates a runtime event against configured rules (``hooks/registry.yaml``
plus its category files) and returns exactly one decision. This is
enforcement, not an advisory prompt: a caller is expected to act on DENY and
REQUIRE_* the same way regardless of which agent or session produced the
event. See ``hooks/registry.yaml`` for which events are wired to a real
automatic trigger today versus evaluable only on explicit request.
"""
from __future__ import annotations

ACTIONS = ["ALLOW", "DENY", "WARN", "REQUIRE_APPROVAL", "REQUIRE_EVIDENCE", "RUN_CHECK"]
BLOCKING_ACTIONS = {"DENY", "REQUIRE_APPROVAL", "REQUIRE_EVIDENCE", "RUN_CHECK"}

# Most restrictive first: when multiple rules match the same event, the most
# restrictive action wins, never the first or last rule evaluated.
_PRIORITY = {action: index for index, action in enumerate(
    ["DENY", "REQUIRE_APPROVAL", "REQUIRE_EVIDENCE", "RUN_CHECK", "WARN", "ALLOW"]
)}


def _condition_matches(condition: dict, context: dict) -> bool:
    for field, expected in (condition or {}).items():
        actual = context.get(field)
        if isinstance(expected, dict):
            if "in" in expected and actual not in expected["in"]:
                return False
            if "equals" in expected and actual != expected["equals"]:
                return False
            if "truthy" in expected and bool(actual) != expected["truthy"]:
                return False
        elif actual != expected:
            return False
    return True


def evaluate(event: str, context: dict, lifecycle_hooks: dict) -> dict:
    """Return {"event", "action", "matched_rules", "messages"} for one event.

    ``lifecycle_hooks`` is ``bundle.lifecycle_hooks`` as loaded by the
    registry: ``{"events": [...], "default_action": "ALLOW", "rules": [...]}``.
    """
    candidates = [rule for rule in (lifecycle_hooks.get("rules") or []) if rule.get("event") == event]
    matched = [rule for rule in candidates if _condition_matches(rule.get("when") or {}, context)]
    if not matched:
        return {
            "event": event,
            "action": lifecycle_hooks.get("default_action", "ALLOW"),
            "matched_rules": [],
            "messages": [],
        }
    matched.sort(key=lambda rule: _PRIORITY.get(rule.get("action"), len(_PRIORITY)))
    winning_action = matched[0]["action"]
    winners = [rule for rule in matched if rule.get("action") == winning_action]
    return {
        "event": event,
        "action": winning_action,
        "matched_rules": [rule["id"] for rule in winners],
        "messages": [rule.get("message", "") for rule in winners],
    }
