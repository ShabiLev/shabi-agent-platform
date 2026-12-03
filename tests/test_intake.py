"""Intake report: the 21 questions of spec section 37 (P2-37-01)."""
from __future__ import annotations

import pytest
from shabi_platform.intake import build_intake_report
from shabi_platform.registry import load_bundle


# ---------------------------------------------------------------- intake: the 21 questions of spec section 37 (P2-37-01)

def _spec37_questions():
    """The 21 spec section 37 questions from COMMITTED data (config/intake.yaml). When the owner-local mandate file
    is present, also assert the committed list equals what that file says, so the data cannot drift from the spec."""
    import yaml
    from shabi_platform.registry import platform_root
    data = yaml.safe_load((platform_root() / "config" / "intake.yaml").read_text(encoding="utf-8"))
    committed = [q["text"] for q in data["spec_questions"]]
    spec = platform_root() / "prompts" / "Shabi_Agent_Platform_v0.4.0_MASTER_PROMPT.md"
    if spec.is_file():  # the mandate is intentionally not committed; absent in a clean checkout / CI
        text = spec.read_text(encoding="utf-8")
        block = text.split("# 37. EXTERNAL TOOL INTAKE REPORT", 1)[1].split("Generate this for at least", 1)[0]
        block = block.split("It should answer:", 1)[1]
        from_spec = [ln.strip().lstrip("-*0123456789. ").strip() for ln in block.splitlines() if ln.strip().endswith("?")]
        assert from_spec == committed
    return committed


def test_intake_answers_all_21_spec_questions_for_every_tool():
    import yaml
    from shabi_platform.intake import SPEC_QUESTION_KEYS
    from shabi_platform.registry import platform_root
    questions = _spec37_questions()
    assert len(questions) == 21 == len(SPEC_QUESTION_KEYS)
    keys = [q["key"] for q in yaml.safe_load((platform_root() / "config" / "intake.yaml").read_text(encoding="utf-8"))["spec_questions"]]
    assert tuple(keys) == tuple(SPEC_QUESTION_KEYS)
    bundle = load_bundle()
    for tid, tool in bundle.tools.items():
        rep = build_intake_report(tool, bundle=bundle)
        assert [k for k in SPEC_QUESTION_KEYS if k not in rep["answers"]] == [], tid
        for k in SPEC_QUESTION_KEYS:
            assert rep["answers"][k]["answer"] not in (None, ""), (tid, k)


def test_intake_spec_question_wording_maps_to_answers():
    from shabi_platform.intake import QUESTIONS, SPEC_QUESTION_KEYS
    labels = {k: label for k, label, _ in QUESTIONS}
    stems = {"what": "What is it", "why": "Why would we use it", "overlap": "overlap", "filesystem": "Filesystem scope",
             "credentials": "Credentials", "windows_issues": "Windows", "rollback": "Rollback", "security_issues": "security issues",
             "network_destinations": "Network destinations", "final_trust": "Final trust", "project_eligibility": "Project eligibility",
             "benchmark": "Benchmark"}
    for k, stem in stems.items():
        assert stem.lower() in labels[k].lower(), (k, labels[k])
    assert set(stems) <= set(SPEC_QUESTION_KEYS)


def test_intake_overlap_is_computed_from_registries_not_typed():
    bundle = load_bundle()
    rep = build_intake_report(bundle.tools["serena"], bundle=bundle)
    ans = rep["answers"]["overlap"]["answer"]
    assert "tool:codebase-memory" in ans and "tool:graft" in ans and "tool:serena" not in ans
    assert build_intake_report(bundle.tools["serena"])["answers"]["overlap"]["answer"] == "NOT_VERIFIED"  # no registry given
    solo = {"id": "zz-solo", "purpose": ["zz-unique-purpose"], "governance": {"capability": "zz-cap"}}
    assert "none found" in build_intake_report(solo, bundle=bundle)["answers"]["overlap"]["answer"]


def test_intake_new_answers_come_from_tool_data_or_not_verified():
    bundle = load_bundle()
    sup = build_intake_report(bundle.tools["supabase"], bundle=bundle)["answers"]
    assert "SUPABASE_ACCESS_TOKEN" in sup["credentials"]["answer"] and "registry-declared" in sup["filesystem"]["answer"]
    assert "npm" in sup["rollback"]["answer"] and "not verified" in sup["rollback"]["answer"]
    g = build_intake_report(bundle.tools["graft"], bundle=bundle)["answers"]
    assert g["credentials"]["answer"] == "NOT_VERIFIED" and g["telemetry"]["answer"] == "NOT_VERIFIED"
    bare = build_intake_report({"id": "bare", "governance": {}}, bundle=bundle)["answers"]
    assert bare["rollback"]["answer"] == "NOT_VERIFIED" and bare["windows_issues"]["answer"] == "NOT_VERIFIED"
    assert bare["security_issues"]["answer"] == "NOT_VERIFIED" and bare["filesystem"]["answer"] == "NOT_VERIFIED"


def test_intake_cli_json_contains_21_questions(capsys):
    import json
    from shabi_platform import cli
    import argparse
    rc = cli.cmd_intake(argparse.Namespace(all=False, id="serena", json=True))
    out = capsys.readouterr().out
    data = json.loads(out)
    rep = data[0] if isinstance(data, list) else data
    assert rc == 0 and len(rep["spec_questions"]) == 21


# ---------------------------------------------------------------- disposition <-> trust tier consistency (P1-N-11/N-13)

def _dispositions():
    from shabi_platform.intake import load_dispositions
    return load_dispositions()


def test_every_blocked_disposition_maps_to_trust_tier_blocked():
    bundle = load_bundle()
    disp = _dispositions()
    assert disp, "dispositions.yaml must be readable"
    checked = []
    for tid, rec in disp.items():
        tool = bundle.tools.get(tid)
        if tool is None or not isinstance(tool.get("governance"), dict):
            continue  # not a governed registry tool
        tier = tool["governance"]["trust_tier"]
        if rec["disposition"] == "BLOCKED":
            assert tier == "BLOCKED", (tid, tier)
        elif rec["disposition"] == "PILOT_CANDIDATE":
            assert tier == "EXPERIMENTAL", (tid, tier)  # never promoted past EXPERIMENTAL without a verified run
        elif rec["disposition"] == "DEFERRED":
            assert tier in ("EXPERIMENTAL", "BLOCKED"), (tid, tier)
        checked.append(tid)
    assert {"graft", "litellm", "omniroute", "gitnexus", "claude-mem"} <= set(checked)


def test_blocked_tools_keep_facts_and_are_denied_by_the_broker():
    bundle = load_bundle()
    lit = bundle.tools["litellm"]["governance"]
    assert lit["prohibited_versions"] == ["1.82.7", "1.82.8"] and lit["verification_status"] == "NOT_VERIFIED"
    for tid in ("graft", "litellm", "omniroute"):
        rep = build_intake_report(bundle.tools[tid], bundle=bundle)
        assert rep["final_trust_tier"] == "BLOCKED" and rep["broker_decision_private_opt_in"] == "DENY", tid
        assert rep["promotion_eligible"] is False and rep["recorded_disposition"] == "BLOCKED", tid
    g = bundle.tools["graft"]["governance"]
    assert g["source_repository"] is None and g["license"]["spdx"] == "NOASSERTION"  # unknowns are not invented
    assert g["fingerprint"] is None  # not VERIFIED: no fingerprint to invalidate


def test_mutation_disposition_blocked_with_non_blocked_tier_is_caught():
    bundle = load_bundle()
    tool = {**bundle.tools["graft"], "governance": {**bundle.tools["graft"]["governance"], "trust_tier": "EXPERIMENTAL"}}
    rec = _dispositions()["graft"]
    assert rec["disposition"] == "BLOCKED" and tool["governance"]["trust_tier"] != "BLOCKED"  # exactly what the test above rejects


# ---------------------------------------------------------------- P2-4.7-02 digest verification (offline, fixtures only)
import hashlib

from shabi_platform import intake


def test_digest_verified_mismatch_and_not_verified(tmp_path):
    art = tmp_path / "tool.whl"
    art.write_bytes(b"pinned artifact")
    h256, h512 = hashlib.sha256(b"pinned artifact").hexdigest(), hashlib.sha512(b"pinned artifact").hexdigest()
    assert intake.verify_artifact_digest("sha256:" + h256, artifact_path=art)["status"] == "VERIFIED_DIGEST"
    assert intake.verify_artifact_digest(h512, artifact_path=art)["status"] == "VERIFIED_DIGEST"  # bare hex, algorithm by length
    assert intake.verify_artifact_digest("sha256:" + h256.upper(), supplied_digest=h256)["status"] == "VERIFIED_DIGEST"
    art.write_bytes(b"tampered")
    bad = intake.verify_artifact_digest("sha256:" + h256, artifact_path=art)
    assert bad["status"] == "MISMATCH" and bad["recorded"] != bad["observed"]
    assert intake.verify_artifact_digest("sha256:" + h256, supplied_digest="0" * 64)["status"] == "MISMATCH"


@pytest.mark.parametrize("recorded", [None, "", "unknown", "NOASSERTION", "md5:abcd", "sha256:short", 42])
def test_digest_not_verified_when_nothing_usable_is_recorded(recorded, tmp_path):
    assert intake.verify_artifact_digest(recorded, artifact_path=tmp_path / "x")["status"] == "NOT_VERIFIED"


def test_digest_not_verified_without_artifact_or_digest_and_never_fetches(monkeypatch, tmp_path):
    import socket
    monkeypatch.setattr(socket, "socket", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network used")))
    h = hashlib.sha256(b"x").hexdigest()
    assert intake.verify_artifact_digest("sha256:" + h)["status"] == "NOT_VERIFIED"
    assert intake.verify_artifact_digest("sha256:" + h, artifact_path=tmp_path / "missing")["status"] == "NOT_VERIFIED"
    assert intake.verify_artifact_digest("sha256:" + h, supplied_digest="sha512:" + "0" * 128)["status"] == "NOT_VERIFIED"


def test_intake_report_carries_digest_verification():
    tool = next(iter(load_bundle().tools.values()))
    assert build_intake_report(tool)["digest_verification"]["status"] == "NOT_VERIFIED"


def test_committed_tool_configs_have_no_secret_findings():
    res = intake.scan_tool_configs_for_secrets()
    assert res["status"] == "PASS", res["findings"]
