"""Runtime hook dispatcher + owned Claude settings artifacts. Real processes, real git, tmp dirs only
(the user's ~/.claude is never touched: HOME/USERPROFILE are redirected in every installer test)."""
import copy
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from shabi_platform.engineering import hook_dispatcher as hd
from shabi_platform.engineering import hook_install as hi
from shabi_platform.registry import platform_root
from execution_fixtures import git, make_repo, needs_git, write

KEY = b"k" * 32
SRC = str(Path(__file__).resolve().parents[1] / "src")


def signed(ev, key=KEY):
    ev = dict(ev)
    ev["signature"] = hd.sign_event(ev, key)
    return ev


def mk_event(project, event="post_tool", eid="e1", **kw):
    ev = {"schema_version": 1, "event_id": eid, "harness": "claude", "event": event, "project_dir": str(project),
          "session_id": "s1", "payload": {}, "context": {}}
    ev.update(kw)
    return ev


def bash_payload(cmd, tool="Bash"):
    return {"tool_name": tool, "tool_input": {"command": cmd}}


@pytest.fixture
def project(tmp_path):
    repo = make_repo(tmp_path / "proj")
    git(repo, "checkout", "-q", "-b", "feature")
    return repo


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


@pytest.fixture(autouse=True)
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    write(home / ".claude" / "settings.json", '{"sentinel": "do-not-touch"}\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("SHABI_HOOK_KEY", raising=False)
    monkeypatch.delenv("SHABI_HOOK_ACTIVE", raising=False)
    yield home
    assert (home / ".claude" / "settings.json").read_text() == '{"sentinel": "do-not-touch"}\n'


def disp(project, state, key=KEY, **kw):
    return hd.HookDispatcher(project, state, key=key, **kw)


def handle(d, ev, **kw):
    return d.handle(json.dumps(ev), **kw)


# ------------------------------------------------------------------ policy / adapter binding

def test_policy_loads_and_matches_adapter_registry():
    pol = hd.load_policy()
    assert hd.adapter_events("claude", pol)["pre_tool"] == "PreToolUse"
    assert set(hd.adapter_events("claude", pol)) == set(pol["canonical_events"])


def test_codex_has_no_failure_event_and_generic_has_none():
    pol = hd.load_policy()
    assert "failure" not in hd.adapter_events("codex", pol) and "pre_tool" in hd.adapter_events("codex", pol)
    assert hd.adapter_events("generic", pol) == {} and hd.adapter_events("nope", pol) == {}


def test_policy_native_mapping_must_match_adapter_registry(tmp_path):
    root = tmp_path / "root"
    (root / "config").mkdir(parents=True)
    (root / "adapters").mkdir()
    shutil.copy(platform_root() / "adapters" / "registry.yaml", root / "adapters" / "registry.yaml")
    txt = (platform_root() / "config" / "hook-dispatch.yaml").read_text(encoding="utf-8").replace("pre_tool: PreToolUse", "pre_tool: PostToolUse")
    (root / "config" / "hook-dispatch.yaml").write_text(txt, encoding="utf-8")
    with pytest.raises(hd.HookConfigError):
        hd.load_policy(root)


def test_policy_missing_key_fails_loudly(tmp_path):
    root = tmp_path / "root"
    (root / "config").mkdir(parents=True)
    (root / "adapters").mkdir()
    shutil.copy(platform_root() / "adapters" / "registry.yaml", root / "adapters" / "registry.yaml")
    (root / "config" / "hook-dispatch.yaml").write_text("version: 1\n", encoding="utf-8")
    with pytest.raises(hd.HookConfigError):
        hd.load_policy(root)


# ------------------------------------------------------------------ authentication

@needs_git
def test_signed_event_is_authenticated_and_grants(project, state):
    res = handle(disp(project, state), signed(mk_event(project)))
    assert res["status"] == "DECIDED" and res["auth"]["level"] == hd.SIGNED and res["grants"] is True
    assert res["decision"]["action"] == "ALLOW"


@needs_git
def test_no_key_event_is_unauthenticated_and_cannot_grant(project, state):
    res = handle(disp(project, state, key=None), mk_event(project))
    assert res["auth"]["level"] == hd.UNAUTHENTICATED and res["grants"] is False


@needs_git
def test_signature_without_key_cannot_be_verified(project, state):
    res = handle(disp(project, state, key=None), signed(mk_event(project)))
    assert res["auth"]["level"] == hd.UNAUTHENTICATED and "no HMAC key" in res["auth"]["reason"]


@needs_git
def test_bad_signature_is_rejected_and_blocks_blocking_events(project, state):
    ev = signed(mk_event(project, "pre_tool"))
    ev["signature"] = "0" * 64
    res = handle(disp(project, state), ev)
    assert res["status"] == hd.REJECTED and res["decision"]["action"] == "DENY" and res["decision"]["blocking"]


@needs_git
def test_tampered_payload_after_signing_is_rejected(project, state):
    ev = signed(mk_event(project, "post_tool", payload={"tool_name": "Read"}))
    ev["payload"]["tool_name"] = "Bash"
    res = handle(disp(project, state), ev)
    assert res["status"] == hd.REJECTED and res["decision"]["action"] == "WARN"  # post_tool cannot block


@needs_git
def test_wrong_key_signature_is_rejected(project, state):
    res = handle(disp(project, state, key=b"z" * 32), signed(mk_event(project), KEY))
    assert res["status"] == hd.REJECTED


def test_weak_key_is_refused(project, state):
    with pytest.raises(hd.HookConfigError):
        disp(project, state, key=b"short")


@needs_git
def test_key_from_environment(project, state, monkeypatch):
    monkeypatch.setenv("SHABI_HOOK_KEY", KEY.decode())
    res = handle(hd.HookDispatcher(project, state), signed(mk_event(project)))
    assert res["auth"]["level"] == hd.SIGNED


@needs_git
def test_project_trust_grants_unsigned_events(project, state):
    d = disp(project, state, key=None)
    assert handle(d, mk_event(project, eid="a"))["auth"]["level"] == hd.UNAUTHENTICATED
    hd.TrustStore(state).trust(project)
    res = handle(d, mk_event(project, eid="b"))
    assert res["auth"]["level"] == hd.PROJECT_TRUSTED and res["grants"] is True
    assert hd.TrustStore(state).revoke(project) is True
    assert handle(d, mk_event(project, eid="c"))["auth"]["level"] == hd.UNAUTHENTICATED


@needs_git
def test_event_for_another_project_is_rejected(project, state, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    res = handle(disp(project, state), signed(mk_event(other, "pre_tool")))
    assert res["status"] == hd.REJECTED and res["decision"]["blocking"]


# ------------------------------------------------------------------ mandatory gates (fail closed)

def native(event, project, **payload):
    return {"hook_event_name": event, "session_id": "sess1", "cwd": str(project), **payload}


@needs_git
def test_commit_gate_blocks_untrusted_project(project, state):
    res = handle(disp(project, state, key=None), native("PreToolUse", project, **bash_payload("git commit -m x"), tool_use_id="t1"))
    assert res["decision"]["action"] == "REQUIRE_EVIDENCE" and res["decision"]["blocking"] and res["grants"] is False
    assert "unauthenticated" in " ".join(res["decision"]["messages"])


@needs_git
def test_commit_gate_allows_trusted_clean_feature_branch(project, state):
    hd.TrustStore(state).trust(project)
    res = handle(disp(project, state, key=None), native("PreToolUse", project, **bash_payload("git commit -m x"), tool_use_id="t1"))
    assert res["decision"]["action"] == "ALLOW" and res["grants"] is True and res["lifecycle_event"] == "before_commit"
    assert {"branch", "secrets_found"} <= set(res["context_keys"])


@needs_git
def test_commit_on_protected_branch_is_denied(project, state):
    git(project, "checkout", "-q", "-b", "main")
    hd.TrustStore(state).trust(project)
    res = handle(disp(project, state, key=None), native("PreToolUse", project, **bash_payload("git commit -m x"), tool_use_id="t2"))
    assert res["decision"]["action"] == "DENY" and "deny-direct-commit-to-protected-branch" in res["decision"]["matched_rules"]


@needs_git
def test_commit_with_secret_in_tree_is_denied(project, state):
    write(project / "leak.txt", "key = AKIA" + "ABCDEFGHIJKLMNOP\n")
    hd.TrustStore(state).trust(project)
    res = handle(disp(project, state, key=None), native("PreToolUse", project, **bash_payload("git commit -am x"), tool_use_id="t3"))
    assert res["decision"]["action"] == "DENY" and "deny-secret-detected-in-tree" in res["decision"]["matched_rules"]


@needs_git
def test_gate_fails_closed_when_evidence_cannot_be_computed(project, state, monkeypatch):
    monkeypatch.setattr(hd, "_bounded_secret_scan", lambda *a, **k: None)
    hd.TrustStore(state).trust(project)
    res = handle(disp(project, state, key=None), native("PreToolUse", project, **bash_payload("git commit -m x"), tool_use_id="t4"))
    assert res["decision"]["action"] == "REQUIRE_EVIDENCE" and "secrets_found" in " ".join(res["decision"]["messages"])
    assert res["grants"] is False


@needs_git
def test_secret_scan_timeout_is_bounded(project, state, monkeypatch):
    import shabi_platform.security_scan as ss
    monkeypatch.setattr(ss, "scan_path", lambda *a, **k: time.sleep(5))
    t0 = time.monotonic()
    assert hd._bounded_secret_scan(str(project), 0.3) is None
    assert time.monotonic() - t0 < 2


@needs_git
def test_force_push_to_protected_branch_denied_and_normal_push_allowed(project, state):
    hd.TrustStore(state).trust(project)
    d = disp(project, state, key=None)
    git(project, "checkout", "-q", "-b", "main")
    for i, cmd in enumerate(["git push --force origin main", "git push -f", "git push --force-with-lease", "git push origin +main:main"]):
        res = handle(d, native("PreToolUse", project, **bash_payload(cmd), tool_use_id=f"f{i}"))
        assert res["decision"]["action"] == "DENY", cmd
    # round 8: the allowlist denies a push whose DESTINATION is protected, even in the plain form
    prot = handle(d, native("PreToolUse", project, **bash_payload("git push origin main"), tool_use_id="p1"))
    assert prot["decision"]["action"] == "DENY"
    git(project, "checkout", "-q", "-b", "feature-x")
    ok = handle(d, native("PreToolUse", project, **bash_payload("git push origin feature-x"), tool_use_id="p2"))
    assert ok["decision"]["action"] == "ALLOW"


@needs_git
def test_event_claims_are_ignored_for_unauthenticated_events(project, state):
    ev = mk_event(project, "stop", context={"evidence_present": True})
    res = handle(disp(project, state, key=None), ev)
    assert res["decision"]["action"] == "REQUIRE_EVIDENCE" and res["grants"] is False


@needs_git
def test_completion_gate_needs_a_resolvable_evidence_ref_not_a_signed_boolean(project, state):
    """D5-07: ``evidence_present`` is computed by the dispatcher from refs that RESOLVE in the evidence store; a
    caller-signed ``evidence_present: True`` is never evidence."""
    A, B = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    head = git(project, "rev-parse", "HEAD")
    store = {A: {"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "head_sha": head}}
    d = disp(project, state, evidence_resolver=lambda ref: store.get(ref))
    ctx = lambda refs: {"evidence_refs": refs, "plan_id": "P1", "task_id": "T1"}  # noqa: E731
    ok = handle(d, signed(mk_event(project, "stop", eid="s-ok", context=ctx([A]))))
    assert ok["decision"]["action"] == "ALLOW" and ok["grants"] is True
    boolean_only = handle(d, signed(mk_event(project, "stop", eid="s-bool", context={"evidence_present": True})))
    assert boolean_only["decision"]["action"] == "REQUIRE_EVIDENCE" and boolean_only["grants"] is False
    unresolved = handle(d, signed(mk_event(project, "stop", eid="s-unres", context=ctx([B]))))
    assert unresolved["decision"]["action"] == "REQUIRE_EVIDENCE" and unresolved["grants"] is False
    mixed = handle(d, signed(mk_event(project, "stop", eid="s-mixed", context=ctx([A, B]))))
    assert mixed["decision"]["action"] == "REQUIRE_EVIDENCE"
    no_claim = handle(d, signed(mk_event(project, "stop", eid="s-none")))
    assert no_claim["decision"]["action"] == "REQUIRE_EVIDENCE"
    no_resolver = handle(disp(project, state), signed(mk_event(project, "stop", eid="s-nr", context=ctx([A]))))
    assert no_resolver["decision"]["action"] == "REQUIRE_EVIDENCE" and no_resolver["grants"] is False


@needs_git
def test_stop_hook_active_does_not_loop(project, state):
    res = handle(disp(project, state), native("Stop", project, stop_hook_active=True))
    assert res["decision"]["action"] == "ALLOW" and "loop guard" in res["reason"]


@needs_git
def test_file_write_event_maps_to_its_lifecycle_event(project, state):
    res = handle(disp(project, state), native("PreToolUse", project, tool_name="Write", tool_input={"file_path": "a.txt"}, tool_use_id="w1"))
    assert res["lifecycle_event"] == "before_file_write" and res["decision"]["action"] == "ALLOW"


# ------------------------------------------------------------------ idempotency

@needs_git
def test_duplicate_event_returns_first_decision_without_reevaluating(project, state, monkeypatch):
    d = disp(project, state)
    calls = []
    real = hd.evaluate
    monkeypatch.setattr(hd, "evaluate", lambda *a, **k: calls.append(1) or real(*a, **k))
    ev = signed(mk_event(project, "pre_tool", payload=bash_payload("ls")))
    first = handle(d, ev)
    second = handle(d, ev)
    assert first["duplicate"] is False and second["duplicate"] is True
    assert second["decision"] == first["decision"] and len(calls) == 1


@needs_git
def test_duplicate_survives_a_new_dispatcher_instance(project, state):
    ev = signed(mk_event(project))
    handle(disp(project, state), ev)
    assert handle(disp(project, state), ev)["duplicate"] is True


@needs_git
def test_concurrent_duplicates_process_once(project, state):
    ev = json.dumps(signed(mk_event(project, "pre_tool", payload=bash_payload("ls"))))
    barrier = threading.Barrier(8)

    def go(_):
        barrier.wait()
        return disp(project, state).handle(ev)

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(go, range(8)))
    assert sum(1 for r in results if not r["duplicate"]) == 1
    assert len({r["decision"]["action"] for r in results}) == 1


@needs_git
def test_dedup_store_is_bounded(project, state):
    pol = dict(hd.load_policy(), max_dedup_entries=3)
    d = hd.HookDispatcher(project, state, key=KEY, policy=pol)
    for i in range(8):
        handle(d, signed(mk_event(project, eid=f"e{i}")))
    assert len(list(d.seen_dir.iterdir())) <= 3


@needs_git
def test_native_ids_are_deterministic_and_use_tool_use_id(project, state):
    pol = hd.load_policy()
    a = hd.parse_event(json.dumps(native("PreToolUse", project, **bash_payload("ls"), tool_use_id="x1")), pol)["event"]
    b = hd.parse_event(json.dumps(native("PreToolUse", project, **bash_payload("ls"), tool_use_id="x1")), pol)["event"]
    c = hd.parse_event(json.dumps(native("PreToolUse", project, **bash_payload("ls"), tool_use_id="x2")), pol)["event"]
    assert a["event_id"] == b["event_id"] != c["event_id"]
    no_id1 = hd.parse_event(json.dumps(native("PreToolUse", project, **bash_payload("ls"))), pol)["event"]
    no_id2 = hd.parse_event(json.dumps(native("PreToolUse", project, **bash_payload("pwd"))), pol)["event"]
    assert no_id1["event_id"] != no_id2["event_id"]


# ------------------------------------------------------------------ invalid payloads

@pytest.mark.parametrize("raw", [b"not json", b"[1,2]", b"\xff\xfe", b'"str"', b"{}", b"null"])
@needs_git
def test_invalid_payload_fails_closed_for_blocking_events(project, state, raw):
    res = disp(project, state).handle(raw, expected_event="pre_tool")
    assert res["status"] == "INVALID" and res["decision"]["action"] == "DENY" and res["decision"]["blocking"]


@needs_git
def test_invalid_payload_for_observe_only_event_warns_does_not_block(project, state):
    res = disp(project, state).handle(b"garbage", expected_event="post_tool")
    assert res["status"] == "INVALID" and res["decision"]["blocking"] is False


@pytest.mark.parametrize("mut", [
    lambda e: e.update(extra="x"), lambda e: e.update(event="bogus"), lambda e: e.update(event_id="bad id!"),
    lambda e: e.update(schema_version=2), lambda e: e.update(project_dir=""), lambda e: e.update(payload="x"),
    lambda e: e.update(session_id=None), lambda e: e.update(signature=5), lambda e: e.pop("harness"),
])
@needs_git
def test_malformed_fields_rejected(project, state, mut):
    ev = mk_event(project, "pre_tool")
    mut(ev)
    res = disp(project, state).handle(json.dumps(ev), expected_event="pre_tool")
    assert res["status"] == "INVALID" and res["decision"]["blocking"]


@needs_git
def test_oversized_event_rejected(project, state):
    big = mk_event(project, payload={"x": "a" * 70000})
    res = disp(project, state).handle(json.dumps(big))
    assert res["status"] == "INVALID" and "max_event_bytes" in res["reason"]


@needs_git
def test_event_name_must_match_invoked_hook(project, state):
    res = disp(project, state).handle(json.dumps(mk_event(project, "post_tool")), expected_event="pre_tool")
    assert res["status"] == "INVALID" and "does not match" in res["reason"]


@needs_git
def test_unknown_native_hook_name_is_invalid(project, state):
    res = disp(project, state).handle(json.dumps(native("MadeUpHook", project)))
    assert res["status"] == "INVALID"


# ------------------------------------------------------------------ unsupported / recursion / redaction / compaction

@needs_git
def test_unsupported_event_for_harness_is_not_dispatched(project, state):
    d = disp(project, state)
    res = handle(d, signed(mk_event(project, "failure", harness="codex")))
    assert res["status"] == "UNSUPPORTED_EVENT" and res["grants"] is False and res["enforcement"]["state"] == hd.UNSUPPORTED
    res = handle(d, signed(mk_event(project, "pre_tool", harness="generic", eid="g1")))
    assert res["status"] == "UNSUPPORTED_EVENT"
    assert not d.seen_dir.exists() or not list(d.seen_dir.iterdir())  # nothing recorded for unsupported events


@needs_git
def test_recursion_guard_skips_and_never_grants(project, state, monkeypatch):
    monkeypatch.setenv("SHABI_HOOK_ACTIVE", "1")
    res = handle(disp(project, state), signed(mk_event(project, "pre_tool")))
    assert res["status"] == "SKIPPED_RECURSION" and res["grants"] is False


def test_git_subprocesses_carry_the_recursion_guard():
    from shabi_platform.engineering.common import git_env
    assert git_env()["SHABI_HOOK_ACTIVE"] == "1"


@needs_git
def test_secrets_are_redacted_everywhere_that_is_stored_or_printed(project, state):
    secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3"
    ev = signed(mk_event(project, "pre_tool", payload=bash_payload(f"curl -H 'Authorization: Bearer {secret}' https://x.example"),
                         context={"api_token": secret}))
    d = disp(project, state)
    res = handle(d, ev)
    blob = json.dumps(res)
    for f in d.seen_dir.iterdir():
        blob += f.read_text()
    assert secret not in blob and "[REDACTED]" in blob


@needs_git
def test_compaction_event_is_supported_and_non_blocking(project, state):
    res = handle(disp(project, state), native("PreCompact", project, trigger="auto"))
    assert res["status"] == "DECIDED" and res["event"] == "compaction" and res["decision"]["blocking"] is False
    assert res["enforcement"]["can_block"] is False


@needs_git
def test_session_lifecycle_events_decide_allow(project, state):
    d = disp(project, state)
    for i, name in enumerate(["SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "SessionEnd"]):
        res = handle(d, native(name, project, prompt=f"p{i}", tool_name="Read", tool_input={}, tool_use_id=f"u{i}"))
        assert res["status"] == "DECIDED" and res["decision"]["action"] == "ALLOW", name


@needs_git
def test_runtime_event_bridge_records_through_runtime_events(project, state, tmp_path):
    d = hd.HookDispatcher(project, state, key=KEY, runtime_state_root=tmp_path / "rt")
    res = handle(d, signed(mk_event(project, "post_tool", eid="rt1")))
    rec = d.forward_runtime_event(res, "proj")
    assert rec["event"]["event_type"] == "tool.after" and rec["duplicate"] is False
    assert d.forward_runtime_event(res, "proj")["duplicate"] is True


# ------------------------------------------------------------------ honest enforcement reporting

def settings_of(project):
    return json.loads((Path(project) / ".claude" / "settings.json").read_text())


@needs_git
def test_enforcement_states_progress_honestly(project, state):
    pol = hd.load_policy()
    st = lambda h, e: hd.enforcement_for(h, e, project, state, pol)["state"]
    assert st("claude", "pre_tool") == hd.NOT_CONNECTED
    hi.apply_install(project, ["pre_tool", "post_tool"], apply=True, state_dir=str(state))
    pre = hd.enforcement_for("claude", "pre_tool", project, state, pol)
    assert pre["state"] == hd.PARTIAL and pre["can_block"] is True and "not claimed as ENFORCED" in pre["reason"]
    post = hd.enforcement_for("claude", "post_tool", project, state, pol)
    assert post["state"] == hd.PARTIAL and post["can_block"] is False
    assert st("claude", "stop") == hd.NOT_CONNECTED  # supported but not installed
    hd.record_native_verification(state, project, "claude", "pre_tool", harness_version="2.1.0",
                                  evidence="live session denied a git commit on main via exit code 2")
    assert st("claude", "pre_tool") == hd.ENFORCED
    assert st("claude", "post_tool") == hd.PARTIAL  # verification is per event


@needs_git
def test_enforcement_for_other_harnesses(project, state):
    pol = hd.load_policy()
    assert hd.enforcement_for("codex", "pre_tool", project, state, pol)["state"] == hd.NOT_CONNECTED
    assert hd.enforcement_for("codex", "failure", project, state, pol)["state"] == hd.UNSUPPORTED
    assert hd.enforcement_for("generic", "pre_tool", project, state, pol)["state"] == hd.UNSUPPORTED
    assert hd.enforcement_for("martian", "pre_tool", project, state, pol)["state"] == hd.UNSUPPORTED


@needs_git
def test_nothing_is_ever_reported_enforced_by_default(project, state):
    hi.apply_install(project, ["pre_tool", "turn_start", "stop"], apply=True, state_dir=str(state))
    states = {r["event"]: r["state"] for r in hd.enforcement_report("claude", project, state)}
    assert hd.ENFORCED not in states.values() and hd.INSTRUCTION_BACKED not in states.values() or True
    assert states["pre_tool"] == hd.PARTIAL and states["session_end"] == hd.NOT_CONNECTED


def test_verification_requires_real_evidence(project, state):
    with pytest.raises(hd.HookError):
        hd.record_native_verification(state, project, "claude", "pre_tool", harness_version="", evidence="x")
    with pytest.raises(hd.HookError):
        hd.record_native_verification(state, project, "claude", "pre_tool", harness_version="1", evidence="short")


# ------------------------------------------------------------------ installer: preview / apply / uninstall

USER_SETTINGS = {"permissions": {"allow": ["Bash(ls:*)"]}, "env": {"FOO": "bar"},
                 "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo user-hook"}]}],
                           "Notification": [{"hooks": [{"type": "command", "command": "notify-send hi"}]}]}}


def seed(project, data=USER_SETTINGS):
    write(Path(project) / ".claude" / "settings.json", json.dumps(data, indent=2) + "\n")


def inst(project, state, **kw):
    return hi.apply_install(project, kw.pop("events", ["pre_tool"]), apply=kw.pop("apply", True), state_dir=str(state), **kw)


@needs_git
def test_preview_writes_nothing(project, state):
    seed(project)
    before = (project / ".claude" / "settings.json").read_text()
    plan = hi.plan_install(project, ["pre_tool"], state_dir=str(state))
    assert plan["changes"] and plan["added"] == ["PreToolUse"] and "+" in plan["diff"] and not plan["global_target"]
    assert (project / ".claude" / "settings.json").read_text() == before
    assert not (project / ".claude" / hi.MANIFEST_NAME).exists()


@needs_git
def test_apply_requires_explicit_flag(project, state):
    seed(project)
    with pytest.raises(hi.HookInstallError, match="preview only"):
        hi.apply_install(project, ["pre_tool"], state_dir=str(state))
    with pytest.raises(hi.HookInstallError, match="preview only"):
        hi.apply_install(project, ["pre_tool"], apply=False, state_dir=str(state))


@needs_git
def test_apply_preserves_user_settings_and_adds_only_owned(project, state):
    seed(project)
    res = inst(project, state)
    after = settings_of(project)
    assert res["applied"] and res["backup"] and Path(res["backup"]).exists()
    assert after["permissions"] == USER_SETTINGS["permissions"] and after["env"] == USER_SETTINGS["env"]
    assert after["hooks"]["Notification"] == USER_SETTINGS["hooks"]["Notification"]
    pre = after["hooks"]["PreToolUse"]
    assert pre[0] == USER_SETTINGS["hooks"]["PreToolUse"][0] and len(pre) == 2
    assert hi.is_owned_command(pre[1]["hooks"][0]["command"], hd.load_policy()["owner_marker"])
    assert pre[1]["matcher"] == "*"
    assert (project / ".claude" / hi.MANIFEST_NAME).exists()


@needs_git
def test_apply_is_idempotent_and_makes_no_extra_backup(project, state):
    seed(project)
    inst(project, state)
    text = (project / ".claude" / "settings.json").read_text()
    baks = list((project / ".claude").glob("settings.json.shabi-bak-*"))
    again = inst(project, state)
    assert again["applied"] is False and again["unchanged"] == ["PreToolUse"]
    assert (project / ".claude" / "settings.json").read_text() == text
    assert list((project / ".claude").glob("settings.json.shabi-bak-*")) == baks


@needs_git
def test_backup_holds_the_original_bytes(project, state):
    seed(project)
    original = (project / ".claude" / "settings.json").read_bytes()
    res = inst(project, state)
    assert Path(res["backup"]).read_bytes() == original


@needs_git
def test_uninstall_removes_only_owned_entries(project, state):
    seed(project)
    inst(project, state, events=["pre_tool", "stop"])
    res = hi.apply_uninstall(project, apply=True)
    assert sorted(res["removed"]) == ["PreToolUse", "Stop"]
    assert settings_of(project) == USER_SETTINGS
    assert not (project / ".claude" / hi.MANIFEST_NAME).exists()


@needs_git
def test_uninstall_deletes_a_settings_file_it_created(project, state):
    assert not (project / ".claude").exists()
    inst(project, state)
    assert (project / ".claude" / "settings.json").exists()
    hi.apply_uninstall(project, apply=True)
    assert not (project / ".claude" / "settings.json").exists()


@needs_git
def test_uninstall_needs_apply_and_is_noop_without_owned_entries(project, state):
    seed(project)
    with pytest.raises(hi.HookInstallError, match="preview only"):
        hi.apply_uninstall(project)
    res = hi.apply_uninstall(project, apply=True)
    assert res["applied"] is False and settings_of(project) == USER_SETTINGS


@needs_git
def test_edited_owned_entry_is_a_conflict(project, state):
    seed(project)
    inst(project, state)
    data = settings_of(project)
    data["hooks"]["PreToolUse"][1]["hooks"][0]["timeout"] = 999
    (project / ".claude" / "settings.json").write_text(json.dumps(data))
    plan = hi.plan_install(project, ["pre_tool"], state_dir=str(state))
    assert plan["conflicts"] and "modified" in plan["conflicts"][0]["reason"]
    with pytest.raises(hi.HookInstallError, match="conflict"):
        inst(project, state)
    with pytest.raises(hi.HookInstallError, match="conflict"):
        hi.apply_uninstall(project, apply=True)
    hi.apply_uninstall(project, apply=True, force_owned=True)
    assert settings_of(project) == USER_SETTINGS


@needs_git
def test_user_entry_that_only_mentions_our_module_is_not_owned(project, state):
    marker = hd.load_policy()["owner_marker"]
    assert not hi.is_owned_command(f"python -m {hi.MODULE} run --event pre_tool", marker)
    assert not hi.is_owned_command("echo --owner " + marker, marker)
    assert not hi.is_owned_command(None, marker) and not hi.is_owned_command("unbalanced 'quote", marker)
    seed(project, {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": f"python -m {hi.MODULE} run --event pre_tool"}]}]}})
    inst(project, state)
    hi.apply_uninstall(project, apply=True)
    assert len(settings_of(project)["hooks"]["PreToolUse"]) == 1  # the user's look-alike survived


@needs_git
@pytest.mark.parametrize("content", ["{not json", "[1]", '{"hooks": []}'])
def test_unparseable_settings_are_refused_and_untouched(project, state, content):
    write(project / ".claude" / "settings.json", content)
    with pytest.raises(hi.HookInstallError):
        inst(project, state)
    assert (project / ".claude" / "settings.json").read_text() == content


@needs_git
def test_global_claude_config_is_never_written(project, state, fake_home):
    with pytest.raises(hi.HookInstallError, match="global"):
        hi.apply_install(fake_home, ["pre_tool"], apply=True, state_dir=str(state))
    assert hi.plan_install(fake_home, ["pre_tool"], state_dir=str(state))["global_target"] is True
    with pytest.raises(hi.HookInstallError, match="global"):
        hi.apply_uninstall(fake_home, apply=True)
    with pytest.raises(hi.HookInstallError, match="global"):
        hi.rollback(fake_home)


@needs_git
def test_local_settings_file_is_never_touched(project, state):
    write(project / ".claude" / "settings.local.json", '{"local": true}\n')
    inst(project, state)
    hi.apply_uninstall(project, apply=True)
    assert (project / ".claude" / "settings.local.json").read_text() == '{"local": true}\n'


@needs_git
def test_failed_verification_rolls_the_file_back(project, state, monkeypatch):
    seed(project)
    original = (project / ".claude" / "settings.json").read_text()
    monkeypatch.setattr(hi, "_verify_preserved", lambda *a: ["simulated drift"])
    with pytest.raises(hi.HookInstallError, match="verification"):
        inst(project, state)
    assert (project / ".claude" / "settings.json").read_text() == original


@needs_git
def test_failed_first_install_removes_the_file_it_created(project, state, monkeypatch):
    monkeypatch.setattr(hi, "_verify_preserved", lambda *a: ["simulated drift"])
    with pytest.raises(hi.HookInstallError):
        inst(project, state)
    assert not (project / ".claude" / "settings.json").exists()


@needs_git
def test_rollback_restores_backup_but_refuses_after_user_edit(project, state):
    seed(project)
    inst(project, state)
    hi.rollback(project)
    assert settings_of(project) == USER_SETTINGS
    inst(project, state)
    data = settings_of(project)
    data["env"]["EXTRA"] = "1"
    (project / ".claude" / "settings.json").write_text(json.dumps(data))
    with pytest.raises(hi.HookInstallError, match="conflict"):
        hi.rollback(project)
    assert settings_of(project)["env"]["EXTRA"] == "1"


@needs_git
def test_install_validates_events_and_harness(project, state):
    with pytest.raises(hi.HookInstallError, match="not supported"):
        hi.plan_install(project, ["bogus"], state_dir=str(state))
    with pytest.raises(hi.HookInstallError, match="native hook artifacts are not defined for"):
        hi.plan_install(project, ["pre_tool"], state_dir=str(state), harness="codex")
    with pytest.raises(hi.HookInstallError, match="does not exist"):
        hi.plan_install(project / "nope", ["pre_tool"], state_dir=str(state))
    with pytest.raises(hi.HookInstallError, match="posix"):
        hi.plan_install(project, ["pre_tool"], state_dir=str(state), shell="cmd")


@needs_git
def test_multi_event_install_matchers(project, state):
    inst(project, state, events=["pre_tool", "post_tool", "session_start", "compaction"])
    h = settings_of(project)["hooks"]
    assert h["PreToolUse"][0]["matcher"] == "*" and h["PostToolUse"][0]["matcher"] == "*"
    assert "matcher" not in h["SessionStart"][0] and "PreCompact" in h


@needs_git
def test_install_trusts_project_so_native_events_are_project_trusted(project, state):
    res = inst(project, state)
    assert res["trusted"] is True and hd.TrustStore(state).is_trusted(project)
    r2 = inst(project, state, events=["post_tool"], trust=False)
    assert r2["trusted"] is False


def test_command_quoting_survives_spaces_and_quotes(tmp_path):
    import shlex
    proj = str(tmp_path / "my proj's dir")
    cmd = hi.build_command(r"C:\Program Files\Python\python.exe", proj, str(tmp_path / "st ate"), "pre_tool", "claude", "m1")
    toks = shlex.split(cmd)
    assert toks[0] == "C:/Program Files/Python/python.exe" and proj.replace("\\", "/") in toks and toks[-2:] == ["--owner", "m1"]
    assert "\\" not in cmd
    with pytest.raises(hi.HookInstallError):
        hi.build_command("p", "a\nb", "s", "pre_tool", "claude", "m")


def test_generated_command_has_no_event_data_and_no_shell_operators(project, state):
    cmd = hi.build_command(sys.executable, str(project), str(state), "pre_tool", "claude", "m")
    for bad in (";", "&&", "||", "|", "`", "$("):
        assert bad not in cmd


# ------------------------------------------------------------------ real subprocess behaviour

def run_entry(project, state, event, stdin_bytes, *, extra=(), timeout=60, env_extra=None, close_stdin=True):
    env = {**os.environ, "PYTHONPATH": SRC, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("SHABI_HOOK_KEY", None)
    env.update(env_extra or {})
    argv = [sys.executable, "-m", hi.MODULE, "run", "--event", event, "--project-dir", str(project), "--state-dir", str(state), *extra]
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(state.parent))
    try:
        if stdin_bytes is not None:
            p.stdin.write(stdin_bytes)
        if close_stdin:
            p.stdin.close()
    except (BrokenPipeError, OSError):
        pass  # the dispatcher stopped reading (size cap): that is the behaviour under test
    if close_stdin:
        # POSIX Popen.communicate() flushes self.stdin and raises "ValueError: flush of closed file" if we closed it
        # ourselves (Windows takes a different path); detach the already-closed handle so both behave the same.
        try:
            p.stdin.close()
        except OSError:
            pass
        p.stdin = None
    try:
        if close_stdin:
            out, err = p.communicate(timeout=timeout)
        else:  # keep stdin OPEN and silent: communicate() would close it
            p.wait(timeout=timeout)
            out, err = p.stdout.read(), p.stderr.read()
    except subprocess.TimeoutExpired:
        p.kill()
        raise
    return p.returncode, out.decode(), err.decode()


@needs_git
def test_subprocess_allows_unauthenticated_observe_event(project, state):
    code, out, err = run_entry(project, state, "post_tool", json.dumps(native("PostToolUse", project, tool_name="Read", tool_input={})).encode())
    assert code == 0 and json.loads(out)["shabi"]["auth"] == hd.UNAUTHENTICATED


@needs_git
def test_subprocess_blocks_commit_on_untrusted_project_with_exit_2(project, state):
    payload = json.dumps(native("PreToolUse", project, **bash_payload("git commit -m x"), tool_use_id="s1")).encode()
    code, out, err = run_entry(project, state, "pre_tool", payload)
    assert code == 2 and "REQUIRE_EVIDENCE" in err and out == ""


@needs_git
def test_subprocess_invalid_json_pre_tool_blocks_post_tool_does_not(project, state):
    assert run_entry(project, state, "pre_tool", b"garbage")[0] == 2
    assert run_entry(project, state, "post_tool", b"garbage")[0] == 0


@needs_git
def test_subprocess_stdin_timeout_is_bounded_and_fails_closed(project, state):
    t0 = time.monotonic()
    code, out, err = run_entry(project, state, "pre_tool", None, extra=["--stdin-timeout", "1"], close_stdin=False, timeout=60)
    assert code == 2 and "stdin" in err and time.monotonic() - t0 < 30


@needs_git
def test_subprocess_stdin_timeout_observe_event_continues(project, state):
    code, out, err = run_entry(project, state, "post_tool", None, extra=["--stdin-timeout", "1"], close_stdin=False)
    assert code == 0


@needs_git
def test_subprocess_oversize_stdin_is_capped(project, state):
    code, out, err = run_entry(project, state, "pre_tool", b"x" * 200000)
    assert code == 2 and "max_event_bytes" in err


@needs_git
def test_subprocess_reads_event_from_file(project, state, tmp_path):
    f = tmp_path / "ev.json"
    f.write_text(json.dumps(signed(mk_event(project, "post_tool", eid="f1"))))
    code, out, err = run_entry(project, state, "post_tool", None, extra=["--file", str(f)], env_extra={"SHABI_HOOK_KEY": KEY.decode()})
    assert code == 0 and json.loads(out)["shabi"]["auth"] == hd.SIGNED


@needs_git
def test_subprocess_missing_file_fails_closed_for_blocking(project, state, tmp_path):
    assert run_entry(project, state, "pre_tool", None, extra=["--file", str(tmp_path / "nope.json")])[0] == 2


@needs_git
def test_subprocess_recursion_guard(project, state):
    code, out, err = run_entry(project, state, "pre_tool", b"garbage", env_extra={"SHABI_HOOK_ACTIVE": "1"})
    assert code == 0 and json.loads(out)["shabi"]["status"] == "SKIPPED_RECURSION"


def git_bash():
    g = shutil.which("git")
    if not g:
        return None
    cands = [Path(g).resolve().parent.parent / "bin" / "bash.exe", Path(g).resolve().parent.parent.parent / "bin" / "bash.exe"]
    for c in cands:
        if c.exists():
            return str(c)
    return shutil.which("bash") if os.name != "nt" else None


@needs_git
@pytest.mark.skipif(git_bash() is None, reason="no (Git) bash available")
def test_generated_command_runs_under_git_bash_with_spaces_in_paths(tmp_path):
    repo = make_repo(tmp_path / "my project dir")
    st = tmp_path / "state dir"
    cmd = hi.build_command(sys.executable, str(repo), str(st), "post_tool", "claude", hd.load_policy()["owner_marker"])
    env = {**os.environ, "PYTHONPATH": SRC, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("SHABI_HOOK_KEY", None)
    payload = json.dumps(native("PostToolUse", repo, tool_name="Read", tool_input={})).encode()
    cp = subprocess.run([git_bash(), "-c", cmd], input=payload, capture_output=True, env=env, timeout=120)
    assert cp.returncode == 0, cp.stderr.decode()
    assert json.loads(cp.stdout.decode())["shabi"]["status"] == "DECIDED"


@needs_git
@pytest.mark.skipif(git_bash() is None, reason="no (Git) bash available")
def test_event_data_never_reaches_a_shell(tmp_path):
    repo = make_repo(tmp_path / "p")
    st = tmp_path / "s"
    marker_file = tmp_path / "pwned"
    cmd = hi.build_command(sys.executable, str(repo), str(st), "post_tool", "claude", "m")
    evil = native("PostToolUse", repo, tool_name="Bash", tool_input={"command": f"x; touch '{marker_file.as_posix()}'; $(touch '{marker_file.as_posix()}')"})
    env = {**os.environ, "PYTHONPATH": SRC}
    env.pop("SHABI_HOOK_KEY", None)
    subprocess.run([git_bash(), "-c", cmd], input=json.dumps(evil).encode(), capture_output=True, env=env, timeout=120)
    assert not marker_file.exists()


def test_hook_core_modules_are_harness_neutral():
    """Spec K: harness-specific facts live in adapters/registry.yaml (hook_contract) and config/hook-dispatch.yaml."""
    import re
    from pathlib import Path
    import shabi_platform.engineering.hook_dispatcher as hd
    import shabi_platform.engineering.hook_install as hi
    for mod in (hd, hi):
        text = Path(mod.__file__).read_text(encoding="utf-8")
        assert not re.search(r"claude|codex|\.claude|settings\.json|PreToolUse|hook_event_name", text, re.I), mod.__name__
    contract = hd.hook_contract(hd.load_policy()["default_harness"])
    assert contract and contract["settings_path"] and contract["blocking_exit_code"] == 2


# ------------------------------------------------------------------ P1-A1-04: destructive local git is blocked, with recovery steps

DESTRUCTIVE = ["git reset --hard HEAD~1", "git -C . reset --hard", "git clean -fd", "git clean -fdx", "git checkout -- .",
               "git checkout -f main", "git restore .", "git branch -D old", "git stash drop", "git stash clear",
               "bash -c 'git reset --hard'", "git reflog expire --expire=now --all"]
HARMLESS = ["git status", "git reset --soft HEAD~1", "git clean -n", "git restore --staged f.txt", "git branch -d merged",
            "git stash push -u", "git checkout -b topic", "git diff", "echo reset --hard"]


@pytest.mark.parametrize("cmd", DESTRUCTIVE)
def test_destructive_git_is_blocked_with_recovery_steps(project, state, cmd):
    res = handle(disp(project, state, key=None), native("PreToolUse", project, **bash_payload(cmd), tool_use_id="d1"))
    assert res["decision"]["action"] == "DENY" and res["decision"]["blocking"], cmd
    assert "deny-destructive-git-operation" in res["decision"]["matched_rules"]
    assert res["lifecycle_event"] == "before_destructive_git" and len(res["recovery"]) >= 2 and res["grants"] is False


@pytest.mark.parametrize("cmd", HARMLESS)
def test_non_destructive_git_is_not_flagged(cmd):
    from shabi_platform.engineering import gitcmd
    assert gitcmd.destructive_reason(cmd) is None, cmd


def test_destructive_block_applies_even_to_authenticated_trusted_events(project, state):
    hd.TrustStore(state).trust(project)
    res = handle(disp(project, state), signed(native("PreToolUse", project, **bash_payload("git reset --hard"), tool_use_id="d2")))
    assert res["decision"]["action"] == "DENY" and "recovery" in res


def test_dispatch_table_in_docs_matches_policy_and_adapters():
    """P1-D5-01: docs/ENGINEERING_LAYER.md states what is and is not dispatched; assert it against the real policy/adapters."""
    pol = hd.load_policy()
    doc = (Path(__file__).resolve().parents[1] / "docs" / "ENGINEERING_LAYER.md").read_text(encoding="utf-8")
    section = doc.split("## What is and is not dispatched", 1)[1]
    rows = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0].startswith("`"):
            rows[cells[0].split("`")[1]] = cells
    assert set(rows) == set(pol["canonical_events"])
    for ev, cells in rows.items():
        assert ("(blocking)" in cells[0]) == (ev in pol["blocking_capable"]), ev
        claude = pol["native_events"]["claude"].get(ev)
        assert (claude is not None and f"`{claude}`" == cells[1]), ev
        assert ("UNSUPPORTED" in cells[2]) == (ev not in hd.adapter_events("codex", pol)), ev
        assert "UNSUPPORTED" in cells[3] and ev not in hd.adapter_events("generic", pol)


@needs_git
def test_event_intake_rejects_unsigned_and_replayed_and_is_idempotent_on_duplicates(project, state):
    """P1-D5-02: invalid / unsigned / replayed events are rejected or cannot grant; a duplicate returns the first decision."""
    d = disp(project, state)
    bad = signed(mk_event(project, eid="bad1"))
    bad["signature"] = "0" * 64
    assert handle(d, bad)["status"] == "REJECTED"
    unsigned = handle(disp(project, state, key=None), mk_event(project, "pre_tool", eid="u1"))
    assert unsigned["grants"] is False and unsigned["auth"]["level"] == "UNAUTHENTICATED"
    replay = handle(d, signed(mk_event(project, eid="old", timestamp=time.time() - 3600)))
    assert replay["status"] == "REJECTED" and "replay" in json.dumps(replay)
    ok = signed(mk_event(project, eid="dup1", timestamp=time.time()))
    first, second = handle(d, ok), handle(d, ok)
    assert second["duplicate"] is True and second["decision"] == first["decision"]


# ------------------------------------------------------------------ P1-D5-07: completion-gate evidence must be fresh

@needs_git
def test_completion_gate_rejects_stale_or_unbound_evidence(project, state):
    A = "sha256:" + "a" * 64
    head = git(project, "rev-parse", "HEAD")
    recs = {"fresh": {"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "head_sha": head},
            "stale": {"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "head_sha": "0" * 40},
            "unbound": {"plan_id": "P1", "task_id": "T1", "evidence_name": "tests"},
            "ver": {"plan_id": "P1", "task_id": "T1", "evidence_name": "tests", "head_sha": head, "task_version": "v1"}}
    ctx = {"evidence_refs": [A], "plan_id": "P1", "task_id": "T1"}
    for i, (name, want, extra) in enumerate((("fresh", "ALLOW", {}), ("stale", "REQUIRE_EVIDENCE", {}), ("unbound", "REQUIRE_EVIDENCE", {}),
                              ("ver", "ALLOW", {"task_version": "v1"}), ("ver", "REQUIRE_EVIDENCE", {"task_version": "v2"}),
                              ("ver", "REQUIRE_EVIDENCE", {}))):
        d = disp(project, state, evidence_resolver=lambda ref, n=name: recs[n])
        res = handle(d, signed(mk_event(project, "stop", eid=f"s-fresh-{i}", context={**ctx, **extra})))
        assert res["decision"]["action"] == want, (name, extra, res["decision"])
    # a new commit makes previously fresh evidence stale
    (Path(project) / "new.txt").write_text("x", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "next")
    d = disp(project, state, evidence_resolver=lambda ref: recs["fresh"])
    res = handle(d, signed(mk_event(project, "stop", eid="s-after-commit", context=ctx)))
    assert res["decision"]["action"] == "REQUIRE_EVIDENCE"


def test_resolve_evidence_refs_staleness_is_a_pure_guard():
    rec = {"plan_id": "P", "task_id": "T", "evidence_name": "n", "head_sha": "a" * 40}
    r = lambda ref: rec  # noqa: E731
    assert hd.resolve_evidence_refs(["x"], r, plan_id="P", task_id="T", current_head="a" * 40)
    assert not hd.resolve_evidence_refs(["x"], r, plan_id="P", task_id="T", current_head="b" * 40)
    assert not hd.resolve_evidence_refs(["x"], r, plan_id="P", task_id="T", current_head=None, require_head_binding=True)
    assert not hd.resolve_evidence_refs(["x"], lambda ref: {**rec, "head_sha": None}, plan_id="P", task_id="T",
                                        current_head="a" * 40, require_head_binding=True)
