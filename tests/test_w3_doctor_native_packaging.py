"""W3: doctor (spec section 30), native config-surface verification, harness matrix honesty, packaging."""
from __future__ import annotations

import json
import os
import re
import sys
from argparse import Namespace as NS
from pathlib import Path

import pytest
import yaml

from shabi_platform import cli, doctor_report as dr, native_verify as nv, readiness, registry

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def report():
    return dr.build_report(probe_host=False)


# ------------------------------------------------------------------ doctor
def test_report_shape(report):
    assert report["schema"] == "shabi-doctor/1"
    for key in ("platform", "project", "registry", "tools", "tool_categories", "execution_gate", "execution", "host",
                "native_verification", "overall", "failures", "warnings", "exit_code"):
        assert key in report
    assert report["overall"] in ("READY", "READY WITH WARNINGS", "NOT READY")


def test_every_category_is_a_spec_section_30_category(report):
    assert set(report["tool_categories"]) == set(dr.CATEGORIES)
    assert {t["category"] for t in report["tools"]} <= set(dr.CATEGORIES)
    assert sum(report["tool_categories"].values()) == len(report["tools"])


def test_exit_code_matches_failures(report):
    assert report["exit_code"] == (1 if report["failures"] else 0)
    assert dr.exit_code(report) == report["exit_code"]


def test_strict_turns_warnings_into_failure():
    fake = {"failures": [], "warnings": ["x"]}
    assert dr.exit_code(fake) == 0 and dr.exit_code(fake, strict=True) == 1
    assert dr.exit_code({"failures": ["boom"], "warnings": []}) == 1


def test_governed_tools_are_not_marked_ready_by_presence(report):
    bundle_tools = registry.load_bundle().tools
    for t in report["tools"]:
        tdef = bundle_tools[t["id"]]
        gov = tdef.get("governance") or {}
        if gov.get("trust_tier", "CORE") not in ("CORE",) and t["category"] == "READY":
            pytest.fail(f"{t['id']} is a governed tool but reported READY")


def test_gated_tools_are_never_executed_by_the_doctor(report):
    gated = [t for t in report["tools"] if t["execution_gate"] != "ALLOWED"]
    assert gated, "expected at least one governed tool behind the gate"
    for t in gated:
        assert t["command"] == "-" and t["category"] != "READY"


def test_gate_summary_counts_add_up(report):
    assert sum(report["execution_gate"]["summary"].values()) == len(report["tools"])


def test_denied_tool_is_blocked_by_policy():
    row = {"id": "x", "state": "READY", "relevant": True}
    assert dr.tool_category(row, {}, True, set(), {"x"})[0] == "BLOCKED BY POLICY"


def test_blocked_tier_is_blocked_by_policy():
    row = {"id": "x", "state": "NOT_VERIFIED", "relevant": True}
    assert dr.tool_category(row, {"governance": {"trust_tier": "BLOCKED"}}, True, set(), set())[0] == "BLOCKED BY POLICY"


def test_governed_tool_not_enabled_is_disabled_by_project():
    row = {"id": "x", "state": "NOT_VERIFIED", "relevant": True}
    tdef = {"governance": {"trust_tier": "VERIFIED", "verification_status": "NOT_VERIFIED"}}
    assert dr.tool_category(row, tdef, True, set(), set())[0] == "DISABLED BY PROJECT"
    assert dr.tool_category(row, tdef, True, {"x"}, set())[0] == "UNVERIFIED"


def test_stale_verification_category():
    row = {"id": "x", "state": "BLOCKED", "relevant": True}
    tdef = {"id": "x", "governance": {"trust_tier": "VERIFIED", "verification_status": "VERIFIED", "fingerprint": "deadbeef"}}
    assert dr.tool_category(row, tdef, True, {"x"}, set())[0] == "STALE VERIFICATION"


def test_not_relevant_is_not_required():
    row = {"id": "x", "state": "NOT_INSTALLED", "relevant": False}
    assert dr.tool_category(row, {}, True, set(), set())[0] == "NOT REQUIRED"


def test_state_mapping_never_upgrades_unknown_to_ready():
    row = {"id": "x", "state": "SOMETHING_NEW", "relevant": True}
    assert dr.tool_category(row, {}, False, set(), set())[0] == "UNVERIFIED"


def test_execution_section_lists_providers_and_isolation(report):
    names = {p["name"] for p in report["execution"]["providers"]}
    assert {"local_command", "claude_code", "codex"} <= names
    assert report["execution"]["isolation"]
    assert report["execution"]["paid_model_usage_allowed"] is False
    paid = [p for p in report["execution"]["providers"] if p["name"] in ("claude_code", "codex")]
    assert all(p["status"] == "NOT_CONNECTED" for p in paid)


def test_native_section_is_honest(report):
    nvs = report["native_verification"]
    assert nvs["verified_count"] == 0 and nvs["public_launch_claim_allowed"] is False


def test_platform_section_has_no_user_home(report):
    assert report["platform"]["root_mode"] in ("source", "installed")
    assert report["platform"]["version"] == (REPO / "VERSION").read_text(encoding="utf-8").strip()


def test_cmd_doctor_json_is_pure_json(capsys):
    rc = cli.cmd_doctor(NS(json=True, no_probe=True, strict=False))
    d = json.loads(capsys.readouterr().out)
    assert rc == d["exit_code"] and d["schema"] == "shabi-doctor/1"


def test_cmd_doctor_text_keeps_legacy_header_and_overall(capsys, monkeypatch):
    monkeypatch.chdir(REPO / "examples" / "flowproof")
    rc = cli.cmd_doctor(NS(json=False, no_probe=True, strict=False))
    out = capsys.readouterr().out
    assert "Shabi Agent Platform Doctor" in out and "Overall:" in out and "Governance states" in out and isinstance(rc, int)


def test_doctor_without_namespace_attrs_still_works(capsys):
    assert isinstance(cli.cmd_doctor(NS()), int)


def test_doctor_reports_older_manifest_schema(tmp_path, monkeypatch):
    (tmp_path / ".shabi").mkdir()
    (tmp_path / ".shabi" / "project.yaml").write_text(
        yaml.safe_dump({"schemaVersion": 2, "project": {"name": "p", "type": ["web"]}, "platform": {"version": "0.3.0"}}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    rep = dr.build_report(probe_host=False)
    assert rep["project"]["migration_needed"] is True and "migrate" in rep["project"]["next_step"]
    assert any("migrate" in w for w in rep["warnings"])


def test_doctor_invalid_manifest_is_a_failure(tmp_path, monkeypatch):
    (tmp_path / ".shabi").mkdir()
    (tmp_path / ".shabi" / "project.yaml").write_text("schemaVersion: 3\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    rep = dr.build_report(probe_host=False)
    assert rep["project"]["status"] == "INVALID" and rep["exit_code"] == 1 and rep["overall"] == "NOT READY"


def test_doctor_no_project_is_a_warning_not_a_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rep = dr.build_report(probe_host=False)
    assert rep["project"]["status"] == "NONE" and any("shabi init" in w for w in rep["warnings"])


# ------------------------------------------------------------------ native_verify engine (fake harness = python itself)
def fake_cfg(**spec):
    base = {"binary": "python-fake", "shim_targets": [], "help_flags": ["-c"], "help_subcommands": []}
    base.update(spec)
    return {"limits": {"timeout_seconds": 30, "max_output_bytes": 65536, "max_scan_bytes": 1 << 30},
            "harnesses": {"fake": base}}


def which_python(_name):
    return sys.executable


def test_verify_harness_with_installed_binary():
    r = nv.verify_harness("fake", config=fake_cfg(), which=which_python)
    assert r["installed"] and r["tested_version"] and r["live_session"] == "NOT_EXECUTED"
    assert r["status"] == "CONFIG_SURFACE_VERIFIED" and all(c["result"] == "PASS" for c in r["checks"])


def test_missing_flag_is_recorded_as_fail():
    r = nv.verify_harness("fake", config=fake_cfg(help_flags=["--definitely-not-a-flag"]), which=which_python)
    assert r["status"] == "CONFIG_SURFACE_FAILED"
    assert any(c["id"] == "help_flags_present" and c["result"] == "FAIL" for c in r["checks"])


def test_not_installed_has_no_checks_and_no_evidence():
    r = nv.verify_harness("fake", config=fake_cfg(), which=lambda n: None)
    assert r["status"] == "NOT_INSTALLED" and r["checks"] == [] and nv.evidence_from_result(r) is None


def test_binary_scan_finds_and_misses_tokens():
    got = nv.binary_contains(sys.executable, ["python", "zzzz-not-in-binary-9f8e7d6c5b4a"])
    assert got["python"] is True and got["zzzz-not-in-binary-9f8e7d6c5b4a"] is False


def test_binary_scan_of_missing_file_is_all_false():
    assert nv.binary_contains("/no/such/file", ["x"]) == {"x": False}


def test_shim_is_never_executed(tmp_path):
    shim = tmp_path / "tool.cmd"
    shim.write_text("@echo SHOULD-NOT-RUN\n", encoding="utf-8")
    r = nv.verify_harness("fake", config=fake_cfg(binary="tool"), which=lambda n: str(shim))
    assert r["status"] == "INSTALLED_NOT_PROBED" and r["checks"] == []


def test_shim_target_next_to_shim_is_used(tmp_path):
    shim = tmp_path / "tool.cmd"
    shim.write_text("rem", encoding="utf-8")
    sub = tmp_path / "pkg"
    sub.mkdir()
    real = sub / ("real.exe" if os.name == "nt" else "real")
    real.write_bytes(Path(sys.executable).read_bytes()[:0])  # placeholder; resolution only
    res = nv.resolve_executable({"binary": "tool", "shim_targets": ["pkg/" + real.name]}, which=lambda n: str(shim))
    assert res["status"] == "FOUND" and res["via"] == "shim-target"


def test_shim_version_read_from_package_metadata(tmp_path):
    app = tmp_path / "app"
    (app / "bin").mkdir(parents=True)
    (app / "package.json").write_text('{"version": "9.8.7"}', encoding="utf-8")
    shim = app / "bin" / "tool.cmd"
    shim.write_text("rem", encoding="utf-8")
    r = nv.verify_harness("fake", config=fake_cfg(binary="tool", package_json="../package.json"), which=lambda n: str(shim))
    assert r["tested_version"] == "9.8.7" and r["status"] == "INSTALLED_NOT_PROBED" and nv.evidence_from_result(r) is None


def test_probe_runs_in_neutral_scrubbed_environment(tmp_path):
    marker = "SHABI_SECRET_FOR_TEST"
    os.environ[marker] = "leak"
    try:
        r = nv.run_probe(sys.executable, ["-c", f"import os;print(os.environ.get('{marker}','absent'), os.getcwd())"], str(tmp_path), 30, 4096)
    finally:
        del os.environ[marker]
    assert r["exit_code"] == 0 and r["output"].startswith("absent")


def test_probe_timeout_is_reported_not_raised(tmp_path):
    r = nv.run_probe(sys.executable, ["-c", "import time;time.sleep(30)"], str(tmp_path), 0.5, 4096)
    assert r["timed_out"] is True and r["exit_code"] is None


def test_probe_output_is_bounded(tmp_path):
    r = nv.run_probe(sys.executable, ["-c", "print('x'*100000)"], str(tmp_path), 30, 1000)
    assert len(r["output"]) <= 1000


def test_evidence_is_never_pass_and_only_for_executed_checks():
    r = nv.verify_harness("fake", config=fake_cfg(), which=which_python)
    ev = nv.evidence_from_result(r)
    assert ev["result"] == "PARTIAL" and ev["live_session"] == "NOT_EXECUTED" and ev["scope"] == "config_surface_only"
    assert ev["checks"] == r["checks"]


def test_failed_check_yields_fail_evidence():
    r = nv.verify_harness("fake", config=fake_cfg(help_flags=["--nope"]), which=which_python)
    assert nv.evidence_from_result(r)["result"] == "FAIL"


def test_write_evidence_refuses_pass(tmp_path):
    with pytest.raises(ValueError, match="never writes a PASS"):
        nv.write_evidence({"harness": "claude", "result": "PASS"}, tmp_path)


def test_unknown_harness_is_a_keyerror():
    with pytest.raises(KeyError):
        nv.verify_harness("nonexistent", config=fake_cfg())


def test_adapter_events_come_from_the_registry():
    assert "PreToolUse" in nv.adapter_events(REPO, "claude")
    assert "PostToolUseFailure" not in nv.adapter_events(REPO, "codex")
    assert nv.adapter_events(REPO, "generic") == []


def test_config_covers_all_harness_ids():
    cfg = nv.load_config()
    assert {"claude", "codex", "cursor", "copilot", "gemini", "opencode", "windsurf"} <= set(cfg["harnesses"])
    assert cfg["harnesses"]["cursor"]["adapter_expected"] is False


def test_cmd_native_verify_unknown_harness(capsys):
    assert cli.cmd_native_verify(NS(harness=["nope"], write=False, json=False)) == 1
    assert "unknown harness" in capsys.readouterr().out


# ------------------------------------------------------------------ matrix honesty
def write_ev(root, dirname, **over):
    d = root / "tests" / "native" / dirname
    d.mkdir(parents=True)
    doc = {"harness": dirname, "tested_version": "1.2.3", "date": "2026-01-01", "result": "PARTIAL", "scope": "config_surface_only",
           "live_session": "NOT_EXECUTED", "checks": [{"id": "a", "result": "PASS"}]}
    doc.update(over)
    (d / "evidence.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "plat"
    (r / "adapters").mkdir(parents=True)
    (r / "adapters" / "registry.yaml").write_text((REPO / "adapters" / "registry.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (r / "config").mkdir()
    (r / "config" / "public-readiness.yaml").write_text(
        (REPO / "config" / "public-readiness.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    return r


def by_id(matrix):
    return {h["id"]: h for h in matrix["harnesses"]}


def test_partial_evidence_is_config_only_and_not_native_verified(root):
    write_ev(root, "claude")
    m = readiness.harness_matrix(root)
    c = by_id(m)["claude"]
    assert c["native_verified"] is False and c["native_verification"] == "PARTIAL_CONFIG_ONLY" and c["tested_version"] == "1.2.3"
    assert m["native_verified_count"] == 0 and m["native_partial_config_only_count"] == 1
    assert m["public_launch_claim_allowed"] is False


def test_typed_pass_evidence_is_NOT_verified(root):
    """Round 16: a hand-written result: PASS is self-attestation. VERIFIED needs a verified live record (tests/test_round16_native_live.py)."""
    write_ev(root, "claude", result="PASS")
    c = by_id(readiness.harness_matrix(root))["claude"]
    assert c["native_verified"] is False and c["native_verification"] == "NOT_VERIFIED"


@pytest.mark.parametrize("over", [
    {"live_session": "EXECUTED"}, {"scope": "full"}, {"checks": []}, {"checks": [{"id": "a", "result": "FAIL"}]},
    {"checks": [{"id": "a", "result": "PASS"}, {"id": "b", "result": "FAIL"}]}, {"result": "FAIL"}, {"tested_version": ""},
    {"date": None}, {"harness": "codex"}, {"checks": "yes"},
])
def test_malformed_or_failed_partial_evidence_is_not_counted(root, over):
    write_ev(root, "claude", **over)
    c = by_id(readiness.harness_matrix(root))["claude"]
    assert c["native_verification"] == "NOT_VERIFIED" and c["native_verified"] is False


def test_three_partials_never_unlock_the_launch_claim(root):
    for h in ("claude", "codex", "gemini"):
        write_ev(root, h)
    m = readiness.harness_matrix(root)
    assert m["native_partial_config_only_count"] == 3 and m["public_launch_claim_allowed"] is False


def test_partial_does_not_enable_enforced(root):
    write_ev(root, "claude")
    for cell in by_id(readiness.harness_matrix(root))["claude"]["features"].values():
        assert cell["status"] != "ENFORCED"


def test_markdown_shows_partial_config_only(root):
    write_ev(root, "claude")
    assert "PARTIAL_CONFIG_ONLY" in readiness.render_matrix_markdown(readiness.harness_matrix(root))


def test_repo_evidence_matches_what_was_recorded():
    m = readiness.harness_matrix(REPO)
    rows = by_id(m)
    for h in ("claude", "codex"):
        ev = yaml.safe_load((REPO / "tests" / "native" / h / "evidence.yaml").read_text(encoding="utf-8"))
        assert ev["result"] == "PARTIAL" and ev["live_session"] == "NOT_EXECUTED" and ev["checks"]
        assert rows[h]["native_verification"] == "PARTIAL_CONFIG_ONLY"
    assert m["native_verified_count"] == 0 and m["public_launch_claim_allowed"] is False


def test_repo_evidence_contains_no_user_paths_or_secrets():
    for p in (REPO / "tests" / "native").rglob("*.yaml"):
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:\\\\|/Users/|/home/|AppData", text), p


def test_cursor_is_installed_or_not_but_never_connected():
    probe = yaml.safe_load((REPO / "tests" / "native" / "host-probe.yaml").read_text(encoding="utf-8"))
    for h in ("cursor", "copilot", "opencode", "windsurf"):
        assert probe["harnesses"][h]["adapter"] == "NOT_CONNECTED" and probe["harnesses"][h]["checks_total"] == 0
    # gemini has an adapter definition (round 16) but was never run: no checks, not natively verified
    assert probe["harnesses"]["gemini"]["adapter"] == "ADAPTER_DEFINED" and probe["harnesses"]["gemini"]["checks_total"] == 0
    assert by_id(readiness.harness_matrix(REPO))["cursor"]["native_verification"] == "NOT_VERIFIED"


def test_harness_support_doc_is_regenerated_from_the_matrix():
    doc = readiness.render_support_doc(readiness.harness_matrix(REPO)).replace("\r\n", "\n").strip()
    on_disk = (REPO / "docs" / "HARNESS_SUPPORT.md").read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    assert doc == on_disk


def test_support_doc_states_live_session_not_executed():
    text = (REPO / "docs" / "HARNESS_SUPPORT.md").read_text(encoding="utf-8")
    assert "no live session ran" in text and "PARTIAL_CONFIG_ONLY" in text and "Public readiness is incomplete" in text


# ------------------------------------------------------------------ packaging
def test_data_dirs_in_registry_match_setup_py_and_exist():
    src = (REPO / "setup.py").read_text(encoding="utf-8")
    block = re.search(r"DATA_DIRS = \((.*?)\)", src, re.S).group(1)
    setup_dirs = tuple(re.findall(r'"([^"]+)"', block))
    assert setup_dirs == registry.PLATFORM_DATA_DIRS
    for d in registry.PLATFORM_DATA_DIRS:
        assert (REPO / d).is_dir(), d


def test_manifest_in_grafts_every_data_dir():
    text = (REPO / "MANIFEST.in").read_text(encoding="utf-8")
    for d in registry.PLATFORM_DATA_DIRS:
        assert f"graft {d}\n" in text + "\n", d


def test_source_checkout_resolves_to_repo_root():
    assert registry.platform_root() == REPO and registry.platform_root_mode() == "source"


def test_installed_layout_resolves_packaged_data(tmp_path, monkeypatch):
    pkg = tmp_path / "site" / "shabi_platform"
    (pkg / "_data").mkdir(parents=True)
    (pkg / "_data" / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    monkeypatch.setattr(registry, "__file__", str(pkg / "registry.py"))
    assert registry.platform_root() == (pkg / "_data").resolve() and registry.platform_root_mode() == "installed"


def test_missing_data_fails_loudly(tmp_path, monkeypatch):
    pkg = tmp_path / "site" / "shabi_platform"
    pkg.mkdir(parents=True)
    monkeypatch.setattr(registry, "__file__", str(pkg / "registry.py"))
    with pytest.raises(FileNotFoundError, match="Reinstall"):
        registry.platform_root()


def test_lookalike_directory_is_not_a_source_checkout(tmp_path):
    (tmp_path / "VERSION").write_text("1\n", encoding="utf-8")
    assert registry._is_source_checkout(tmp_path) is False


def test_pyproject_registers_slow_marker_and_matches_version_file():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert "slow:" in text and 'name = "shabi-agent-platform"' in text
    assert 'version = "' + (REPO / 'VERSION').read_text(encoding='utf-8').strip() + '"' in text  # pyproject agrees with VERSION


def test_ci_has_clean_install_and_linux_validation_without_dropping_steps():
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8"))
    assert {"test", "clean-install"} <= set(wf["jobs"])
    ci = wf["jobs"]["clean-install"]
    assert set(ci["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    assert ci["strategy"]["matrix"]["python-version"] == ["3.12"]
    names = [s.get("name", "") for s in ci["steps"]]
    assert any("linux-validation" in n for n in names)
    test_steps = " ".join(str(s.get("run", "")) + str(s.get("name", "")) for s in wf["jobs"]["test"]["steps"])
    for needed in ("shabi audit", "shabi security-scan .", "generate-commands", "git diff --exit-code", "--cov-fail-under=80"):
        assert needed in test_steps


# ---- P2-30-01 / P1-J-04: every one of the ten section-30 states is reachable; READY needs checks, not presence
def _row(state, **checks):
    return {"id": "x", "state": state, "relevant": True, "checks": checks}


def test_installed_state_is_reachable_without_ready():
    cat, why = dr.tool_category(_row("DEGRADED", installed="PASS", health="N/A"), {}, False, set(), set())
    assert cat == "INSTALLED" and "not READY" in why
    assert dr.tool_category(_row("DEGRADED", installed="PASS", health="PASS"), {}, False, set(), set())[0] == "DEGRADED"


def test_version_mismatch_state_is_reachable():
    assert dr.tool_category(_row("MISCONFIGURED", version="FAIL"), {}, False, set(), set())[0] == "VERSION MISMATCH"
    assert dr.tool_category(_row("MISCONFIGURED", version="PASS", configuration="FAIL"), {}, False, set(), set())[0] == "DEGRADED"


def test_real_tool_runtime_reaches_installed_and_version_mismatch():
    import sys
    from shabi_platform import tool_runtime as tr
    base = {"id": "synthetic", "detect": {"commands": [sys.executable]}, "command": [sys.executable]}
    probe = tr.inspect_tool({**base, "version": {"minimum": "999.0.0", "command": [sys.executable, "--version"], "regex": r"(\d+\.\d+\.\d+)"}})
    assert probe["state"] == "MISCONFIGURED" and dr.tool_category(
        {"id": "synthetic", "state": probe["state"], "relevant": True, "checks": probe["checks"]}, {}, False, set(), set())[0] == "VERSION MISMATCH"
    bare = tr.inspect_tool(base)
    assert bare["state"] == "DEGRADED" and dr.tool_category(
        {"id": "synthetic", "state": bare["state"], "relevant": True, "checks": bare["checks"]}, {}, False, set(), set())[0] == "INSTALLED"


def test_all_ten_categories_are_reachable():
    gov = lambda tier, vs, extra=None: {"id": "x", "governance": {"trust_tier": tier, "verification_status": vs, **(extra or {})}}  # noqa: E731
    seen = {
        dr.tool_category(_row("DEGRADED", installed="PASS", health="N/A"), {}, False, set(), set())[0],
        dr.tool_category(_row("NOT_INSTALLED"), {}, False, set(), set())[0],
        dr.tool_category({"id": "x", "state": "NOT_INSTALLED", "relevant": False}, {}, False, set(), set())[0],
        dr.tool_category(_row("NOT_VERIFIED"), gov("VERIFIED", "NOT_VERIFIED"), True, set(), set())[0],
        dr.tool_category(_row("BLOCKED"), {}, False, set(), {"x"})[0],
        dr.tool_category(_row("MISCONFIGURED", version="FAIL"), {}, False, set(), set())[0],
        dr.tool_category(_row("NOT_VERIFIED"), gov("VERIFIED", "NOT_VERIFIED"), True, {"x"}, set())[0],
        dr.tool_category(_row("BLOCKED"), {"id": "x", "governance": {"trust_tier": "VERIFIED", "verification_status": "VERIFIED", "fingerprint": "deadbeef"}}, True, {"x"}, set())[0],
        dr.tool_category(_row("READY", health="PASS"), {}, False, set(), set())[0],
        dr.tool_category(_row("DEGRADED", installed="PASS", health="FAIL"), {}, False, set(), set())[0],
    }
    assert seen == set(dr.CATEGORIES)
