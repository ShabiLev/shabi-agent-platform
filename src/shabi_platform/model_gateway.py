"""Provider-neutral model-gateway adapter contract. No vendor code and no network I/O live here: an adapter
(a gateway product, a direct provider client, a test double) implements ``GatewayAdapter`` OUTSIDE core.

Shabi owns policy (``context_policy.model_policy_decision``). An adapter only executes an already-allowed request
and reports what actually served it; until it does, ``actual_model_verified`` stays False."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping


class GatewayAdapter(ABC):
    """Contract for a gateway adapter. Implementations must never widen a policy decision."""

    @abstractmethod
    def status(self) -> str:
        """``CONNECTED`` or ``NOT_CONNECTED`` (never assumed)."""

    @abstractmethod
    def complete(self, request: Mapping[str, Any], decision: Mapping[str, Any]) -> dict[str, Any]:
        """Run one request that ``decision`` ALLOWed. Return ``{requested_model, actual_model, actual_provider,
        fallback_used, usage}``; a missing actual model/provider means the result is NOT_VERIFIED."""


class NotConnectedGateway(GatewayAdapter):
    """The default: nothing is contacted."""

    def status(self) -> str:
        return "NOT_CONNECTED"

    def complete(self, request: Mapping[str, Any], decision: Mapping[str, Any]) -> dict[str, Any]:
        return {"status": "NOT_CONNECTED", "actual_model_verified": False}


def verified(result: Mapping[str, Any]) -> bool:
    """A served model counts as verified only when the adapter reported both the actual model and provider."""
    return bool(result.get("actual_model")) and bool(result.get("actual_provider")) and result.get("status") != "NOT_CONNECTED"
