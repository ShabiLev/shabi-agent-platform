"""v0.4.0 closure (round-10 finding): every branch of tool_runtime.execution_gate_detail, including the BLOCKED tiers.

Each test fails if the corresponding branch is removed (the function would then return None / a different state)."""
import pytest

from shabi_platform import tool_runtime as tr
from shabi_platform.governance import load_governance_config, tool_fingerprint


def _tool(tier="COMMUNITY", status="NOT_VERIFIED", **gov):
    d = {"id": "t1", "governance": {"trust_tier": tier, "verification_status": status, **gov}}
    return d


TIERS = load_governance_config()["trust_tiers"]["order"]
NON_CORE = [t for t in TIERS if t not in ("BLOCKED", "CORE")]


def test_malformed_definition_is_blocked():
    assert tr.execution_gate_detail("nope")[0] == tr.GATE_BLOCKED
    assert tr.execution_gate_detail({"id": "t", "governance": "x"}) == (tr.GATE_BLOCKED, "malformed governance block: commands are not executed")


def test_blocked_tier_is_blocked_even_when_enabled_and_verified():
    d = _tool("BLOCKED", "VERIFIED")
    d["governance"]["fingerprint"] = tool_fingerprint(d)
    state, why = tr.execution_gate_detail(d, {"t1"}, "verify")
    assert state == tr.GATE_BLOCKED and "BLOCKED" in why


def test_unknown_tier_is_blocked():
    state, why = tr.execution_gate_detail(_tool("MADE_UP_TIER"), {"t1"})
    assert state == tr.GATE_BLOCKED and "unknown trust tier" in why


def test_stale_fingerprint_is_blocked_for_core_and_non_core():
    for tier in ("CORE", NON_CORE[0]):
        d = _tool(tier, "VERIFIED", fingerprint="0" * 64)
        state, why = tr.execution_gate_detail(d, {"t1"})
        assert state == tr.GATE_BLOCKED and "STALE" in why, tier


@pytest.mark.parametrize("enabled", [None, set(), {"other"}, ["t1"]])
def test_governed_tool_not_enabled_is_blocked(enabled):
    for tier in NON_CORE:
        state, why = tr.execution_gate_detail(_tool(tier), enabled)
        assert state == tr.GATE_BLOCKED and "not enabled" in why, tier


def test_enabled_but_not_verified_is_not_verified_state_until_verify_purpose():
    d = _tool(NON_CORE[0])
    state, why = tr.execution_gate_detail(d, {"t1"})
    assert state == tr.GATE_NOT_VERIFIED and "until verified" in why
    assert tr.execution_gate_detail(d, {"t1"}, "verify") is None  # the verify action may probe an enabled, unverified tool


def test_enabled_verified_governed_tool_may_run():
    d = _tool(NON_CORE[0], "VERIFIED")
    d["governance"]["fingerprint"] = tool_fingerprint(d)
    assert tr.execution_gate_detail(d, {"t1"}) is None


def test_core_tier_is_grandfathered_and_legacy_definition_is_not_gated():
    assert tr.execution_gate_detail(_tool("CORE")) is None
    assert tr.execution_gate_detail({"id": "legacy"}) is None


def test_gate_reason_form_and_inspect_tool_reports_blocked_state():
    assert tr.execution_gate(_tool("BLOCKED")) and tr.execution_gate(_tool("CORE")) is None
    rep = tr.inspect_tool(_tool("BLOCKED"), {"t1"})
    assert rep["state"] == tr.GATE_BLOCKED and rep["checks"]["permissions"] == tr.CHECK_FAIL and rep["command"] is None
    rep2 = tr.inspect_tool(_tool(NON_CORE[0]), {"t1"})
    assert rep2["state"] == tr.GATE_NOT_VERIFIED and rep2["checks"]["permissions"] == tr.CHECK_NA
