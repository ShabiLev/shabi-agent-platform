from pathlib import Path
import importlib
import json
import os
import time
from hashlib import sha256

import pytest

from shabi_platform.adapters import adapter_capabilities, plan_sync, rollback_adapter, sync_adapter


@pytest.fixture(autouse=True)
def isolated_adapter_integrity_root(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_STATE_ROOT", str(tmp_path / "integrity-state"))


def test_capability_matrix_is_honest():
    assert adapter_capabilities("claude")["features"]["hooks"] == "PARTIAL"
    assert adapter_capabilities("codex")["features"]["sessions"] == "PARTIAL"
    assert adapter_capabilities("generic")["features"]["hooks"] == "UNSUPPORTED"


@pytest.mark.parametrize("adapter", ["claude", "codex", "generic"])
def test_declared_feature_status_matches_generated_artifacts(tmp_path, adapter):
    """`hooks` and `checkpoints` must not claim NATIVE/ADAPTER_BACKED unless sync
    actually generates a matching artifact; otherwise the capability matrix lies."""
    plan = plan_sync(adapter, tmp_path)
    generated_paths = {change["path"].lower() for change in plan["changes"]}
    features = adapter_capabilities(adapter)["features"]

    hook_backed = any("hook" in path or "settings.json" in path for path in generated_paths)
    assert hook_backed == (features["hooks"] in {"NATIVE", "ADAPTER_BACKED"})

    checkpoint_backed = any("checkpoint" in path for path in generated_paths)
    assert checkpoint_backed == (features["checkpoints"] in {"NATIVE", "ADAPTER_BACKED"})


def test_dry_run_is_deterministic_and_does_not_write(tmp_path):
    first = plan_sync("generic", tmp_path)
    second = plan_sync("generic", tmp_path)
    assert first == second
    assert not any(tmp_path.iterdir())


def test_apply_preserves_unowned_files_and_rollback(tmp_path):
    unowned = tmp_path / "notes.txt"
    unowned.write_text("mine", encoding="utf-8")
    result = sync_adapter("generic", tmp_path, apply=True)
    assert result["mode"] == "APPLIED"
    assert unowned.read_text(encoding="utf-8") == "mine"
    generated = tmp_path / ".shabi" / "adapters" / "generic" / "commands.json"
    assert generated.exists()
    rolled = rollback_adapter(tmp_path)
    assert rolled["status"] == "ROLLED_BACK"
    assert not generated.exists()
    assert unowned.read_text(encoding="utf-8") == "mine"


def test_apply_refuses_unowned_collision(tmp_path):
    generated = tmp_path / ".shabi" / "adapters" / "generic" / "commands.json"
    generated.parent.mkdir(parents=True)
    generated.write_text("user-owned", encoding="utf-8")
    with pytest.raises(FileExistsError, match="unowned"):
        sync_adapter("generic", tmp_path, apply=True)
    assert generated.read_text(encoding="utf-8") == "user-owned"


def test_second_apply_rollback_preserves_prior_managed_files(tmp_path):
    sync_adapter("generic", tmp_path, apply=True)
    generated = tmp_path / ".shabi" / "adapters" / "generic" / "commands.json"
    before = generated.read_bytes()
    sync_adapter("generic", tmp_path, apply=True)
    rollback_adapter(tmp_path)
    assert generated.read_bytes() == before
    assert (tmp_path / ".shabi-adapter-manifest.json").exists()


def test_linked_destination_is_rejected(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / ".shabi"
    from linkutil import make_dir_link
    if make_dir_link(link, real) is None:
        pytest.skip("neither a symlink nor a junction can be created here")
    with pytest.raises(ValueError, match="linked"):
        sync_adapter("generic", tmp_path, apply=True)


def test_rollback_refuses_user_modified_managed_file(tmp_path):
    sync_adapter("generic", tmp_path, apply=True)
    generated = tmp_path / ".shabi" / "adapters" / "generic" / "commands.json"
    generated.write_text("user changed this", encoding="utf-8")
    with pytest.raises(ValueError, match="modified managed"):
        rollback_adapter(tmp_path)
    assert generated.read_text(encoding="utf-8") == "user changed this"
    with pytest.raises(ValueError, match="modified outside"):
        sync_adapter("generic", tmp_path, apply=True)


def test_manifest_cannot_target_unowned_file_outside_artifact_root(tmp_path):
    sync_adapter("generic", tmp_path, apply=True)
    notes = tmp_path / "notes.txt"
    notes.write_text("mine", encoding="utf-8")
    manifest_path = tmp_path / ".shabi-adapter-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    digest = sha256(notes.read_bytes()).hexdigest()
    manifest["mutations"] = [{"path": "notes.txt", "sha256": digest}]
    manifest["managed"].append({"path": "notes.txt", "sha256": digest})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="integrity|outside"):
        rollback_adapter(tmp_path)
    assert notes.read_text(encoding="utf-8") == "mine"


def test_backup_tampering_is_detected(tmp_path, monkeypatch):
    module = importlib.import_module("shabi_platform.adapters.sync")
    sync_adapter("generic", tmp_path, apply=True)
    original_render = module._render
    monkeypatch.setattr(module, "_render", lambda adapter, root=None: {
        path: payload + b"\n" for path, payload in original_render(adapter, root).items()
    })
    sync_adapter("generic", tmp_path, apply=True)
    manifest = json.loads((tmp_path / module.MANIFEST).read_text(encoding="utf-8"))
    backup = tmp_path / manifest["backup"] / manifest["backedUp"][0]["path"]
    backup.write_bytes(b"MALICIOUS")
    with pytest.raises(ValueError, match="integrity"):
        rollback_adapter(tmp_path)


def test_mid_apply_failure_rolls_back_partial_state(tmp_path, monkeypatch):
    module = importlib.import_module("shabi_platform.adapters.sync")
    original_create = module._atomic_create
    def fail_generated(path, payload):
        if path.name == "commands.json":
            raise OSError("injected write failure")
        return original_create(path, payload)
    monkeypatch.setattr(module, "_atomic_create", fail_generated)
    with pytest.raises(OSError, match="injected"):
        sync_adapter("generic", tmp_path, apply=True)
    assert not (tmp_path / ".shabi-adapter-manifest.json").exists()
    assert not (tmp_path / ".shabi-adapter-journal.json").exists()


def test_crash_journal_is_recovered_on_next_apply(tmp_path, monkeypatch):
    module = importlib.import_module("shabi_platform.adapters.sync")
    original_create = module._atomic_create
    def crash_after_publish(path, payload):
        original_create(path, payload)
        raise KeyboardInterrupt("injected abrupt stop")
    monkeypatch.setattr(module, "_atomic_create", crash_after_publish)
    with pytest.raises(KeyboardInterrupt):
        sync_adapter("generic", tmp_path, apply=True)
    assert not (tmp_path / module.JOURNAL).exists()
    assert not (tmp_path / ".shabi" / "adapters" / "generic" / "commands.json").exists()
    monkeypatch.setattr(module, "_atomic_create", original_create)
    sync_adapter("generic", tmp_path, apply=True)
    assert not (tmp_path / module.JOURNAL).exists()
    rollback_adapter(tmp_path)
    assert not (tmp_path / ".shabi" / "adapters" / "generic" / "commands.json").exists()


@pytest.mark.parametrize("unsafe", [
    "../outside.txt", "..\\outside.txt", "sub/../../outside.txt",
    "C:/absolute/path", "//server/share", "a/b\x00c",
])
def test_safe_relative_rejects_path_traversal(unsafe):
    module = importlib.import_module("shabi_platform.adapters.sync")
    with pytest.raises(ValueError, match="Unsafe managed path"):
        module._safe_relative(unsafe)


def test_confined_rejects_drive_omitted_rooted_path(tmp_path):
    """On POSIX, '/absolute/path' is absolute, so `_safe_relative` itself rejects it
    ("Unsafe managed path"). On Windows, PureWindowsPath('/x').is_absolute() is False,
    so it slips past `_safe_relative` alone and is instead stopped by `_confined`'s
    second-layer resolve().relative_to(target) check ("escapes target"). Either way the
    real, always-applied guard (`_confined`) must refuse it."""
    module = importlib.import_module("shabi_platform.adapters.sync")
    with pytest.raises(ValueError, match="escapes target|Unsafe managed path"):
        module._confined(tmp_path, Path("/absolute/path"))


@pytest.mark.parametrize("device", [
    "CON", "con.txt", "PRN/child", "nested/NUL.json", "COM1", "LPT1.log", "COM9", "LPT9.log", "com5",
])
def test_safe_relative_rejects_windows_device_paths(device):
    module = importlib.import_module("shabi_platform.adapters.sync")
    with pytest.raises(ValueError, match="Unsafe Windows device path"):
        module._safe_relative(device)


def test_stale_adapter_lock_is_recovered(tmp_path):
    lock = tmp_path / ".shabi-adapter.lock"
    lock.write_text("999999999\n", encoding="ascii")
    old = time.time() - 600
    os.utime(lock, (old, old))
    assert sync_adapter("generic", tmp_path, apply=True)["mode"] == "APPLIED"


def test_create_race_never_deletes_unowned_file(tmp_path, monkeypatch):
    module = importlib.import_module("shabi_platform.adapters.sync")
    original_create = module._atomic_create
    def race(path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"USER-OWNED-RACE")
        return original_create(path, payload)
    monkeypatch.setattr(module, "_atomic_create", race)
    with pytest.raises(FileExistsError, match="race-created"):
        sync_adapter("generic", tmp_path, apply=True)
    victim = tmp_path / ".shabi" / "adapters" / "generic" / "commands.json"
    assert victim.read_bytes() == b"USER-OWNED-RACE"


# ---- P1-K-06: idempotent sync, conflicts, unsupported-feature messages, uninstall, user-managed config preserved

@pytest.mark.parametrize("adapter", ["claude", "codex", "generic"])
def test_second_sync_produces_no_diff(tmp_path, adapter):
    sync_adapter(adapter, tmp_path, apply=True)
    before = {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*")
              if p.is_file() and ".shabi-adapter-backups" not in p.parts and p.name != ".shabi-adapter-manifest.json"}
    again = sync_adapter(adapter, tmp_path)  # dry run after apply
    assert {c["status"] for c in again["changes"]} == {"UNCHANGED"}
    sync_adapter(adapter, tmp_path, apply=True)
    after = {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*")
             if p.is_file() and ".shabi-adapter-backups" not in p.parts and p.name != ".shabi-adapter-manifest.json"}
    assert before == after


def test_uninstall_leaves_user_managed_harness_config_intact(tmp_path):
    claude_cfg = tmp_path / ".claude" / "settings.json"
    codex_cfg = tmp_path / ".codex" / "config.toml"
    claude_cfg.parent.mkdir(parents=True)
    codex_cfg.parent.mkdir(parents=True)
    claude_cfg.write_bytes(b'{"hooks": {"mine": true}}\n')
    codex_cfg.write_bytes(b'model = "mine"\n')
    for adapter in ("claude", "codex"):
        sync_adapter(adapter, tmp_path, apply=True)
        assert claude_cfg.read_bytes() == b'{"hooks": {"mine": true}}\n' and codex_cfg.read_bytes() == b'model = "mine"\n'
        assert rollback_adapter(tmp_path)["status"] == "ROLLED_BACK"
        assert claude_cfg.read_bytes() == b'{"hooks": {"mine": true}}\n' and codex_cfg.read_bytes() == b'model = "mine"\n'


def test_conflict_with_user_file_is_reported_not_overwritten(tmp_path):
    sync_adapter("generic", tmp_path, apply=True)
    generated = tmp_path / ".shabi" / "adapters" / "generic" / "commands.json"
    generated.write_text("edited by user", encoding="utf-8")
    assert {c["status"] for c in sync_adapter("generic", tmp_path)["changes"]} == {"UPDATE"}  # the dry run shows the conflict
    with pytest.raises(ValueError, match="modified outside Shabi"):
        sync_adapter("generic", tmp_path, apply=True)
    assert generated.read_text(encoding="utf-8") == "edited by user"


def test_unsupported_features_are_stated_per_adapter():
    codex = adapter_capabilities("codex")
    assert any("Hook" in m for m in codex["unsupported"])
    assert adapter_capabilities("generic")["features"]["hooks"] == "UNSUPPORTED" and adapter_capabilities("generic")["unsupported"]


# ---- P1-D4-06: native-worktree support is declared per harness; nothing VERIFIED without evidence, so Shabi's manager is used

@pytest.mark.parametrize("adapter", ["claude", "codex", "generic"])
def test_native_worktree_declared_per_harness_and_never_trusted_without_evidence(adapter):
    from shabi_platform.engineering import native_worktrees as nw
    cap = nw.native_capability(adapter)
    assert cap["status"] in nw.STATUSES, cap  # declared, not NOT_DECLARED
    if cap["status"] == "VERIFIED":
        assert cap["evidence"]
    sel = nw.select_strategy(adapter)
    assert sel["strategy"] == nw.SHABI and sel["manager"] == nw.MANAGER  # no duplicate native mechanism claimed
