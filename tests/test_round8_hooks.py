"""Round 8: push gate is an ALLOWLIST with fail-closed default (reviewer's exact bypass inputs); completion gate evidence is
bound to plan+task; production resolver wiring."""
import json
import random
import re

import pytest

from shabi_platform import evidence_refs as er
from shabi_platform.engineering import gitcmd
from shabi_platform.engineering import hook_dispatcher as hd
from execution_fixtures import git, make_repo, needs_git

KEY = b"k" * 32


def feat(_path=None):
    return "feat"


def verdict(cmd, branch="feat", protected=("main", "master")):
    return gitcmd.assess_push(cmd, protected=protected, branch_resolver=lambda _p=None: branch)


REVIEWER_DENY = [
    "env -i git push -f",
    "git\n push -f",
    "git\\\n push -f",
    'echo "$(git push -f)"',
    'git push "$(echo -f)"',
    "git push origin $BR",
    "git push --mir",
    "git push --del origin x",
    "git push --prun",
    'env -S "git push -f"',
    'powershell "git push -f"',
    'bash -c "$CMD"',
    "find . -maxdepth 0 -exec git push -f ; ",
    "find . -exec git push --force {} +",
    "python -c \"import os; os.system('git push -f')\"",
    "node -e \"require('child_process').execSync('git push -f')\"",
    "git send-pack --force origin",
    "git config push.default current",
    "git config remote.origin.push +refs/*:refs/*",
    "git push -f origin feat:main",
    "git push origin HEAD:main",
    "git push origin +HEAD:main",
    # extra forms
    "git push --force", "git push -f", "git push --mirror", "git push origin :topic", "git push --tags", "git push --dry-run",
    "git push -u -f origin x", "git push origin feat x", "GIT push -f", "git.exe push -f", "/usr/bin/git push -f",
    "'git' 'push' -f", 'g""it push -f', "git pu\\sh -f", "git​ push -f", "ｇｉｔ push -f", "git push -f # ok",
    "git push; rm -rf x", "git push && echo hi", "git push | cat", "git push > out", "git push\tfeat", "git push feat\n",
    "sudo git push", "command git push", "time git push", "nice git push", "xargs git push", "sh -c 'git push'", "cmd /c git push -f",
    "pwsh -c git push", "eval git push", "git -c alias.p=push p", "git -c x=y push", "git --git-dir=x push", "git push -C x",
    "git push origin 'feat'", "git push origin $(echo feat)", "git push origin `echo feat`", "git push -uf origin x",
    "git push --force-with-lease", "git push --follow-tags", "$G push", "git remote add --mirror=push o u",
]


@pytest.mark.parametrize("cmd", REVIEWER_DENY)
def test_reviewer_inputs_are_denied(cmd):
    v = verdict(cmd)
    assert v["push_class"] is True and v["allowed"] is False, cmd
    assert v["reason"]


def test_denied_reason_is_the_fail_closed_message():
    assert verdict("git push -f")["reason"] == "unverifiable git push (fail closed); use the plain form or push from a human shell"


@pytest.mark.parametrize("cmd", ["git push", "git push origin feat/x", "git push -u origin my-branch", "git -C ../repo push",
                                 "git push --set-upstream origin my-branch", "git push origin HEAD", "git push origin", "git.exe push origin x"])
def test_plain_forms_are_allowed_on_a_non_protected_branch(cmd):
    v = verdict(cmd)
    assert v["allowed"] is True, (cmd, v)


@pytest.mark.parametrize("cmd", ["git push origin main", "git push origin master", "git push origin refs/heads/main", "git push main",
                                 "git push origin MAIN", "git push -u origin main"])
def test_destination_in_protected_list_is_denied(cmd):
    v = verdict(cmd)
    assert v["allowed"] is False and v["destination"], (cmd, v)


@pytest.mark.parametrize("cmd", ["git push", "git push origin HEAD", "git push -u origin", "git -C ../repo push"])
def test_head_or_implicit_destination_on_a_protected_current_branch_is_denied(cmd):
    assert verdict(cmd, branch="main")["allowed"] is False


def test_unknown_current_branch_fails_closed():
    assert gitcmd.assess_push("git push", branch_resolver=lambda _p=None: None)["allowed"] is False
    assert gitcmd.assess_push("git push", branch_resolver=None)["allowed"] is False

    def boom(_p=None):
        raise RuntimeError("x")
    assert gitcmd.assess_push("git push", branch_resolver=boom)["allowed"] is False


def test_the_c_path_is_given_to_the_branch_resolver():
    seen = []
    gitcmd.assess_push("git -C ../repo push", branch_resolver=lambda p=None: seen.append(p) or "feat")
    assert seen == ["../repo"]


@pytest.mark.parametrize("cmd", ["git status", "git log --oneline", "echo hello world", "ls -la", "git commit -m wip", "pip install digit"])
def test_non_push_commands_are_not_push_class(cmd):
    assert verdict(cmd)["push_class"] is False


# ------------------------------------------------------------------ property-style fuzz

_ORACLE = re.compile(r"git(?:\.exe)? (?:-C [A-Za-z0-9._/\\:-]+ )?push(?: (?:-u|--set-upstream))?(?: [A-Za-z0-9._][A-Za-z0-9._/-]*){0,2}")
_POOL = ["git", "GIT", "git.exe", "/usr/bin/git", "'git'", '"git"', "g''it", "push", "'push'", "pu\\sh", "-f", "--force", "-u", "-C", "..",
         "origin", "main", "feat", "HEAD", "+HEAD:main", "feat:main", ":x", "--mirror", "--mir", "--delete", "--prune", "&&", ";", "|",
         "$(echo", ")", "`x`", "$BR", "-c", "alias.p=push", "env", "sudo", "bash", "-c", "\"git push -f\"", "\n", "\\\n", "​",
         "send-pack", "config", "push.default", "remote", "xargs", "find", "-exec", "python", "node", "-e", "time"]


def _is_pushish(cmd: str) -> bool:
    flat = cmd.replace("\\\n", "").replace("'", "").replace('"', "").replace("\\", "").replace("​", "").casefold()
    return bool(re.search(r"(?<![a-z0-9_])git(?:\.exe)?(?![a-z0-9_])", flat) and re.search(r"(?<![a-z0-9_])push(?![a-z0-9_])", flat))


def test_fuzz_any_git_push_command_off_the_exact_simple_form_is_never_allowed():
    rnd = random.Random(8)
    checked = 0
    for _ in range(6000):
        n = rnd.randint(2, 9)
        cmd = rnd.choice([" ", " ", "  ", "\t"]).join(rnd.choice(_POOL) for _ in range(n))
        if not _is_pushish(cmd):
            continue
        checked += 1
        v = verdict(cmd, branch="feat")
        if v["allowed"]:
            assert _ORACLE.fullmatch(cmd), f"allowed but not the exact simple form: {cmd!r}"
            assert "main" not in cmd.split()[2:], cmd
    assert checked > 500


@pytest.mark.parametrize("seed", range(3))
def test_fuzz_mutations_of_the_allowed_form_never_open_a_hole(seed):
    rnd = random.Random(seed)
    base = "git push -u origin feat"
    inserts = ["-f", "--force", "+x", ":y", ";", "&&", "|", "$(x)", "`x`", "\n", "\\\n", "​", ">", "<", "(", ")", "{", "}", "$", "'"]
    for _ in range(800):
        parts = base.split(" ")
        parts.insert(rnd.randint(0, len(parts)), rnd.choice(inserts))
        cmd = rnd.choice([" ", ""]).join(parts) if rnd.random() < 0.2 else " ".join(parts)
        v = verdict(cmd)
        if v["allowed"] and _is_pushish(cmd):
            assert _ORACLE.fullmatch(cmd), cmd


# ------------------------------------------------------------------ dispatcher integration

def signed(ev):
    ev = dict(ev)
    ev["signature"] = hd.sign_event(ev, KEY)
    return ev


def pre_tool(project, cmd, eid):
    return signed({"schema_version": 1, "event_id": eid, "harness": "claude", "event": "pre_tool", "project_dir": str(project),
                   "session_id": "s", "payload": {"tool_name": "Bash", "tool_input": {"command": cmd}}, "context": {}})


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("SHABI_HOOK_KEY", raising=False)
    monkeypatch.delenv("SHABI_HOOK_ACTIVE", raising=False)


@needs_git
@pytest.mark.parametrize("branch", ["feat-a", "main"])
def test_dispatcher_denies_every_reviewer_input_on_any_branch(tmp_path, branch):
    repo = make_repo(tmp_path / "proj")
    git(repo, "checkout", "-q", "-B", branch)
    d = hd.HookDispatcher(repo, tmp_path / "state", key=KEY)
    for i, cmd in enumerate(REVIEWER_DENY[:40]):
        res = d.handle(json.dumps(pre_tool(repo, cmd, f"r{i}")))
        assert res["lifecycle_event"] == "before_push" and res["decision"]["action"] == "DENY", (cmd, res["decision"])


@needs_git
def test_dispatcher_allows_plain_push_only_to_non_protected(tmp_path):
    repo = make_repo(tmp_path / "proj")
    git(repo, "checkout", "-q", "-B", "feat-a")
    d = hd.HookDispatcher(repo, tmp_path / "state", key=KEY)
    ok = d.handle(json.dumps(pre_tool(repo, "git push", "a1")))
    assert ok["decision"]["action"] == "ALLOW"
    ok2 = d.handle(json.dumps(pre_tool(repo, "git -C . push -u origin my-branch", "a2")))
    assert ok2["decision"]["action"] == "ALLOW"
    bad = d.handle(json.dumps(pre_tool(repo, "git push origin main", "a3")))
    assert bad["decision"]["action"] == "DENY"
    git(repo, "checkout", "-q", "-B", "main")
    bad2 = d.handle(json.dumps(pre_tool(repo, "git push", "a4")))
    assert bad2["decision"]["action"] == "DENY"


# ------------------------------------------------------------------ completion gate binding

def mk_stop(project, eid, ctx):
    return signed({"schema_version": 1, "event_id": eid, "harness": "claude", "event": "stop", "project_dir": str(project),
                   "session_id": "s", "payload": {}, "context": ctx})


def test_resolve_evidence_refs_requires_a_record_bound_to_plan_and_task():
    rec = {"plan_id": "P", "task_id": "T", "evidence_name": "tests"}
    ok = lambda ref: rec  # noqa: E731
    assert hd.resolve_evidence_refs(["r"], ok, plan_id="P", task_id="T") is True
    assert hd.resolve_evidence_refs(["r"], ok, plan_id="P", task_id="OTHER") is False   # valid hash, other task
    assert hd.resolve_evidence_refs(["r"], ok, plan_id="OTHER", task_id="T") is False   # valid hash, other plan
    assert hd.resolve_evidence_refs(["r"], ok, plan_id=None, task_id=None) is False     # nothing to bind to
    assert hd.resolve_evidence_refs(["r"], lambda ref: True, plan_id="P", task_id="T") is False  # bare existence is not a binding
    assert hd.resolve_evidence_refs(["r"], lambda ref: {**rec, "evidence_name": ""}, plan_id="P", task_id="T") is False
    assert hd.resolve_evidence_refs(["r"], lambda ref: None, plan_id="P", task_id="T") is False


@needs_git
def test_from_config_builds_the_resolver_from_the_evidence_store_and_binds_to_plan_task(tmp_path):
    repo = make_repo(tmp_path / "proj")
    home = tmp_path / "evhome"
    store = er.EvidenceRefStore(home)
    head = hd.out(hd.git(["rev-parse", "HEAD"], str(repo)))  # a legitimately bound record carries the current head
    bound = store.put(json.dumps({"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "head_sha": head}), kind="log",
                      attest={"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "producer": "operator"})
    stale = store.put(json.dumps({"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "head_sha": "0" * 40}), kind="log",
                      attest={"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "producer": "operator"})
    other = store.put(json.dumps({"plan_id": "P1", "task_id": "T2", "evidence_name": "tests"}), kind="log")  # unattested
    unbound = store.put("tests passed: 12", kind="log")
    d = hd.HookDispatcher.from_config(repo, tmp_path / "state", key=KEY, evidence_store_home=home)
    ctx = lambda ref: {"evidence_refs": [ref], "plan_id": "P1", "task_id": "T1"}  # noqa: E731
    ok = d.handle(json.dumps(mk_stop(repo, "e1", ctx(bound["ref"]))))
    assert ok["decision"]["action"] == "ALLOW" and ok["grants"] is True
    for i, ref in enumerate([other["ref"], unbound["ref"], stale["ref"], "sha256:" + "0" * 64]):
        res = d.handle(json.dumps(mk_stop(repo, f"e-bad{i}", ctx(ref))))
        assert res["decision"]["action"] == "REQUIRE_EVIDENCE" and res["grants"] is False, ref


@needs_git
def test_from_config_without_an_evidence_store_fails_closed(tmp_path):
    repo = make_repo(tmp_path / "proj")
    d = hd.HookDispatcher.from_config(repo, tmp_path / "state", key=KEY, evidence_store_home=tmp_path / "does-not-exist")
    assert d.evidence_resolver is None
    res = d.handle(json.dumps(mk_stop(repo, "e1", {"evidence_refs": ["sha256:" + "a" * 64], "plan_id": "P", "task_id": "T"})))
    assert res["decision"]["action"] == "REQUIRE_EVIDENCE" and res["grants"] is False
