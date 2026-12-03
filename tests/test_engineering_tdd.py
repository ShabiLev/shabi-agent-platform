"""TDD runner: real RED/GREEN/REFACTOR through the execution runner (real git repo, real pytest)."""
import copy
import json
from pathlib import Path

import pytest

from shabi_platform import tdd_evidence as te
from shabi_platform.engineering import tdd_runner as tr
from shabi_platform.execution import runner as rn
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import load_execution_config
from execution_fixtures import PYTEST_ARGV, TEST_ID, git, make_repo, needs_git, tree_snapshot, write

pytestmark = needs_git

BROADER = ["{python}", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
FIX = [{"name": "apply_fix", "argv": ["git", "apply", "fix.patch"]}]
REFACTORED = "def add(a, b):\n    # sum of two numbers\n    return a + b\n"


def provider(enabled=True):
    spec = dict(load_execution_config()["providers"]["local_command"], enabled=enabled)
    return LocalCommandProvider("local_command", spec)


@pytest.fixture
def env(tmp_path):
    return make_repo(tmp_path / "repo"), tmp_path / "state"


def retrust(repo):
    """Trust is bound to the HEAD tree: re-trust (OPERATOR API) after the fixture commits more changes."""
    from shabi_platform.execution import trust
    trust.add(repo)


def add_refactor_patch(repo):
    write(repo / "calc.py", "def add(a, b):\n    return a + b\n")
    git(repo, "add", "calc.py")
    write(repo / "calc.py", REFACTORED)
    write(repo / "refactor.patch", git(repo, "diff", "--no-color") + "\n")
    git(repo, "reset", "-q", "--hard")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "refactor patch")
    retrust(repo)


def cycle(env, prov=None, **kw):
    repo, state = env
    args = dict(test_id=TEST_ID, test_argv=PYTEST_ARGV, fix_commands=FIX, allowed_paths=["calc.py", "tests"])
    args.update(kw)
    return tr.run_tdd_cycle(repo, state, prov or provider(), **args)


def test_real_red_green_cycle_is_verified(env):
    repo, _ = env
    head = git(repo, "rev-parse", "HEAD")
    tree = tree_snapshot(repo)
    res = cycle(env)
    assert res["status"] == tr.TDD_VERIFIED, res
    red, green = res["records"]
    assert red["phase"] == "RED" and red["failure_reason"] == "assertion_failure" and red["executed_sha"] == head
    assert green["phase"] == "GREEN" and green["exit_status"] == 0 and green["executed_sha"] != head
    assert res["tdd_validation"]["status"] == te.VALID
    assert git(repo, "rev-parse", "HEAD") == head and tree_snapshot(repo) == tree  # user repo untouched


def test_refactor_and_broader_run(env):
    repo, _ = env
    add_refactor_patch(repo)
    res = cycle(env, refactor_commands=[{"name": "refactor", "argv": ["git", "apply", "refactor.patch"]}], broader_argv=BROADER)
    assert res["status"] == tr.TDD_VERIFIED, res
    assert [r["phase"] for r in res["records"]] == ["RED", "GREEN", "REFACTOR", "BROADER"]
    ref, broad = res["records"][2:]
    assert ref["executed_sha"] == broad["executed_sha"] != res["records"][1]["executed_sha"]


def test_broader_only(env):
    res = cycle(env, broader_argv=BROADER)
    assert res["status"] == tr.TDD_VERIFIED and [r["phase"] for r in res["records"]] == ["RED", "GREEN", "BROADER"]


def test_red_that_already_passes_is_not_proven(tmp_path):
    repo = make_repo(tmp_path / "repo")
    git(repo, "apply", "fix.patch")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "already fixed")
    retrust(repo)
    res = tr.run_tdd_cycle(repo, tmp_path / "state", provider(), test_id=TEST_ID, test_argv=PYTEST_ARGV,
                           fix_commands=[{"name": "noop", "argv": PYTEST_ARGV}], allowed_paths=["calc.py", "tests"])
    assert res["status"] == tr.RED_NOT_PROVEN and res["tasks"]["red"] == "failed" and res["tasks"]["green"] != "verified"
    assert not any(r["phase"] == "GREEN" for r in res["records"])


def test_red_failing_for_import_error_is_not_proven(tmp_path):
    repo = make_repo(tmp_path / "repo")
    write(repo / "tests" / "test_calc.py", "from missing_module import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "broken test")
    retrust(repo)
    res = tr.run_tdd_cycle(repo, tmp_path / "state", provider(), test_id=TEST_ID, test_argv=PYTEST_ARGV, fix_commands=FIX,
                           allowed_paths=["calc.py", "tests"])
    assert res["status"] == tr.RED_NOT_PROVEN
    assert "wrong reason" in " ".join(res["errors"]) or res["tasks"]["red"] == "failed"


def test_weakened_assertion_is_rejected(tmp_path):
    repo = make_repo(tmp_path / "repo")
    write(repo / "tests" / "test_calc.py", "from calc import add\n\n\ndef test_add():\n    pass\n")
    write(repo / "weaken.patch", "")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "wip")
    # RED must fail first, so keep the real failing test at base and weaken it in the 'fix'
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    write(repo / "tests" / "test_calc.py", "from calc import add\n\n\ndef test_add():\n    pass\n")
    write(repo / "weaken.patch", git(repo, "diff", "--no-color") + "\n")
    git(repo, "checkout", "--", "tests/test_calc.py")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "weaken patch")
    retrust(repo)
    res = tr.run_tdd_cycle(repo, tmp_path / "state", provider(), test_id=TEST_ID, test_argv=PYTEST_ARGV,
                           fix_commands=[{"name": "weaken", "argv": ["git", "apply", "weaken.patch"]}],
                           allowed_paths=["calc.py", "tests"])
    assert res["status"] == tr.TDD_INVALID, res
    assert {"WEAKENED_ASSERTIONS"} & {v["code"] for v in res["tdd_validation"]["violations"]}


def test_base_sha_mismatch_refused(env):
    res = cycle(env, expected_base_sha="0" * 40)
    assert res["status"] == tr.BASE_MISMATCH and res["ran"] is False


def test_expected_base_sha_prefix_ok(env):
    repo, _ = env
    res = cycle(env, expected_base_sha=git(repo, "rev-parse", "HEAD")[:12])
    assert res["status"] == tr.TDD_VERIFIED


def test_not_connected_runs_nothing(env):
    repo, state = env
    res = cycle(env, provider(enabled=False))
    assert res["status"] == rn.NOT_CONNECTED and res["ran"] is False and res["records"] == []
    assert not state.exists()


def test_cancelled_cycle_is_not_verified(env):
    token = rn.CancelToken()
    token.set()
    res = cycle(env, cancel_token=token)
    assert res["status"] != tr.TDD_VERIFIED and res["status"] == rn.CANCELLED


def test_builder_validates_inputs(env):
    repo, _ = env
    with pytest.raises(tr.TddRunnerError):
        tr.build_cycle_plan("p", str(repo), test_id="", test_argv=PYTEST_ARGV, fix_commands=[], allowed_paths=["a"])
    with pytest.raises(tr.TddRunnerError):
        tr.build_cycle_plan("p", str(repo), test_id="t", test_argv=PYTEST_ARGV, fix_commands=[], allowed_paths=[])


def test_plan_shape_red_is_nonzero_and_green_same_command(env):
    repo, _ = env
    plan = tr.build_cycle_plan("p", str(repo), test_id=TEST_ID, test_argv=PYTEST_ARGV, fix_commands=FIX, allowed_paths=["calc.py"])
    red = plan["tasks"][0]["commands"][0]
    green = plan["tasks"][1]["commands"][-1]
    assert red["expect"] == "nonzero" and red["tdd_phase"] == "RED" and green["expect"] == "zero" and green["argv"] == red["argv"]
    assert plan["tasks"][1]["deps"] == ["red"]


# ------------------------------------------------------------------ fabricated records

def test_supplied_records_must_match_real_stored_evidence(env):
    res = cycle(env)
    ev = res["evidence_dir"]
    assert tr.verify_records_against_store(res["records"], ev)["status"] == "VERIFIED"
    forged = copy.deepcopy(res["records"])
    forged[0]["executed_sha"] = "b" * 40
    v = tr.verify_records_against_store(forged, ev)
    assert v["status"] == "REJECTED" and v["problems"][0]["code"] == "FABRICATED_RECORD"


def test_invented_red_is_rejected_even_if_the_contract_would_accept_it(env):
    res = cycle(env)
    green = res["records"][1]
    invented = {"test_id": TEST_ID, "base_sha": green["base_sha"], "target_sha": green["target_sha"],
                "executed_sha": green["base_sha"], "command": ["pytest", "-x"], "exit_status": 1, "outcome": "failed",
                "phase": "RED", "failure_reason": "assertion_failure"}
    v = tr.verify_records_against_store([invented, green], res["evidence_dir"])
    assert v["status"] == "REJECTED" and [p["record"] for p in v["problems"]] == [0]


def test_forged_exit_status_is_rejected(env):
    res = cycle(env)
    forged = copy.deepcopy(res["records"])
    forged[1]["exit_status"] = 1
    assert tr.verify_records_against_store(forged, res["evidence_dir"])["status"] == "REJECTED"


def test_non_mapping_record_and_missing_store(tmp_path):
    assert tr.verify_records_against_store(["x"], tmp_path / "nope")["status"] == "REJECTED"


def test_corrupted_evidence_object_is_ignored(env):
    res = cycle(env)
    d = Path(res["evidence_dir"])
    for p in d.glob("*.json"):
        p.write_text("{}")  # hash no longer matches content address
    assert tr.verify_records_against_store(res["records"], d)["status"] == "REJECTED"


# ------------------------------------------------------------------ exceptions

def test_documented_exception_via_tdd_rules():
    exc = tr.record_exception("documentation-only", "README wording only, no behavior touched", "reviewer-b", "dev-a", scope=["docs/*"])
    verdict = te.validate_cycle([], exceptions=[exc], approver_check=lambda a: True)
    assert verdict["status"] == te.EXCEPTION_APPROVED


@pytest.mark.parametrize("args", [
    ("documentation-only", "short", "b", "a"),
    ("documentation-only", "a perfectly long reason here", "same", "SAME"),
    ("made-up-category", "a perfectly long reason here", "b", "a"),
    ("config-only", "a perfectly long reason here", "", "a"),
])
def test_bad_exceptions_are_refused(args):
    with pytest.raises(tr.TddRunnerError):
        tr.record_exception(*args)


def test_exception_does_not_waive_an_unrelated_violation(env):
    res = cycle(env, test_argv=PYTEST_ARGV)
    forged = copy.deepcopy(res["records"])
    forged[1]["skipped"] = 2  # skipped relabeled as pass is not waivable
    exc = tr.record_exception("non-behavioral", "pure rename, behavior is identical", "rev-b", "dev-a", scope=["src/a.py"])
    assert te.validate_cycle(forged, exceptions=[exc], approver_check=lambda a: True)["status"] == te.INVALID


def test_cycle_with_exception_is_labelled_via_validator(env):
    exc = tr.record_exception("environment-unavailable", "legacy system has no runnable test environment", "rev-b", "dev-a", scope=["legacy/*"])
    res = cycle(env, exceptions=[te.sign_exception(exc)])
    assert res["status"] == tr.TDD_VERIFIED and res["tdd_validation"]["status"] == te.VALID  # real evidence needs no waiver


def test_untrusted_repo_is_tdd_unisolated_never_verified(tmp_path):
    repo = make_repo(tmp_path / "repo", trusted=False)
    res = tr.run_tdd_cycle(repo, tmp_path / "state", provider(), test_id=TEST_ID, test_argv=PYTEST_ARGV, fix_commands=FIX,
                           allowed_paths=["calc.py", "tests"], accept_untrusted_code=True)
    assert res["status"] == tr.TDD_UNISOLATED != tr.TDD_VERIFIED
    assert res["trust"] == "target_code_self_reported" and res["runner_status"] == rn.EXECUTED_UNISOLATED
    assert [r["phase"] for r in res["records"]] == ["RED", "GREEN"]


def test_trusted_repo_reports_trust_label(env):
    assert cycle(env)["trust"] == "operator-trusted"


def test_real_run_records_carry_all_five_bindings_and_each_is_required(env):
    """P1-D2-01: the producer emits test identity, base/target SHA, command, exit status and outcome from a real run."""
    res = cycle(env)
    assert res["status"] == tr.TDD_VERIFIED, res
    for rec in res["records"]:
        for binding in ("test_id", "base_sha", "target_sha", "command", "exit_status", "outcome"):
            assert rec.get(binding) not in (None, ""), (rec["phase"], binding)
    for binding in ("test_id", "base_sha", "target_sha", "command", "exit_status", "outcome"):
        broken = copy.deepcopy(res["records"])
        del broken[0][binding]
        verdict = te.validate_cycle(broken)
        assert verdict["status"] == te.INVALID and "MISSING_FIELD" in {v["code"] for v in verdict["violations"]}, binding
