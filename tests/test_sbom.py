"""Supply-chain inventory: CycloneDX 1.5 SBOM + third-party license inventory (shabi_platform.sbom)."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from shabi_platform import sbom

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "setup.py").is_file(), reason="needs a source checkout")


@pytest.fixture(scope="module")
def bom():
    return sbom.build_sbom(ROOT)


def _prop(c, name):
    return next((p["value"] for p in c.get("properties", []) if p["name"] == name), None)


def test_sbom_shape_and_validation(bom):
    assert bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.5" and bom["version"] == 1
    assert bom["serialNumber"].startswith("urn:uuid:")
    assert sbom.validate_sbom(bom) == []
    main = bom["metadata"]["component"]
    assert main["name"] == "shabi-agent-platform" and main["version"] == (ROOT / "VERSION").read_text().strip()
    assert "timestamp" not in bom["metadata"]  # reproducible: no wall-clock


def test_sbom_is_deterministic(bom):
    assert json.dumps(sbom.build_sbom(ROOT), sort_keys=True) == json.dumps(bom, sort_keys=True)


def test_declared_runtime_dependencies_and_extras_are_components(bom):
    declared = sbom.declared_dependencies(ROOT)
    names = {c["name"].lower().replace("_", "-") for c in bom["components"]}
    for d in declared:
        assert d["name"].lower().replace("_", "-") in names, d
    scopes = {d["scope"] for d in declared}
    assert "runtime" in scopes and "extra:artifacts" in scopes and "extra:browser" in scopes
    runtime = {d["name"].lower() for d in declared if d["scope"] == "runtime"}
    assert {"pyyaml", "jsonschema", "cryptography"} <= runtime


def test_installed_versions_come_from_metadata_and_pins_get_hashes(bom):
    from importlib import metadata
    yaml_c = next(c for c in bom["components"] if c["name"].lower() == "pyyaml")
    assert yaml_c["version"] == metadata.version("PyYAML")
    assert yaml_c["purl"] == f"pkg:pypi/pyyaml@{yaml_c['version']}"
    assert _prop(yaml_c, "shabi:installed") == "true"
    hashed = [c for c in bom["components"] if c.get("hashes")]
    for c in hashed:
        assert c["hashes"][0]["alg"] == "SHA-256" and len(c["hashes"][0]["content"]) == 64
    # an optional extra that is pinned in artifact-libs.md and installed here carries its recorded sha256
    if any(c["name"].lower() == "python-docx" and c.get("version") == "1.2.0" for c in bom["components"]):
        assert any(c["name"].lower() == "python-docx" and c.get("hashes") for c in bom["components"])


def test_every_governed_tool_is_an_external_capability_component(bom):
    reg = yaml.safe_load((ROOT / "tools" / "registry.yaml").read_text(encoding="utf-8"))["tools"]
    caps = {c["name"]: c for c in bom["components"] if _prop(c, "shabi:kind") == "external-capability"}
    for tid in reg:
        assert tid in caps, tid
        assert _prop(caps[tid], "shabi:trust-tier") and _prop(caps[tid], "shabi:verification-status")
        assert _prop(caps[tid], "shabi:license-risk")
    assert "not an installed dependency" in caps[reg[0]]["description"]


def test_risky_licenses_are_flagged_not_hidden(bom):
    caps = {c["name"]: c for c in bom["components"] if _prop(c, "shabi:kind") == "external-capability"}
    assert _prop(caps["gitnexus"], "shabi:license-risk") == "NONCOMMERCIAL"
    assert _prop(caps["openmontage"], "shabi:license-risk") == "COPYLEFT-STRONG"
    assert _prop(caps["serena"], "shabi:license-risk") == "COPYLEFT-STRONG"
    assert _prop(caps["gitnexus"], "shabi:disposition") == "BLOCKED"
    # NOASSERTION is unknown, never reported as a license
    unknown = [c for c in caps.values() if _prop(c, "shabi:license-spdx-recorded") == "NOASSERTION"]
    assert unknown and all("licenses" not in c and _prop(c, "shabi:license-risk") == "UNKNOWN" for c in unknown)


@pytest.mark.parametrize("spdx,restriction,expected", [
    ("MIT", "none", "PERMISSIVE-LIKELY"), ("Apache-2.0", None, "PERMISSIVE-LIKELY"),
    ("AGPL-3.0", "none", "COPYLEFT-STRONG"), ("GPL-3.0-or-later AND MIT", "none", "COPYLEFT-STRONG"),
    ("LGPL-3.0-only", None, "COPYLEFT-WEAK"), ("MPL-2.0", None, "COPYLEFT-WEAK"),
    ("PolyForm-Noncommercial-1.0.0", "noncommercial", "NONCOMMERCIAL"), ("NOASSERTION", "unknown", "UNKNOWN"),
    ("", None, "UNKNOWN"), ("MIT", "needs attribution to vendor", "RESTRICTED"),
])
def test_license_risk_heuristic(spdx, restriction, expected):
    assert sbom.license_risk(spdx, restriction) == expected


def test_validator_rejects_malformed_documents(bom):
    def broken(mut):
        b = copy.deepcopy(bom)
        mut(b)
        return sbom.validate_sbom(b)

    assert broken(lambda b: b.update(specVersion="1.4"))
    assert broken(lambda b: b.update(serialNumber="x"))
    assert broken(lambda b: b["components"][0].update(type="nonsense"))
    assert broken(lambda b: b["components"][0].pop("name"))
    assert broken(lambda b: b["components"].append(copy.deepcopy(b["components"][0])))  # duplicate bom-ref
    assert broken(lambda b: b["components"][0].update(hashes=[{"alg": "SHA-256", "content": "abc"}]))
    assert broken(lambda b: b["dependencies"].append({"ref": "nope", "dependsOn": []}))
    assert broken(lambda b: b["dependencies"][0].update(dependsOn=["nope"]))
    assert broken(lambda b: b["components"][0].update(licenses=[{"license": {"id": "MIT", "name": "MIT"}}]))


def test_license_inventory_document(bom):
    text = sbom.render_third_party_licenses(ROOT, bom)
    assert "not legal advice" in text and "no public license" in text.lower()
    for tid in yaml.safe_load((ROOT / "tools" / "registry.yaml").read_text(encoding="utf-8"))["tools"]:
        assert f"| {tid} |" in text
    for flagged in ("gitnexus", "openmontage", "serena"):
        assert flagged in text.split("## Python dependencies")[0], flagged
    assert "obra/superpowers" in text and "Jesse Vincent" in text and "MIT" in text
    assert "22f0b463e7a5e579904dd6211a520321035526f7" in text
    assert "inventory" in text.lower()


def test_committed_outputs_are_valid_and_cover_the_current_registry():
    committed = ROOT / "docs" / "release" / "v0.4.0" / "sbom" / sbom.SBOM_FILENAME
    assert committed.is_file(), "run `shabi sbom`"
    data = json.loads(committed.read_text(encoding="utf-8"))
    assert sbom.validate_sbom(data) == []
    ids = {c["name"] for c in data["components"] if _prop(c, "shabi:kind") == "external-capability"}
    reg = set(yaml.safe_load((ROOT / "tools" / "registry.yaml").read_text(encoding="utf-8"))["tools"])
    assert reg <= ids
    assert (ROOT / "docs" / "THIRD_PARTY_LICENSES.md").is_file()


def test_cli_stdout_and_write(tmp_path):
    cp = subprocess.run([sys.executable, "-m", "shabi_platform.cli", "sbom", "--stdout"], capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stderr
    assert sbom.validate_sbom(json.loads(cp.stdout)) == []
    out, lic = tmp_path / "sbom", tmp_path / "LIC.md"
    cp = subprocess.run([sys.executable, "-m", "shabi_platform.cli", "sbom", "--out", str(out), "--licenses", str(lic)],
                        capture_output=True, text=True, timeout=120)
    assert cp.returncode == 0, cp.stderr
    assert "license-risk NONCOMMERCIAL: capability gitnexus" in cp.stdout and "no legal conclusion" in cp.stdout.lower()
    f = out / sbom.SBOM_FILENAME
    assert f.is_file() and lic.is_file()
    v = subprocess.run([sys.executable, "-m", "shabi_platform.cli", "sbom", "--validate", str(f)], capture_output=True, text=True, timeout=120)
    assert v.returncode == 0 and "PASS" in v.stdout and "not vendored" in v.stdout
    f.write_text(json.dumps({"bomFormat": "nope"}), encoding="utf-8")
    v = subprocess.run([sys.executable, "-m", "shabi_platform.cli", "sbom", "--validate", str(f)], capture_output=True, text=True, timeout=120)
    assert v.returncode == 1 and "FAIL" in v.stdout


def test_writing_refuses_an_invalid_sbom(monkeypatch, tmp_path):
    monkeypatch.setattr(sbom, "validate_sbom", lambda b: ["boom"])
    with pytest.raises(sbom.SbomError):
        sbom.write_outputs(ROOT, tmp_path / "o", tmp_path / "l.md")
    assert not (tmp_path / "o" / sbom.SBOM_FILENAME).exists()


# ------------------------------------------------------------------ P1-O-05: bound to a commit, to the pins and to the VERSION string
def _top_prop(data, name):
    return next((p["value"] for p in data["metadata"]["properties"] if p["name"] == name), None)


def test_fresh_sbom_records_the_source_commit_and_the_deferred_version_bump(bom):
    commit = _top_prop(bom, "shabi:source-commit")
    assert commit and (commit == "NOT_RECORDED" or len(commit) == 40)
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert bom["metadata"]["component"]["version"] == version
    note = _top_prop(bom, "shabi:version-note")
    assert note and (version == "0.4.0" or "deferred" in note)


def test_committed_sbom_names_a_commit_that_is_an_ancestor_of_head_and_the_current_version():
    data = json.loads((ROOT / "docs" / "release" / "v0.4.0" / "sbom" / sbom.SBOM_FILENAME).read_text(encoding="utf-8"))
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert data["metadata"]["component"]["version"] == version, "VERSION changed: regenerate with `shabi sbom`"
    commit = _top_prop(data, "shabi:source-commit")
    assert commit and commit != "NOT_RECORDED", "regenerate with `shabi sbom` inside a git checkout"
    probe = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", f"{commit}^{{commit}}"], capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("source commit not present in this clone (shallow or exported tree)")
    anc = subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", commit, "HEAD"], capture_output=True, text=True)
    assert anc.returncode == 0, "SBOM names a commit that is not an ancestor of HEAD"


def test_committed_sbom_python_versions_equal_the_installed_distributions():
    from importlib import metadata
    data = json.loads((ROOT / "docs" / "release" / "v0.4.0" / "sbom" / sbom.SBOM_FILENAME).read_text(encoding="utf-8"))
    mismatches, checked = [], 0
    for c in data["components"]:
        if _prop(c, "shabi:kind") == "external-capability" or not c.get("version") or not str(c.get("purl", "")).startswith("pkg:pypi/"):
            continue
        if any("not installed" in str(p.get("value")) for p in c.get("properties", [])):
            continue
        try:
            installed = metadata.version(c["name"])
        except metadata.PackageNotFoundError:
            continue
        checked += 1
        if installed != c["version"]:
            mismatches.append((c["name"], c["version"], installed))
    assert checked >= 5
    assert not mismatches, f"SBOM pins differ from the installed environment (regenerate with `shabi sbom`): {mismatches}"
