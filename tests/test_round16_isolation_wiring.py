"""Round 16: container isolation is wired into `shabi run` (explicit selection, fail-closed, pinned image, constrained create argv,
controlled mounts, data-classification gate, cancellation, cleanup reporting, honest states). FAKE ENGINES ONLY: nothing here contacts
a real container engine and none of it is live isolation verification."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shabi_platform import cli, plan_lifecycle as pl
from shabi_platform.execution import isolation as iso, procs
from shabi_platform.execution.isolation import ContainerBackend, IsolatedResult, build_isolation, validate_live
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import CONNECTED, NOT_CONNECTED, NOT_VERIFIED, StatusReport, load_execution_config
from shabi_platform.execution.runner import BLOCKED_BY_POLICY, EXECUTED_ISOLATED_SELF_REPORTED, EXECUTED_VERIFIED, execute_plan
from execution_fixtures import make_repo, needs_git, red_green_plan
from test_execution_isolation import AttestingIsolation

PIN = "img@sha256:" + "a" * 64


def _spec(**over):
    spec = {"kind": "container", "enabled": True, "binary": sys.executable, "version_argv": ["-c", "print('Docker version 99')"],
            "info_argv": ["-c", "pass"], "image_inspect_argv": ["-c", "pass"], "image": PIN, "pids_limit": 64, "memory": "512m", "cpus": "1"}
    spec.update(over)
    return {"isolation": {"fake": spec}}


# ------------------------------------------------------------------ status ladder / discovery
def test_unpinned_image_is_refused_even_when_the_engine_is_fine():
    st = build_isolation("fake", _spec(image="img:latest")).status()
    assert st.status == NOT_VERIFIED and "digest" in st.reason
    assert build_isolation("fake", _spec(image="img@sha256:" + "a" * 63)).status().status == NOT_VERIFIED  # truncated digest
    assert build_isolation("fake", _spec(image=PIN)).status().status == CONNECTED
    assert build_isolation("fake", _spec(image="img:latest", require_digest_pin=False)).status().status == CONNECTED  # explicit operator opt-out only


def test_image_must_exist_locally_and_is_never_pulled():
    st = build_isolation("fake", _spec(image_inspect_argv=["-c", "raise SystemExit(1)"])).status()
    assert st.status == NOT_VERIFIED and "never pulls" in st.reason


def test_rootless_requirement_is_enforced_and_never_guessed():
    probe_yes = {"argv": ["-c", "print('true')"], "expect_contains": "true"}
    probe_no = {"argv": ["-c", "print('false')"], "expect_contains": "true"}
    assert build_isolation("fake", _spec(require_rootless=True, rootless_probe=probe_yes)).status().status == CONNECTED
    assert build_isolation("fake", _spec(require_rootless=True, rootless_probe=probe_no)).status().status == NOT_VERIFIED
    assert build_isolation("fake", _spec(require_rootless=True)).status().status == NOT_VERIFIED  # no probe: unknown is not rootless
    d = build_isolation("fake", _spec(rootless_probe=probe_no)).discover()
    assert d["rootless"] is False and d["status"] == CONNECTED


def test_discovery_reports_facts_and_never_claims_live_validation():
    d = build_isolation("fake", _spec()).discover()
    assert d["status"] == CONNECTED and d["image_digest_pinned"] is True and d["pull"] == "never" and d["live_validated"] is False
    assert d["limits"] == {"pids": 64, "memory": "512m", "cpus": "1", "user": "65534:65534"} and "SECRET" not in d["allowed_data_classifications"]
    shipped = build_isolation("container_podman", load_execution_config()).discover()
    assert shipped["status"] == NOT_CONNECTED and shipped["live_validated"] is False


def test_shipped_container_backends_are_disabled_digest_pinned_and_podman_requires_rootless():
    cfg = load_execution_config()["isolation"]
    assert cfg["container_podman"]["require_rootless"] is True and cfg["container_docker"]["image"] is None
    for spec in cfg.values():
        assert spec["enabled"] is False and spec.get("require_digest_pin", True) is True


# ------------------------------------------------------------------ create argv / mounts
def test_create_argv_has_no_pull_no_network_and_all_resource_limits():
    b = build_isolation("fake", _spec())
    argv = b.build_create_argv("/usr/bin/docker", "shabi-abc", ["{python}", "-m", "pytest"], mounts=[("/h", "/work", "rw")], network="none", readonly=True)
    j = " ".join(argv)
    for needle in ("--pull never", "--network none", "--cap-drop ALL", "no-new-privileges", "--pids-limit 64", "--memory 512m", "--memory-swap 512m",
                   "--cpus 1", "--user 65534:65534", "--read-only", "shabi.managed=1"):
        assert needle in j, needle
    assert argv[argv.index("--entrypoint") + 1] == ""  # the image's own entrypoint can never swallow or replace the argv
    assert argv[-4:] == ["python", "-m", "pytest"][-4:] or argv[-3:] == ["python", "-m", "pytest"]
    for bad in ("--privileged", "--network=host", "--pid", "--cap-add", "--device", "-v"):
        assert bad not in argv


def test_controlled_mounts_are_real_directories_under_work_only(tmp_path):
    d = tmp_path / "w"
    d.mkdir()
    (d / ".git").mkdir()
    out = ContainerBackend.controlled_mounts([(str(d), "/work", "rw")])
    assert out == [(str(d), "/work", "rw"), (str(d / ".git"), "/work/.git", "ro")]  # .git is re-mounted read-only
    with pytest.raises(ValueError):
        ContainerBackend.controlled_mounts([(str(d), "/etc", "rw")])
    with pytest.raises(ValueError):
        ContainerBackend.controlled_mounts([(str(tmp_path / "missing"), "/work", "rw")])
    with pytest.raises(ValueError):
        ContainerBackend.controlled_mounts([])
    with pytest.raises(ValueError):
        ContainerBackend.controlled_mounts([(str(d), "/work", "rw")] * 5)
    f = tmp_path / "file.txt"
    f.write_text("x")
    with pytest.raises(ValueError):
        ContainerBackend.controlled_mounts([(str(f), "/work", "ro")])  # a file is not a directory
    link = tmp_path / "link"
    try:
        os.symlink(d, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        ContainerBackend.controlled_mounts([(str(link), "/work", "rw")])


def _recording_run_bounded(calls, rm_exit=0, start_stdout=b"out"):
    def fake(argv, **kw):
        calls.append(list(argv))
        verb = argv[1] if len(argv) > 1 else ""
        if verb == "rm":
            return procs.ProcResult(list(argv), rm_exit, b"", b"")
        if verb == "start":
            return procs.ProcResult(list(argv), 0, start_stdout, b"")
        return procs.ProcResult(list(argv), 0, b"", b"")
    return fake


def _patch_engine(monkeypatch, calls, **kw):
    monkeypatch.setattr("shabi_platform.execution.isolation.procs.run_bounded", _recording_run_bounded(calls, **kw))
    monkeypatch.setattr(ContainerBackend, "status", lambda self: StatusReport(CONNECTED, "stub", {"version": "Docker 99", "rootless": True}))
    monkeypatch.setattr(ContainerBackend, "_binary", lambda self: "/usr/bin/fake-engine")


def test_run_mounts_work_git_read_only_and_records_evidence(monkeypatch, tmp_path):
    (tmp_path / ".git").mkdir()
    calls: list = []
    _patch_engine(monkeypatch, calls)
    r = build_isolation("fake", _spec()).run(["python", "-V"], mounts=[(str(tmp_path), "/work", "rw")], timeout=5, max_output_bytes=100)
    create = next(c for c in calls if c[1] == "create")
    mounts = [create[i + 1] for i, a in enumerate(create) if a == "--mount"]
    assert len(mounts) == 2 and mounts[1].endswith("target=/work/.git,readonly")
    assert r.cleanup_ok is True and r.evidence["image"] == PIN and r.evidence["network"] == "none" and r.evidence["live_validated"] is False
    assert r.evidence["engine_version"] == "Docker 99" and len(r.evidence["profile_sha256"]) == 64 and r.evidence["cleanup_ok"] is True


def test_cancelled_before_start_creates_nothing(monkeypatch, tmp_path):
    calls: list = []
    _patch_engine(monkeypatch, calls)

    class Tok:
        def is_set(self):
            return True
    r = build_isolation("fake", _spec()).run(["python", "-V"], mounts=[(str(tmp_path), "/work", "rw")], timeout=5, max_output_bytes=100, cancel_token=Tok())
    assert calls == [] and r.run.cancelled is True


def test_timeout_kills_and_container_is_removed(monkeypatch, tmp_path):
    calls: list = []

    def fake(argv, **kw):
        calls.append(list(argv))
        if argv[1] == "start":
            return procs.ProcResult(list(argv), None, b"", b"", timed_out=True)
        return procs.ProcResult(list(argv), 0, b"", b"")
    monkeypatch.setattr("shabi_platform.execution.isolation.procs.run_bounded", fake)
    monkeypatch.setattr(ContainerBackend, "status", lambda self: StatusReport(CONNECTED, "stub"))
    monkeypatch.setattr(ContainerBackend, "_binary", lambda self: "/usr/bin/fake-engine")
    r = build_isolation("fake", _spec()).run(["python", "-V"], mounts=[(str(tmp_path), "/work", "rw")], timeout=1, max_output_bytes=100)
    assert [c[1] for c in calls] == ["create", "start", "kill", "rm"] and r.run.timed_out and r.cleanup_ok


def test_failed_removal_is_retried_then_reported_not_hidden(monkeypatch, tmp_path):
    calls: list = []
    _patch_engine(monkeypatch, calls, rm_exit=1)
    r = build_isolation("fake", _spec()).run(["python", "-V"], mounts=[(str(tmp_path), "/work", "rw")], timeout=5, max_output_bytes=100)
    verbs = [c[1] for c in calls]
    assert verbs.count("rm") == 2 and verbs.count("kill") == 2 and r.cleanup_ok is False and r.evidence["cleanup_ok"] is False


def test_unavailable_backend_refuses_to_run(tmp_path):
    with pytest.raises(RuntimeError):
        build_isolation("fake", _spec(enabled=False)).run(["python"], mounts=[(str(tmp_path), "/work", "rw")], timeout=1, max_output_bytes=10)


# ------------------------------------------------------------------ the CLI path
def _plan_file(tmp_path, repo):
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    return f


def _ns(f, repo, state, **kw):
    base = dict(plan=str(f), execute=True, provider=None, repo=str(repo), state_dir=str(state), allow_paid_model_usage=False,
                accept_untrusted_code=True, isolation=None)
    base.update(kw)
    return NS(**base)


@needs_git
def test_cli_isolation_unavailable_fails_closed_and_runs_nothing(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo", trusted=False)
    rc = cli.cmd_run(_ns(_plan_file(tmp_path, repo), repo, tmp_path / "state", isolation="container_podman"))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["status"] == NOT_CONNECTED and out.get("ran") is False
    assert "Nothing was run" in out["message"]  # no host-side fallback


def test_cli_unknown_isolation_backend_is_an_error(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    f = tmp_path / "p.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    rc = cli.cmd_run(_ns(f, repo, tmp_path / "state", isolation="no-such-backend"))
    assert rc == 1 and "unknown isolation backend" in capsys.readouterr().out


def test_cli_passes_the_selected_backend_into_the_runner(tmp_path, capsys, monkeypatch):
    seen = {}

    def fake_execute(plan, provider, store, **kw):
        seen.update(kw)
        return {"status": "EXECUTED_ISOLATED_SELF_REPORTED", "ran": False}
    monkeypatch.setattr("shabi_platform.execution.runner.execute_plan", fake_execute)
    repo = tmp_path / "repo"
    repo.mkdir()
    f = tmp_path / "p.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    rc = cli.cmd_run(_ns(f, repo, tmp_path / "state", isolation="container_podman"))
    assert rc == 3 and getattr(seen["isolation"], "name", None) == "container_podman"  # exit 3 = ran but self-reported, never 0
    seen.clear()
    cli.cmd_run(_ns(f, repo, tmp_path / "state"))
    assert seen["isolation"] is None  # no flag, no backend


def test_cli_isolation_subcommands_status_and_validate(capsys):
    assert cli.cmd_isolation(NS(action="status", backend=None)) == 1  # nothing CONNECTED on this host
    rows = json.loads(capsys.readouterr().out)
    assert {r["backend"] for r in rows} == {"container_docker", "container_podman"} and all(r["live_validated"] is False for r in rows)
    assert cli.cmd_isolation(NS(action="validate", backend=None)) == 1  # explicit backend required
    assert "requires --backend" in capsys.readouterr().out
    assert cli.cmd_isolation(NS(action="validate", backend="container_podman")) == 1
    rec = json.loads(capsys.readouterr().out)
    assert rec["result"] == NOT_CONNECTED and rec["live_validated"] is False if "live_validated" in rec else rec["result"] == NOT_CONNECTED


# ------------------------------------------------------------------ runner policy
def _provider():
    return LocalCommandProvider("local_command", load_execution_config()["providers"]["local_command"])


@needs_git
def test_classification_not_allowed_in_backend_blocks_before_anything_runs(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)
    for cls in ("SECRET", "PRODUCTION_SENSITIVE"):
        res = execute_plan(red_green_plan(repo), _provider(), store, repo=repo, state_dir=tmp_path / "state", isolation=AttestingIsolation(),
                           classification=cls, accept_untrusted_code=True)
        assert res["status"] == BLOCKED_BY_POLICY and res["ran"] is False and "not allowed in isolation backend" in res["errors"][0]


@needs_git
def test_backend_without_a_classification_policy_fails_closed(tmp_path):
    class NoPolicy(AttestingIsolation):
        allowed_classifications = lambda self: ()  # noqa: E731
    repo = make_repo(tmp_path / "repo", trusted=False)
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)
    res = execute_plan(red_green_plan(repo), _provider(), store, repo=repo, state_dir=tmp_path / "state", isolation=NoPolicy(), accept_untrusted_code=True)
    assert res["status"] == BLOCKED_BY_POLICY


@needs_git
def test_agent_provider_with_isolation_is_refused_because_it_would_run_on_the_host(tmp_path):
    class AgentLike:
        name, kind = "agent_like", "cli-harness"

        def status(self):
            return StatusReport(CONNECTED, "double")
    repo = make_repo(tmp_path / "repo", trusted=False)
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)
    res = execute_plan(red_green_plan(repo), AgentLike(), store, repo=repo, state_dir=tmp_path / "state", isolation=AttestingIsolation(), accept_untrusted_code=True)
    assert res["status"] == BLOCKED_BY_POLICY and "not run inside an isolation backend" in res["errors"][0]


@needs_git
def test_isolated_run_is_never_verified_and_records_isolation_evidence(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)  # an untrusted repo: the container limits the host damage only; the result stays self-reported
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)

    class Evidenced(AttestingIsolation):
        def run(self, argv, **kw):
            r = super().run(argv, **kw)
            r.evidence = {"backend": self.name, "image": PIN, "live_validated": False, "cleanup_ok": True}
            return r
    res = execute_plan(red_green_plan(repo), _provider(), store, repo=repo, state_dir=tmp_path / "state", isolation=Evidenced(), accept_untrusted_code=True)
    assert res["status"] == EXECUTED_ISOLATED_SELF_REPORTED and res["status"] != EXECUTED_VERIFIED
    assert res["trust_summary"]["isolation"] == "fake_container"


@needs_git
def test_cleanup_failure_is_a_violation_not_a_pass(tmp_path):
    class Leaky(AttestingIsolation):
        def run(self, argv, **kw):
            r = super().run(argv, **kw)
            r.cleanup_ok = False
            return r
    repo = make_repo(tmp_path / "repo", trusted=False)
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)
    res = execute_plan(red_green_plan(repo), _provider(), store, repo=repo, state_dir=tmp_path / "state", isolation=Leaky(), accept_untrusted_code=True)
    assert res["status"] not in (EXECUTED_ISOLATED_SELF_REPORTED, EXECUTED_VERIFIED)


# ------------------------------------------------------------------ live validation is never self-certifying
def _probe_out(**over):
    probes = {"network": "OK", "rootfs_readonly": "OK", "non_root": "OK", "no_capabilities": "OK", "work_git_readonly": "OK", "memory_limit": "OK"}
    probes.update(over)
    return "\n".join(f"PROBE {k} {v}" for k, v in probes.items()).encode()


def _validate_with(monkeypatch, stdout, exit_code=0, cleanup_ok=True):
    b = build_isolation("fake", _spec())

    def fake_run(self, argv, **kw):
        return IsolatedResult(procs.ProcResult(list(argv), exit_code, stdout, b""), {}, "fake", cleanup_ok, {})
    monkeypatch.setattr(ContainerBackend, "run", fake_run)
    return validate_live(b)


def test_validation_pass_is_self_run_and_never_independent_or_live_verified(monkeypatch):
    rec = _validate_with(monkeypatch, _probe_out())
    assert rec["result"] == "SELF_RUN_PASS" and rec["independent"] is False and rec["live_validated"] is False
    assert "NOT independent" in rec["note"]


@pytest.mark.parametrize("stdout,kw", [
    (_probe_out(network="FAIL"), {}),
    (_probe_out(non_root="FAIL"), {}),
    (_probe_out(work_git_readonly="UNKNOWN"), {}),            # a required probe that is not OK is a failure
    (b"PROBE network OK\n", {}),                               # missing required probes
    (b"", {}),                                                 # engine printed nothing
    (_probe_out(), {"exit_code": 1}),
    (_probe_out(), {"cleanup_ok": False}),
    (b"PROBE network OK\nPROBE rootfs_readonly OK\nPROBE non_root OK\nPROBE no_capabilities OK\nPROBE work_git_readonly OK PROBE x\n", {}),
])
def test_validation_fails_on_any_missing_or_failed_required_property(monkeypatch, stdout, kw):
    rec = _validate_with(monkeypatch, stdout, **kw)
    assert rec["result"] == "FAIL" and rec["live_validated"] is False


def test_validation_with_unavailable_engine_runs_nothing():
    rec = validate_live(build_isolation("fake", _spec(enabled=False)))
    assert rec["result"] == NOT_CONNECTED and rec["note"] == "nothing was run" and rec["probes"] == {}


def test_probe_parser_ignores_forged_lines():
    assert iso.parse_probes(b"PROBE network OK\nPROBE x MAYBE\nprobe y OK\nPROBE a b c\n") == {"network": "OK"}
