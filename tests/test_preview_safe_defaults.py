"""PUBLIC_PREVIEW safe-default guard: the SHIPPED configuration must keep every risky, unverified or infrastructure-dependent capability off.

These assert the shipped config files, not behaviour: a later edit that enables a provider, an isolation backend, a gateway endpoint, a trusted signer or a
pinned native reviewer must fail here and be a deliberate, reviewed change.
"""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _y(rel):
    return yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))


def test_only_the_deterministic_local_runner_is_enabled_and_no_provider_may_spend():
    providers = _y("config/execution.yaml")["providers"]
    enabled = sorted(k for k, v in providers.items() if v.get("enabled"))
    assert enabled == ["local_command"], enabled
    assert providers["local_command"]["kind"] == "deterministic-reference"
    for name, spec in providers.items():
        assert not spec.get("allow_paid_model_usage", False), name


def test_no_isolation_backend_is_enabled_or_pre_pinned():
    for name, spec in _y("config/execution.yaml")["isolation"].items():
        assert spec["enabled"] is False, name
        assert spec.get("image") in (None, ""), f"{name}: an image must be operator-supplied"


def test_model_gateway_is_fully_disabled_with_no_endpoint():
    for name, spec in _y("config/model-gateway.yaml")["providers"].items():
        assert spec["enabled"] is False, name
        assert not spec.get("base_url") and not spec.get("allowed_hosts") and not spec.get("models"), name
        assert spec.get("allow_loopback") is False, name


def test_compression_defaults_off_and_critical_evidence_always_bypasses():
    c = _y("config/governance.yaml")["compression"]
    assert c["default_mode"] == "off"
    must_bypass = {"user_instruction", "policy", "code_under_review", "security_evidence", "release_evidence", "test_failure", "stack_trace",
                   "secret", "hash_or_signature", "sql_validation_count", "financial_reconciliation", "destructive_preview"}
    assert must_bypass <= set(c["bypass_classes"])
    assert not (set(c["allowed_classes"]) & set(c["bypass_classes"]))


def test_skill_hub_trusts_nobody_by_default_and_is_offline():
    h = _y("config/skillhub.yaml")
    assert h["signing"]["trusted_signers"] == []
    assert h["catalog"]["offline"] is True
    assert h["collision_rules"]["trusted_namespaces"] == []


def test_no_native_reviewer_is_pinned_so_nothing_can_read_as_live_verified():
    assert _y("config/native-reviewers.yaml")["reviewers"] == []


def test_external_tools_are_never_auto_installed_or_enabled_by_default():
    reg = (ROOT / "tools" / "registry.yaml").read_text(encoding="utf-8").lower()
    assert "auto_install: true" not in reg and "autoinstall: true" not in reg
    tpl = _y("templates/project.yaml")
    assert not (tpl.get("tools") or {}).get("enabledChecks")


def test_host_launching_introspection_requires_an_explicit_flag():
    cli = (ROOT / "src" / "shabi_platform" / "cli.py").read_text(encoding="utf-8")
    assert "--allow-host-execution" in cli and "allow_host_execution" in cli


def test_budget_ceiling_is_finite_and_small():
    b = _y("config/model-gateway.yaml")["budget"]
    assert 0 < b["max_cost_usd"] <= 5.0 and b["max_requests"] <= 20
