"""W3: onboarding (init / quickstart / guided), migration backup + rollback, Hebrew-safe stdio."""
from __future__ import annotations

import io
import json
import sys
from argparse import Namespace as NS

import pytest
import yaml

from shabi_platform import cli, initdetect as idt, migration, onboarding


def toy(tmp_path, name="toy"):
    root = tmp_path / name
    (root / "tests").mkdir(parents=True)
    (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "requirements.txt").write_text("pytest\npymongo\n", encoding="utf-8")
    (root / "tests" / "test_app.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    (root / ".env").write_text("SECRET_TOKEN=hunter2-never-read\n", encoding="utf-8")
    return root


def init_args(root, **kw):
    base = dict(path=str(root), profile="corporate", apply=False)
    base.update(kw)
    return NS(**base)


V2 = {"schemaVersion": 2, "project": {"name": "legacy", "type": ["web"]}, "platform": {"version": "0.3.0"}}


def v2_project(tmp_path, text=None):
    root = tmp_path / "proj"
    (root / ".shabi").mkdir(parents=True)
    path = root / ".shabi" / "project.yaml"
    payload = text if text is not None else "# my comment\r\n" + yaml.safe_dump(V2).replace("\n", "\r\n")
    path.write_bytes(payload.encode("utf-8"))
    return root, path


# ------------------------------------------------------------------ init: existing-project onboarding
def test_init_detects_stack_and_never_reads_secrets(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, json=True)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "create" and out["dry_run"] is True
    assert "hunter2-never-read" not in json.dumps(out)
    assert not (root / ".shabi").exists()


def test_init_dry_run_is_default_and_writes_nothing(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root)) == 0
    assert "Dry run" in capsys.readouterr().out
    assert not (root / ".shabi").exists()


def test_init_yes_is_noninteractive_consent_and_idempotent(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, yes=True)) == 0
    assert (root / ".shabi" / "project.yaml").is_file()
    first = (root / ".shabi" / "project.yaml").read_bytes()
    assert cli.cmd_init(init_args(root, yes=True)) == 0
    assert (root / ".shabi" / "project.yaml").read_bytes() == first
    assert "unchanged" in capsys.readouterr().out


def test_init_never_prompts(tmp_path, monkeypatch):
    root = toy(tmp_path)
    monkeypatch.setattr("builtins.input", lambda *a: (_ for _ in ()).throw(AssertionError("init must never prompt")))
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert cli.cmd_init(init_args(root, yes=True, guided=True)) == 0


def test_init_never_overwrites_existing_manifest_and_shows_diff(tmp_path, capsys):
    root, path = v2_project(tmp_path)
    before = path.read_bytes()
    assert cli.cmd_init(init_args(root, yes=True)) == 1
    out = capsys.readouterr().out
    assert path.read_bytes() == before
    assert "never overwritten" in out and "schemaVersion" in out and "--- .shabi/project.yaml (existing)" in out


def test_init_existing_v2_points_to_migrate(tmp_path, capsys):
    root, _ = v2_project(tmp_path)
    cli.cmd_init(init_args(root))
    out = capsys.readouterr().out
    assert "shabi migrate" in out and "--rollback" in out


def test_plan_init_reports_existing_state(tmp_path):
    root, _ = v2_project(tmp_path)
    p = idt.plan_init(root)
    assert p["status"] == "refused" and p["existing"]["schemaVersion"] == 2 and "migrate" in p["existing"]["next_step"]
    assert p["diff"].startswith("--- ")


def test_diff_is_bounded(tmp_path):
    huge = "schemaVersion: 2\nproject: {name: x, type: [web]}\nplatform: {version: '0.3.0'}\nnotes:\n" + "".join(f"  - n{i}\n" for i in range(500))
    root, _ = v2_project(tmp_path, huge)
    assert "diff truncated" in idt.plan_init(root)["diff"]


def test_init_clear_error_for_missing_directory(tmp_path, capsys):
    assert cli.cmd_init(init_args(tmp_path / "nope")) == 1
    assert capsys.readouterr().out.startswith("ERROR:")


# ------------------------------------------------------------------ packs / profile
def test_packs_are_validated_and_recorded(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, yes=True, packs="software-engineering, quality-engineering")) == 0
    data = yaml.safe_load((root / ".shabi" / "project.yaml").read_text(encoding="utf-8"))
    assert data["onboarding"]["packs"] == ["software-engineering", "quality-engineering"]
    assert idt.validate_generated(data) == []


def test_unknown_pack_is_a_clear_error_and_writes_nothing(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, yes=True, packs="software-engineering,not-a-pack")) == 1
    out = capsys.readouterr().out
    assert "not-a-pack" in out and "available:" in out
    assert not (root / ".shabi").exists()


def test_duplicate_packs_are_deduplicated():
    assert idt.validate_pack_selection(["operations", "operations", " "]) == ["operations"]


def test_private_profile_is_recorded(tmp_path):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, yes=True, profile="private")) == 0
    data = yaml.safe_load((root / ".shabi" / "project.yaml").read_text(encoding="utf-8"))
    assert data["tool_policy"]["profile"] == "private" and data["tool_policy"]["allow_external_egress"] is False


def test_classification_can_tighten_but_never_loosen(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, yes=True, classification="production-sensitive")) == 0
    data = yaml.safe_load((root / ".shabi" / "project.yaml").read_text(encoding="utf-8"))
    assert data["data"]["classification"] == "PRODUCTION_SENSITIVE"
    root2 = toy(tmp_path, "toy2")
    assert cli.cmd_init(init_args(root2, yes=True, classification="PUBLIC")) == 1
    assert "never loosens" in capsys.readouterr().out and not (root2 / ".shabi").exists()


def test_unknown_classification_rejected():
    with pytest.raises(idt.InitError, match="unknown classification"):
        idt.resolve_classification("top-secret-ish", {"data_classification": {"order": ["PUBLIC", "SECRET"], "default": "PUBLIC"}})


def test_defaults_stay_conservative(tmp_path):
    m = idt.build_manifest(idt.detect_project(toy(tmp_path)))
    assert m["tool_policy"]["allow_write"] is False and m["data"]["external_egress"] is False


# ------------------------------------------------------------------ guided / quickstart
def test_guided_walkthrough_is_plain_language_and_readonly(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, guided=True)) == 0
    out = capsys.readouterr().out
    assert "guided setup" in out and "I did not open passwords" in out and "--apply" in out
    assert "hunter2" not in out and not (root / ".shabi").exists()


def test_guided_for_existing_manifest_explains_next_step(tmp_path, capsys):
    root, _ = v2_project(tmp_path)
    assert cli.cmd_init(init_args(root, guided=True)) == 0
    assert "already exists" in capsys.readouterr().out


def test_guided_text_has_no_user_paths(tmp_path):
    root = toy(tmp_path)
    text = onboarding.guided_walkthrough(idt.plan_init(root))
    assert str(tmp_path) not in text


def test_quickstart_is_a_dry_run_ending_in_plan_only(tmp_path, capsys):
    root = toy(tmp_path)
    rc = cli.cmd_quickstart(NS(path=str(root), profile="corporate", packs=None, write_plan=None, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "OK" and out["mode"] == "dry-run"
    assert out["steps"]["plan_only"]["status"] == "PLAN_ONLY" and out["steps"]["plan_only"]["connection"] == "NOT_CONNECTED"
    assert out["steps"]["init"]["status"] == "create" and not (root / ".shabi").exists()
    assert any("shabi init" in n for n in out["next_steps"]) and "no task was executed" in out["honesty"]


def test_quickstart_text_output(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_quickstart(NS(path=str(root), profile="corporate", packs=None, write_plan=None, json=False)) == 0
    out = capsys.readouterr().out
    assert "nothing is written" in out and "Next steps" in out


def test_quickstart_in_existing_repo_with_current_manifest(tmp_path, capsys):
    root = toy(tmp_path)
    assert cli.cmd_init(init_args(root, yes=True)) == 0
    capsys.readouterr()
    rc = cli.cmd_quickstart(NS(path=str(root), profile="corporate", packs=None, write_plan=None, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["steps"]["init"]["status"] == "unchanged"


def test_quickstart_write_plan_and_run_roundtrip(tmp_path, capsys):
    root = toy(tmp_path)
    plan = tmp_path / "out" / "plan.json"
    assert cli.cmd_quickstart(NS(path=str(root), profile="corporate", packs=None, write_plan=str(plan), json=True)) == 0
    capsys.readouterr()
    assert plan.is_file()
    assert cli.cmd_run(NS(plan=str(plan), execute=False, state_dir=None, allow_paid_model_usage=False)) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PLAN_ONLY"
    assert cli.cmd_quickstart(NS(path=str(root), profile="corporate", packs=None, write_plan=str(plan), json=True)) == 1  # never overwrites


def test_quickstart_bad_pack_fails_cleanly(tmp_path, capsys):
    root = toy(tmp_path)
    rc = cli.cmd_quickstart(NS(path=str(root), profile="corporate", packs="zzz", write_plan=None, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["status"] == "FAILED"


def test_sample_plan_validates():
    from shabi_platform.plan_lifecycle import validate_plan
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        assert validate_plan(onboarding.sample_plan(d)) == []


# ------------------------------------------------------------------ migration backup + rollback
def run_migrate(monkeypatch, root, **kw):
    monkeypatch.chdir(root)
    base = dict(apply=False, rollback=False, force=False)
    base.update(kw)
    return cli.cmd_migrate(NS(**base))


def test_migrate_dry_run_changes_nothing(tmp_path, monkeypatch, capsys):
    root, path = v2_project(tmp_path)
    before = path.read_bytes()
    assert run_migrate(monkeypatch, root) == 0
    assert path.read_bytes() == before and "Dry run" in capsys.readouterr().out
    assert not list(path.parent.glob("*.bak*"))


def test_rollback_restores_byte_exact_original(tmp_path, monkeypatch, capsys):
    root, path = v2_project(tmp_path)
    original = path.read_bytes()
    assert run_migrate(monkeypatch, root, apply=True) == 0
    assert path.read_bytes() != original and "schemaVersion: 3" in path.read_text(encoding="utf-8")
    assert run_migrate(monkeypatch, root, rollback=True) == 0
    assert path.read_bytes() == original  # CRLF + comment preserved exactly
    assert "byte-for-byte" in capsys.readouterr().out


def test_rollback_keeps_a_safety_copy_of_the_migrated_file(tmp_path, monkeypatch):
    root, path = v2_project(tmp_path)
    assert run_migrate(monkeypatch, root, apply=True) == 0
    migrated = path.read_bytes()
    assert run_migrate(monkeypatch, root, rollback=True) == 0
    safety = list(path.parent.glob("project.yaml.bak.pre-rollback-*"))
    assert len(safety) == 1 and safety[0].read_bytes() == migrated


def test_rollback_twice_is_refused_cleanly(tmp_path, monkeypatch, capsys):
    root, _ = v2_project(tmp_path)
    run_migrate(monkeypatch, root, apply=True)
    assert run_migrate(monkeypatch, root, rollback=True) == 0
    capsys.readouterr()
    assert run_migrate(monkeypatch, root, rollback=True) == 1
    assert "no migration to roll back" in capsys.readouterr().out


def test_rollback_refuses_when_manifest_edited_after_migration(tmp_path, monkeypatch, capsys):
    root, path = v2_project(tmp_path)
    run_migrate(monkeypatch, root, apply=True)
    path.write_text(path.read_text(encoding="utf-8") + "\n# user edit\n", encoding="utf-8")
    edited = path.read_bytes()
    assert run_migrate(monkeypatch, root, rollback=True) == 1
    assert path.read_bytes() == edited and "changed after the migration" in capsys.readouterr().out
    assert run_migrate(monkeypatch, root, rollback=True, force=True) == 0
    assert b"schemaVersion: 2" in path.read_bytes()
    assert list(path.parent.glob("project.yaml.bak.pre-rollback-*"))[0].read_bytes() == edited


def test_rollback_refuses_tampered_backup(tmp_path, monkeypatch, capsys):
    root, path = v2_project(tmp_path)
    run_migrate(monkeypatch, root, apply=True)
    (path.parent / "project.yaml.bak").write_bytes(b"tampered")
    migrated = path.read_bytes()
    assert run_migrate(monkeypatch, root, rollback=True) == 1
    assert path.read_bytes() == migrated and "checksum" in capsys.readouterr().out


def test_rollback_refuses_missing_backup(tmp_path, monkeypatch, capsys):
    root, path = v2_project(tmp_path)
    run_migrate(monkeypatch, root, apply=True)
    (path.parent / "project.yaml.bak").unlink()
    assert run_migrate(monkeypatch, root, rollback=True) == 1
    assert "missing" in capsys.readouterr().out


def test_rollback_without_journal_is_a_clear_error(tmp_path, monkeypatch, capsys):
    root, _ = v2_project(tmp_path)
    assert run_migrate(monkeypatch, root, rollback=True) == 1
    assert "no migration to roll back" in capsys.readouterr().out


def test_corrupt_journal_is_refused_not_guessed(tmp_path, monkeypatch, capsys):
    root, path = v2_project(tmp_path)
    (path.parent / migration.JOURNAL_NAME).write_text("{not json", encoding="utf-8")
    assert run_migrate(monkeypatch, root, rollback=True) == 1
    assert "unreadable" in capsys.readouterr().out


def test_migrate_roundtrip_then_migrate_again_keeps_both_backups(tmp_path, monkeypatch):
    root, path = v2_project(tmp_path)
    original = path.read_bytes()
    run_migrate(monkeypatch, root, apply=True)
    run_migrate(monkeypatch, root, rollback=True)
    assert run_migrate(monkeypatch, root, apply=True) == 0
    assert (path.parent / "project.yaml.bak").read_bytes() == original
    assert len(list(path.parent.glob("project.yaml.*.bak"))) == 1  # second backup never clobbers the first
    assert run_migrate(monkeypatch, root, rollback=True) == 0
    assert path.read_bytes() == original


def test_journal_and_backups_match_the_gitignore_pattern(tmp_path, monkeypatch):
    root, path = v2_project(tmp_path)
    run_migrate(monkeypatch, root, apply=True)
    for f in path.parent.iterdir():
        if f.name != "project.yaml":
            assert f.name.startswith("project.yaml.bak") or f.name.endswith(".bak"), f.name


def test_migrate_keeps_a_platform_version_pin_and_does_not_fail(tmp_path, monkeypatch, capsys):
    text = yaml.safe_dump({**V2, "platform": {"version": "0.0.1"}})
    root, path = v2_project(tmp_path, text)
    assert run_migrate(monkeypatch, root, apply=True) == 0
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["platform"]["version"] == "0.0.1"
    assert "kept as written" in capsys.readouterr().out


def test_migrate_already_current_is_noop(tmp_path, monkeypatch, capsys):
    root = toy(tmp_path)
    cli.cmd_init(init_args(root, yes=True))
    capsys.readouterr()
    assert run_migrate(monkeypatch, root, apply=True) == 0
    assert "nothing to do" in capsys.readouterr().out


def test_unknown_schema_version_cannot_migrate(tmp_path, monkeypatch, capsys):
    root, _ = v2_project(tmp_path, yaml.safe_dump({**V2, "schemaVersion": 9}))
    assert run_migrate(monkeypatch, root, apply=True) == 1


def test_migration_preserves_unknown_user_keys(tmp_path, monkeypatch):
    root, path = v2_project(tmp_path, yaml.safe_dump({**V2, "my_custom": {"keep": [1, 2, 3]}}))
    run_migrate(monkeypatch, root, apply=True)
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["my_custom"] == {"keep": [1, 2, 3]}


# ------------------------------------------------------------------ Hebrew-safe stdio
def test_configure_stdio_never_raises_on_legacy_code_page(monkeypatch):
    raw = io.BytesIO()
    legacy = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", legacy)
    onboarding.configure_stdio()
    print("שלום עולם")  # would raise UnicodeEncodeError on a strict cp1252 stream
    legacy.flush()
    assert raw.getvalue()


def test_pipe_output_is_utf8_hebrew_roundtrip(monkeypatch):
    raw = io.BytesIO()
    pipe = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", pipe)
    onboarding.configure_stdio()
    print(json.dumps({"t": "שלום"}, ensure_ascii=False))
    pipe.flush()
    assert json.loads(raw.getvalue().decode("utf-8"))["t"] == "שלום"


def test_hebrew_project_name_and_readme_survive_init(tmp_path, capsys):
    root = tmp_path / "פרויקט"
    root.mkdir()
    (root / "README.md").write_text("שלום", encoding="utf-8")
    (root / "main.py").write_text("x = 1\n", encoding="utf-8")
    assert cli.cmd_init(init_args(root, yes=True)) == 0
    text = (root / ".shabi" / "project.yaml").read_text(encoding="utf-8")
    assert yaml.safe_load(text)["schemaVersion"] == 3
    assert (root / "README.md").read_text(encoding="utf-8") == "שלום"


def test_cli_help_is_english_first():
    help_text = cli.build_parser().format_help()
    assert "quickstart" in help_text and "doctor" in help_text and "native-verify" in help_text
    assert all(ord(c) < 128 for c in help_text)


# ---- P1-J-05: a novice follows docs/GUIDED_START.md literally (the commands are READ FROM THE DOC, not retyped here)
import re as _re
import shlex as _shlex
from pathlib import Path as _P

_GUIDE = _P(__file__).resolve().parents[1] / "docs" / "GUIDED_START.md"


def _guide_commands():
    text = _GUIDE.read_text(encoding="utf-8")
    blocks = _re.findall(r"```powershell\n(.*?)```", text, _re.S)
    return [ln.strip() for b in blocks for ln in b.splitlines() if ln.strip().startswith("shabi ")]


def test_novice_follows_the_guided_start_script(tmp_path, monkeypatch, capsys):
    root = toy(tmp_path)
    monkeypatch.chdir(root)
    cmds = _guide_commands()
    verbs = [c.split()[1] for c in cmds]
    assert verbs[:1] == ["doctor"] and "quickstart" in verbs and "init" in verbs and "plan" in verbs  # the guide's own order
    for line in cmds:
        argv = _shlex.split(line.replace("<PROJECT_ROOT>", root.as_posix()), posix=True)[1:]
        verb = argv[0]
        if verb == "doctor":
            continue  # environment health is covered by tests/test_w3_doctor_native_packaging.py; it needs no project here
        args = cli.build_parser().parse_args(argv)
        before = sorted(p.name for p in root.rglob("*"))
        rc = args.func(args)
        out = capsys.readouterr().out
        assert rc == 0, (line, out[-300:])
        if verb == "quickstart":
            assert "PLAN_ONLY" in out and sorted(p.name for p in root.rglob("*")) == before  # a rehearsal: writes nothing
        if verb == "init":
            assert (root / ".shabi" / "project.yaml").is_file()
        if verb == "plan":
            assert "Task Plan" in out and "Team:" in out and "Gates:" in out
    assert (root / ".env").read_text(encoding="utf-8").startswith("SECRET_TOKEN")  # secrets file untouched


def test_guided_start_commands_all_exist_in_the_cli():
    parser = cli.build_parser()
    for line in _guide_commands():
        argv = _shlex.split(line.replace("<PROJECT_ROOT>", "x"), posix=True)[1:]
        assert callable(parser.parse_args(argv).func), line


# ---- P1-J-06: Hebrew task text round-trips through `shabi plan` and its report on a legacy (non-UTF-8) console
@pytest.mark.parametrize("codepage", ["cp1252", "cp437", "cp1255"])
def test_hebrew_task_text_through_plan_on_a_legacy_console(tmp_path, monkeypatch, codepage):
    root = toy(tmp_path)
    monkeypatch.chdir(root)
    assert cli.cmd_init(init_args(root, yes=True)) == 0
    raw = io.BytesIO()
    legacy = io.TextIOWrapper(raw, encoding=codepage, errors="strict")
    monkeypatch.setattr(sys, "stdout", legacy)
    onboarding.configure_stdio()
    task = "הוספת סיכום מכירות חודשי לדוח"
    rc = cli.cmd_plan(NS(task=task))
    sys.stdout.flush()
    assert rc == 0
    out = raw.getvalue().decode("utf-8", errors="replace")  # configure_stdio() re-encodes the console stream as UTF-8
    assert "Task Plan" in out and "Gates:" in out
    assert task in out  # the Hebrew survived: not '?' and not a UnicodeEncodeError
