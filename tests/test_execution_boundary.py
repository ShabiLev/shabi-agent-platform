"""Boundary, sandbox, provider registry and harness-adapter contract tests (no network, no real model)."""
import copy
import json
import os
import sys

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution import boundary as bnd
from shabi_platform.execution.provider import (CONNECTED, NOT_CONNECTED, NOT_VERIFIED, ExecutionConfigError,
                                               build_provider, check_execution_config, list_providers,
                                               load_execution_config)
from shabi_platform.execution.runner import (BLOCKED_BY_POLICY, EXECUTED_UNISOLATED, EXECUTED_VERIFIED, FAILED, NOT_VERIFIED as R_NV,
                                             execute_plan)
from shabi_platform.execution.sandbox import MARKER_NAME, Sandbox, SandboxError
from execution_fixtures import cfg_with, git, make_repo, needs_git, tree_snapshot, write

pytestmark = needs_git


@pytest.fixture
def sb(tmp_path):
    repo = make_repo(tmp_path / "repo")
    box = Sandbox.create(repo, tmp_path / "boxes", "run-test-1")
    yield repo, box
    box.cleanup()


def boundary_for(box, paths=("calc.py", "tests"), commands=(), cfg=None, **kw):
    task = {"id": "t", "allowed_paths": list(paths), "commands": list(commands)}
    return bnd.ToolBoundary(sandbox=box, task=task, cfg=cfg or cfg_with(), **kw)


# --------------------------------------------------------------- paths ----
def test_path_escape_and_secret_and_git_internals_are_denied(sb):
    repo, box = sb
    write(__import__("pathlib").Path(box.work_dir) / ".env", "TOKEN=abc\n")
    b = boundary_for(box, paths=(".",))
    assert b.write_file("calc.py", b"x = 1\n").allowed
    for bad in ("../evil.txt", "..\\evil.txt", "tests/../../evil.txt", os.path.abspath("evil.txt"), "C:evil", "nul",
                ".env", ".git/config", "sub/.env.production", "key.pem"):
        r = b.write_file(bad, b"x")
        assert not r.allowed, bad
    assert not b.read_file(".env").allowed and not b.read_file(".git/HEAD").allowed
    assert [d["action"] for d in b.denials].count("write_file") >= 10  # denials are recorded, not swallowed
    assert any(e.type == "denied" for e in b.events)
    assert not os.path.exists(os.path.join(os.path.dirname(box.work_dir), "evil.txt"))


def test_write_outside_allowed_paths_denied_and_no_allowed_paths_denies_all(sb):
    repo, box = sb
    b = boundary_for(box, paths=("tests",))
    assert not b.write_file("calc.py", b"x").allowed
    assert b.write_file("tests/new_test.py", b"x").allowed
    assert not boundary_for(box, paths=()).read_file("calc.py").allowed


def test_symlink_escape_denied(sb, tmp_path):
    repo, box = sb
    outside = tmp_path / "outside"
    outside.mkdir()
    link = os.path.join(box.work_dir, "tests", "lnk")
    from linkutil import make_dir_link
    if make_dir_link(link, outside) is None:
        pytest.skip("neither a symlink nor a junction can be created here")
    b = boundary_for(box)
    assert not b.write_file("tests/lnk/x.txt", b"x").allowed
    assert not (outside / "x.txt").exists()


# ------------------------------------------------------------ commands ----
def test_undeclared_command_shell_string_and_unknown_actions_are_denied(sb):
    repo, box = sb
    spec = {"name": "ok", "argv": ["{python}", "-c", "print('hi')"]}
    b = boundary_for(box, commands=[spec])
    assert b.run_command(spec["argv"]).ok
    assert not b.run_command(["git", "status"]).allowed
    assert not b.run_command(["{python}", "-c", "print('hi')", "; rm -rf /"]).allowed
    assert not b.run_command("python -c 'print(1)'").allowed  # shell strings are never accepted
    assert not b.run_command([]).allowed
    assert not b.perform("format_disk").allowed
    assert not b.perform("network").allowed
    assert not b.network("https://example.invalid").allowed
    assert len(b.ledger) == 1 and len(b.denials) >= 5


def _any_cmd_cfg():
    cfg = cfg_with()
    cfg["command_policy"]["templates"].append({"id": "test-any", "kind": "generic", "argv": ["{any}", "{rest}"]})
    return cfg


def test_unresolvable_executable_and_planted_binary_denied(sb):
    repo, box = sb
    spec = {"name": "x", "argv": ["definitely-not-a-real-binary-xyz"]}
    assert "command policy" in boundary_for(box, commands=[spec]).run_command(spec["argv"]).reason  # default policy
    b = boundary_for(box, commands=[spec], cfg=_any_cmd_cfg())  # policy layer opened ONLY to test the resolver
    r = b.run_command(spec["argv"])
    assert not r.allowed and "does not resolve" in r.reason
    planted = os.path.join(box.work_dir, "tests", "tool" + (".exe" if os.name == "nt" else ""))
    open(planted, "wb").write(b"x")
    spec2 = {"name": "y", "argv": [planted]}
    assert "inside the sandbox" in boundary_for(box, commands=[spec2], cfg=_any_cmd_cfg()).run_command([planted]).reason


def test_command_that_changes_files_outside_allowed_paths_is_a_violation(sb):
    repo, box = sb
    argv = ["{python}", "-c", "open('extra.txt','w').write('x')"]
    b = boundary_for(box, commands=[{"name": "w", "argv": argv}])
    r = b.run_command(argv)
    assert r.allowed and b.violations == ["extra.txt"] and r.record["violations"] == ["extra.txt"]


def test_max_actions_and_deadline_enforced(sb):
    repo, box = sb
    spec = {"name": "ok", "argv": ["{python}", "-c", "pass"]}
    b = boundary_for(box, commands=[spec], cfg=cfg_with(max_actions=2))
    assert b.run_command(spec["argv"]).allowed and b.run_command(spec["argv"]).allowed
    assert "max_actions" in b.run_command(spec["argv"]).reason
    b2 = boundary_for(box, commands=[spec], task_timeout=0.0)
    assert "deadline" in b2.run_command(spec["argv"]).reason


def test_egress_gate_reuses_governance_classification():
    prov = load_execution_config()["providers"]["claude_code"]
    assert bnd.egress_decision(prov, "INTERNAL")[0] is True
    for denied in ("CONFIDENTIAL", "PRODUCTION_SENSITIVE", "SECRET", None, "garbage"):
        assert bnd.egress_decision(prov, denied)[0] is False, denied
    assert bnd.egress_decision(load_execution_config()["providers"]["local_command"], "SECRET")[0] is True  # no egress


# ------------------------------------------------------------- sandbox ----
def test_sandbox_refuses_dirty_source_wrong_base_and_in_repo_location(tmp_path):
    repo = make_repo(tmp_path / "repo")
    with pytest.raises(SandboxError, match="outside the target repository"):
        Sandbox.create(repo, repo / "boxes", "run-test-2")
    with pytest.raises(SandboxError, match="base SHA mismatch"):
        Sandbox.create(repo, tmp_path / "b", "run-test-3", expected_base_sha="0" * 40)
    write(repo / "calc.py", "dirty\n")
    with pytest.raises(SandboxError, match="uncommitted"):
        Sandbox.create(repo, tmp_path / "b", "run-test-4")
    assert not (tmp_path / "b" / "run-test-4").exists()  # nothing left behind


def test_cleanup_only_deletes_tool_owned_directories(tmp_path):
    repo = make_repo(tmp_path / "repo")
    base = tmp_path / "boxes"
    box = Sandbox.create(repo, base, "run-test-5")
    # a foreign directory with no marker next to it must never be touched
    foreign = base / "run-foreign-1"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("precious")
    imposter = Sandbox(str(foreign), str(foreign / "work"), box.base_sha, "tok", str(repo), [])
    assert imposter.cleanup() is False and (foreign / "keep.txt").exists()
    # a forged marker with the wrong token is refused too
    (foreign / MARKER_NAME).write_text(json.dumps({"magic": "shabi-sandbox-v1", "run_id": "run-foreign-1",
                                                   "token": "other", "base_sha": box.base_sha}))
    assert imposter.cleanup() is False and (foreign / "keep.txt").exists()
    # readonly .git files do not block cleanup of the tool-owned sandbox
    for d, _, files in os.walk(os.path.join(box.work_dir, ".git", "objects")):
        for f in files[:3]:
            os.chmod(os.path.join(d, f), 0o444)
    assert box.cleanup() is True and not os.path.exists(box.run_dir)
    assert (repo / "calc.py").exists() and git(repo, "status", "--porcelain") == ""


def test_snapshot_changed_files_and_reset(sb):
    repo, box = sb
    assert box.changed_files() == [] and box.head_sha() == box.base_sha
    write(__import__("pathlib").Path(box.work_dir) / "calc.py", "x = 1\n")
    write(__import__("pathlib").Path(box.work_dir) / "new.txt", "n\n")
    assert box.changed_files() == ["calc.py", "new.txt"]
    sha = box.snapshot()
    assert sha != box.base_sha and box.changed_files() == ["calc.py", "new.txt"]
    box.reset_to(box.base_sha)
    assert box.changed_files() == [] and box.head_sha() == box.base_sha
    assert git(repo, "status", "--porcelain") == ""


# ------------------------------------------------------------ providers ----
def test_registry_is_data_driven_and_validates_loudly():
    cfg = load_execution_config()
    names = {r["name"] for r in list_providers(cfg)}
    assert {"local_command", "claude_code", "codex"} <= names
    rows = {r["name"]: r for r in list_providers(cfg)}
    assert rows["local_command"]["capabilities"]["is_ai_agent"] is False
    assert rows["local_command"]["kind"] == "deterministic-reference"
    assert rows["claude_code"]["status"] == NOT_CONNECTED and rows["codex"]["status"] == NOT_CONNECTED
    assert cfg["providers"]["claude_code"]["allow_paid_model_usage"] is False
    bad = copy.deepcopy(cfg)
    bad["providers"]["x"] = {"kind": "mystery", "enabled": True, "allowed_data_classifications": []}
    with pytest.raises(ExecutionConfigError):
        check_execution_config(bad)
    with pytest.raises(ExecutionConfigError):
        build_provider("nope", cfg)


def fake_harness_cfg(tmp_path, *, enabled=True, paid=True, script=None, help_tokens=None, version="fakeharness 9.9.9"):
    """A cli-harness provider backed by a FAKE executable (this python interpreter running inline code)."""
    cfg = copy.deepcopy(load_execution_config())
    script = script or "open('calc.py','w').write('def add(a, b):\\n    return a + b\\n')"
    cfg["providers"]["fake_harness"] = {
        "kind": "cli-harness", "enabled": enabled, "allow_paid_model_usage": paid, "binary": sys.executable,
        "version_argv": ["-c", f"print({version!r})"],
        "help_argv": ["-c", "print('--print --output-format --permission-mode')"],
        "required_help_tokens": help_tokens or ["--print", "--permission-mode"],
        "invocation": ["-c", script, "{prompt}"],
        "data_egress": "project_content", "allowed_data_classifications": ["PUBLIC", "INTERNAL"]}
    return cfg


def record_live_verification(state, version="9.9.9"):
    from shabi_platform.execution.cli_harness import record_live_verification as rec
    state.mkdir(parents=True, exist_ok=True)
    rec(state, "fake_harness", version, "unit-test fake")


def test_harness_status_ladder_connected_only_after_probe_and_live_verification(tmp_path):
    state = tmp_path / "state"
    p = build_provider("fake_harness", fake_harness_cfg(tmp_path, enabled=False), state_dir=state)
    assert p.status().status == NOT_CONNECTED  # disabled
    p = build_provider("fake_harness", fake_harness_cfg(tmp_path), state_dir=state)
    st = p.status()
    assert st.status == NOT_VERIFIED and st.details["version"] == "9.9.9" and "live verification" in st.reason
    assert build_provider("fake_harness", fake_harness_cfg(tmp_path, help_tokens=["--no-such-flag"]),
                          state_dir=state).status().status == NOT_VERIFIED
    record_live_verification(state, "1.0.0")  # recorded for a DIFFERENT version
    assert p.status().status == NOT_VERIFIED
    record_live_verification(state)
    assert p.status().status == CONNECTED
    missing = fake_harness_cfg(tmp_path)
    missing["providers"]["fake_harness"]["binary"] = "no-such-harness-binary-xyz"
    assert build_provider("fake_harness", missing, state_dir=state).status().status == NOT_CONNECTED


def _repo(path):
    return make_repo(path, classification="INTERNAL")


def _plan(repo):
    return pl.new_plan("h-plan", str(repo), [{
        "id": "fix", "owner": "dev", "risk": "low", "acceptance_criteria": ["test passes"],
        "expected_evidence": ["green_run"], "allowed_paths": ["calc.py", "tests"],
        "data_classification": "INTERNAL",
        "commands": [{"name": "t", "argv": ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                            "tests/test_calc.py::test_add"], "expect": "zero",
                      "evidence": "green_run"}]}]) | {"data_classification": "INTERNAL"}


def _hrun(tmp_path, cfg, plan, *, allow_paid=False, state=None, classification=None, name="fake_harness"):
    repo = tmp_path / "repo"
    state = state or tmp_path / "state"
    store = pl.PlanStore(state / "runs" / "h-plan" / "plan.json", sign=True)
    prov = build_provider(name, cfg, state_dir=state, allow_paid_model_usage=allow_paid)
    return execute_plan(plan, prov, store, repo=repo, state_dir=state, config=cfg, classification=classification,
                        accept_untrusted_code=True), store  # agent-kind provider: default-deny lives in test_execution_trust_model.py


def test_harness_not_verified_runs_nothing_even_when_installed(tmp_path):
    repo = _repo(tmp_path / "repo")
    res, store = _hrun(tmp_path, fake_harness_cfg(tmp_path), _plan(repo))
    assert res["status"] == R_NV and res["ran"] is False and not store.path.exists()
    assert repo.joinpath("calc.py").read_text() == "def add(a, b):\n    return a - b\n"


def test_harness_runs_through_boundary_with_post_hoc_enforcement(tmp_path):
    repo = _repo(tmp_path / "repo")
    record_live_verification(tmp_path / "state")
    before = tree_snapshot(repo)
    res, store = _hrun(tmp_path, fake_harness_cfg(tmp_path), _plan(repo))
    assert res["status"] == EXECUTED_UNISOLATED, res  # agent-authored edits are never "verified"
    log = store.path.parent / "evidence"
    assert tree_snapshot(repo) == before  # the harness only ever saw the sandbox
    ledger = [json.loads(p.read_text()) for p in log.iterdir()]
    kinds = {r["action"] for o in ledger for r in o.get("ledger", [])}
    assert "delegate" in kinds and "command" in kinds
    redacted = [r for o in ledger for r in o.get("ledger", []) if r["action"] == "delegate"][0]
    assert redacted["argv"][1] == "<invocation-redacted>"  # prompt/script never persisted in evidence


def test_harness_paid_usage_requires_opt_in(tmp_path):
    repo = _repo(tmp_path / "repo")
    record_live_verification(tmp_path / "state")
    cfg = fake_harness_cfg(tmp_path, paid=False)
    res, store = _hrun(tmp_path, cfg, _plan(repo), allow_paid=False)
    assert res["status"] == FAILED
    assert "paid model usage is not opted in" in json.dumps(store.load()["tasks"][0]["history"])
    assert repo.joinpath("calc.py").read_text().endswith("a - b\n")
    # the explicit runtime opt-in flag (CLI --allow-paid-model-usage) enables it
    repo2 = _repo(tmp_path / "r2" / "repo")
    record_live_verification(tmp_path / "r2" / "state")
    res2, _ = _hrun(tmp_path / "r2", cfg, _plan(repo2), allow_paid=True)
    assert res2["status"] == EXECUTED_UNISOLATED


def test_harness_writing_outside_allowed_paths_is_rejected_post_hoc(tmp_path):
    repo = _repo(tmp_path / "repo")
    record_live_verification(tmp_path / "state")
    evil = ("open('calc.py','w').write('def add(a, b):\\n    return a + b\\n');"
            "open('.env','w').write('X=1');open('sneaky.py','w').write('import os')")
    res, store = _hrun(tmp_path, fake_harness_cfg(tmp_path, script=evil), _plan(repo))
    assert res["status"] == FAILED
    task = store.load()["tasks"][0]
    assert task["state"] == "failed" and "outside allowed_paths" in json.dumps(task["history"])
    assert git(repo, "status", "--porcelain") == ""


def test_harness_blocked_for_sensitive_data_before_anything_runs(tmp_path):
    repo = _repo(tmp_path / "repo")
    record_live_verification(tmp_path / "state")
    plan = _plan(repo)
    for level in ("CONFIDENTIAL", "SECRET", "PRODUCTION_SENSITIVE"):
        plan["data_classification"] = level
        res, store = _hrun(tmp_path, fake_harness_cfg(tmp_path), plan)
        assert res["status"] == BLOCKED_BY_POLICY and res["ran"] is False and not store.path.exists(), level


def test_real_installed_harnesses_are_never_run_by_default():
    rows = {r["name"]: r for r in list_providers(load_execution_config())}
    for name in ("claude_code", "codex"):
        assert rows[name]["status"] == NOT_CONNECTED and "disabled" in rows[name]["reason"]
