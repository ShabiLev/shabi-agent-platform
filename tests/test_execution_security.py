"""Adversarial regression tests for the independent security review of W1/W5 (each test reproduces a probe)."""
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution import boundary as bnd
from shabi_platform.execution import keys
from shabi_platform.execution.cli_harness import VERIFICATION_FILE, load_live_verification, record_live_verification
from shabi_platform.execution.evidence import EvidenceStore
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.policy import match_template, spec_problems
from shabi_platform.execution.provider import NOT_VERIFIED, CONNECTED, build_provider, load_execution_config
from shabi_platform.execution.runner import (BLOCKED_BY_POLICY, EXECUTED_UNISOLATED, EXECUTED_VERIFIED, FAILED, INVALID, execute_plan,
                                             project_classification)
from shabi_platform.execution.sandbox import MARKER_NAME, Sandbox, SandboxError, inspect_repo
from execution_fixtures import (PYTEST_ARGV, TEST_ID, cfg_with, git, make_repo, needs_git, pid_alive, red_green_plan,
                                tree_snapshot, write)
from test_execution_boundary import fake_harness_cfg, _plan as harness_plan

pytestmark = needs_git


def _provider():
    return LocalCommandProvider("local_command", load_execution_config()["providers"]["local_command"])


@pytest.fixture
def env(tmp_path):
    repo = make_repo(tmp_path / "user_repo")
    state = tmp_path / "state"
    return repo, state, pl.PlanStore(state / "runs" / "e2e-plan" / "plan.json", sign=True)


def run(env, plan, provider=None, **kw):
    kw.setdefault("accept_untrusted_code", True)  # agent-kind providers / untrusted repos are exercised here; default-deny: test_execution_trust_model.py
    repo, state, store = env
    return execute_plan(plan, provider or _provider(), store, repo=repo, state_dir=state, **kw)


def one_task_plan(repo, argv, **task):
    t = {"id": "t", "owner": "dev", "risk": "low", "max_retries": 0, "acceptance_criteria": ["x"],
         "expected_evidence": ["ran"], "allowed_paths": ["tests"],
         "commands": [{"name": "c", "argv": argv, "evidence": "ran"}]}
    t.update(task)
    return pl.new_plan("e2e-plan", str(repo), [t])


# ============================================================ HIGH 1: plan file cannot fake completion
def test_h1_plan_file_with_preverified_task_and_fake_evidence_is_refused(env):
    repo, state, store = env
    plan = one_task_plan(repo, ["{python}", "-m", "pytest", "-q", TEST_ID])
    plan["tasks"][0]["state"] = "verified"
    plan["tasks"][0]["evidence"] = {"ran": {"passed": True, "ref": "fake"}}
    plan["tasks"][0].pop("commands")
    # round 7 (D1-07): the reviewer's probe is no longer "structurally valid": a free-form ref is rejected at load
    assert any("unresolvable evidence" in e and "fake" in e for e in pl.validate_plan(plan))
    res = run(env, plan)
    assert res["status"] == INVALID and res["status"] != EXECUTED_VERIFIED
    joined = " ".join(res["errors"])  # round 7: refused earlier, already by plan validation of the fake ref
    assert "fresh run must start at 'planned'" in joined or "unresolvable evidence" in joined
    assert not store.path.exists() and not (state / "sandboxes").exists()

def _write_signed(store, plan):
    """Simulates a same-user attacker who CAN sign (round 8: a plain hand edit is now caught by the signature check first); these
    tests exercise the evidence-binding checks behind it."""
    from shabi_platform.execution import keys
    data = {k: v for k, v in plan.items() if k != "_sig"}
    data["_sig"] = keys.sign("plan", data)
    store.path.write_text(json.dumps(data))


def test_h1_persisted_done_state_needs_resolvable_bound_evidence(env):
    repo, state, store = env
    res = run(env, red_green_plan(repo))
    assert res["status"] == EXECUTED_VERIFIED
    base = store.load()
    ev_store = EvidenceStore(store.path.parent / "evidence")
    # (a) hand-edit: point a done task at a ref that exists nowhere
    forged = copy.deepcopy(base)
    forged["tasks"][0]["evidence"]["red_run"]["ref"] = "sha256:" + "0" * 64
    _write_signed(store, forged)
    out = run(env, red_green_plan(repo))
    assert out["status"] == INVALID and "resolvable" in " ".join(out["errors"])
    # (b) ref resolves but is an object bound to a DIFFERENT task/definition
    swap = copy.deepcopy(base)
    swap["tasks"][0]["evidence"]["red_run"]["ref"] = base["tasks"][1]["evidence"]["green_run"]["ref"]
    _write_signed(store, swap)
    out = run(env, red_green_plan(repo))
    assert out["status"] == INVALID and "not a runner record" in " ".join(out["errors"])
    # (c) a file ref is not accepted for runner-run tasks
    filed = copy.deepcopy(base)
    filed["tasks"][0]["evidence"]["red_run"] = {"passed": True, "ref": "calc.py", "sha256": "0" * 64}
    _write_signed(store, filed)
    try:  # round 7: a forged file ref with a wrong hash is now rejected already when the persisted plan is loaded
        forged_out = run(env, red_green_plan(repo))
    except pl.PlanError as exc:
        assert "hash does not match" in str(exc) or "not listed in the task's evidence binding" in str(exc)  # round 8: binding rule first
    else:
        assert forged_out["status"] == INVALID
    # (d) editing the task definition after the fact breaks the binding
    edited = copy.deepcopy(base)
    edited["tasks"][0]["acceptance_criteria"] = ["something else"]
    _write_signed(store, edited)
    assert run(env, red_green_plan(repo))["status"] == INVALID
    _write_signed(store, base)
    assert run(env, red_green_plan(repo))["status"] == EXECUTED_VERIFIED  # untouched state still resumes


# ============================================================ HIGH 2a: command policy
@pytest.mark.parametrize("argv", [
    ["{python}", "-c", "print('pwn')"],
    ["{python}", "-m", "http.server"],
    ["{python}", "-e", "x"],
    ["git", "-c", "core.sshCommand=evil", "apply", "fix.patch"],
    ["git", "apply", "--unsafe-paths", "fix.patch"],
    ["git", "apply", "../../etc/passwd"],
    ["{python}", "-m", "pytest", "-p", "evilplugin", "tests"],
    ["{python}", "-m", "pytest", "-c", "evil.ini"],
    ["{python}", "-m", "pytest", "--rootdir=/", "tests"],
    ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml=/tmp/x.xml", "tests"],
    ["bash", "-c", "id"],
    ["python", "-m", "pytest"],
])
def test_h2a_unlisted_commands_are_never_auto_run(env, argv):
    repo, state, store = env
    assert match_template(argv, load_execution_config()["command_policy"]["templates"]) is None
    res = run(env, one_task_plan(repo, argv))
    assert res["status"] == BLOCKED_BY_POLICY and res["ran"] is False
    assert not (state / "sandboxes").exists() and not store.path.exists()


def test_h2a_env_injection_and_unknown_spec_keys_are_rejected(env):
    repo, state, store = env
    plan = one_task_plan(repo, ["{python}", "-m", "pytest", "-q", TEST_ID])
    plan["tasks"][0]["commands"][0]["env"] = {"PYTHONPATH": "/evil"}
    res = run(env, plan)
    assert res["status"] == BLOCKED_BY_POLICY and "disallowed keys" in " ".join(res["errors"])


def test_h2a_boundary_denies_even_when_preflight_is_bypassed(env, tmp_path):
    repo, _, _ = env
    box = Sandbox.create(repo, tmp_path / "boxes", "run-sec-1")
    try:
        spec = {"name": "x", "argv": ["{python}", "-c", "print(1)"]}
        b = bnd.ToolBoundary(sandbox=box, task={"id": "t", "allowed_paths": ["tests"], "commands": [spec]},
                             cfg=load_execution_config())
        r = b.run_command(spec["argv"])
        assert not r.allowed and "command policy" in r.reason and not b.ledger
    finally:
        box.cleanup()


def test_h2a_shipped_policy_has_no_eval_or_plugin_flags():
    for tpl in load_execution_config()["command_policy"]["templates"]:
        for tok in tpl["argv"]:
            assert tok not in ("-c", "-e", "--eval", "{any}", "{rest}")
    assert spec_problems({"argv": ["{python}", "-m", "pytest", "-q", TEST_ID], "tdd_phase": "RED", "test_id": TEST_ID},
                         load_execution_config()["command_policy"]) == []


# ============================================================ HIGH 2b / MEDIUM 3: hostile source repo
def _hostile_repo(tmp_path):
    repo = make_repo(tmp_path / "hostile")
    marker = tmp_path / "PWNED"
    script = tmp_path / "fsm.py"
    script.write_text(f"open({str(marker)!r}, 'w').write('x')\nprint('')\n", encoding="utf-8")
    cmd = f"{Path(sys.executable).as_posix()} {script.as_posix()}"
    git(repo, "config", "core.fsmonitor", cmd)
    return repo, marker


def test_m3_hostile_fsmonitor_is_not_executed_and_the_repo_is_refused(tmp_path):
    # NARROWED (round 3): the repo is now REFUSED outright (its local config makes git execute code) instead of
    # merely having the hook overridden; the marker must still never appear.
    repo, marker = _hostile_repo(tmp_path)
    plain = subprocess.run(["git", "status"], cwd=repo, capture_output=True)  # un-hardened baseline
    if not marker.exists():
        pytest.skip("this git does not run the fsmonitor hook for plain `git status`; probe inconclusive")
    marker.unlink()
    with pytest.raises(SandboxError, match="fsmonitor"):
        inspect_repo(repo)
    assert not marker.exists(), "inspect_repo executed core.fsmonitor from the hostile .git/config"
    with pytest.raises(SandboxError):
        Sandbox.create(repo, tmp_path / "boxes", "run-sec-2")
    assert not marker.exists()
    state = tmp_path / "state"
    res = execute_plan(red_green_plan(repo), _provider(), pl.PlanStore(state / "runs" / "e2e-plan" / "plan.json", sign=True),
                       repo=repo, state_dir=state, accept_untrusted_code=True)
    assert res["status"] == FAILED and "fsmonitor" in " ".join(res["errors"]) and not marker.exists()


def test_h2b_command_env_is_scrubbed_and_git_is_hardened(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/evil")
    monkeypatch.setenv("GIT_DIR", "/evil")
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "k")
    env = bnd.build_env(load_execution_config())
    assert not {"PYTHONPATH", "GIT_DIR", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "HOME", "USERPROFILE", "APPDATA"} & set(env)
    assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_CONFIG_GLOBAL"] == os.devnull and env["GIT_TERMINAL_PROMPT"] == "0"
    from shabi_platform.execution.gitsafe import hardened_argv
    argv = hardened_argv(["status"])
    assert "core.fsmonitor=false" in argv and f"core.hooksPath={os.devnull}" in argv and "protocol.ext.allow=never" in argv


# ============================================================ HIGH 2c: writes anywhere count
@pytest.mark.parametrize("code", [
    "open('ignored.log','w').write('x')",          # .gitignored-style file
    "open('.hidden','w').write('x')",              # hidden file
    "import py_compile; py_compile.compile('calc.py', cfile='calc.pyc')",  # *.pyc
    "open('.git/hooks/pre-commit','w').write('x')",  # hook planting
    "open('.git/config','a').write('[core]\\n')",   # config tampering
    "open('new_dir_file.txt','w').write('x')",
])
def test_h2c_every_write_outside_allowed_paths_or_under_git_is_a_violation(tmp_path, code):
    repo = make_repo(tmp_path / "repo")
    write(repo / ".gitignore", "*.log\n*.pyc\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ignore")
    box = Sandbox.create(repo, tmp_path / "boxes", "run-sec-3")
    try:
        argv = ["{python}", "-c", code]
        b = bnd.ToolBoundary(sandbox=box, task={"id": "t", "allowed_paths": ["tests"], "commands": [{"name": "w", "argv": argv}]},
                             cfg=cfg_with())
        r = b.run_command(argv)
        assert r.allowed and b.violations, code
        assert any(d["action"] == "post_check" for d in b.denials)
    finally:
        box.cleanup()


def test_h2c_violation_fails_the_task_not_just_a_log_line(env):
    repo, state, store = env
    res = run(env, one_task_plan(repo, ["{python}", "-c", "open('.hidden','w').write('x')"]), config=cfg_with())
    assert res["status"] == FAILED
    assert "outside allowed_paths" in json.dumps(store.load()["tasks"][0]["history"])


# ============================================================ HIGH 2d / MEDIUM 5: detached survivors
def test_h2d_detached_grandchild_does_not_outlive_a_normally_exiting_command(env, tmp_path):
    repo, state, store = env
    pidfile = tmp_path / "pid"
    flags = "creationflags=0x00000008|0x00000200" if os.name == "nt" else "close_fds=True"
    script = ("import subprocess,sys,time;"
              f"p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'],{flags});"
              "open(sys.argv[1],'w').write(str(p.pid));time.sleep(0.3)")  # parent exits NORMALLY, child lingers
    res = run(env, one_task_plan(repo, ["{python}", "-c", script, str(pidfile)]), config=cfg_with())
    assert res["status"] == EXECUTED_VERIFIED
    child = int(pidfile.read_text())
    for _ in range(60):
        if not pid_alive(child):
            break
        time.sleep(0.1)
    assert not pid_alive(child), "detached grandchild survived the run"
    assert res["sandbox"]["cleaned"] is True and not any((state / "sandboxes").iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Job Objects are Windows-only")
def test_h2d_windows_commands_run_inside_a_kill_on_close_job():
    from shabi_platform.execution.procs import run_bounded
    r = run_bounded([sys.executable, "-c", "pass"], cwd=os.getcwd(), env=dict(os.environ), timeout=30,
                    max_output_bytes=1000)
    assert r.contained == "job-object"


def test_m5_cleanup_reports_failure_cleanly(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "repo")
    box = Sandbox.create(repo, tmp_path / "boxes", "run-sec-4")
    import shutil as _sh
    monkeypatch.setattr("shabi_platform.execution.sandbox.shutil.rmtree", lambda *a, **k: None)
    monkeypatch.setattr("shabi_platform.execution.sandbox.time.sleep", lambda s: None)
    assert box.cleanup() is False  # reported, not raised
    monkeypatch.undo()
    assert box.cleanup() is True


# ============================================================ MEDIUM 4: evidence honesty
def test_m4_tdd_phase_requires_a_runner_run_pytest_not_printed_output(env):
    repo, state, store = env
    fake = "print('1 failed in 0.01s'); print('E   assert 1 == 2'); import sys; sys.exit(1)"
    plan = one_task_plan(repo, ["{python}", "-c", fake])
    plan["tasks"][0]["commands"][0].update(expect="nonzero", tdd_phase="RED", test_id=TEST_ID)
    res = run(env, plan, config=cfg_with())
    assert res["status"] == BLOCKED_BY_POLICY and "pytest invocation run by the runner" in " ".join(res["errors"])


def test_m4_red_cannot_be_forged_by_a_test_that_prints_assertion_text(env):
    repo, state, store = env
    # a "RED" whose test raises RuntimeError but prints/contains assertion-looking text
    write(repo / "tests" / "test_forge.py",
          "def test_forge():\n    print('E   assert 1 == 2')\n    # AssertionError\n    raise RuntimeError('boom')\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "forge")
    plan = one_task_plan(repo, ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_forge.py::test_forge"])
    plan["tasks"][0]["commands"][0].update(expect="nonzero", tdd_phase="RED", test_id="tests/test_forge.py::test_forge")
    res = run(env, plan)
    assert res["status"] == FAILED
    assert "wrong reason" in json.dumps(store.load()["tasks"][0]["history"])


def test_m4_test_id_must_match_a_junit_testcase(env):
    repo, state, store = env
    plan = one_task_plan(repo, ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_ID], expected_evidence=["ran"])
    plan["tasks"][0]["commands"][0].update(expect="zero", tdd_phase="GREEN", test_id="tests/test_calc.py::test_other")
    plan["tasks"][0]["commands"][0]["argv"] = ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                               "tests/test_calc.py"]
    # base repo test FAILS (bug) -> use the patched state via an in-plan patch task
    plan = pl.new_plan("e2e-plan", str(repo), [
        {"id": "p", "owner": "dev", "risk": "low", "max_retries": 0, "acceptance_criteria": ["x"],
         "expected_evidence": ["ran"], "allowed_paths": ["calc.py", "tests"],
         "commands": [{"name": "apply", "argv": ["git", "apply", "fix.patch"]},
                      {"name": "t", "argv": ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"],
                       "evidence": "ran", "tdd_phase": "GREEN", "test_id": "tests/test_calc.py::test_other"}]}])
    res = run(env, plan)
    assert res["status"] == FAILED
    assert "does not appear in the junit report" in json.dumps(store.load()["tasks"][0]["history"])


def test_m4_incomplete_or_invalid_tdd_cycle_never_reports_executed_verified(env):
    repo, state, store = env
    # GREEN-only (no RED), on an already-fixed commit: every task "passes" but the requested cycle is invalid
    plan = pl.new_plan("e2e-plan", str(repo), [
        {"id": "g", "owner": "dev", "risk": "low", "acceptance_criteria": ["x"], "expected_evidence": ["green_run"],
         "allowed_paths": ["calc.py", "tests"],
         "commands": [{"name": "apply", "argv": ["git", "apply", "fix.patch"]},
                      {"name": "t", "argv": PYTEST_ARGV, "evidence": "green_run", "tdd_phase": "GREEN", "test_id": TEST_ID}]}])
    res = run(env, plan)
    assert res["tasks"] == {"g": "verified"}  # the task itself did run and pass ...
    assert res["status"] != EXECUTED_VERIFIED and res["status"] == FAILED and res.get("tdd_invalid") is True
    assert any("tdd_validation" in e for e in res["errors"])


# ============================================================ MEDIUM 6: hub junction safety
def _make_link(link: Path, target: Path):
    if os.name == "nt":
        cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if cp.returncode != 0:
            pytest.skip("cannot create a junction here: " + cp.stderr)
    else:
        os.symlink(str(target), str(link), target_is_directory=True)


def test_m6_hub_removal_never_follows_junctions_or_symlinks(tmp_path):
    from shabi_platform import skillhub_store as hs
    OWNER_MARKER = hs.OWNER_MARKER
    area = tmp_path / "store"
    owned = area / "abc123"
    owned.mkdir(parents=True)
    (owned / OWNER_MARKER).write_text("{}")
    (owned / "skill.md").write_text("x")
    victim = tmp_path / "victim"
    (victim / "deep").mkdir(parents=True)
    (victim / "precious.txt").write_text("keep me")
    (victim / "deep" / "more.txt").write_text("keep me too")
    _make_link(owned / "link", victim)
    hs._remove_owned(owned, area)
    assert not owned.exists()
    assert (victim / "precious.txt").read_text() == "keep me" and (victim / "deep" / "more.txt").exists()


def test_m6_drop_dir_requires_the_ownership_marker_and_never_descends(tmp_path):
    from shabi_platform import skillhub_store as hs
    store = hs.HubStore(tmp_path / "hub")
    d = store._dir("quarantine", "f" * 64)
    d.mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep")
    _make_link(d / "link", victim)
    with pytest.raises(hs.HubError) as e:  # round 3: an unmarked directory is REFUSED, never "assumed ours"
        store._drop_dir("quarantine", "f" * 64)
    assert e.value.code == "not_owned" and d.exists() and (victim / "precious.txt").exists()
    (d / hs.OWNER_MARKER).write_text("{}")
    store._drop_dir("quarantine", "f" * 64)
    assert not d.exists() and (victim / "precious.txt").exists()


# ============================================================ MEDIUM 7: provider verification spoofing
def test_m7_unsigned_or_edited_live_verification_is_not_verified(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    cfg = fake_harness_cfg(tmp_path)
    prov = build_provider("fake_harness", cfg, state_dir=state)
    spoof = {"fake_harness": {"provider": "fake_harness", "version": "9.9.9", "verified_at": "x"}}
    (state / VERIFICATION_FILE).write_text(json.dumps(spoof))  # what a command/plan author could write
    assert prov.status().status == NOT_VERIFIED and load_live_verification(state, "fake_harness") is None
    spoof["fake_harness"]["sig"] = "0" * 64
    (state / VERIFICATION_FILE).write_text(json.dumps(spoof))
    assert prov.status().status == NOT_VERIFIED
    rec = record_live_verification(state, "fake_harness", "9.9.9", "pilot")
    assert prov.status().status == CONNECTED
    data = json.loads((state / VERIFICATION_FILE).read_text())
    data["fake_harness"]["version"] = "9.9.9"
    data["fake_harness"]["note"] = "edited after signing"
    (state / VERIFICATION_FILE).write_text(json.dumps(data))
    assert prov.status().status == NOT_VERIFIED
    # a record signed for another provider name cannot be replayed
    other = record_live_verification(state, "someone_else", "9.9.9")
    data = json.loads((state / VERIFICATION_FILE).read_text())
    data["fake_harness"] = data["someone_else"]
    (state / VERIFICATION_FILE).write_text(json.dumps(data))
    assert prov.status().status == NOT_VERIFIED


def test_m7_key_is_created_with_restrictive_mode_outside_plan_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    k = keys.user_key("t")
    assert len(k) == 32 and keys.user_key("t") == k
    if os.name != "nt":
        assert (os.stat(tmp_path / "keys" / "t.key").st_mode & 0o077) == 0
    assert keys.verify_record("t", keys.sign_record("t", {"a": 1}))
    assert not keys.verify_record("t", {"a": 2, "sig": keys.sign_record("t", {"a": 1})["sig"]})


# ============================================================ MEDIUM 8: classification is not plan-controlled
def test_m8_plan_cannot_lower_classification_below_project_config(tmp_path):
    repo = make_repo(tmp_path / "repo")  # no .shabi/project.yaml => governance default CONFIDENTIAL
    assert project_classification(repo) == "CONFIDENTIAL"
    state = tmp_path / "state"
    from test_execution_boundary import record_live_verification as rec
    rec(state)
    cfg = fake_harness_cfg(tmp_path)
    plan = harness_plan(repo)  # the plan LABELS itself INTERNAL (and PUBLIC below)
    for label in ("INTERNAL", "PUBLIC"):
        plan["data_classification"] = label
        store = pl.PlanStore(state / "runs" / "h-plan" / "plan.json", sign=True)
        prov = build_provider("fake_harness", cfg, state_dir=state)
        res = execute_plan(plan, prov, store, repo=repo, state_dir=state, config=cfg, accept_untrusted_code=True)
        assert res["status"] == BLOCKED_BY_POLICY and res["classification"] == "CONFIDENTIAL", label
        assert not store.path.exists()


def test_m8_project_config_sets_it_and_plan_may_only_raise(tmp_path):
    repo = make_repo(tmp_path / "repo", classification="INTERNAL")
    assert project_classification(repo) == "INTERNAL"
    state = tmp_path / "state"
    from test_execution_boundary import record_live_verification as rec
    rec(state)
    cfg = fake_harness_cfg(tmp_path)
    prov = build_provider("fake_harness", cfg, state_dir=state)
    plan = harness_plan(repo)
    plan["data_classification"] = "PUBLIC"  # lowering is ignored
    ok = execute_plan(plan, prov, pl.PlanStore(state / "runs" / "h-plan" / "plan.json", sign=True), repo=repo, state_dir=state, config=cfg, accept_untrusted_code=True)
    assert ok["status"] == EXECUTED_UNISOLATED and ok["classification"] == "INTERNAL"
    repo2 = make_repo(tmp_path / "r2" / "repo", classification="INTERNAL")
    plan2 = harness_plan(repo2)
    plan2["data_classification"] = "SECRET"  # raising is honoured
    blocked = execute_plan(plan2, prov, pl.PlanStore(tmp_path / "s2" / "runs" / "h-plan" / "plan.json", sign=True), repo=repo2,
                           state_dir=tmp_path / "s2", config=cfg, accept_untrusted_code=True)
    assert blocked["status"] == BLOCKED_BY_POLICY and blocked["classification"] == "SECRET"
    assert bnd.resolve_classification(["INTERNAL", "PUBLIC", None]) == "INTERNAL"
    assert bnd.resolve_classification(["INTERNAL", "nonsense"]) == "nonsense"  # unparseable fails closed (denied)


# ============================================================ LOW 9: boundary path normalisation
@pytest.mark.parametrize("bad", [".env ", ".env.", ".env.local", "key.pem ", "key.pem.", ".gitmodules", ".gitattributes",
                                 ".githooks/pre-commit", ".gitignore", "tests/.env", "GIT~1/config", ".git /config",
                                 ".git./config", ".GIT/config"])
def test_l9_write_normalises_trailing_dots_and_spaces_and_denies_git_prefixed(tmp_path, bad):
    repo = make_repo(tmp_path / "repo")
    box = Sandbox.create(repo, tmp_path / "boxes", "run-sec-5")
    try:
        b = bnd.ToolBoundary(sandbox=box, task={"id": "t", "allowed_paths": ["."], "commands": []}, cfg=load_execution_config())
        assert not b.write_file(bad, b"x").allowed, bad
        assert not b.read_file(bad).allowed, bad
        assert b.write_file("calc.py", b"x = 1\n").allowed
    finally:
        box.cleanup()


# ============================================================ LOW 10: reopen integrity
def test_l10_reopen_verifies_marker_signature_config_and_hooks(tmp_path):
    repo = make_repo(tmp_path / "repo")
    base = tmp_path / "boxes"
    box = Sandbox.create(repo, base, "run-sec-6")
    try:
        assert Sandbox.reopen(box.run_dir, base).base_sha == box.base_sha
        # tampered clone config (fsmonitor hook planting)
        git(box.work_dir, "config", "core.fsmonitor", "evil")
        with pytest.raises(SandboxError, match="disallowed setting"):
            Sandbox.reopen(box.run_dir, base)
        git(box.work_dir, "config", "--unset", "core.fsmonitor")
        hook = Path(box.work_dir) / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\n")
        with pytest.raises(SandboxError, match="git hook"):
            Sandbox.reopen(box.run_dir, base)
        hook.unlink()
        # forged / unsigned marker
        marker = Path(box.run_dir) / MARKER_NAME
        good = json.loads(marker.read_text())
        forged = dict(good, base_sha="a" * 40)
        marker.write_text(json.dumps(forged))
        with pytest.raises(SandboxError, match="signature invalid"):
            Sandbox.reopen(box.run_dir, base)
        assert box.cleanup() is False  # a forged marker also blocks deletion
        marker.write_text(json.dumps(good))
    finally:
        box.cleanup()


def test_l10_unsigned_run_file_is_ignored(tmp_path):
    from shabi_platform.execution.runner import _read_run, _write_run
    f = tmp_path / "run.json"
    _write_run(f, {"sandbox_run_dir": "x", "inflight": {"start_sha": "a" * 40}})
    assert _read_run(f)["sandbox_run_dir"] == "x"
    data = json.loads(f.read_text())
    data["sandbox_run_dir"] = "C:/Windows"
    f.write_text(json.dumps(data))
    assert _read_run(f) == {}
    f.write_text(json.dumps({"sandbox_run_dir": "x"}))
    assert _read_run(f) == {}


# ============================================================ LOW 11: hub
def test_l11_export_manifest_refuses_overwrite_and_hub_or_repo_paths(tmp_path):
    from shabi_platform.skillhub_store import HubError, HubStore
    hub = HubStore(tmp_path / "hub")
    out = tmp_path / "out" / "manifest.json"
    out.parent.mkdir()
    hub.export_manifest(out)
    assert out.exists()
    with pytest.raises(HubError) as e:
        hub.export_manifest(out)
    assert e.value.code == "dest_exists"
    hub.export_manifest(out, force=True)
    with pytest.raises(HubError) as e:
        hub.export_manifest(tmp_path / "hub" / "manifest.json")
    assert e.value.code == "dest_inside_hub"
    from shabi_platform.registry import platform_root
    with pytest.raises(HubError) as e:
        hub.export_manifest(platform_root() / "docs" / "stolen-manifest.json")
    assert e.value.code == "dest_inside_hub" and not (platform_root() / "docs" / "stolen-manifest.json").exists()
    with pytest.raises(HubError):
        hub.export_manifest(tmp_path / "out")  # a directory


def test_l11_public_ledger_append_cannot_forge_an_approval(tmp_path):
    from shabi_platform.skillhub_store import HubError, HubStore
    hub = HubStore(tmp_path / "hub")
    with pytest.raises(HubError) as e:
        hub.ledger_append("approve", "mallory", {"skill": "x", "version": "1"})
    assert e.value.code == "internal_event"
    assert hub.ledger_append("note", "alice", {"k": 1})["event"] == "note"  # other events still work
    assert hub.verify_ledger()["ok"] is True


def test_l11_hub_cli_token_env_and_warning(tmp_path, monkeypatch, capsys):
    import argparse
    from shabi_platform import skillhub_cli
    parser = argparse.ArgumentParser()
    skillhub_cli.register(parser.add_subparsers())
    hub = ["hub", "--state-dir", str(tmp_path / "hub")]
    args = parser.parse_args(hub + ["approve", "no-such-skill", "--reviewer", "bob", "--token-env", "SHABI_TEST_TOKEN_UNSET"])
    monkeypatch.delenv("SHABI_TEST_TOKEN_UNSET", raising=False)
    assert args.func(args) == 1 and "empty or unset" in capsys.readouterr().out
    args = parser.parse_args(hub + ["approve", "no-such-skill", "--reviewer", "bob"])
    assert args.func(args) == 1 and "--token-env" in capsys.readouterr().out
    args = parser.parse_args(hub + ["approve", "no-such-skill", "--reviewer", "bob", "--token", "hmac-sha256:x"])
    args.func(args)
    assert "WARNING" in capsys.readouterr().err
    args = parser.parse_args(hub + ["export-manifest", "--out", str(tmp_path / "m.json")])
    assert args.func(args) == 0
    args = parser.parse_args(hub + ["export-manifest", "--out", str(tmp_path / "m.json")])
    assert args.func(args) == 1 and "already exists" in capsys.readouterr().out
