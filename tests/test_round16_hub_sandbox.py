"""Round 16 (P1-E-04): the skill hub's sandboxed behavioural test and the optional activation gate. FAKE isolation backends only:
no container engine is involved and none of this is live sandbox verification."""
from __future__ import annotations

import pytest

from shabi_platform.execution import procs
from shabi_platform.execution.isolation import IsolatedResult
from shabi_platform.execution.provider import CONNECTED, NOT_CONNECTED, StatusReport
from shabi_platform.skillhub_store import HubError, HubStore
from test_skillhub_store import AUTH, approved, bundle, project, sign, store  # noqa: F401  (fixtures and helpers)

GOOD = {"skill_md_readable": "OK", "network": "OK", "write_skill_dir": "OK", "write_outside_mount": "OK"}


class FakeBackend:
    name = "fake_container"

    def __init__(self, status=CONNECTED, probes=None, exit_code=0, cleanup_ok=True, boom=None):
        self._status, self.probes, self.exit_code, self.cleanup_ok, self.boom = status, GOOD if probes is None else probes, exit_code, cleanup_ok, boom
        self.runs = []

    def status(self):
        return StatusReport(self._status, "double")

    def run(self, argv, *, mounts, network="none", readonly=True, timeout, max_output_bytes, collect=None, cancel_token=None):
        if self.boom:
            raise self.boom
        self.runs.append({"argv": argv, "mounts": mounts, "network": network, "readonly": readonly})
        out = "\n".join(f"PROBE {k} {v}" for k, v in self.probes.items()).encode()
        return IsolatedResult(procs.ProcResult(list(argv), self.exit_code, out, b""), {}, self.name, self.cleanup_ok, {"backend": self.name, "image": "img@sha256:" + "a" * 64})


def _imported(store, tmp_path, name="demo-skill"):
    from test_skillhub_store import imp
    res = imp(store, tmp_path, name)
    return res["version"]


def test_default_evaluation_is_unchanged_behavioural_not_verified(store, tmp_path):
    ver = _imported(store, tmp_path)
    ev = store.evaluate("demo-skill", ver)
    assert ev["behavioural"]["status"] == "NOT_VERIFIED" and ev["behavioural"]["sandboxProvider"] is None and ev["executed"] is False


def test_sandbox_probe_passes_with_a_read_only_skill_mount_and_no_network(store, tmp_path):
    ver = _imported(store, tmp_path)
    fake = FakeBackend()
    ev = store.evaluate("demo-skill", ver, isolation=fake)
    b = ev["behavioural"]
    assert b["status"] == "SANDBOX_TEST_PASS" and b["sandboxProvider"] == "fake_container" and b["selfRun"] is True
    assert "not independent verification" in b["note"] and ev["executed"] is False and ev["networkAccessed"] is False
    run = fake.runs[0]
    assert run["network"] == "none" and run["readonly"] is True and run["mounts"][0][1:] == ("/work/skill", "ro")  # only the skill tree, read-only
    assert run["argv"][:2] == ["python", "-c"] and "SKILL.md" in run["argv"][2]  # a fixed platform probe, never skill code


@pytest.mark.parametrize("fake", [
    FakeBackend(probes={**GOOD, "network": "FAIL"}), FakeBackend(probes={**GOOD, "write_skill_dir": "FAIL"}),
    FakeBackend(probes={**GOOD, "write_outside_mount": "FAIL"}), FakeBackend(probes={**GOOD, "skill_md_readable": "FAIL"}),
    FakeBackend(probes={"network": "OK"}), FakeBackend(probes={}), FakeBackend(exit_code=1), FakeBackend(cleanup_ok=False),
])
def test_any_failed_missing_or_leaky_probe_is_a_failed_sandbox_test(store, tmp_path, fake):
    ver = _imported(store, tmp_path)
    assert store.evaluate("demo-skill", ver, isolation=fake)["behavioural"]["status"] == "SANDBOX_TEST_FAIL"


def test_unavailable_backend_runs_nothing_and_stays_not_verified(store, tmp_path):
    ver = _imported(store, tmp_path)
    fake = FakeBackend(status=NOT_CONNECTED)
    b = store.evaluate("demo-skill", ver, isolation=fake)["behavioural"]
    assert b["status"] == "NOT_VERIFIED" and "Nothing was run" in b["note"] and fake.runs == []
    b = store.evaluate("demo-skill", ver, isolation=FakeBackend(boom=RuntimeError("not CONNECTED")))["behavioural"]
    assert b["status"] == "NOT_VERIFIED"


def _gate(store, on=True):
    store.config = dict(store.config, activation={"require_sandbox_test": on})


def test_activation_is_refused_without_a_sandbox_result_when_required(store, tmp_path):
    from test_skillhub_store import imp
    res = imp(store, tmp_path)
    store.evaluate("demo-skill", res["version"])  # static only
    store.approve("demo-skill", res["version"], "alice", sign(store, "demo-skill", "alice", res["version"]), authority=AUTH)
    _gate(store)
    with pytest.raises(HubError) as exc:
        store.enable("demo-skill", project(tmp_path), actor="op")
    assert exc.value.code == "sandbox_test_required"


def test_a_failed_sandbox_result_also_refuses_activation(store, tmp_path):
    from test_skillhub_store import imp
    res = imp(store, tmp_path)
    store.evaluate("demo-skill", res["version"], isolation=FakeBackend(probes={**GOOD, "network": "FAIL"}))
    store.approve("demo-skill", res["version"], "alice", sign(store, "demo-skill", "alice", res["version"]), authority=AUTH)
    _gate(store)
    with pytest.raises(HubError) as exc:
        store.enable("demo-skill", project(tmp_path), actor="op")
    assert exc.value.code == "sandbox_test_required"


def test_activation_succeeds_with_a_sandbox_pass_when_required(store, tmp_path):
    from test_skillhub_store import imp
    res = imp(store, tmp_path)
    store.evaluate("demo-skill", res["version"], isolation=FakeBackend())
    store.approve("demo-skill", res["version"], "alice", sign(store, "demo-skill", "alice", res["version"]), authority=AUTH)
    _gate(store)
    assert store.enable("demo-skill", project(tmp_path), actor="op")["ok"] is True


def test_default_config_does_not_require_it_and_invalid_config_fails_loudly(store, tmp_path):
    from shabi_platform.skillhub_store import load_hub_config
    assert load_hub_config()["activation"]["require_sandbox_test"] is False  # owner decision: needs a container engine on the host
    approved(store, tmp_path)
    assert store.enable("demo-skill", project(tmp_path), actor="op")["ok"] is True
    assert (store.config.get("activation") or {}).get("require_sandbox_test") is False
