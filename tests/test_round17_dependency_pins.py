"""Round 17 (P2-44-01): the deterministic CI jobs install ONLY from a hash-pinned lock; nothing floats. The lock was verified by a real
`pip install --require-hashes` into a fresh Windows virtualenv; Linux is verified by the hosted run."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements" / "ci-lock.txt"
WF = ROOT / ".github" / "workflows" / "quality.yml"


def _lock_entries():
    text = LOCK.read_text(encoding="utf-8")
    blocks = [b for b in re.split(r"\n\n", text) if "==" in b and not b.lstrip().startswith("#")]
    return blocks


def test_every_lock_entry_is_an_exact_pin_with_sha256_hashes():
    blocks = _lock_entries()
    assert len(blocks) >= 30
    for b in blocks:
        head = b.splitlines()[0]
        assert head.endswith(" " + chr(92)) and re.match(r"^[A-Za-z0-9_.-]+==[A-Za-z0-9_.!+-]+( ; .+)?$", head[:-2]), head
        hashes = re.findall(r"--hash=sha256:([0-9a-f]{64})", b)
        assert len(hashes) >= 1 and len(set(hashes)) == len(hashes), head
    assert "--index-url" not in LOCK.read_text(encoding="utf-8") and "git+" not in LOCK.read_text(encoding="utf-8")


def test_lock_covers_every_declared_dependency_and_extra():
    meta = __import__("tomllib").loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = {re.split(r"[<>=!~\[; ]", d)[0].lower().replace("_", "-") for d in meta["dependencies"]}
    for extra in ("dev", "browser", "artifacts"):
        declared |= {re.split(r"[<>=!~\[; ]", d)[0].lower().replace("_", "-") for d in meta["optional-dependencies"][extra]}
    locked = {b.splitlines()[0].split("==")[0].lower().replace("_", "-") for b in _lock_entries()}
    assert declared - locked == set(), f"declared but not locked: {sorted(declared - locked)}"
    for line in (ROOT / "requirements" / "ci-lock.in").read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.startswith("#"):
            name, ver = line.split("==")[0].strip().lower().replace("_", "-"), re.split(r"[ ;]", line.split("==")[1])[0]
            assert any(b.lower().replace("_", "-").startswith(f"{name}=={ver.lower()}") for b in _lock_entries()), line


def test_exact_pinned_declared_dependencies_agree_with_the_lock():
    meta = __import__("tomllib").loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pins = {}
    for d in [*meta["optional-dependencies"]["dev"], *meta["optional-dependencies"]["browser"], *meta["optional-dependencies"]["artifacts"]]:
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^;\s]+)", d)
        if m:
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    locked = {b.splitlines()[0].split("==")[0].lower().replace("_", "-"): re.split(r"[ ;]", b.splitlines()[0].split("==")[1])[0] for b in _lock_entries()}
    assert {k: v for k, v in pins.items() if locked.get(k) != v} == {}, "pyproject exact pins disagree with the lock"


def test_deterministic_jobs_install_only_from_the_hash_locked_file():
    doc = yaml.safe_load(WF.read_text(encoding="utf-8"))
    for name in ("test", "clean-install", "browser"):
        runs = [s.get("run", "") for s in doc["jobs"][name]["steps"]]
        installs = [r for r in runs if "pip install" in r]
        assert any("--require-hashes -r requirements/ci-lock.txt" in r for r in installs), name
        assert any("--no-deps --no-build-isolation -e ." in r for r in installs), name
        assert any(re.search(r"pip install pip==\d+\.\d+(\.\d+)?$", r.strip()) for r in installs), name
        for r in installs:
            assert "--upgrade" not in r and not re.search(r'-e "\.\[', r) and "pip install build" not in r, f"{name}: floating install: {r}"


def test_whole_workflow_has_no_floating_install_except_the_manual_optional_audit():
    text = WF.read_text(encoding="utf-8")
    floating = [ln.strip() for ln in text.splitlines() if "pip install" in ln and "ci-lock.txt" not in ln and "--no-deps" not in ln and "pip==" not in ln]
    assert all("pip-audit" in ln for ln in floating), floating


def test_lock_matches_its_input_file_offline_check():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "ci_lock.py"), "--check"], capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stdout
