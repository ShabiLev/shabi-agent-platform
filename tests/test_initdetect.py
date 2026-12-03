"""Smart onboarding: read-only detection, conservative manifest, safe apply."""
import os
import subprocess
import sys

import pytest
import yaml

from shabi_platform import initdetect as idt
from shabi_platform.core import validate_manifest
from shabi_platform.governance import load_governance_config

CANARY = "CANARY_CONTENT_MUST_NOT_BE_READ_7731"


def make_python_repo(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (root / "requirements.txt").write_text("pytest\npymongo\n", encoding="utf-8")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("name: ci\n", encoding="utf-8")
    return root


def try_symlink(link, target, is_dir=False):
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this platform")


def test_fresh_toy_repo_detects_facts(tmp_path):
    repo = make_python_repo(tmp_path / "toy-repo")
    facts = idt.detect_project(repo)
    assert facts["name"] == "toy-repo"
    assert "python" in facts["languages"]
    assert "requirements.txt" in facts["manifests"]
    assert "pytest" in facts["test_tools"]
    assert "github-actions" in facts["ci"]
    assert "mongodb" in facts["databases"]
    assert "tests-dir" in facts["layout"]["flags"]
    assert "src-layout" in facts["layout"]["flags"]


def test_empty_repo_reports_uncertainty(tmp_path):
    repo = tmp_path / "empty"
    repo.mkdir()
    facts = idt.detect_project(repo)
    assert facts["languages"] == []
    joined = " ".join(facts["uncertainty"])
    assert "no recognised source languages" in joined
    assert "no CI configuration" in joined


def test_existing_repo_with_harness_and_node(tmp_path):
    repo = tmp_path / "node-app"
    repo.mkdir()
    (repo / "package.json").write_text(
        '{"name":"a","scripts":{"test":"jest"},"devDependencies":{"jest":"1","playwright":"1"},'
        '"dependencies":{"mongoose":"1"}}', encoding="utf-8")
    (repo / "index.ts").write_text("export {}\n", encoding="utf-8")
    (repo / "CLAUDE.md").write_text("# rules\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text("# rules\n", encoding="utf-8")
    (repo / ".claude").mkdir()
    facts = idt.detect_project(repo)
    assert {"claude-code", "agents-md"} <= set(facts["harnesses"])
    assert {"jest", "playwright", "npm-test-script"} <= set(facts["test_tools"])
    assert "mongodb" in facts["databases"]
    assert "typescript" in facts["languages"]


def test_secret_file_contents_never_read(tmp_path, monkeypatch):
    repo = make_python_repo(tmp_path / "repo")
    (repo / ".env").write_text(f"TOKEN_VALUE={CANARY}\n", encoding="utf-8")
    (repo / "server.pem").write_text(CANARY, encoding="utf-8")
    (repo / "credentials.json").write_text(CANARY, encoding="utf-8")
    opened = []
    real_read_text = type(repo).read_text

    def spy(self, *a, **k):
        opened.append(self.name)
        return real_read_text(self, *a, **k)

    monkeypatch.setattr(type(repo), "read_text", spy)
    real_open = open

    def spy_open(file, *a, **k):
        opened.append(os.path.basename(str(file)))
        return real_open(file, *a, **k)

    monkeypatch.setattr("builtins.open", spy_open)
    facts = idt.detect_project(repo)
    monkeypatch.undo()
    assert facts["secret_files_present"] == 3
    assert not any(n in (".env", "server.pem", "credentials.json") for n in opened)
    plan = idt.plan_init(repo)
    assert CANARY not in plan["yaml"]
    assert CANARY not in repr(plan["facts"])


def test_secret_name_matching():
    for name in (".env", ".env.local", "prod.env", "id_rsa", "key.pem", "secrets.yaml",
                 "credentials", ".npmrc", "terraform.tfvars"):
        assert idt.is_secret_name(name), name
    for name in ("environment.py", "README.md", "app.py", "keyboard.js"):
        assert not idt.is_secret_name(name), name


def test_symlink_dir_not_followed_and_outside_not_read(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.rs").write_text("fn main(){}\n", encoding="utf-8")
    (outside / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x=1\n", encoding="utf-8")
    try_symlink(repo / "linked", outside, is_dir=True)
    facts = idt.detect_project(repo)
    assert "rust" not in facts["languages"]
    assert "Cargo.toml" not in facts["manifests"]
    assert facts["skipped_links"] >= 1
    assert any("symlink" in u for u in facts["uncertainty"])


def test_symlinked_manifest_file_not_read(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text('{"dependencies":{"mongoose":"1"}}', encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    try_symlink(repo / "package.json", outside)
    facts = idt.detect_project(repo)
    assert "package.json" not in facts["manifests"]
    assert "mongodb" not in facts["databases"]


def test_root_symlink_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try_symlink(link, real, is_dir=True)
    with pytest.raises(idt.InitError):
        idt.detect_project(link)


def test_non_directory_root_refused(tmp_path):
    with pytest.raises(idt.InitError):
        idt.detect_project(tmp_path / "missing")


def test_file_count_limit_truncates(tmp_path, monkeypatch):
    repo = tmp_path / "big"
    repo.mkdir()
    for i in range(30):
        (repo / f"f{i}.py").write_text("x=1\n", encoding="utf-8")
    monkeypatch.setattr(idt, "MAX_FILES", 10)
    facts = idt.detect_project(repo)
    assert facts["truncated"] is True
    assert facts["files_scanned"] <= 10
    assert any("truncated" in u for u in facts["uncertainty"])


def test_depth_limit(tmp_path, monkeypatch):
    repo = tmp_path / "deep"
    cur = repo
    for i in range(5):
        cur = cur / f"d{i}"
    cur.mkdir(parents=True)
    (cur / "deep.go").write_text("package x\n", encoding="utf-8")
    monkeypatch.setattr(idt, "MAX_DEPTH", 2)
    facts = idt.detect_project(repo)
    assert "go" not in facts["languages"]
    assert facts["truncated"] is True


def test_skip_dirs_ignored(tmp_path):
    repo = tmp_path / "r"
    (repo / "node_modules" / "pkg").mkdir(parents=True)
    (repo / "node_modules" / "pkg" / "x.js").write_text("1", encoding="utf-8")
    facts = idt.detect_project(repo)
    assert "javascript" not in facts["languages"]


def test_detection_is_read_only(tmp_path):
    repo = make_python_repo(tmp_path / "ro")

    def snapshot():
        return sorted((str(p.relative_to(repo)), p.stat().st_mtime_ns, p.stat().st_size)
                      for p in repo.rglob("*"))

    before = snapshot()
    idt.detect_project(repo)
    idt.plan_init(repo)
    assert snapshot() == before
    assert not (repo / ".shabi").exists()


@pytest.mark.parametrize("profile", ["corporate", "private"])
def test_generated_manifest_validates(tmp_path, profile):
    repo = make_python_repo(tmp_path / "v")
    manifest = idt.build_manifest(idt.detect_project(repo), profile)
    assert idt.validate_generated(manifest) == []
    assert validate_manifest(manifest) == []
    assert manifest["schemaVersion"] == 3
    assert manifest["tool_policy"]["profile"] == profile


def test_conservative_defaults_from_governance(tmp_path):
    repo = make_python_repo(tmp_path / "c")
    manifest = idt.build_manifest(idt.detect_project(repo), "private")
    gov = load_governance_config()
    assert manifest["data"]["classification"] == gov["data_classification"]["default"]
    assert manifest["data"]["external_egress"] is False
    pol = manifest["tool_policy"]
    assert pol["allow_external_egress"] is False
    assert pol["allow_write"] is False
    assert pol["denied_tools"] == []
    assert manifest["tools"] == {}
    opt_in = set(gov["trust_tiers"]["require_project_opt_in"])
    assert not opt_in & set(pol["allowed_trust_tiers"])
    assert manifest["onboarding"]["uncertainty"]


def test_unknown_profile_rejected(tmp_path):
    with pytest.raises(idt.InitError):
        idt.build_manifest(idt.detect_project(tmp_path), "enterprise")


def test_manifest_has_no_user_specific_paths(tmp_path):
    repo = make_python_repo(tmp_path / "paths")
    text = idt.plan_init(repo)["yaml"]
    assert str(tmp_path) not in text
    assert str(tmp_path).replace("\\", "/") not in text
    assert os.path.expanduser("~") not in text
    assert "localPath" not in text


def test_project_name_sanitized(tmp_path):
    repo = tmp_path / "my weird$name!"
    repo.mkdir()
    assert idt.detect_project(repo)["name"] == "my-weird-name"


def test_plan_preview_for_fresh_repo(tmp_path):
    repo = make_python_repo(tmp_path / "p")
    plan = idt.plan_init(repo)
    assert plan["status"] == "create"
    assert plan["actions"] == [{"action": "create", "path": ".shabi/project.yaml"}]
    assert plan["never_overwrite"] == [".shabi/project.yaml"]
    assert yaml.safe_load(plan["yaml"]) == plan["manifest"]


def test_apply_creates_manifest_and_is_idempotent(tmp_path):
    repo = make_python_repo(tmp_path / "a")
    plan = idt.plan_init(repo)
    assert idt.apply_init(repo, plan)["status"] == "created"
    target = repo / ".shabi" / "project.yaml"
    first = target.read_bytes()
    assert validate_manifest(yaml.safe_load(first.decode("utf-8"))) == []
    # same preview again: no-op
    assert idt.apply_init(repo, plan)["status"] == "unchanged"
    assert target.read_bytes() == first
    # fresh plan after creation is also stable (the .shabi dir is not a fact)
    again = idt.plan_init(repo)
    assert again["status"] == "unchanged"
    assert idt.apply_init(repo, again)["status"] == "unchanged"
    assert [p.name for p in (repo / ".shabi").iterdir()] == ["project.yaml"]


def test_existing_manifest_never_overwritten(tmp_path):
    repo = make_python_repo(tmp_path / "e")
    (repo / ".shabi").mkdir()
    original = "schemaVersion: 1\nproject: {name: keep, type: [x]}\nplatform: {version: '0.3.0'}\n"
    (repo / ".shabi" / "project.yaml").write_text(original, encoding="utf-8")
    plan = idt.plan_init(repo)
    assert plan["status"] == "refused"
    assert plan["actions"][0]["action"] == "skip"
    with pytest.raises(idt.InitError):
        idt.apply_init(repo, plan)
    assert (repo / ".shabi" / "project.yaml").read_text(encoding="utf-8") == original


def test_apply_refuses_tampered_preview(tmp_path):
    repo = make_python_repo(tmp_path / "t")
    plan = idt.plan_init(repo)
    plan["manifest"]["schemaVersion"] = 99
    with pytest.raises(idt.InitError):
        idt.apply_init(repo, plan)
    plan2 = idt.plan_init(repo)
    plan2["yaml"] += "extra: 1\n"
    with pytest.raises(idt.InitError):
        idt.apply_init(repo, plan2)
    assert not (repo / ".shabi" / "project.yaml").exists()


def test_apply_rejects_garbage_preview(tmp_path):
    with pytest.raises(idt.InitError):
        idt.apply_init(tmp_path, {})


def test_shabi_symlink_dir_refused(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    repo = make_python_repo(tmp_path / "s")
    try_symlink(repo / ".shabi", outside, is_dir=True)
    plan = idt.plan_init(repo)
    assert plan["status"] == "refused"
    with pytest.raises(idt.InitError):
        idt.apply_init(repo, plan)
    assert list(outside.iterdir()) == []


def test_non_ascii_names_are_safe(tmp_path):
    repo = tmp_path / "proj"
    repo.mkdir()
    (repo / "דוח.py").write_text("x=1\n", encoding="utf-8")
    plan = idt.plan_init(repo)
    assert idt.apply_init(repo, plan)["status"] == "created"
    assert "python" in plan["facts"]["languages"]


def test_no_network_or_subprocess_imports():
    src = open(idt.__file__, encoding="utf-8").read()
    for banned in ("import subprocess", "import socket", "urllib", "requests", "http.client"):
        assert banned not in src


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_junction_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.rs").write_text("fn main(){}\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x=1\n", encoding="utf-8")
    proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(repo / "jn"), str(outside)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        pytest.skip("cannot create junction")
    facts = idt.detect_project(repo)
    assert "rust" not in facts["languages"]
    assert facts["skipped_links"] >= 1


def test_init_pins_the_actual_prerelease_platform_version(tmp_path, monkeypatch):
    """Regression: `shabi init` pinned 0.4.0 while VERSION was 0.4.0rc1, so `shabi validate` failed on a fresh project."""
    from shabi_platform import initdetect
    (tmp_path / "VERSION").write_text("0.4.0rc1\n", encoding="utf-8")
    monkeypatch.setattr(initdetect, "platform_root", lambda: tmp_path)
    assert initdetect._platform_version() == "0.4.0rc1"
    (tmp_path / "VERSION").write_text("not-a-version\n", encoding="utf-8")
    assert initdetect._platform_version() == "0.4.0"  # unchanged fallback for a malformed file
