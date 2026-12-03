"""Runtime budget enforcement hook (P1-I-03): deny + record, and budget inheritance for delegated briefs.

``observability/context_loading`` checks the budget at PLAN time only. ``RuntimeBudget`` is the runtime counterpart: every
charge (a tool call, an action, tokens, seconds) is checked against what remains; a charge that would exceed it is DENIED
(nothing is consumed) and every decision, allow or deny, is RECORDED (``decisions`` and the optional ``record`` callback, so a
caller can append it to its own ledger). A child budget (``child``) is carved out of the parent's remaining amount and the
parent is charged for it up front, so delegated work can never spend more than its parent had left.

Counting is by what the caller reports: this module does not measure tokens or time itself (no gateway exists in this
repository); it enforces the declared numbers on the paths that call it (``Dispatcher`` and any tool-call wrapper)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from .common import EngineeringError

#: budget keys this module understands (the same names ``build_brief`` and the routing budget use)
KEYS = ("max_tokens_per_task", "max_actions", "timeout_seconds")


class BudgetError(EngineeringError):
    pass


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


class RuntimeBudget:
    def __init__(self, limits: Mapping[str, Any], *, record: Callable[[dict], None] | None = None, name: str = "root"):
        bad = {k: v for k, v in dict(limits or {}).items() if k in KEYS and not _num(v)}
        if bad:
            raise BudgetError(f"budget limits must be non-negative numbers: {sorted(bad)}")
        self.limits = {k: limits[k] for k in KEYS if k in (limits or {})}
        self.spent = {k: 0 for k in self.limits}
        self.name = name
        self.decisions: list[dict] = []
        self._record = record

    def remaining(self, key: str):
        if key not in self.limits:
            return None
        return self.limits[key] - self.spent[key]

    def _decide(self, decision: str, key: str, amount: Any, subject: str | None, reason: str) -> dict:
        d = {"budget": self.name, "decision": decision, "key": key, "amount": amount, "subject": subject, "reason": reason,
             "remaining_after": self.remaining(key)}
        self.decisions.append(d)
        if self._record is not None:
            self._record(dict(d))
        return d

    def charge(self, key: str, amount: Any, *, subject: str | None = None) -> dict:
        """ALLOW and consume, or DENY and consume nothing. An unknown key, a malformed amount or an exhausted budget is DENIED
        (a limit that was never declared cannot be silently skipped when the caller asks for it by name)."""
        if key not in self.limits:
            return self._decide("DENY", key, amount, subject, f"no {key} limit is declared for this budget: denied (fail closed)")
        if not _num(amount):
            return self._decide("DENY", key, amount, subject, "amount must be a non-negative number")
        if amount > self.remaining(key):
            return self._decide("DENY", key, amount, subject,
                                f"{key}: requested {amount} exceeds the {self.remaining(key)} remaining of {self.limits[key]}")
        self.spent[key] += amount
        return self._decide("ALLOW", key, amount, subject, "within budget")

    def hook(self) -> Callable[[Mapping[str, Any]], dict]:
        """A tool-call hook: ``hook({"key": "max_actions", "amount": 1, "subject": "tool:x"})`` -> decision dict. Callers act on
        DENY exactly like a lifecycle-hook DENY."""
        return lambda event: self.charge(str(event.get("key")), event.get("amount", 1), subject=event.get("subject"))

    def child(self, requested: Mapping[str, Any], *, name: str) -> "RuntimeBudget":
        """Carve a child budget out of what remains. Each requested limit is capped at the parent's remaining amount and the
        parent is charged for it now. A limit the parent does not declare is not inherited (the child gets only declared ones)."""
        granted: dict[str, Any] = {}
        for k in KEYS:
            if k not in self.limits:
                continue
            want = requested.get(k, self.remaining(k))
            want = want if _num(want) else 0
            grant = min(want, self.remaining(k))
            if self.charge(k, grant, subject=f"child:{name}")["decision"] == "ALLOW":
                granted[k] = grant
        return RuntimeBudget(granted, record=self._record, name=name)

    def snapshot(self) -> dict:
        return {"budget": self.name, "limits": dict(self.limits), "spent": dict(self.spent),
                "remaining": {k: self.remaining(k) for k in self.limits}, "denied": sum(d["decision"] == "DENY" for d in self.decisions)}
