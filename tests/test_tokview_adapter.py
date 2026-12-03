from __future__ import annotations

import copy

import pytest

from shabi_platform import tokview_adapter as tv


def test_shipped_config_satisfies_every_listed_default():
    assert tv.validate_config(tv.load_config()) == []


@pytest.mark.parametrize("path,value,fragment", [
    (("network", "bind_host"), ".".join(["0"] * 4), "loopback"), (("network", "remote_access"), True, "remote_access"),
    (("capture", "prompts"), True, "capture"), (("capture", "responses"), True, "capture"),
    (("storage", "retention_days"), 0, "retention_days"), (("storage", "retention_days"), 365, "retention_days"),
    (("storage", "retention_days"), None, "retention_days"), (("telemetry", "enabled"), True, "telemetry"),
    (("secrets", "persist_provider_keys"), True, "persist_provider_keys"), (("enabled",), True, "enabled"),
    (("trust_tier",), "VERIFIED", "EXPERIMENTAL"), (("failure", "on_unavailable"), "abort", "degrade"),
])
def test_each_loosened_default_is_rejected(path, value, fragment):
    cfg = copy.deepcopy(tv.load_config())
    node = cfg
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = value
    assert any(fragment in problem for problem in tv.validate_config(cfg))


def test_missing_sections_and_non_mapping_fail_closed():
    assert tv.validate_config({}) and tv.validate_config("x") and tv.validate_config(None)


def test_tokview_failure_does_not_propagate():
    def boom():
        raise ConnectionRefusedError("proxy down")
    res = tv.isolated(boom)
    assert res["status"] == "UNAVAILABLE" and "ConnectionRefusedError" in res["reason"]
    assert tv.isolated(lambda: 7) == {"status": "OK", "value": 7}
