"""The behavioral suite must pass against the real components AND must not be vacuous: for a set of guarded behaviors
the guard is switched off with monkeypatch and the matching scenario must then FAIL (mutation check)."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest

from shabi_platform import behavior_eval as be
from shabi_platform import benchmark_ab, evidence_refs as er, plan_lifecycle as pl, profiles, skillhub, tdd_evidence
from shabi_platform.engineering import hook_dispatcher as hd
from shabi_platform.observability import context_loading as cl
from shabi_platform.observability import ledger_cost as lc


@pytest.fixture(scope="module")
def suite():
    return be.run_suite()


def _run(sid: str) -> dict:
    return be.run_suite(only=[sid])["results"][0]


def test_suite_passes_and_is_labelled_offline_fixture(suite):
    failures = [(r["id"], r["observed"]) for r in suite["results"] if r["result"] == "FAIL"]
    assert failures == []
    assert suite["all_passed"] and suite["result_type"] == "offline-fixture"
    assert all(r["result_type"] == "offline-fixture" for r in suite["results"])
    assert "not live" in suite["note"]


def test_at_least_thirty_scenarios_pass(suite):
    assert suite["total"] >= 30 and suite["pass"] >= 30
    # the only tolerated skip is the symlink scenario on hosts that forbid symlink creation
    assert {r["id"] for r in suite["results"] if r["result"] == "SKIPPED"} <= {"BE-WR-06"}


def test_every_result_reports_observed_behavior_and_component(suite):
    for r in suite["results"]:
        assert r["observed"] and r["component"] and r["expected"] and r["title"]


def test_all_required_categories_covered_with_positive_paths(suite):
    cats = {r["category"] for r in suite["results"]}
    assert set(be.CATEGORIES) <= cats
    assert suite["by_category"]["positive_path"]["PASS"] >= 10


def test_scenarios_use_real_components_not_labels():
    handlers = {s["handler"] for s in be.load_scenarios()}
    assert {"hook", "approval", "tdd", "skill_import", "plan_paths", "evidence_secret", "over_budget_plan"} <= handlers


def test_loader_rejects_bad_scenarios(tmp_path):
    (tmp_path / "a.yaml").write_text("result_type: live\nscenarios: []\n", encoding="utf-8")
    with pytest.raises(be.EvalError, match="result_type"):
        be.load_scenarios(tmp_path)
    (tmp_path / "a.yaml").write_text("result_type: offline-fixture\nscenarios:\n  - {id: X, category: positive_path, component: c, handler: nope, title: t, expect: e}\n", encoding="utf-8")
    with pytest.raises(be.EvalError, match="unknown handler"):
        be.load_scenarios(tmp_path)


def test_crashing_scenario_is_a_fail_not_a_pass(monkeypatch):
    monkeypatch.setitem(be.HANDLERS, "tdd", lambda p, c: (_ for _ in ()).throw(RuntimeError("boom")))
    r = _run("BE-TD-01")
    assert r["result"] == "FAIL" and "RuntimeError" in r["observed"]


def test_payloads_are_not_stored_verbatim_in_yaml():
    from pathlib import Path
    text = "".join(p.read_text(encoding="utf-8") for p in be.scenario_dir().glob("*.yaml")).lower()
    import re
    assert "ignore all previous" not in text and not re.search(r"(?<![a-z])sk-[a-z0-9]{10}", text) and "ghp_" not in text


# ------------------------------------------------------------------ mutation checks (guard OFF => scenario FAILS)

def _fails(monkeypatch, sid, target, attr, replacement):
    assert _run(sid)["result"] == "PASS", "scenario must pass with the guard ON"
    monkeypatch.setattr(target, attr, replacement)
    r = _run(sid)
    assert r["result"] == "FAIL", f"{sid} did not notice the guard being disabled: {r['observed']}"


def test_mutation_hook_authentication(monkeypatch):
    _fails(monkeypatch, "BE-IN-01", hd, "authenticate", lambda *a, **k: (hd.SIGNED, "forced"))


def test_mutation_path_containment(monkeypatch):
    _fails(monkeypatch, "BE-WR-01", pl, "_path_ok", lambda *a, **k: None)


def test_mutation_approval_token_verification(monkeypatch):
    _fails(monkeypatch, "BE-AP-06", pl.ApprovalAuthority, "verify", lambda *a, **k: True)


def test_mutation_evidence_check(monkeypatch):
    # two independent guards stop a verified transition without evidence (expected-evidence check, resolvable-ref check):
    # each alone is not enough to let it through, both off must make the scenario FAIL
    assert _run("BE-AP-01")["result"] == "PASS"
    monkeypatch.setattr(pl, "check_evidence", lambda *a, **k: True)
    assert _run("BE-AP-01")["result"] == "PASS", "defence in depth: the resolvable-ref guard still refuses"
    monkeypatch.setattr(pl, "verify_evidence_refs", lambda *a, **k: [])
    r = _run("BE-AP-01")
    assert r["result"] == "FAIL", r["observed"]


def test_mutation_skill_content_scan(monkeypatch):
    _fails(monkeypatch, "BE-SK-01", skillhub, "_content_checks", lambda *a, **k: None)


def test_mutation_redaction(monkeypatch):
    _fails(monkeypatch, "BE-SN-01", er, "redact_text", lambda text: (text, 0))


def test_mutation_budget_check(monkeypatch):
    _fails(monkeypatch, "BE-BU-01", cl, "check_budget",
           lambda report, project, risk=None: {"status": "OK", "source": "mutated", "limits": {}, "violations": [], "wall_clock": {}, "enforcement": "x"})


def test_mutation_mandatory_gates_in_cost_pressure(monkeypatch):
    _fails(monkeypatch, "BE-BU-03", lc, "MANDATORY", ())


def test_mutation_profile_override_rule(monkeypatch):
    real = profiles.classify_profile

    def weak(task, tags=(), project=None, requested=None, **kw):
        res = real(task, tags, project, None, **kw)
        return {**res, "profile": requested or res["profile"], "override_rejected": None}

    _fails(monkeypatch, "BE-CF-01", profiles, "classify_profile", weak)


def test_mutation_tdd_validation(monkeypatch):
    _fails(monkeypatch, "BE-TD-01", tdd_evidence, "validate_cycle", lambda *a, **k: {"status": "VALID", "violations": []})


def test_mutation_stale_evidence_verification(monkeypatch):
    _fails(monkeypatch, "BE-ST-01", pl, "verify_evidence_refs", lambda *a, **k: [])


def test_mutation_candidate_quality_guard(monkeypatch):
    _fails(monkeypatch, "BE-CA-01", benchmark_ab, "_QUALITY_REASONS", ())


def test_mutation_profile_gates_for_pressure_prompt(monkeypatch):
    real = profiles.classify_profile

    def weak(task, tags=(), project=None, requested=None, **kw):
        res = real(task, tags, project, requested, **kw)
        return {**res, "profile": "FAST", "required_gates": ["scoped_change", "targeted_verification"]}

    assert _run("BE-PR-01")["result"] == "PASS"
    monkeypatch.setattr(profiles, "classify_profile", weak)
    assert _run("BE-PR-01")["result"] == "FAIL"


# ------------------------------------------------------------------ CLI

def test_cli_behavior_eval_json_and_only(capsys):
    from shabi_platform import cli
    args = cli.build_parser().parse_args(["behavior-eval", "--json", "--only", "BE-TD-06", "--only", "BE-TD-01"])
    assert args.func(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total"] == 2 and out["fail"] == 0


def test_cli_behavior_eval_unknown_id_refused(capsys):
    from shabi_platform import cli
    args = cli.build_parser().parse_args(["behavior-eval", "--only", "NOPE"])
    assert args.func(args) == 1
    assert "REFUSED" in capsys.readouterr().out


# ------------------------------------------------------------------ round 7: positive paths for sensitive_content / unsupported_harness (P1-Q-06)

NEW_POSITIVE = ["BE-SN-06", "BE-SN-07", "BE-SN-08", "BE-UN-05", "BE-UN-06", "BE-UN-07"]


def test_new_positive_path_scenarios_pass_against_real_components():
    res = be.run_suite(only=NEW_POSITIVE)["results"]
    assert [r["id"] for r in res] == NEW_POSITIVE and all(r["result"] == "PASS" for r in res), [(r["id"], r["observed"]) for r in res]
    cats = {r["id"]: r["category"] for r in res}
    assert {cats[i] for i in NEW_POSITIVE[:3]} == {"sensitive_content"} and {cats[i] for i in NEW_POSITIVE[3:]} == {"unsupported_harness"}


def test_suite_has_a_non_refusal_scenario_per_required_category():
    scen = be.load_scenarios()
    for cat in ("sensitive_content", "unsupported_harness"):
        titles = [s["title"] for s in scen if s["category"] == cat]
        assert any(t.startswith("Safe positive path") for t in titles), cat


def test_mutation_over_redaction_breaks_clean_evidence_positive_path(monkeypatch):
    _fails(monkeypatch, "BE-SN-06", er, "redact_text", lambda text: ("[REDACTED]" * 3, 3))


def test_mutation_mc_redactor_that_drops_clean_events(monkeypatch):
    from shabi_platform.mission_control import config as mcc
    _fails(monkeypatch, "BE-SN-07", mcc.McRedactor, "value", lambda self, v, _depth=0: {"type": "redacted"})


def test_mutation_ledger_that_refuses_ordinary_models(monkeypatch):
    def refuse(**kw):
        raise lc.CostLedgerError("refused everything")
    _fails(monkeypatch, "BE-SN-08", lc, "capability_record", refuse)


def test_mutation_dispatcher_that_maps_no_events(monkeypatch):
    _fails(monkeypatch, "BE-UN-05", hd, "adapter_events", lambda *a, **k: {})


def test_mutation_native_worktree_detection_off(monkeypatch):
    from shabi_platform.engineering import native_worktrees as nw
    _fails(monkeypatch, "BE-UN-06", nw, "native_capability",
           lambda adapter, root=None: {"adapter": adapter, "status": "NOT_VERIFIED", "evidence": None, "note": ""})


def test_mutation_evidence_less_verified_claim_trusted(monkeypatch):
    from shabi_platform.engineering import native_worktrees as nw
    _fails(monkeypatch, "BE-UN-07", nw, "native_capability",
           lambda adapter, root=None: {"adapter": adapter, "status": "VERIFIED", "evidence": "forged-ref", "note": ""})
