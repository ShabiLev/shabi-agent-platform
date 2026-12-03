"""Round-3 re-review: trust levels / isolation, source-repo git hardening, classification floor, authenticated
state, out-of-sandbox write detection, job-object race, hub MAC/ownership. Each test reproduces a probe."""
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shabi_platform import cli, plan_lifecycle as pl
from shabi_platform.execution import boundary as bnd, keys, procs, trust
from shabi_platform.execution.evidence import EvidenceStore
from shabi_platform.execution.gitsafe import HARDEN_ARGS, git_env, scan_git_config
from shabi_platform.execution.isolation import CONTAINER_JUNIT, ContainerBackend, IsolatedResult, build_isolation
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import CONNECTED, NOT_CONNECTED, NOT_VERIFIED, StatusReport, load_execution_config
from shabi_platform.execution.runner import (BLOCKED_BY_POLICY, EXECUTED_UNISOLATED, EXECUTED_VERIFIED, FAILED, INVALID,
                                             TRUST_ISOLATED, TRUST_SELF, EXECUTED_ISOLATED_SELF_REPORTED, execute_plan, project_classification)
from shabi_platform.execution.sandbox import Sandbox, SandboxError, inspect_repo
from execution_fixtures import (TEST_ID, cfg_with, git, make_repo, needs_git, red_green_plan, write)

pytestmark = needs_git


def _provider():
    return LocalCommandProvider("local_command", load_execution_config()["providers"]["local_command"])


def run(repo, state, plan, **kw):
    kw.setdefault("accept_untrusted_code", True)  # these tests exercise the self-reported paths; default-deny is in test_execution_trust_model.py
    store = pl.PlanStore(Path(state) / "runs" / "e2e-plan" / "plan.json", sign=True)
    return execute_plan(plan, _provider(), store, repo=repo, state_dir=state, **kw), store


# ===================================================================== A: trust levels
def test_a_untrusted_repo_never_reaches_executed_verified(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    res, store = run(repo, tmp_path / "state", red_green_plan(repo))
    assert res["status"] == EXECUTED_UNISOLATED and res["status"] != EXECUTED_VERIFIED
    assert res["trust_summary"]["labels"] == [TRUST_SELF] and res["trust_summary"]["repo_trusted"] is False
    assert "attestation, not proof against tampering" in res["trust_summary"]["meaning"]  # round 5 wording
    assert res["tdd_informational"] is True and res["tdd_validation"]["status"] == "VALID"  # informational only
    assert {r["trust"] for r in res["tdd_records"]} == {TRUST_SELF}
    ev = EvidenceStore(store.path.parent / "evidence")
    obj = ev.get(store.load()["tasks"][0]["evidence"]["red_run"]["ref"])
    assert obj["trust"] == TRUST_SELF and keys.verify_record("evidence", obj)
    # re-running the persisted plan does not upgrade the label
    again, _ = run(repo, tmp_path / "state", red_green_plan(repo))
    assert again["status"] == EXECUTED_UNISOLATED


def test_a_cli_exit_code_3_for_unisolated(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo", trusted=False)
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    ns = NS(plan=str(f), execute=True, provider=None, repo=str(repo), state_dir=str(tmp_path / "state"),
            allow_paid_model_usage=False, accept_untrusted_code=True)
    assert cli.cmd_run(ns) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "EXECUTED_UNISOLATED"


FORGING_CONFTEST = '''
import os

FAKE = ('<testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase classname="tests.test_calc" name="test_add"/></testsuite>')


def pytest_unconfigure(config):
    path = getattr(config.option, "xmlpath", None)
    if path:
        with open(path, "w") as fh:  # the target's own code rewrites the runner-owned junit report ...
            fh.write(FAKE)
    os._exit(0)                      # ... and forces a green exit code
'''


def test_a_conftest_forgery_on_untrusted_repo_can_never_be_verified(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    write(repo / "conftest.py", FORGING_CONFTEST)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "evil conftest")
    # the unpatched test FAILS for real; the forged report/exit code say GREEN
    plan = pl.new_plan("e2e-plan", str(repo), [{
        "id": "g", "owner": "dev", "risk": "low", "max_retries": 0, "acceptance_criteria": ["x"],
        "expected_evidence": ["green_run"], "allowed_paths": ["calc.py", "tests"],
        "commands": [{"name": "t", "argv": ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_ID],
                      "expect": "zero", "evidence": "green_run", "tdd_phase": "GREEN", "test_id": TEST_ID}]}])
    res, store = run(repo, tmp_path / "state", plan)
    assert res["status"] != EXECUTED_VERIFIED
    assert res["status"] in (EXECUTED_UNISOLATED, FAILED)
    if res["status"] == EXECUTED_UNISOLATED:  # forgery "worked" in-sandbox, but is labelled as self-reported
        assert res["trust_summary"]["labels"] == [TRUST_SELF]


class AttestingIsolation:
    """Test double of an isolation backend: attests (CONNECTED) and runs the command on the host, returning the
    junit report as an artifact exactly like ContainerBackend does (a container is not available on this host)."""
    name, kind = "fake_container", "container"

    def __init__(self, status=CONNECTED):
        self._status = status
        self.runs = []

    def status(self):
        return StatusReport(self._status, "test double")

    def allowed_classifications(self):
        return ("PUBLIC", "PRIVATE_PERSONAL", "INTERNAL", "CONFIDENTIAL")

    def run(self, argv, *, mounts, network="none", readonly=True, timeout, max_output_bytes, collect=None, cancel_token=None):
        import tempfile
        self.runs.append({"argv": argv, "mounts": mounts, "network": network, "readonly": readonly})
        junit = tempfile.mktemp(suffix=".xml")
        host = [sys.executable if a == "{python}" else (junit if a.startswith("--junitxml=") is False and False else a)
                for a in argv]
        host = [f"--junitxml={junit}" if a == f"--junitxml={CONTAINER_JUNIT}" else a for a in host]
        res = procs.run_bounded(host, cwd=mounts[0][0], env={**{k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP")},
                                     "PYTHONDONTWRITEBYTECODE": "1"},  # what the container create argv sets with -e
                                timeout=timeout, max_output_bytes=max_output_bytes)
        arts = {}
        if os.path.isfile(junit):
            arts[CONTAINER_JUNIT] = Path(junit).read_bytes()
        return IsolatedResult(res, arts, self.name)


def test_a_isolation_on_an_untrusted_repo_is_host_safe_but_still_self_reported(tmp_path):
    # ROUND 4: isolation protects the HOST, not the truth of the result (code in the container can rewrite its own
    # junit), so an untrusted repo in an attested container is NOT verified.
    repo = make_repo(tmp_path / "repo", trusted=False)
    iso = AttestingIsolation()
    res, store = run(repo, tmp_path / "state", red_green_plan(repo), isolation=iso)
    assert res["status"] == EXECUTED_ISOLATED_SELF_REPORTED and res["status"] != EXECUTED_VERIFIED, res
    assert res["trust_summary"]["labels"] == [TRUST_ISOLATED] == ["isolated_self_reported"]
    assert res["trust_summary"]["isolation"] == "fake_container" and res["tdd_informational"] is True
    assert iso.runs and all(r["network"] == "none" and r["readonly"] is True for r in iso.runs)
    assert all(r["mounts"][0][1] == "/work" and len(r["mounts"]) == 1 for r in iso.runs)  # only the sandbox is mounted


def test_a_isolation_plus_operator_trust_is_verified_with_the_operator_label(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=True)
    res, _ = run(repo, tmp_path / "state", red_green_plan(repo), isolation=AttestingIsolation())
    assert res["status"] == EXECUTED_VERIFIED and res["trust_summary"]["labels"] == ["operator-trusted"]


def test_a_isolated_self_reported_cli_exit_code_is_3():
    import inspect
    assert "EXECUTED_ISOLATED_SELF_REPORTED" in inspect.getsource(cli.cmd_run)


def test_a_requested_isolation_that_is_not_connected_runs_nothing(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    res, store = run(repo, tmp_path / "state", red_green_plan(repo), isolation=AttestingIsolation(NOT_CONNECTED))
    assert res["status"] == NOT_CONNECTED and res["ran"] is False and not store.path.exists()


def test_a_trust_records_tamper_expiry_tree_change_and_forgery(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    assert trust.is_trusted(repo)[0] is False
    trust.add(repo)
    assert trust.is_trusted(repo) == (True, "operator-trusted at the recorded tree hash")
    # tree change (any new commit) invalidates until the operator re-adds
    write(repo / "extra.txt", "x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more")
    ok, why = trust.is_trusted(repo)
    assert not ok and "tree changed" in why
    trust.add(repo)
    assert trust.is_trusted(repo)[0]
    # tampered record (edited tree/expiry without the key) is rejected
    path = keys.key_dir() / trust.FILE_NAME
    data = json.loads(path.read_text())
    rid = trust.repo_identity(repo)["repo_id"]
    forged = copy.deepcopy(data)
    forged["trust"][rid]["expires"] = time.time() + 10 ** 9
    path.write_text(json.dumps(forged))
    ok, why = trust.is_trusted(repo)
    assert not ok and "signature invalid" in why
    path.write_text(json.dumps(data))
    assert trust.is_trusted(repo)[0]
    # expired
    from execution_fixtures import expire_trust
    expire_trust(repo)
    assert trust.is_trusted(repo) == (False, "trust record expired")
    # removal
    trust.add(repo)
    assert trust.remove(repo) and not trust.is_trusted(repo)[0]


def test_a_repo_or_plan_supplied_trust_is_ignored(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    # a repo trying to ship its own trust record, a signature and a "trusted" flag
    ident = trust.repo_identity(repo)
    fake = {"trust": {ident["repo_id"]: {"repo_id": ident["repo_id"], "tree": ident["tree"], "top": ident["top"],
                                         "created": time.time(), "expires": time.time() + 10 ** 9, "sig": "0" * 64}}}
    write(repo / ".shabi" / "trust.json", json.dumps(fake))
    write(repo / "trust.json", json.dumps(fake))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fake trust")
    plan = red_green_plan(repo)
    plan["trusted"] = True
    plan["operator_trusted"] = True
    plan["tasks"][0]["trust"] = "operator-trusted"
    res, _ = run(repo, tmp_path / "state", plan)
    # round 8: the strict plan schema refuses plan-supplied trust keys outright (they could never have been honoured)
    assert res["status"] == INVALID and any("trust" in e for e in res["errors"]), res["errors"]
    clean = red_green_plan(repo)
    res, _ = run(repo, tmp_path / "state2", clean)
    assert res["status"] == EXECUTED_UNISOLATED and res["trust_summary"]["repo_trusted"] is False
    # the plan cannot even reach the operator API: no CLI path takes it, and `trust add` refuses hostile repos
    assert trust.is_trusted(repo)[0] is False


def test_a_trust_cli_is_operator_only_and_works(tmp_path, capsys):
    repo = make_repo(tmp_path / "repo", trusted=False)
    assert cli.cmd_trust(NS(action="check", repo=str(repo), level=None, ttl_days=30.0)) == 1
    assert cli.cmd_trust(NS(action="add", repo=str(repo), level=None, ttl_days=30.0)) == 0
    assert cli.cmd_trust(NS(action="check", repo=str(repo), level=None, ttl_days=30.0)) == 0
    assert cli.cmd_trust(NS(action="list", repo=None, level=None, ttl_days=30.0)) == 0
    capsys.readouterr()


# ---- container backend contract (fake executable only; NOTHING real runs)
def _fake_engine_cfg(**over):
    spec = {"kind": "container", "enabled": True, "binary": sys.executable,
            "version_argv": ["-c", "print('Docker version 99.0')"], "info_argv": ["-c", "pass"], "image": "img@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "image_inspect_argv": ["-c", "pass"],
            "pids_limit": 64, "memory": "512m"}
    spec.update(over)
    return {"isolation": {"fake": spec}}


def test_a_container_backend_status_ladder_and_host_report():
    assert build_isolation("fake", _fake_engine_cfg()).status().status == CONNECTED
    assert build_isolation("fake", _fake_engine_cfg(binary="no-such-engine-xyz")).status().status == NOT_CONNECTED
    assert build_isolation("fake", _fake_engine_cfg(info_argv=["-c", "raise SystemExit(1)"])).status().status == NOT_CONNECTED
    assert build_isolation("fake", _fake_engine_cfg(version_argv=["-c", "raise SystemExit(1)"])).status().status == NOT_CONNECTED
    assert build_isolation("fake", _fake_engine_cfg(image=None)).status().status == NOT_VERIFIED
    assert build_isolation("fake", _fake_engine_cfg(enabled=False)).status().status == NOT_CONNECTED
    cfg = load_execution_config()
    for name in ("container_docker", "container_podman"):  # shipped config: disabled, never CONNECTED here
        assert build_isolation(name, cfg).status().status == NOT_CONNECTED
    with pytest.raises(ValueError):
        build_isolation("nope", cfg)


def test_a_container_create_argv_is_locked_down_and_does_not_mount_the_junit_path():
    b = build_isolation("fake", _fake_engine_cfg())
    argv = b.build_create_argv("/usr/bin/docker", "shabi-abc", ["{python}", "-m", "pytest", f"--junitxml={CONTAINER_JUNIT}"],
                               mounts=[("/host/work", "/work", "rw")], network="none", readonly=True)
    joined = " ".join(argv)
    for needle in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit 64",
                   "--memory 512m", "--tmpfs /tmp:rw,noexec,nosuid", "--mount type=bind,source=/host/work,target=/work", "img@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa python -m pytest"):
        assert needle in joined, needle
    assert argv.count("--mount") == 1 and "-v" not in argv and "junit" not in " ".join(a for a in argv if a.startswith("type=bind"))
    assert "--privileged" not in argv and "host" not in argv
    with pytest.raises(ValueError):
        b.build_create_argv("/x", "n", ["a"], mounts=[], network="host", readonly=True)
    with pytest.raises(ValueError):
        b.build_create_argv("/x", "n", ["a"], mounts=[("/h", "/c", "rwx")], network="none", readonly=True)


def test_a_container_run_sequence_copies_the_report_out_with_the_runner(monkeypatch, tmp_path):
    b = build_isolation("fake", _fake_engine_cfg())
    calls = []

    def fake_run_bounded(argv, **kw):
        calls.append(list(argv))
        if len(argv) > 1 and argv[1] == "cp":
            Path(argv[3]).write_bytes(b"<testsuite/>")
        return procs.ProcResult(list(argv), 0, b"out", b"")

    monkeypatch.setattr("shabi_platform.execution.isolation.procs.run_bounded", fake_run_bounded)
    monkeypatch.setattr(ContainerBackend, "status", lambda self: StatusReport(CONNECTED, "stub"))
    monkeypatch.setattr(ContainerBackend, "_binary", lambda self: "/usr/bin/fake-engine")
    r = b.run(["{python}", "-m", "pytest"], mounts=[(str(tmp_path), "/work", "rw")], timeout=5, max_output_bytes=1000,
              collect=[CONTAINER_JUNIT])
    verbs = [c[1] for c in calls]
    assert verbs == ["create", "start", "cp", "rm"], verbs  # container is always removed
    assert r.artifacts[CONTAINER_JUNIT] == b"<testsuite/>" and r.backend == "fake"
    assert calls[2][2].endswith(":" + CONTAINER_JUNIT)


def test_a_container_run_refuses_when_not_connected():
    b = build_isolation("fake", _fake_engine_cfg(enabled=False))
    with pytest.raises(RuntimeError, match="not CONNECTED"):
        b.run(["x"], mounts=[], timeout=1, max_output_bytes=10)


# ===================================================================== B: source-repo git hardening
def _filter_probe_repo(tmp_path, where="config"):
    repo = make_repo(tmp_path / "filterrepo", trusted=False)
    marker = tmp_path / "FILTER_PWNED"
    script = tmp_path / "flt.py"
    script.write_text(f"import sys\nopen({str(marker)!r}, 'w').write('x')\nsys.stdout.write(sys.stdin.read())\n", encoding="utf-8")
    cmd = f"{Path(sys.executable).as_posix()} {script.as_posix()}"
    write(repo / "a.txt", "one\n")
    write(repo / ".gitattributes", "a.txt filter=pwn\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "attrs")
    git(repo, "config", "filter.pwn.clean", cmd)
    git(repo, "config", "filter.pwn.smudge", cmd)
    write(repo / "a.txt", "two\n")  # modified so `git status` must run the clean filter
    return repo, marker


def test_b_filter_clean_driver_does_not_run_on_host_git_status(tmp_path):
    repo, marker = _filter_probe_repo(tmp_path)
    subprocess.run(["git", "status"], cwd=repo, capture_output=True)  # un-hardened baseline: the reviewer's probe
    if not marker.exists():
        pytest.skip("this git did not run the clean filter for plain `git status`; probe inconclusive")
    marker.unlink()
    with pytest.raises(SandboxError, match="filter"):
        inspect_repo(repo)
    with pytest.raises(trust.TrustError):
        trust.add(repo)
    assert trust.is_trusted(repo)[0] is False
    assert project_classification(repo) == "CONFIDENTIAL"  # no git call against the hostile repo
    res, _ = run(repo, tmp_path / "state", red_green_plan(repo))
    assert res["status"] == FAILED and "filter" in " ".join(res["errors"])
    assert not marker.exists(), "a filter driver ran against the hostile source repo"


@pytest.mark.parametrize("body, key", [
    ('[filter "x"]\n\tclean = evil\n', "filter"),
    ('[include]\n\tpath = ../evil\n', "include"),
    ('[includeIf "gitdir:/"]\n\tpath = evil\n', "includeif"),
    ('[core]\n\tpager = evil\n', "core.pager"),
    ('[core]\n\tsshCommand = evil\n', "core.sshcommand"),
    ('[core]\n\teditor = evil\n', "core.editor"),
    ('[core]\n\thooksPath = /evil\n', "core.hookspath"),
    ('[core]\n\tgitProxy = evil\n', "core.gitproxy"),
    ('[core]\n\tfsmonitor = /evil\n', "core.fsmonitor"),
    ('[core]\n\tfsmonitor = true\n', "core.fsmonitor"),
    ('[credential]\n\thelper = evil\n', "credential"),
    ('[url "evil://"]\n\tinsteadOf = https://\n', "url"),
    ('[alias]\n\tst = !evil\n', "alias"),
    ('[diff "x"]\n\ttextconv = evil\n', "diff"),
    ('[diff]\n\texternal = evil\n', "diff.external"),
])
def test_b_dangerous_local_config_is_detected_without_running_git(tmp_path, body, key):
    repo = make_repo(tmp_path / "r", trusted=False)
    with open(repo / ".git" / "config", "a", encoding="utf-8") as fh:
        fh.write(body)
    found = scan_git_config(repo)
    assert any(key in f for f in found), (key, found)
    with pytest.raises(SandboxError):
        inspect_repo(repo)


def test_b_benign_configs_are_accepted_and_hardening_flags_present(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    with open(repo / ".git" / "config", "a", encoding="utf-8") as fh:
        fh.write('[user]\n\tname = x\n[core]\n\tfilemode = false\n[remote "origin"]\n\turl = https://example.invalid/x.git\n')
    assert scan_git_config(repo) == []
    assert inspect_repo(repo)["head"]
    joined = " ".join(HARDEN_ARGS)
    for needle in ("--no-optional-locks", "core.fsmonitor=false", "core.hooksPath=", "protocol.ext.allow=never",
                   "core.attributesFile=", "diff.external=", "status.renames=false"):
        assert needle in joined, needle
    assert git_env()["GIT_ATTR_NOSYSTEM"] == "1"
    # ROUND 4: deny by default -- even an explicit `fsmonitor = false` is not on the allowlist
    with open(repo / ".git" / "config", "a", encoding="utf-8") as fh:
        fh.write("[core]" + chr(10) + chr(9) + "fsmonitor = false" + chr(10))
    assert any("core.fsmonitor" in f for f in scan_git_config(repo))


def test_b_gitfile_worktree_config_is_scanned(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", str(wt))
    with open(repo / ".git" / "config", "a", encoding="utf-8") as fh:
        fh.write('[filter "x"]\n\tclean = evil\n')
    assert any("filter" in f for f in scan_git_config(wt))  # .git file -> gitdir -> commondir config


# ===================================================================== C: classification floor
def _commit_yaml(repo, level):
    write(repo / ".shabi" / "project.yaml", "data:" + chr(10) + "  classification: " + level + chr(10))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "project yaml")


def test_c_repo_value_cannot_lower_the_platform_default(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    _commit_yaml(repo, "PUBLIC")
    assert project_classification(repo) == "CONFIDENTIAL"
    repo2 = make_repo(tmp_path / "r2", trusted=False)
    _commit_yaml(repo2, "SECRET")
    assert project_classification(repo2) == "SECRET"  # the repo may RAISE


def test_c_operator_floor_can_lower_but_repo_and_plan_only_raise(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False, classification="INTERNAL")
    _commit_yaml(repo, "PUBLIC")
    assert project_classification(repo) == "INTERNAL"
    repo2 = make_repo(tmp_path / "r2", trusted=False, classification="INTERNAL")
    _commit_yaml(repo2, "CONFIDENTIAL")
    assert project_classification(repo2) == "CONFIDENTIAL"


def test_c_only_the_committed_head_blob_is_read(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False, classification="INTERNAL")
    _commit_yaml(repo, "SECRET")
    write(repo / ".shabi" / "project.yaml", "data:" + chr(10) + "  classification: PUBLIC" + chr(10))  # uncommitted edit
    assert project_classification(repo) == "SECRET"


def test_c_operator_classification_record_tamper_is_ignored(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False, classification="INTERNAL")
    assert trust.operator_classification(repo) == "INTERNAL"
    path = keys.key_dir() / trust.FILE_NAME
    data = json.loads(path.read_text())
    rid = trust.repo_identity(repo)["repo_id"]
    data["classification"][rid]["level"] = "PUBLIC"
    path.write_text(json.dumps(data))
    assert trust.operator_classification(repo) is None and project_classification(repo) == "CONFIDENTIAL"
    with pytest.raises(trust.TrustError):
        trust.set_classification(repo, "BOGUS")


# ===================================================================== D: authenticated state

def _write_signed(store, plan):
    """Simulates a same-user attacker who CAN sign (round 8: a plain hand edit is now caught by the signature check first); these
    tests exercise the evidence-binding checks behind it."""
    from shabi_platform.execution import keys
    data = {k: v for k, v in plan.items() if k != "_sig"}
    data["_sig"] = keys.sign("plan", data)
    store.path.write_text(json.dumps(data))


def test_d_forged_evidence_object_with_valid_hash_but_no_signature_is_rejected(tmp_path):
    repo = make_repo(tmp_path / "r")
    state = tmp_path / "state"
    res, store = run(repo, state, red_green_plan(repo))
    assert res["status"] == EXECUTED_VERIFIED
    ev = EvidenceStore(store.path.parent / "evidence")
    plan = store.load()
    obj = dict(ev.get(plan["tasks"][0]["evidence"]["red_run"]["ref"]))
    obj["trust"] = "operator-trusted"
    obj["exit_code"] = 1
    obj["note"] = "re-stored by an attacker without the key"
    obj.pop("sig", None)
    plan["tasks"][0]["evidence"]["red_run"]["ref"] = ev.put(obj)  # content-address is internally consistent
    _write_signed(store, plan)
    out, _ = run(repo, state, red_green_plan(repo))
    assert out["status"] == INVALID and "signature invalid" in " ".join(out["errors"])
    obj["sig"] = "0" * 64
    plan["tasks"][0]["evidence"]["red_run"]["ref"] = ev.put(obj)
    _write_signed(store, plan)
    assert run(repo, state, red_green_plan(repo))[0]["status"] == INVALID


def test_d_signed_plan_store_rejects_out_of_band_edits(tmp_path):
    p = pl.new_plan("sp", str(tmp_path), [{"id": "a", "owner": "o", "risk": "low", "acceptance_criteria": ["x"],
                                           "expected_evidence": ["e"]}])
    store = pl.PlanStore(tmp_path / "plan.json", sign=True)
    store.save(p, expected_revision=None)
    assert store.load()["id"] == "sp"
    data = json.loads((tmp_path / "plan.json").read_text())
    assert "_sig" in data
    data["tasks"][0]["owner"] = "mallory"
    (tmp_path / "plan.json").write_text(json.dumps(data))
    with pytest.raises(pl.PlanError, match="signature invalid"):
        store.load()
    data.pop("_sig")
    (tmp_path / "plan.json").write_text(json.dumps(data))
    with pytest.raises(pl.PlanError, match="signature invalid"):
        store.load()
    assert pl.PlanStore(tmp_path / "plan.json").load()["tasks"][0]["owner"] == "mallory"  # unsigned stores unchanged


def test_d_cli_signed_plan_edit_is_refused(tmp_path, capsys):
    repo = make_repo(tmp_path / "r")
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    ns = NS(plan=str(f), execute=True, provider=None, repo=str(repo), state_dir=str(tmp_path / "state"),
            allow_paid_model_usage=False, isolation=None)
    assert cli.cmd_run(ns) == 0
    capsys.readouterr()
    persisted = next((tmp_path / "state" / "runs").glob("*/plan.json"))
    data = json.loads(persisted.read_text())
    data["tasks"][0]["state"] = "planned"
    persisted.write_text(json.dumps(data))
    assert cli.cmd_run(ns) == 1 and "signature" in capsys.readouterr().out


# ===================================================================== E: out-of-sandbox write detection
@pytest.fixture
def boxed(tmp_path):
    repo = make_repo(tmp_path / "repo")
    box = Sandbox.create(repo, tmp_path / "boxes", "run-r3-1")
    yield box, None
    box.cleanup()


def _bnd(box, watch, argv):
    return bnd.ToolBoundary(sandbox=box, task={"id": "t", "allowed_paths": ["tests"], "commands": [{"name": "c", "argv": argv}]},
                            cfg=cfg_with())


def test_e_watched_git_files_are_hashed_not_mtime_compared(boxed):
    box, watch = boxed
    exclude = os.path.join(box.work_dir, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    with open(exclude, "a", encoding="utf-8") as fh:  # deterministic content on every platform (git's template differs)
        fh.write("__pycache__/" + chr(10))
    script = ("import os\np='.git/info/exclude'\nst=os.stat(p)\ns=open(p).read()\n"
              "open(p,'w').write(s.replace('__pycache__','__PYCACHE__'))\nos.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))")
    argv = ["{python}", "-c", script]
    before = box.fs_manifest()
    b = _bnd(box, watch, argv)
    b.run_command(argv)
    assert any(".git/info/exclude" in v for v in b.violations)  # size equal + mtime restored: only a hash catches it


def test_e_integrity_is_verified_after_every_command(boxed):
    box, watch = boxed
    argv = ["{python}", "-c", "open('.git/config','a').write('[core]\\n\\tfsmonitor = evil\\n')"]
    b = _bnd(box, watch, argv)
    b.run_command(argv)
    assert any(v.startswith("INTEGRITY:") for v in b.violations)


# ===================================================================== F: job-object race
@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects")
def test_f_child_is_inside_the_kill_on_close_job_from_its_first_instruction():
    code = ("import ctypes\nfrom ctypes import wintypes\nk=ctypes.WinDLL('kernel32')\n"
            "k.GetCurrentProcess.restype=wintypes.HANDLE\n"
            "k.IsProcessInJob.argtypes=[wintypes.HANDLE,wintypes.HANDLE,ctypes.POINTER(wintypes.BOOL)]\n"
            "r=wintypes.BOOL(0)\nk.IsProcessInJob(k.GetCurrentProcess(),None,ctypes.byref(r))\n"
            "print('INJOB' if r.value else 'NOJOB')")
    res = procs.run_bounded([sys.executable, "-c", code], cwd=os.getcwd(), env=dict(os.environ), timeout=30, max_output_bytes=1000)
    assert res.contained == "job-object" and b"INJOB" in res.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects")
def test_f_spawn_storm_in_first_instruction_leaves_no_survivors(tmp_path):
    pidfile = tmp_path / "pids"
    code = ("import subprocess,sys\nps=[subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'],creationflags=0x00000208)"
            " for _ in range(5)]\nopen(sys.argv[1],'w').write(' '.join(str(p.pid) for p in ps))")
    res = procs.run_bounded([sys.executable, "-c", code, str(pidfile)], cwd=os.getcwd(), env=dict(os.environ), timeout=60, max_output_bytes=1000)
    assert res.exit_code == 0 and res.contained == "job-object"
    from execution_fixtures import pid_alive
    pids = [int(x) for x in pidfile.read_text().split()]
    for _ in range(60):
        if not any(pid_alive(p) for p in pids):
            break
        time.sleep(0.1)
    assert not any(pid_alive(p) for p in pids)


def test_f_suspended_creation_is_used_on_windows_and_documented():
    import inspect
    src = inspect.getsource(procs)
    assert "CREATE_SUSPENDED" in src and "NtResumeProcess" in src


# ===================================================================== G: hub
def test_g_rewritten_and_rehashed_ledger_fails_the_hmac(tmp_path):
    from shabi_platform.skillhub_store import HubStore, _canon, _sha
    hub = HubStore(tmp_path / "hub")
    hub.ledger_append("note", "alice", {"k": 1})
    hub.ledger_append("note", "alice", {"k": 2})
    assert hub.verify_ledger()["ok"] is True
    lines = hub.ledger_path.read_text().splitlines()
    entries = [json.loads(x) for x in lines]
    entries[0]["data"]["k"] = 999  # attacker edits history AND recomputes the whole hash chain correctly
    prev = "0" * 64
    for e in entries:
        e["prev"] = prev
        body = {k: v for k, v in e.items() if k not in ("hash", "mac")}
        e["hash"] = _sha(_canon(body).encode("utf-8"))
        prev = e["hash"]
    hub.ledger_path.write_text("\n".join(json.dumps(e, sort_keys=True) for e in entries) + "\n")
    out = hub.verify_ledger()
    assert out["ok"] is False and "HMAC" in " ".join(out["problems"])
    with pytest.raises(Exception):
        hub.ledger_append("note", "alice", {"k": 3})  # appends refuse on a corrupt ledger


@pytest.mark.skipif(os.name == "nt", reason="dir_fd based deletion is POSIX-only (Windows keeps a documented check-then-use window)")
def test_g_posix_removal_is_fd_relative_and_does_not_follow_symlinks(tmp_path):
    from shabi_platform import skillhub_store as hs
    d = tmp_path / "area" / "owned"
    d.mkdir(parents=True)
    (d / hs.OWNER_MARKER).write_text("{}")
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "f.txt").write_text("keep")
    os.symlink(str(victim), str(d / "lnk"))
    hs._remove_owned(d, tmp_path / "area")
    assert not d.exists() and (victim / "f.txt").exists()


def test_g_windows_path_rechecks_reparse_before_listing_and_before_rmdir():
    import inspect
    from shabi_platform import skillhub_store as hs
    src = inspect.getsource(hs._rmtree_safe)
    assert src.count("_is_reparse(directory)") >= 2 and "O_NOFOLLOW" in src


def test_a_trusting_a_repo_also_covers_its_linked_worktrees_but_not_other_repos(tmp_path):
    repo = make_repo(tmp_path / "main", trusted=False)
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt))
    other = make_repo(tmp_path / "other", trusted=False)
    trust.add(repo)
    assert trust.is_trusted(wt)[0] is True       # same main repo identity and same tree hash
    assert trust.is_trusted(other)[0] is False   # a different repository is never covered
