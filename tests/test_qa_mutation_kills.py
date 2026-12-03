"""Regression tests added after an independent QA mutation review: each test below FAILS against the mutant
named in its docstring and passes on the real code.

Link tests use a real symlink where permitted and an NTFS junction otherwise (``mk_junction``), so they run on Windows without the
symlink privilege and on Linux CI. The round-3 survivor list (Q2-Q4) is not preserved in the repository: survivors are NOT
claimed killed beyond the mutants named below; see W0-R3-Q next_action."""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from shabi_platform import initdetect as idt
from shabi_platform import plan_lifecycle as pl
from shabi_platform.editorial import check_rewrite
from shabi_platform.engineering import worktrees as wt
from shabi_platform.engineering.common import load_config
from shabi_platform.execution import boundary as bnd
from shabi_platform.execution import runner as rn
from shabi_platform.execution.evidence import EvidenceStore
from shabi_platform.execution.local_command import LocalCommandProvider
from shabi_platform.execution.policy import safe_relpath
from shabi_platform.execution.provider import load_execution_config
from shabi_platform.execution.sandbox import Sandbox
from shabi_platform.profiles import classify_profile, load_profile_registry
from execution_fixtures import cfg_with, make_repo, needs_git, write


def mk_junction(link: Path, target: Path) -> bool:
    try:
        if os.name == "nt":
            cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
            return cp.returncode == 0
        os.symlink(target, link, target_is_directory=True)
        return True
    except OSError:
        return False


# ============================================================ 1-3: execution/boundary.py
@pytest.fixture
def sb(tmp_path):
    repo = make_repo(tmp_path / "repo")
    box = Sandbox.create(repo, tmp_path / "boxes", "run-qa-1")
    yield repo, box
    box.cleanup()


def _boundary(box, paths=("calc.py", "tests"), cfg=None):
    return bnd.ToolBoundary(sandbox=box, task={"id": "t", "allowed_paths": list(paths), "commands": []},
                            cfg=cfg or cfg_with())


@needs_git
def test_unknown_action_type_is_denied_by_default_and_recorded(sb):
    """Kills: ALLOWED_ACTIONS gate in _gate()/perform() replaced by `if False`."""
    _, box = sb
    b = _boundary(box)
    r = b._gate("format_disk", path="x")  # what every real action passes through
    assert r is not None and r.allowed is False and "unknown action type" in r.reason
    assert b.denials[-1]["action"] == "format_disk" and any(e.type == "denied" for e in b.events)
    # the generic dispatcher must deny BEFORE dispatching (network() would otherwise deny with another reason)
    for bogus in ("network", "__init__", "_gate", "evil"):
        d = b.perform(bogus)
        assert d.allowed is False and "unknown action type" in d.reason, bogus
        assert b.denials[-1]["action"] == bogus
    assert b.ledger == []  # nothing was performed


@needs_git
def test_denied_path_components_are_enforced_independently_of_prefixes_and_patterns(sb):
    """Kills: `False and p in denied` in _path_problem (the .git default is also caught by the prefix rule,
    so use a component only the denied_path_components list knows about)."""
    _, box = sb
    cfg = cfg_with()
    cfg["denied_path_components"] = ["vault_internal"]
    cfg["denied_path_prefixes"] = []
    cfg["secret_file_patterns"] = []
    b = _boundary(box, paths=(".",), cfg=cfg)
    assert b.write_file("ok/file.txt", b"x").allowed
    for bad in ("vault_internal/a.txt", "ok/VAULT_INTERNAL/a.txt", "ok/vault_internal./a.txt"):
        r = b.write_file(bad, b"x")
        assert not r.allowed and "denied" in r.reason, bad
        assert not b.read_file(bad).allowed
    assert not (Path(box.work_dir) / "vault_internal").exists()


@needs_git
def test_path_is_rechecked_after_makedirs_symlink_swap(sb, tmp_path, monkeypatch):
    """Kills: removing the `full2, reason = self._path_problem(rel)` re-check in write_file()."""
    _, box = sb
    outside = tmp_path / "outside"
    outside.mkdir()
    b = _boundary(box, paths=("tests",))
    real_makedirs = os.makedirs
    swapped = {}

    def swapping_makedirs(path, *a, **k):
        real_makedirs(path, *a, **k)
        p = Path(path)
        if p.name == "swapme" and not swapped:
            p.rmdir()  # attacker swaps the freshly created directory for a link to the outside
            swapped["ok"] = mk_junction(p, outside)

    monkeypatch.setattr(bnd.os, "makedirs", swapping_makedirs)
    r = b.write_file("tests/swapme/evil.txt", b"pwned")
    monkeypatch.undo()
    if not swapped.get("ok"):
        pytest.skip("cannot create a symlink/junction on this host")
    assert not r.allowed, "write through a swapped link must be denied"
    assert not (outside / "evil.txt").exists()
    assert any(d["action"] == "write_file" for d in b.denials)


# ============================================================ 4-5: execution/runner.py
def _provider():
    return LocalCommandProvider("local_command", load_execution_config()["providers"]["local_command"])


def _review_plan(repo):
    return pl.new_plan("e2e-plan", str(repo), [
        {"id": "risky", "owner": "dev", "risk": "high", "reviewer": "rita", "acceptance_criteria": ["x"],
         "expected_evidence": ["ran"], "allowed_paths": ["tests"],
         "commands": [{"name": "n", "argv": ["{python}", "-c", "print(1)"], "evidence": "ran"}]}])


def _approve_run(tmp_path, monkeypatch, tamper):
    repo = make_repo(tmp_path / "user_repo")
    state = tmp_path / "state"
    store = pl.PlanStore(state / "runs" / "e2e-plan" / "plan.json", sign=True)
    keys = {"rita": b"rita-reviewer-key-0123456789"}
    auth = pl.ApprovalAuthority.token_only_for_tests(lambda ident: keys.get(ident))
    approvals = {"risky": {}}  # placeholder; the hook below fills in a VALID token once evidence exists
    original = rn._try_approve

    def hooked(st, tid, aps, authority, estore, store_, errors):
        task = pl._task(st["cur"], tid)
        if tamper:  # corrupt a stored evidence object AFTER it was written, BEFORE approval is considered
            for item in task["evidence"].values():
                path = estore.dir / (item["ref"].split(":", 1)[1] + ".json")
                path.write_bytes(path.read_bytes() + b" ")
        aps["risky"] = {"reviewer": "rita", "token": auth.sign("e2e-plan", task, "rita", task["evidence"])}
        return original(st, tid, aps, authority, estore, store_, errors)

    monkeypatch.setattr(rn, "_try_approve", hooked)
    res = rn.execute_plan(_review_plan(repo), _provider(), store, repo=repo, state_dir=state, config=cfg_with(),
                          authority=auth, approvals=approvals)
    return res, store


@needs_git
def test_approval_with_valid_token_goes_through_when_evidence_is_intact(tmp_path, monkeypatch):
    """Control for the next test: proves the hook produces a genuinely acceptable approval."""
    res, store = _approve_run(tmp_path, monkeypatch, tamper=False)
    assert res["status"] == rn.EXECUTED_VERIFIED, res
    assert store.load()["tasks"][0]["state"] == "verified"


@needs_git
def test_approval_is_refused_when_evidence_object_hash_does_not_verify(tmp_path, monkeypatch):
    """Kills: `if problems:` -> `if False:` before approve_task in runner._try_approve."""
    res, store = _approve_run(tmp_path, monkeypatch, tamper=True)
    assert res["status"] == rn.REVIEW_NEEDED, res
    assert store.load()["tasks"][0]["state"] == "review-needed"
    assert any("hash verification" in e and "approval refused" in e for e in res["errors"]), res["errors"]


def _simple_plan(repo):
    return pl.new_plan("e2e-plan", str(repo), [
        {"id": "t1", "owner": "dev", "risk": "low", "acceptance_criteria": ["x"], "expected_evidence": ["ran"],
         "allowed_paths": ["tests"], "commands": [{"name": "n", "argv": ["{python}", "-c", "print(1)"], "evidence": "ran"}]}])


@needs_git
@pytest.mark.parametrize("trusted,isolated,label,iso_name", [
    (False, False, "target_code_self_reported", None),
    (False, True, "isolated_self_reported", "fake_container"),
    (True, False, "operator-trusted", None),
    (True, True, "operator-trusted", "fake_container"),
])
def test_stored_evidence_carries_the_right_trust_and_isolation_label(tmp_path, trusted, isolated, label, iso_name):
    """Kills: swapping/inverting the trust label expression `TRUST_OPERATOR if trusted else
    TRUST_ISOLATED_SELF if rec.get('isolation') else TRUST_SELF` in runner._run_task."""
    from test_execution_isolation import AttestingIsolation
    repo = make_repo(tmp_path / "repo", trusted=trusted)
    store = pl.PlanStore(tmp_path / "state" / "runs" / "e2e-plan" / "plan.json", sign=True)
    res = rn.execute_plan(_simple_plan(repo), _provider(), store, repo=repo, state_dir=tmp_path / "state",
                          config=cfg_with(), isolation=AttestingIsolation() if isolated else None,
                          accept_untrusted_code=not trusted)  # default-deny: untrusted code needs the explicit override
    assert res["ran"] and res["tasks"] == {"t1": "verified"}, res
    obj = EvidenceStore(store.path.parent / "evidence").get(store.load()["tasks"][0]["evidence"]["ran"]["ref"])
    assert (obj.get("trust"), obj.get("isolation")) == (label, iso_name)
    assert res["trust_summary"]["labels"] == [label]
    expected = {"operator-trusted": rn.EXECUTED_VERIFIED, "isolated_self_reported": rn.EXECUTED_ISOLATED_SELF_REPORTED,
                "target_code_self_reported": rn.EXECUTED_UNISOLATED}[label]
    assert res["status"] == expected


# ============================================================ 6: execution/policy.py
@pytest.mark.parametrize("bad", ["C:x", "a:b", "C:\\x", "c:/x", "src/a:b", "dir/file.txt:stream", "1:x", "x:", "::", ":a"])
def test_safe_relpath_rejects_drive_letters_and_colons(bad):
    """Kills: dropping `or ":" in value` (and, for `C:x`/`a:b`, the drive regex)."""
    assert safe_relpath(bad) is False


def test_safe_relpath_still_accepts_plain_relative_paths():
    for good in ("a/b.py", "tests/test_x.py", "x"):
        assert safe_relpath(good) is True


# ============================================================ 7: engineering/worktrees.py paths_overlap
CASES = [("src", "src/app"), ("src/app", "src"), ("src/", "src/app/"), ("SRC/App", "src"), ("./src", "src/app"),
         ("src\\app", "SRC"), ("", "x"), ("src", "srcx")]


@pytest.mark.parametrize("a,b", CASES)
def test_paths_overlap_is_symmetric_with_slashes_and_case(a, b):
    """Kills: dropping either startswith arm of paths_overlap and un-normalised input."""
    assert wt.paths_overlap(a, b) == wt.paths_overlap(b, a)


def test_paths_overlap_contains_both_directions_and_not_siblings():
    assert wt.paths_overlap("src", "src/app") and wt.paths_overlap("src/app", "src")
    assert wt.paths_overlap("src/", "src/app/") and wt.paths_overlap("src/app/", "src/")
    assert wt.paths_overlap("SRC/App", "src") and wt.paths_overlap("src", "SRC/App/")
    assert wt.paths_overlap("src\\app", "SRC") and wt.paths_overlap("SRC", "src\\app")
    assert not wt.paths_overlap("src", "srcx") and not wt.paths_overlap("srcx", "src")
    assert not wt.paths_overlap("src/a", "src/b")


# ============================================================ 8: worktrees ownership guard
@needs_git
def test_remove_refuses_a_worktree_git_no_longer_lists_and_leaves_it_untouched(tmp_path):
    """Kills: `if self._listed_entry(m['path']) is None: raise WorktreeOwnershipError` removed in remove()."""
    repo = make_repo(tmp_path / "user_repo")
    mgr = wt.WorktreeManager(repo, tmp_path / "wt_state", config=dict(load_config("worktrees.yaml")))
    m = mgr.create("T1", "agent-a")
    write(Path(m["path"]) / "precious.txt", "keep me")
    for d in (Path(repo) / ".git" / "worktrees").iterdir():  # git forgets the worktree; directory + manifest remain
        shutil.rmtree(d)
    assert mgr._listed_entry(m["path"]) is None and os.path.isdir(m["path"])
    with pytest.raises(wt.WorktreeOwnershipError):
        mgr.remove(m["id"])
    assert (Path(m["path"]) / "precious.txt").read_text() == "keep me"
    assert mgr.get(m["id"])["status"] != "removed"


# ============================================================ 9-10: initdetect
def test_safe_read_never_opens_secret_named_files_even_if_they_look_like_hint_files(tmp_path, monkeypatch):
    """Kills: `is_secret_name(path.name)` check removed from initdetect._safe_read (the directory walk also skips
    secrets, so this guard is only reachable directly or via a hint table that names a secret file)."""
    root = tmp_path / "r"
    root.mkdir()
    canary = "CANARY_SECRET_9921"
    names = [".env", ".env.local", "credentials.json", "secrets.yaml", "prod.pem"]
    for n in names:
        (root / n).write_text(canary, encoding="utf-8")
    (root / "package.json").write_text('{"scripts":{"test":"jest"}}', encoding="utf-8")
    opened = []
    real_open, real_read_text = open, Path.read_text
    monkeypatch.setattr("builtins.open", lambda f, *a, **k: (opened.append(os.path.basename(str(f))), real_open(f, *a, **k))[1])
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (opened.append(self.name), real_read_text(self, *a, **k))[1])
    rr = root.resolve()
    for n in names:
        assert idt._safe_read(rr, root / n) is None, n
    assert not any(n in names for n in opened), opened
    assert idt._safe_read(rr, root / "package.json") is not None  # a normal hint file is still readable
    monkeypatch.setattr(idt, "HINT_FILES", set(idt.HINT_FILES) | set(names))
    monkeypatch.setattr(idt, "MANIFEST_FILES", {**idt.MANIFEST_FILES, **{n: "x" for n in names}})
    opened.clear()
    facts = idt.detect_project(root)
    assert not any(n in names for n in opened), opened
    assert canary not in repr(facts)


def _repo(tmp_path, name="p"):
    root = tmp_path / name
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("x=1\n", encoding="utf-8")
    return root


def _link_must_not_be_reached(monkeypatch):
    """apply_init has a second, atomic layer (os.link). The pre-check must refuse BEFORE it, so a mutant that
    drops the pre-check cannot hide behind the atomic layer."""
    def boom(*a, **k):
        raise AssertionError("os.link reached although an existing manifest should have been refused earlier")
    monkeypatch.setattr(idt.os, "link", boom)


def test_init_never_overwrites_existing_manifest_plan_and_apply(tmp_path, monkeypatch):
    """Kills: removing the 'existing manifest' refusal in plan_init / apply_init."""
    root = _repo(tmp_path)
    (root / ".shabi").mkdir()
    target = root / ".shabi" / "project.yaml"
    original = "schemaVersion: 3\nproject: {name: mine}\n"
    target.write_text(original, encoding="utf-8")
    plan = idt.plan_init(root)
    assert plan["status"] == "refused" and plan["actions"][0]["action"] == "skip"
    _link_must_not_be_reached(monkeypatch)
    with pytest.raises(idt.InitError):
        idt.apply_init(root, plan)
    forged = copy.deepcopy(plan)  # a FORGED preview claiming it is a create must not help
    forged["status"], forged["reason"] = "create", ""
    forged["actions"] = [{"action": "create", "path": idt.MANIFEST_REL}]
    with pytest.raises(idt.InitError):
        idt.apply_init(root, forged)
    assert target.read_text(encoding="utf-8") == original
    assert [p.name for p in (root / ".shabi").iterdir()] == ["project.yaml"]  # no temp litter either


def test_apply_refuses_when_manifest_appears_between_plan_and_apply(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    plan = idt.plan_init(root)
    assert plan["status"] == "create"
    (root / ".shabi").mkdir()
    target = root / ".shabi" / "project.yaml"
    target.write_text("schemaVersion: 3\nproject: {name: raced}\n", encoding="utf-8")
    _link_must_not_be_reached(monkeypatch)
    with pytest.raises(idt.InitError):
        idt.apply_init(root, plan)
    assert target.read_text(encoding="utf-8") == "schemaVersion: 3\nproject: {name: raced}\n"


@pytest.mark.parametrize("exc", [FileExistsError, PermissionError])
def test_apply_refuses_when_manifest_appears_inside_the_link_window(tmp_path, monkeypatch, exc):
    """The file shows up AFTER the pre-checks, right at the atomic create: it still must not be replaced."""
    root = _repo(tmp_path)
    plan = idt.plan_init(root)
    target = root / ".shabi" / "project.yaml"
    theirs = "schemaVersion: 3\nproject: {name: theirs}\n"

    def racing_link(src, dst, *a, **k):
        Path(dst).write_text(theirs, encoding="utf-8")
        raise exc(17, "exists")

    monkeypatch.setattr(idt.os, "link", racing_link)
    with pytest.raises(idt.InitError):
        idt.apply_init(root, plan)
    assert target.read_text(encoding="utf-8") == theirs
    assert [p.name for p in (root / ".shabi").iterdir()] == ["project.yaml"]


# ============================================================ 11: profiles implied-risk max
def test_cooccurring_risk_signals_resolve_to_the_stricter_profile():
    """Kills: `risk_profile = max(implied, key=rank)` -> `min(...)`: DEEP (complexity) + CRITICAL (billing)."""
    r = classify_profile("refactor the module architecture of the billing pricing")
    assert {"complexity", "billing"} <= set(r["signals"]) if "signals" in r else True
    assert r["profile"] == "CRITICAL", r["reasons"]


@pytest.mark.parametrize("flip", [False, True])
def test_stricter_signal_wins_regardless_of_registry_order(flip):
    reg = copy.deepcopy(load_profile_registry())
    sig = reg["risk_signals"]
    sig["mid"] = {"profile": "STANDARD", "keywords": ["widgetmid"], "tags": []}
    sig["deep2"] = {"profile": "DEEP", "keywords": ["widgetdeep"], "tags": []}
    if flip:
        reg["risk_signals"] = dict(reversed(list(sig.items())))
    assert classify_profile("tune widgetmid and widgetdeep", registry=reg)["profile"] == "DEEP"
    assert classify_profile("tune widgetdeep and the billing pricing", registry=reg)["profile"] == "CRITICAL"


# ============================================================ 12: editorial language check
def _codes(r):
    return {v.code for v in r.violations}


# Near-tie texts: the Hebrew-letter share moves by < 0.35, so ONLY the dominant-language rule can reject them.
HE_SRC = "שלום עולם טוב abcdefghij"   # 11 Hebrew / 10 Latin letters -> 'he'
EN_SRC = "שלום עולם abcdefghijkl"     # 8 Hebrew / 12 Latin letters  -> 'en'


def test_hebrew_source_rewritten_in_english_is_rejected_by_the_language_rule_alone():
    """Kills: weakening `s_lang != 'none' and r_lang != s_lang` (e.g. only flagging en->he)."""
    r = check_rewrite(HE_SRC, EN_SRC)
    assert "language_changed" in _codes(r) and "script_ratio_shift" not in _codes(r)
    assert not r.ok and r.fallback_used and r.final_text == HE_SRC


def test_english_source_rewritten_with_hebrew_is_rejected_by_the_language_rule_alone():
    r = check_rewrite(EN_SRC, HE_SRC)
    assert "language_changed" in _codes(r) and "script_ratio_shift" not in _codes(r)
    assert not r.ok and r.fallback_used and r.final_text == EN_SRC


def test_same_language_near_tie_rewrite_is_not_flagged_as_a_language_change():
    assert "language_changed" not in _codes(check_rewrite(HE_SRC, "שלום עולם טוב abcdefghi"))
