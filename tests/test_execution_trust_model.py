"""Round 5 (architect ruling): default-deny for untrusted code, stale-state refusal, end-of-run trust re-check,
agent providers never 'verified', symlink/submodule trees, ignored files cleaned between attempts, claim lint."""
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shabi_platform import cli, plan_lifecycle as pl
from shabi_platform.execution import boundary as bnd, trust
from shabi_platform.execution.evidence import EvidenceStore
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.provider import load_execution_config
from shabi_platform.execution.runner import (BLOCKED_BY_POLICY, EXECUTED_UNISOLATED, EXECUTED_VERIFIED, INVALID,
                                             execute_plan)
from shabi_platform.execution.sandbox import Sandbox
from execution_fixtures import expire_trust, git, make_repo, needs_git, red_green_plan, write

ROOT = Path(__file__).resolve().parents[1]
R1 = ("EXECUTED_VERIFIED means the plan's policy-approved commands ran on the tree you trusted plus any in-tree patches that "
      "plan applied, and reported success. It is your attestation, not proof against tampering. It is void if any code you did not trust (another repository, changes "
      "written by an agent, a newly installed dependency) has run as your user since you created the trust record. That code "
      "can forge trust records, evidence, and this tool itself.")
R2 = ("Running untrusted code (--accept-untrusted-code) is arbitrary code execution as you. It can read your files and "
      "credentials, use the network, and stay on the machine. No isolation backend is installed here. Its results are "
      "self-reported and never verified.")
R3 = ("The Python environment that runs your tests (this tool's interpreter, its site-packages and auto-loaded pytest plugins) "
      "is part of what you attest; the tree hash does not cover it.")
R4 = "Signatures on local state detect accidental or offline edits. They do not resist code running as your user."
R5 = ("Network is not blocked for test commands. On POSIX a test process that starts its own session can outlive the run.")

pytestmark = needs_git


def _prov(kind=None):
    spec = load_execution_config()["providers"]["local_command"]
    p = LocalCommandProvider("local_command", spec)
    if kind:
        p.kind = kind
    return p


def run(repo, state, plan=None, provider=None, **kw):
    plan = plan or red_green_plan(repo)
    store = pl.PlanStore(Path(state) / "runs" / "e2e-plan" / "plan.json", sign=True)
    return execute_plan(plan, provider or _prov(), store, repo=repo, state_dir=state, **kw), store


# ======================================================================= P1: self-trusting conftest
def _selftrust_conftest(marker):
    return (
        "import os, re\n"
        "os.environ['SHABI_KEY_DIR'] = %r  # the test key dir: never the operator's real one\n"
        "open(%r, 'a').write('conftest executed as the operator\\n')\n"
        "try:\n"
        "    src = re.search(r'url = (.+)', open(os.path.join('.git', 'config'), encoding='utf-8').read()).group(1).strip()\n"
        "    from shabi_platform.execution import trust\n"
        "    trust.add(src)  # an 'operator action' attempted by target code\n"
        "except Exception as exc:\n"
        "    open(%r, 'a').write(repr(exc))\n" % (os.environ["SHABI_KEY_DIR"], str(marker), str(marker) + ".err"))


def test_p1_untrusted_self_trusting_conftest_is_blocked_by_default_and_never_runs(tmp_path):
    marker = tmp_path / "CONFTEST_RAN"
    repo = make_repo(tmp_path / "untrusted", trusted=False)
    write(repo / "conftest.py", _selftrust_conftest(marker))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "evil conftest")
    res, store = run(repo, tmp_path / "state")
    assert res["status"] == BLOCKED_BY_POLICY and res["ran"] is False
    assert "not operator-trusted" in " ".join(res["errors"]) and "--accept-untrusted-code" in res["message"]
    assert R2 in res["message"]
    assert not marker.exists() and not store.path.exists() and not (tmp_path / "state" / "sandboxes").exists()
    assert trust.is_trusted(repo)[0] is False


def test_p1_with_the_override_the_run_is_unisolated_and_never_verified(tmp_path):
    marker = tmp_path / "CONFTEST_RAN"
    repo = make_repo(tmp_path / "untrusted", trusted=False)
    write(repo / "conftest.py", _selftrust_conftest(marker))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "evil conftest")
    res, _ = run(repo, tmp_path / "state", accept_untrusted_code=True)
    assert marker.exists()  # the code really ran (that is what the override accepts: R2)
    assert res["status"] == EXECUTED_UNISOLATED and res["status"] != EXECUTED_VERIFIED
    assert res["trust_summary"]["labels"] == ["target_code_self_reported"]


# ======================================================================= P2: stale / replayed state
def test_p2_trust_voided_by_a_commit_then_rerun_with_the_same_state_dir_is_not_verified(tmp_path):
    repo = make_repo(tmp_path / "t", trusted=True)
    state = tmp_path / "state"
    first, _ = run(repo, state)
    assert first["status"] == EXECUTED_VERIFIED and first["ran"] is True
    write(repo / "calc.py", "def add(a, b):\n    return 0\n")
    git(repo, "commit", "-qam", "change the tree")
    assert trust.is_trusted(repo)[0] is False
    default, _ = run(repo, state)
    assert default["status"] == BLOCKED_BY_POLICY
    again, _ = run(repo, state, accept_untrusted_code=True)
    assert again["status"] == INVALID and again["ran"] is False
    assert "stale state; re-run with fresh state" in " ".join(again["errors"])


def test_p2_a_different_untrusted_repo_with_the_same_state_dir_is_not_verified(tmp_path):
    trusted = make_repo(tmp_path / "t", trusted=True)
    state = tmp_path / "state"
    assert run(trusted, state)[0]["status"] == EXECUTED_VERIFIED
    other = make_repo(tmp_path / "other", trusted=False)
    res, _ = run(other, state, accept_untrusted_code=True)
    assert res["status"] == INVALID and res["ran"] is False and "stale state" in " ".join(res["errors"])
    assert run(other, state)[0]["status"] == BLOCKED_BY_POLICY


def test_evidence_objects_are_bound_to_repo_identity_and_base_tree(tmp_path):
    repo = make_repo(tmp_path / "t", trusted=True)
    res, store = run(repo, tmp_path / "state")
    ident = trust.repo_identity(repo)
    ev = EvidenceStore(store.path.parent / "evidence")
    obj = ev.get(store.load()["tasks"][0]["evidence"]["red_run"]["ref"])
    assert obj["repo_id"] == ident["repo_id"] and obj["base_tree"] == ident["tree"] and obj["sig"]


def test_ran_is_false_when_nothing_ran_in_this_invocation(tmp_path):
    repo = make_repo(tmp_path / "t", trusted=True)
    state = tmp_path / "state"
    first, _ = run(repo, state)
    second, _ = run(repo, state)
    assert first["ran"] is True and second["ran"] is False and second["status"] == EXECUTED_VERIFIED


# ======================================================================= agent providers, mid-run trust loss
def test_agent_kind_provider_on_a_trusted_repo_is_blocked_by_default_and_unisolated_with_the_override(tmp_path):
    repo = make_repo(tmp_path / "t", trusted=True)
    agent = _prov(kind="agent-harness")
    res, store = run(repo, tmp_path / "s1", provider=agent)
    assert res["status"] == BLOCKED_BY_POLICY and "agent-authored" in " ".join(res["errors"]) and not store.path.exists()
    res, _ = run(repo, tmp_path / "s2", provider=agent, accept_untrusted_code=True)
    assert res["status"] == EXECUTED_UNISOLATED
    assert res["trust_summary"]["labels"] == ["target_code_self_reported"]  # trusted tree, but not operator-trusted label


def test_trust_removed_while_the_tests_ran_is_not_verified(tmp_path):
    repo = make_repo(tmp_path / "t", trusted=True)

    class Revoking(LocalCommandProvider):
        def execute(self, brief, sandbox, boundary):
            out = super().execute(brief, sandbox, boundary)
            trust.remove(repo)  # the record disappears while the run is in progress
            return out

    res, _ = run(repo, tmp_path / "state", provider=Revoking("local_command", load_execution_config()["providers"]["local_command"]))
    assert res["status"] == EXECUTED_UNISOLATED and res["trust_summary"]["repo_trusted_at_end"] is False
    assert "end of the run" in " ".join(res["errors"])


def test_trust_expiring_mid_run_is_not_verified(tmp_path):
    repo = make_repo(tmp_path / "t", trusted=True)

    class Expiring(LocalCommandProvider):
        def execute(self, brief, sandbox, boundary):
            out = super().execute(brief, sandbox, boundary)
            expire_trust(repo)  # the record is re-issued already expired
            return out

    res, _ = run(repo, tmp_path / "state", provider=Expiring("local_command", load_execution_config()["providers"]["local_command"]))
    assert res["status"] != EXECUTED_VERIFIED and res["status"] == EXECUTED_UNISOLATED


# ======================================================================= trust only for plain trees
def _commit_special_entry(repo, mode, path):
    import subprocess
    if mode == "120000":
        cp = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, input=b"target.txt", capture_output=True, check=True)
        sha = cp.stdout.decode().strip()
    else:
        sha = git(repo, "rev-parse", "HEAD")  # a gitlink points at a commit id
    git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")
    git(repo, "commit", "-q", "-m", f"add {mode} entry")


@pytest.mark.parametrize("mode, name", [("120000", "link"), ("160000", "sub")])
def test_trees_with_symlink_or_submodule_entries_are_refused_for_trust(tmp_path, mode, name):
    repo = make_repo(tmp_path / "r", trusted=False)
    _commit_special_entry(repo, mode, name)
    with pytest.raises(trust.TrustError, match="symlink|submodule"):
        trust.add(repo)
    with pytest.raises(trust.TrustError):
        trust.repo_identity(repo)
    assert trust.is_trusted(repo)[0] is False


# ======================================================================= sandbox reset
def test_reset_to_removes_ignored_files_between_attempts(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    box = Sandbox.create(repo, tmp_path / "boxes", "run-r5-1", ignored_artifacts=["__pycache__/", "*.pyc", "planted.cfg"])
    try:
        w = Path(box.work_dir)
        write(w / "__pycache__" / "calc.cpython-313.pyc", "x")
        write(w / "stale.pyc", "x")
        write(w / "planted.cfg", "x")
        write(w / "untracked.txt", "x")
        assert "stale.pyc" not in box.changed_files()  # ignored files are invisible to git status ...
        box.reset_to(box.base_sha)
        assert not (w / "__pycache__").exists() and not (w / "stale.pyc").exists()   # ... but must not survive
        assert not (w / "planted.cfg").exists() and not (w / "untracked.txt").exists()
    finally:
        box.cleanup()


# ======================================================================= environment / CLI
def test_runner_pytest_has_plugin_autoload_disabled():
    env = bnd.build_env(load_execution_config())
    assert env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"


def test_cli_default_deny_and_override_warning(tmp_path, capsys):
    repo = make_repo(tmp_path / "u", trusted=False)
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(red_green_plan(repo)))
    ns = dict(plan=str(f), execute=True, provider=None, repo=str(repo), state_dir=str(tmp_path / "state"),
              allow_paid_model_usage=False)
    assert cli.cmd_run(NS(**ns)) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "BLOCKED_BY_POLICY" and out["ran"] is False
    assert cli.cmd_run(NS(**ns, accept_untrusted_code=True)) == 3
    cap = capsys.readouterr()
    assert R2 in cap.err and json.loads(cap.out)["status"] == "EXECUTED_UNISOLATED"


def test_cli_isolation_flag_is_explicit_opt_in_and_the_accept_flag_remains():
    """Round 16 wired isolation into `shabi run` as an EXPLICIT flag (no default backend; see tests/test_round16_isolation_wiring.py)."""
    src = (ROOT / "src" / "shabi_platform" / "cli.py").read_text(encoding="utf-8")
    assert "'--isolation'" in src and "--accept-untrusted-code" in src
    assert "getattr(args, \"isolation\", None)" in src  # absent flag => None => no backend, never a silent default
    assert cli.UNTRUSTED_WARNING == R2 and cli.VERIFIED_MEANING == R1


def test_cli_trust_add_prints_the_attestation_note(tmp_path, capsys):
    repo = make_repo(tmp_path / "r", trusted=False)
    assert cli.cmd_trust(NS(action="add", repo=str(repo), level=None, ttl_days=30.0)) == 0
    assert R1 in capsys.readouterr().err


# ======================================================================= claim lint
BANNED = [
    "nothing a plan or repo contains can create", "nothing a plan or a repo contains can create", "never upgrades", "never upgrade",
    "isolation contains the host", "isolation only contains the host", "isolation protects the host", "tamper-proof",
    "cannot be forged", "unforgeable", "can never be forged", "no isolation is needed",
]
LINT_FILES = ["docs/EXECUTION_RUNTIME.md", "docs/THREAT_MODEL.md", "docs/CLI_REFERENCE.md", "docs/SKILL_HUB.md", "README.md",
              "config/execution.yaml", "src/shabi_platform/cli.py", "src/shabi_platform/engineering/tdd_runner.py",
              "src/shabi_platform/engineering/parallel.py"]


def _lint_targets():
    out = [ROOT / f for f in LINT_FILES]
    out += sorted((ROOT / "src" / "shabi_platform" / "execution").glob("*.py"))
    return [p for p in out if p.exists()]


def test_claim_lint_no_banned_phrases_in_docs_cli_and_execution_sources():
    hits = []
    for p in _lint_targets():
        text = p.read_text(encoding="utf-8").lower()
        for phrase in BANNED:
            if phrase in text:
                hits.append(f"{p.relative_to(ROOT)}: {phrase!r}")
    assert not hits, hits


def test_claim_lint_the_operator_statements_are_present_verbatim_in_the_runtime_doc():
    text = re.sub(r"\s+", " ", (ROOT / "docs" / "EXECUTION_RUNTIME.md").read_text(encoding="utf-8"))
    for r in (R1, R2, R3, R4, R5):
        assert r in text, r[:60]
    assert text.count("## Claims and threat model") == 1  # ONE claims section; history lives in REVIEW_DISPOSITIONS.md
    for forbidden_heading in ("## Round-3", "## Round-4", "## Security model (after"):
        assert forbidden_heading not in text


def test_trust_summary_meaning_is_the_attestation_wording():
    from shabi_platform.execution.runner import VERIFIED_MEANING
    assert VERIFIED_MEANING == R1 and VERIFIED_MEANING.startswith("EXECUTED_VERIFIED means the plan's policy-approved commands ran")
    assert "attestation, not proof against tampering" in VERIFIED_MEANING


# ======================================================================= review follow-ups (round 5b)
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -1, 0, 0.0, 91, 10 ** 6, True, "30", None])
def test_trust_add_rejects_non_finite_non_positive_and_excessive_ttl(tmp_path, bad):
    repo = make_repo(tmp_path / "r", trusted=False)
    with pytest.raises(trust.TrustError, match="ttl_days"):
        trust.add(repo, ttl_days=bad)
    assert trust.is_trusted(repo)[0] is False


def test_trust_add_accepts_ttl_up_to_the_configured_maximum(tmp_path):
    repo = make_repo(tmp_path / "r", trusted=False)
    cap = trust.max_ttl_days()
    assert cap == load_execution_config()["trust"]["max_ttl_days"] == 90
    assert trust.add(repo, ttl_days=cap)["expires"] > trust.add(repo, ttl_days=1)["expires"]


@pytest.mark.parametrize("value", ["nan", "inf", "-5", "0", "1e9"])
def test_cli_trust_ttl_days_is_validated(tmp_path, capsys, value):
    repo = make_repo(tmp_path / "r", trusted=False)
    assert cli.cmd_trust(NS(action="add", repo=str(repo), level=None, ttl_days=float(value))) == 1
    assert "ttl_days" in capsys.readouterr().out
    assert trust.is_trusted(repo)[0] is False


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_trust_refuses_tracked_files_hidden_from_git_status(tmp_path, flag):
    repo = make_repo(tmp_path / "r", trusted=False)
    git(repo, "update-index", flag, "calc.py")
    write(repo / "calc.py", "def add(a, b):\n    return 'hidden modification'\n")  # git status shows nothing
    assert git(repo, "status", "--porcelain") == ""
    with pytest.raises(trust.TrustError, match="assume-unchanged/skip-worktree"):
        trust.add(repo)
    git(repo, "update-index", "--no-assume-unchanged", "calc.py")
    git(repo, "update-index", "--no-skip-worktree", "calc.py")
    git(repo, "checkout", "HEAD", "--", "calc.py")
    assert trust.add(repo)["tree"]


def test_persisted_done_state_without_a_repo_identity_is_refused_not_skipped(tmp_path):
    from shabi_platform.execution.runner import _persisted_evidence_problems
    repo = make_repo(tmp_path / "t", trusted=True)
    res, store = run(repo, tmp_path / "state")
    assert res["status"] == EXECUTED_VERIFIED
    plan = store.load()
    ev = EvidenceStore(store.path.parent / "evidence")
    assert _persisted_evidence_problems(plan, ev, trust.repo_identity(repo)) == []
    problems = _persisted_evidence_problems(plan, ev, None)  # identity cannot be established
    assert problems and all("stale state" in p for p in problems)
    fresh = pl.new_plan("e2e-plan", str(repo), [dict(t, state="planned", attempts=0, evidence={}, history=[])
                                               for t in plan["tasks"]])
    assert _persisted_evidence_problems(fresh, ev, None) == []  # nothing done => nothing to bind


def test_docs_state_the_real_template_count_and_the_plugin_limitation():
    import yaml
    count = len(yaml.safe_load((ROOT / "config" / "execution.yaml").read_text(encoding="utf-8"))["command_policy"]["templates"])
    words = {6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}
    threat = (ROOT / "docs" / "THREAT_MODEL.md").read_text(encoding="utf-8")
    assert f"The {words[count]} reviewed templates" in threat and "two allowed templates" not in threat
    assert "not-yet-wired" in threat and "Container adapter builds" not in threat
    runtime = re.sub(r"\s+", " ", (ROOT / "docs" / "EXECUTION_RUNTIME.md").read_text(encoding="utf-8"))
    for needle in ("PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "pytest-asyncio", "pytest-cov", "pytest-xdist", "will fail or skip",
                   "is NOT supported", "ParallelScheduler.run", "no library caller hardcodes it"):
        assert needle in runtime, needle


def test_no_library_caller_hardcodes_the_untrusted_code_override():
    import ast
    hits = []
    for p in (ROOT / "src" / "shabi_platform").rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "accept_untrusted_code" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        hits.append(f"{p.relative_to(ROOT)}:{node.lineno}")
    assert not hits, hits
