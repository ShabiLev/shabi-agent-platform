"""Round 7 (P1-P-03): checkpoints carry decisions, commands/results, tool versions, reviewer obligations and budget; secrets
REJECT the write; resume validates against schemas/engineering-checkpoint.schema.json."""
import copy
import json
from pathlib import Path

import pytest

from shabi_platform.engineering import checkpoint as cp
from shabi_platform.execution.evidence import EvidenceStore
from execution_fixtures import git, make_repo, needs_git

pytestmark = needs_git

REQUIRED = ["schema", "id", "created", "repo", "branch", "base_sha", "current_sha", "dirty", "plan", "next_action", "evidence",
            "worktrees", "gates", "decisions", "commands", "tool_versions", "reviewer_obligations", "budget", "content_sha256"]


@pytest.fixture
def env(tmp_path):
    repo = make_repo(tmp_path / "repo")
    git(repo, "checkout", "-q", "-b", "feature")
    return repo, tmp_path / "state", EvidenceStore(tmp_path / "evidence")


def plan_for(store, sha):
    ref = store.put({"executed_sha": sha, "task_id": "T1", "exit_code": 0})
    return {"id": "plan-1", "revision": 3, "root": ".", "tasks": [
        {"id": "T1", "owner": "dev", "risk": "high", "reviewer": "rita", "allowed_paths": ["calc.py"], "state": "review-needed",
         "evidence": {"unit": {"passed": True, "ref": ref}}},
        {"id": "T2", "owner": "dev", "risk": "low", "allowed_paths": ["docs"], "state": "planned", "evidence": {}}]}


def write(env, **kw):
    repo, state, store = env
    return cp.write_checkpoint(repo, state, plan=plan_for(store, git(repo, "rev-parse", "HEAD")), evidence_store=store,
                               next_action="run T2", requirement_ids=["R-1"], gates={"tests": "PASSED"}, **kw)


FULL = dict(decisions=["chose sequential fallback", "kept FAST profile"],
            commands=[{"argv": ["python", "-m", "pytest", "-q"], "exit_code": 0, "result": "12 passed", "evidence_ref": "sha256:" + "a" * 64},
                      {"command": "git status", "exit_code": 0, "result": "clean"}],
            tool_versions={"python": "3.12.1", "git": "2.45.0"},
            reviewer_obligations=[{"task": "T9", "reviewer": "rita", "kind": "security-review"}],
            budget={"tokens_used": 1200, "tokens_limit": 50000, "elapsed_seconds": 91})


def test_checkpoint_records_decisions_commands_tool_versions_obligations_and_budget(env):
    body = write(env, **FULL)["checkpoint"]
    assert set(REQUIRED) <= set(body)
    assert body["decisions"] == FULL["decisions"]
    assert body["commands"][0] == {"command": "python -m pytest -q", "exit_code": 0, "result": "12 passed",
                                   "evidence_ref": "sha256:" + "a" * 64}
    assert body["tool_versions"] == FULL["tool_versions"] and body["budget"]["tokens_used"] == 1200
    kinds = {(o["task"], o["kind"]) for o in body["reviewer_obligations"]}
    assert ("T9", "security-review") in kinds and ("T1", "independent-review") in kinds  # T1 derived from review-needed
    assert cp.schema_problems(body) == []


def test_new_fields_default_to_empty_and_budget_is_null_when_unknown(env):
    body = write(env)["checkpoint"]
    assert body["decisions"] == [] and body["commands"] == [] and body["tool_versions"] == {} and body["budget"] is None
    assert cp.schema_problems(body) == []


def secret_samples():
    return {
        "aws": "AKIA" + "ABCDEFGHIJKLMNOP",
        "github": "ghp_" + "a" * 36,
        "bearer": "Authorization: Bearer " + "abcdef0123456789abcdef",
        "jwt": "eyJ" + "a" * 12 + "." + "b" * 12 + "." + "c" * 8,
        "pem": "-----BEGIN " + "PRIVATE KEY-----",
        "url-cred": "https://user:" + "hunter2pass" + "@example.com/x",
    }


@pytest.mark.parametrize("name", list(secret_samples()))
@pytest.mark.parametrize("field", ["decisions", "commands", "next_action", "label", "tool_versions", "budget", "gates"])
def test_secret_looking_values_reject_the_checkpoint_write(env, name, field):
    repo, state, store = env
    secret = secret_samples()[name]
    kw = dict(FULL)
    next_action, label, gates = "run T2", "", {"tests": "PASSED"}
    if field == "decisions":
        kw["decisions"] = ["use " + secret]
    elif field == "commands":
        kw["commands"] = [{"command": "curl " + secret, "exit_code": 0, "result": "ok"}]
    elif field == "next_action":
        next_action = "export " + secret
    elif field == "label":
        label = secret
    elif field == "tool_versions":
        kw["tool_versions"] = {"tool": secret}
    elif field == "budget":
        kw["budget"] = {"note": secret}
    elif field == "gates":
        gates = {"tests": secret}
    with pytest.raises(cp.CheckpointError, match="REJECTED"):
        cp.write_checkpoint(repo, state, plan=plan_for(store, git(repo, "rev-parse", "HEAD")), evidence_store=store,
                            next_action=next_action, label=label, gates=gates, **kw)
    d = cp.checkpoint_dir(state, cp.repo_facts(repo)["top"])
    assert not d.exists() or not list(d.glob("0*-*.json"))  # nothing was written


def test_secret_named_key_with_a_string_value_rejects_but_numeric_token_counts_are_fine(env):
    repo, state, store = env
    with pytest.raises(cp.CheckpointError, match="REJECTED"):
        write(env, budget={"api_key": "not-a-number" "-but-a-secret" "-value"})
    body = write(env, budget={"tokens_used": 12, "token_limit": 100})["checkpoint"]
    assert body["budget"]["tokens_used"] == 12


def test_resume_validates_the_checkpoint_against_the_schema(env):
    repo, state, store = env
    res = write(env, **FULL)
    ok = cp.resume_check(repo, res["checkpoint"], state_root=state, evidence_store=store, claim=False)
    assert ok["status"] in (cp.OK, cp.REVALIDATE) and ok["reviewer_obligations"] and ok["decisions"] == FULL["decisions"]
    for field in ("decisions", "commands", "tool_versions", "reviewer_obligations", "budget"):
        broken = copy.deepcopy(res["checkpoint"])
        del broken[field]
        broken["content_sha256"] = cp.canonical_hash({k: v for k, v in broken.items() if k != "content_sha256"})
        out = cp.resume_check(repo, broken, state_root=state, evidence_store=store, claim=False)
        assert out["status"] == cp.INVALID and "schema" in out["problems"][0]["message"] and field in out["problems"][0]["message"], field


def test_loading_a_checkpoint_file_missing_spec_fields_is_invalid(env, tmp_path):
    repo, state, store = env
    body = write(env)["checkpoint"]
    del body["tool_versions"]
    body["content_sha256"] = cp.canonical_hash({k: v for k, v in body.items() if k != "content_sha256"})
    path = tmp_path / "old.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    out = cp.resume_check(repo, str(path), state_root=state, claim=False)
    assert out["status"] == cp.INVALID and "schema" in out["problems"][0]["message"]


def test_schema_file_requires_the_spec_p_fields():
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "engineering-checkpoint.schema.json").read_text(encoding="utf-8"))
    assert {"decisions", "commands", "tool_versions", "reviewer_obligations", "budget"} <= set(schema["required"])
