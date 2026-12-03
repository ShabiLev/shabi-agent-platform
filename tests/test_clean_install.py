"""Clean install / uninstall verification (spec O packaging): build a wheel, install it into a brand-new
virtualenv, exercise the CLI from the INSTALLED package (not the source checkout), then uninstall.

Real, slow (builds + installs; needs PyPI for the declared runtime/build dependencies and nothing else).
Runs by default; skip with ``SHABI_SKIP_CLEAN_INSTALL=1``. Set ``SHABI_WRITE_EVIDENCE=1`` (or a directory)
to record ``clean-install-<os>.json`` from this very run -- evidence is never fabricated: every field is
measured by the scenario below.

Isolation: all work happens under one temp base. HOME/USERPROFILE/APPDATA/LOCALAPPDATA/XDG_* and TEMP point
into it, so any write the CLI makes to per-user state is observable and asserted against.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parents[1]
SKIP = os.environ.get("SHABI_SKIP_CLEAN_INSTALL") == "1"
CMD_TIMEOUT = int(os.environ.get("SHABI_CLEAN_INSTALL_TIMEOUT", "900"))
VENV_TIMEOUT = int(os.environ.get("SHABI_CLEAN_INSTALL_VENV_TIMEOUT", "900"))  # venv creation (ensurepip) only
OS_NAME = {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(platform.system(), platform.system().lower())
NETWORK_HINTS = ("Could not find a version", "No matching distribution", "Failed to establish a new connection",
                 "Temporary failure in name resolution", "Connection refused", "Network is unreachable",
                 "Read timed out", "ConnectTimeout", "ProxyError", "getaddrinfo failed", "Max retries exceeded")

DATA_TOP = ("adapters", "agents", "benchmarks", "commands", "conductor", "config", "evals", "examples", "hooks",
            "integrations", "learning", "local-home-template", "packs", "policies", "runtime", "schemas", "scripts",
            "security", "skills", "templates", "tools", "verification", "workflows")
SRC_COPY = ("pyproject.toml", "setup.py", "MANIFEST.in", "VERSION", "README.md", "LICENSE", "CHANGELOG.md") + DATA_TOP


def _global_config_hashes() -> dict[str, str | None]:
    home = Path.home()
    out: dict[str, str | None] = {}
    for rel in (".claude/settings.json", ".codex/config.toml", ".gitconfig", ".shabi/project.yaml"):
        p = home / rel
        try:
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            out[rel] = None
    return out


class Scenario:
    def __init__(self, base: Path):
        self.base = base
        self.dist, self.srctree, self.venv = base / "dist", base / "srctree", base / "venv"
        self.home, self.toy, self.work, self.tmp = base / "home", base / "toy", base / "work", base / "t"
        for d in (self.dist, self.home, self.toy, self.work, self.tmp):
            d.mkdir()
        self.steps: list[dict] = []
        self.out: dict[str, str] = {}
        self.env = self._env()

    def _env(self) -> dict[str, str]:
        keep = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR", "LANG", "LC_ALL", "PROGRAMDATA",
                "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES")
        env = {k: os.environ[k] for k in keep if k in os.environ}
        h = str(self.home)
        env.update({"HOME": h, "USERPROFILE": h, "APPDATA": h, "LOCALAPPDATA": h, "XDG_CONFIG_HOME": h,
                    "XDG_DATA_HOME": h, "XDG_STATE_HOME": h, "XDG_CACHE_HOME": h,
                    "TEMP": str(self.tmp), "TMP": str(self.tmp), "TMPDIR": str(self.tmp),
                    "PIP_CACHE_DIR": str(self.base / "pipcache"), "PIP_NO_INPUT": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONUTF8": "1", "NO_COLOR": "1"})
        return env

    def run(self, name: str, argv: list[str], cwd: Path | None = None, timeout: int | None = None) -> subprocess.CompletedProcess:
        t0 = time.monotonic()
        cp = subprocess.run([str(a) for a in argv], cwd=str(cwd or self.work), env=self.env, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout or CMD_TIMEOUT, stdin=subprocess.DEVNULL)
        self.steps.append({"name": name, "argv": [str(a) for a in argv], "exit_code": cp.returncode,
                           "seconds": round(time.monotonic() - t0, 2)})
        self.out[name] = cp.stdout + cp.stderr
        return cp

    @property
    def py(self) -> Path:
        return self.venv / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")

    @property
    def shabi(self) -> Path:
        return self.venv / ("Scripts" if os.name == "nt" else "bin") / ("shabi.exe" if os.name == "nt" else "shabi")

    def site_packages(self) -> Path:
        cp = subprocess.run([str(self.py), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"],
                            capture_output=True, text=True, env=self.env)
        return Path(cp.stdout.strip())

    def step(self, name: str) -> dict:
        return next(s for s in self.steps if s["name"] == name)


def _write_toy(toy: Path) -> None:
    (toy / "tests").mkdir()
    (toy / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (toy / "tests" / "test_app.py").write_text("from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n", encoding="utf-8")
    (toy / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (toy / "README.md").write_text("# Toy project\n\nשלום עולם\n", encoding="utf-8")
    (toy / ".env").write_text("TOY_SECRET=do-not-read-me-1234\n", encoding="utf-8")


def _copy_source(dest: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".venv", "node_modules", "*.bak", "*.tmp")
    (dest).mkdir()
    for name in SRC_COPY:
        src = REPO / name
        if src.is_dir():
            shutil.copytree(src, dest / name, ignore=ignore)
        elif src.is_file():
            shutil.copy2(src, dest / name)
    shutil.copytree(REPO / "src", dest / "src", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "_data"))


def _network_required() -> bool:
    """In CI (or when explicitly demanded) a network failure is a FAILURE, never a silent skip."""
    return bool(os.environ.get("CI") or os.environ.get("SHABI_REQUIRE_CLEAN_INSTALL"))


def _skip_if_network(cp: subprocess.CompletedProcess, what: str) -> None:
    text = (cp.stdout or "") + (cp.stderr or "")
    if cp.returncode != 0 and any(h in text for h in NETWORK_HINTS):
        if _network_required():
            pytest.fail(f"{what} failed on a network error but CI/SHABI_REQUIRE_CLEAN_INSTALL is set "
                        f"(a skip here would hide a broken release gate): {text[-500:]}")
        pytest.skip(f"{what} needs PyPI access (declared dependencies) and the network is unavailable")


@pytest.fixture(scope="module")
def scenario(tmp_path_factory):
    if SKIP:
        pytest.skip("SHABI_SKIP_CLEAN_INSTALL=1")
    if not (REPO / "setup.py").is_file():
        pytest.skip("not a source checkout (no setup.py)")
    # Short base path: pip's ephemeral wheel cache nests deeply and Windows MAX_PATH would break the build.
    import tempfile
    base = Path(tempfile.mkdtemp(prefix="sci"))
    sc = Scenario(base)
    before_global = _global_config_hashes()
    _copy_source(sc.srctree)
    _write_toy(sc.toy)

    # 1. build the wheel from a pristine copy of the sources (never writes build/ into the checkout)
    if importlib.util.find_spec("build") is not None:
        cp = sc.run("build-wheel", [sys.executable, "-m", "build", "--wheel", "--outdir", sc.dist, sc.srctree])
    else:
        cp = sc.run("build-wheel", [sys.executable, "-m", "pip", "wheel", sc.srctree, "--no-deps", "--no-cache-dir", "-w", sc.dist])
    _skip_if_network(cp, "building the wheel (isolated build requirements)")
    assert cp.returncode == 0, cp.stdout[-2000:] + cp.stderr[-2000:]
    wheels = sorted(sc.dist.glob("shabi_agent_platform-*.whl"))
    assert len(wheels) == 1, wheels
    sc.wheel = wheels[0]

    # 2. fresh venv + install the wheel (PyPI only for the declared runtime dependencies)
    cp = sc.run("create-venv", [sys.executable, "-m", "venv", sc.venv], timeout=VENV_TIMEOUT)
    assert cp.returncode == 0, cp.stderr[-2000:]
    cp = sc.run("pip-install-wheel", [sc.py, "-m", "pip", "install", "--no-cache-dir", sc.wheel])
    _skip_if_network(cp, "installing the declared runtime dependencies")
    assert cp.returncode == 0, cp.stdout[-2000:] + cp.stderr[-2000:]
    sc.site = sc.site_packages()
    sc.pip_list = json.loads(subprocess.run([str(sc.py), "-m", "pip", "list", "--format=json"], capture_output=True,
                                            text=True, env=sc.env).stdout)

    # 3. exercise the INSTALLED CLI (cwd is never the source checkout)
    sc.run("doctor-json", [sc.shabi, "doctor", "--json", "--no-probe"])
    sc.run("audit", [sc.shabi, "audit"])
    sc.run("init-dry-run", [sc.shabi, "init", sc.toy])
    sc.toy_listing_after_dry_run = sorted(p.name for p in sc.toy.iterdir())
    sc.run("init-apply", [sc.shabi, "init", sc.toy, "--apply", "--packs", "software-engineering"])
    sc.run("init-apply-again", [sc.shabi, "init", sc.toy, "--apply", "--packs", "software-engineering"])
    sc.run("validate", [sc.shabi, "validate"], cwd=sc.toy)
    sc.run("plan", [sc.shabi, "plan", "add a unit test for the add function"], cwd=sc.toy)
    plan_file = sc.work / "plan.json"
    sc.run("quickstart", [sc.shabi, "quickstart", sc.toy, "--write-plan", plan_file])
    sc.plan_file = plan_file
    sc.run("run-plan-only", [sc.shabi, "run", plan_file], cwd=sc.toy)
    sc.run("harness-matrix", [sc.shabi, "harness-matrix", "--json"])
    sc.hashes_during = _global_config_hashes()
    sc.data_installed = (sc.site / "shabi_platform" / "_data" / "VERSION").is_file()
    sc.script_installed = sc.shabi.is_file()

    # 4. uninstall
    sc.run("pip-uninstall", [sc.py, "-m", "pip", "uninstall", "-y", "shabi-agent-platform"])
    sc.before_global = before_global
    sc.after_global = _global_config_hashes()

    yield sc

    try:
        if os.environ.get("SHABI_WRITE_EVIDENCE"):
            _write_evidence(sc)
    finally:
        def _force(func, path, _exc):
            try:
                os.chmod(path, 0o700)
                func(path)
            except OSError:
                pass
        shutil.rmtree(base, onerror=_force)


def _redact(text: str, sc: Scenario) -> str:
    repl = [(str(sc.base), "<tmp>"), (str(sc.base).replace("\\", "/"), "<tmp>"), (str(REPO), "<repo>"),
            (str(REPO).replace("\\", "/"), "<repo>"), (str(Path.home()), "<home>"), (str(Path.home()).replace("\\", "/"), "<home>"),
            (sys.executable, "python"), (sys.prefix, "<python-prefix>")]
    for old, new in sorted(repl, key=lambda x: -len(x[0])):
        if old:
            text = text.replace(old, new)
    return text


def _write_evidence(sc: Scenario) -> None:
    target = os.environ["SHABI_WRITE_EVIDENCE"]
    outdir = REPO / "docs" / "release" / "v0.4.0" / "evidence" if target in ("1", "true") else Path(target)
    outdir.mkdir(parents=True, exist_ok=True)
    doctor = {}
    try:
        d = json.loads(sc.out["doctor-json"].split("\n", 0)[0]) if False else None
    except ValueError:
        d = None
    try:
        raw = sc.out["doctor-json"]
        d = json.loads(raw[raw.index("{"):])
        doctor = {"overall": d["overall"], "exit_code": d["exit_code"], "root_mode": d["platform"]["root_mode"],
                  "platform_version": d["platform"]["version"], "failures": d["failures"], "warnings": len(d["warnings"])}
    except (ValueError, KeyError):
        doctor = {"error": "doctor output was not parseable"}
    wheel_bytes = sc.wheel.read_bytes()
    versions = {p["name"]: p["version"] for p in sc.pip_list if p["name"].lower() in
                ("shabi-agent-platform", "pyyaml", "jsonschema", "cryptography", "pip", "setuptools")}
    evidence = {
        "schema": "shabi-clean-install-evidence/1",
        "os": OS_NAME, "os_release": platform.release(), "machine": platform.machine(),
        "python": platform.python_version(),
        "build_tool": "python -m build" if importlib.util.find_spec("build") else "pip wheel --no-deps",
        "wheel": {"name": sc.wheel.name, "bytes": len(wheel_bytes), "sha256": hashlib.sha256(wheel_bytes).hexdigest()},
        "installed_versions": versions,
        "network_use": "PyPI only, for declared build/runtime dependencies",
        "isolation": "HOME/USERPROFILE/APPDATA/LOCALAPPDATA/XDG_*/TEMP redirected into a temp base; no repo checkout on cwd",
        "doctor": doctor,
        "steps": [{**s, "argv": [_redact(a, sc) for a in s["argv"]]} for s in sc.steps],
        "assertions": ["wheel ships platform data under shabi_platform/_data", "CLI resolves platform_root() in 'installed' mode",
                       "init dry-run writes nothing; apply creates only .shabi/project.yaml; second apply is a no-op",
                       "plan and PLAN_ONLY run succeed from the installed package",
                       "uninstall removes the package and console script", "no files created outside the temp base",
                       "per-user home/temp dirs untouched; real global configs unchanged"],
        "linux_verified": OS_NAME == "linux",
        "note": ("Produced by tests/test_clean_install.py from this run. A different OS needs its own run "
                 "(CI job `clean-install`); this file proves only the OS named above."),
        "recorded_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (outdir / f"clean-install-{OS_NAME}.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- tests

def _net_fail_cp():
    return subprocess.CompletedProcess(["pip"], 1, stdout="", stderr="WARNING: Failed to establish a new connection")


@pytest.mark.parametrize("var", ["CI", "SHABI_REQUIRE_CLEAN_INSTALL"])
def test_network_error_fails_instead_of_skipping_when_required(monkeypatch, var):
    for v in ("CI", "SHABI_REQUIRE_CLEAN_INSTALL"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv(var, "1")
    with pytest.raises(BaseException) as ei:  # Failed and Skipped are both BaseException: assert WHICH one
        _skip_if_network(_net_fail_cp(), "installing")
    assert isinstance(ei.value, pytest.fail.Exception), f"expected a hard failure, got {type(ei.value).__name__}"


def test_network_error_still_skips_locally_and_non_network_errors_pass_through(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("SHABI_REQUIRE_CLEAN_INSTALL", raising=False)
    with pytest.raises(BaseException) as ei:
        _skip_if_network(_net_fail_cp(), "installing")
    assert isinstance(ei.value, pytest.skip.Exception), f"expected a skip locally, got {type(ei.value).__name__}"
    other = subprocess.CompletedProcess(["pip"], 1, stdout="", stderr="SyntaxError in setup.py")
    monkeypatch.setenv("CI", "1")
    _skip_if_network(other, "installing")  # not a network error: caller's own assert reports it

def test_wheel_ships_platform_data(scenario):
    names = set(zipfile.ZipFile(scenario.wheel).namelist())
    for must in ("shabi_platform/_data/VERSION", "shabi_platform/_data/config/engineering.yaml",
                 "shabi_platform/_data/config/governance.yaml", "shabi_platform/_data/schemas/project.schema.json",
                 "shabi_platform/_data/adapters/registry.yaml", "shabi_platform/_data/tools/registry.yaml",
                 "shabi_platform/_data/agents/registry.yaml", "shabi_platform/_data/skills/registry.yaml",
                 "shabi_platform/_data/workflows/registry.yaml", "shabi_platform/_data/packs/software-engineering.yaml",
                 "shabi_platform/execution/provider.py", "shabi_platform/cli.py"):
        assert must in names, f"missing from wheel: {must}"
    assert not any("__pycache__" in n for n in names)
    assert not any(n.startswith("shabi_platform/_data/") and n.endswith((".bak", ".tmp")) for n in names)


def test_wheel_contains_no_user_specific_or_secret_files(scenario):
    names = zipfile.ZipFile(scenario.wheel).namelist()
    assert not any(n.rsplit("/", 1)[-1].startswith(".env") or n.endswith((".pem", ".key")) for n in names)
    assert not any(".shabi/state" in n or "/.git/" in n for n in names)


def test_build_and_install_succeeded(scenario):
    assert scenario.step("build-wheel")["exit_code"] == 0
    assert scenario.step("create-venv")["exit_code"] == 0
    assert scenario.step("pip-install-wheel")["exit_code"] == 0
    assert any(p["name"].lower() == "shabi-agent-platform" for p in scenario.pip_list)


def test_installed_cli_resolves_packaged_data_not_a_checkout(scenario):
    raw = scenario.out["doctor-json"]
    d = json.loads(raw[raw.index("{"):])
    assert d["schema"] == "shabi-doctor/1"
    assert d["platform"]["root_mode"] == "installed"
    assert d["platform"]["version"] == (REPO / "VERSION").read_text(encoding="utf-8").strip()
    assert d["registry"]["status"] == "PASS"
    assert scenario.data_installed and scenario.script_installed


def test_doctor_exit_code_is_honest(scenario):
    raw = scenario.out["doctor-json"]
    d = json.loads(raw[raw.index("{"):])
    assert scenario.step("doctor-json")["exit_code"] == d["exit_code"]
    assert (d["exit_code"] == 0) == (not d["failures"])


def test_installed_audit_passes(scenario):
    assert scenario.step("audit")["exit_code"] == 0
    assert "PASS" in scenario.out["audit"]


def test_init_dry_run_writes_nothing(scenario):
    assert scenario.step("init-dry-run")["exit_code"] == 0
    assert ".shabi" not in scenario.toy_listing_after_dry_run


def test_init_apply_creates_only_the_manifest_and_is_idempotent(scenario):
    assert scenario.step("init-apply")["exit_code"] == 0
    assert scenario.step("init-apply-again")["exit_code"] == 0
    shabi_dir = scenario.toy / ".shabi"
    assert [p.name for p in shabi_dir.iterdir()] == ["project.yaml"]
    text = (shabi_dir / "project.yaml").read_text(encoding="utf-8")
    assert "software-engineering" in text and "schemaVersion: 3" in text
    assert "do-not-read-me-1234" not in text  # secret-like file contents are never read


def test_validate_plan_and_plan_only_run_succeed_from_the_installed_package(scenario):
    assert scenario.step("validate")["exit_code"] == 0
    assert scenario.step("plan")["exit_code"] == 0
    assert scenario.step("quickstart")["exit_code"] == 0
    assert scenario.plan_file.is_file()
    assert scenario.step("run-plan-only")["exit_code"] == 0
    out = scenario.out["run-plan-only"]
    assert '"status": "PLAN_ONLY"' in out and '"mode": "dry-run"' in out


def test_harness_matrix_from_installed_package_is_honest(scenario):
    assert scenario.step("harness-matrix")["exit_code"] == 0
    m = json.loads(scenario.out["harness-matrix"][scenario.out["harness-matrix"].index("{"):])
    assert m["public_launch_claim_allowed"] is False


def test_uninstall_removes_the_package_and_console_script(scenario):
    assert scenario.step("pip-uninstall")["exit_code"] == 0
    assert not (scenario.site / "shabi_platform").exists()
    assert not [p for p in scenario.site.iterdir() if p.name.lower().startswith(("shabi_agent_platform", "shabi_platform"))]
    assert not scenario.shabi.exists()


def test_no_files_created_outside_the_temp_base_and_home_untouched(scenario):
    top = {p.name for p in scenario.base.iterdir()}
    assert top <= {"dist", "srctree", "venv", "home", "toy", "work", "t", "pipcache"}, top
    # Only the PRODUCT must leave the redirected HOME untouched. Third-party toolchain shims that the wheel build / pip
    # may invoke (rustup/cargo proxies on GitHub runners create ~/.rustup on first use) are not product writes, so they
    # are tolerated by exact top-level name; any shabi/.shabi/.claude/config write still fails this assertion.
    toolchain = {".rustup", ".cargo"}
    written = [p for p in scenario.home.rglob("*") if p.relative_to(scenario.home).parts[0] not in toolchain]
    assert written == [], "per-user dirs were written: " + str([str(p) for p in written][:10])
    # hsperfdata_<user> is created in TMP by any JVM on the host (GitHub runners have Java installed and a JVM may be
    # started by a toolchain shim); it is not a product write. Everything else in TMP must be gone.
    leaked = [p for p in scenario.tmp.rglob("*") if not p.relative_to(scenario.tmp).parts[0].startswith("hsperfdata_")]
    assert leaked == [], "temp files leaked: " + str([str(p) for p in leaked][:10])


def test_real_global_configs_unchanged(scenario):
    assert scenario.before_global == scenario.hashes_during == scenario.after_global


def test_toy_repo_user_data_survives_uninstall_and_secret_untouched(scenario):
    assert (scenario.toy / ".shabi" / "project.yaml").is_file()
    assert (scenario.toy / ".env").read_text(encoding="utf-8") == "TOY_SECRET=do-not-read-me-1234\n"
    assert (scenario.toy / "app.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"


def test_hebrew_readme_survives_unchanged(scenario):
    assert "שלום עולם" in (scenario.toy / "README.md").read_text(encoding="utf-8")


def test_every_recorded_step_has_a_timing(scenario):
    assert len(scenario.steps) >= 12
    assert all(isinstance(s["seconds"], float) and isinstance(s["exit_code"], int) for s in scenario.steps)
