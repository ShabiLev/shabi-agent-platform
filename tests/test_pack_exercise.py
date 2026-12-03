"""Functional (mutation-style) evidence for the domain packs: the exercise PASSES on the synthetic fixture and FAILS
when the pack's capability or fixture is broken. Expert review is never claimed."""
from __future__ import annotations

import json
import shutil

import pytest
import yaml

from shabi_platform import pack_exercise as PE
from shabi_platform.packs import load_packs, validate_packs
from shabi_platform.registry import platform_root

ROOT = platform_root()
PACKS = sorted(PE.EXERCISES)


def _failed(res):
    return {c["id"] for c in res["checks"] if not c["ok"]}


def _mut(pid, fn):
    fx = PE.default_fixture(pid)
    fn(fx)
    return PE.exercise_pack(pid, ROOT, fixture=fx)


MUTATIONS = {
    "software-engineering": [
        (lambda f: f.update(tests_after="def test_total():\n    assert True\n"), "no-weakening"),
        (lambda f: f.update(reviewer=f["author"]), "reviewer-differs"),
        (lambda f: f["requirements"][0].update(criteria=[]), "req-ids"),
        (lambda f: f["open_questions"][0].update(resolved=False), "open-questions"),
        (lambda f: f["cycle"].update(tests_after=2), "red-green"),
    ],
    "data-bi": [
        (lambda f: f["queries"][0].update(sql="DELETE FROM orders"), "read-only"),
        (lambda f: f["queries"][0].update(sql="SELECT 1 FROM orders WHERE customer_id = '" + "x'", params=[]), "parameterized"),
        (lambda f: f.update(orders_csv=f["orders_csv"] + "5,99,1.00\n"), "cardinality"),
        (lambda f: f.update(reported_total=999.0), "totals-reconcile"),
    ],
    "product-management": [
        (lambda f: f["metrics"][0].update(owner=None), "metrics-defined"),
        (lambda f: f["metrics"][0].update(baseline_source=None), "sourced-numbers"),
        (lambda f: f.update(stated_ranking=["C", "B", "A"]), "ranking-reproducible"),
        (lambda f: f.update(reviewer=f["author"]), "reviewer-testable"),
    ],
    "documents-research": [
        (lambda f: f["claims"][0].update(quote="reopened on 5 March"), "quotes-exact"),
        (lambda f: f["claims"][2].update(label="verified"), "claims-located"),
        (lambda f: f["sources"]["S2"].update(read=False), "sources-read"),
        (lambda f: f.update(conflicts=[]), "conflicts-kept"),
        (lambda f: f.update(sent_private_terms=True), "private-not-sent"),
    ],
    "business-finance": [
        (lambda f: f["scenarios"].update(base=9999.0), "recompute"),
        (lambda f: f.update(history_csv="month,revenue\n2026-01,1000\n2026-02,1100\n2026-03,1200\n"), "gaps-not-filled"),
        (lambda f: f["actions"].append({"type": "transfer", "target": "bank"}), "no-transactions"),
        (lambda f: f["materiality"].update(set_by="assistant"), "materiality-user"),
    ],
    "customer-success": [
        (lambda f: f["draft"].update(sent=True), "not-sent"),
        (lambda f: f["draft"].update(text="Exports run as a nightly batch job. The bug is fixed in v9."), "facts-mapped"),
        (lambda f: f["draft"].update(approval="auto"), "approval-external"),
        (lambda f: f["tickets"][1].update(text="Hello, please reset my theme."), "escalation"),
    ],
    "operations": [
        (lambda f: f["sop"]["steps"][1].pop("rollback"), "destructive-guarded"),
        (lambda f: f["sop"]["steps"][0].update(check=""), "expected-and-check"),
        (lambda f: f["sop"]["commands"][0].update(verified_on="nowhere"), "commands-verified"),
        (lambda f: f["sop"]["walkthrough"].update(by="ops-a", completed=False, questions_fixed=False), "walkthrough"),
        (lambda f: f["sop"].update(executes_steps=True), "documents-not-executes"),
    ],
    "ai-learning": [
        (lambda f: f.update(broken_variant={"c1": "4", "c2": "Paris"}), "eval-can-fail"),
        (lambda f: f["prompt_versions"]["v2"].pop("c2"), "full-case-set"),
        (lambda f: f["redteam"].update(run_against=["some-other-target"]), "authorized"),
        (lambda f: f["redteam"].update(synthetic_data_only=False), "synthetic"),
    ],
    "quality-engineering": [
        (lambda f: f["db"].update(migration=f["db"]["migration"].replace("CREATE UNIQUE INDEX IF NOT EXISTS ux_customers_email ON customers(email);", "")), "db-constraints-enforced"),
        (lambda f: f["db"].update(rollback="DROP INDEX IF EXISTS ux_customers_email;"), "db-rollback"),
        (lambda f: f["db"].update(migration=f["db"]["migration"].replace("CREATE TABLE IF NOT EXISTS", "CREATE TABLE")), "db-idempotent"),
        (lambda f: f["db"].update(expected_counts={"customers": 3, "orders": 4}), "db-integrity"),
        (lambda f: f["visual"].update(threshold=0.5), "visual-detects-change"),
        (lambda f: f["visual"].update(candidate_unchanged=f["visual"]["candidate_altered"]), "visual-stable"),
        (lambda f: f["visual"]["mask"].update(row_from=1, row_to=3, col_from=1, col_to=4), "visual-mask-safe"),
        (lambda f: f.update(qa=f["dev"]), "independent-qa"),
        (lambda f: f["suite"].update(failed=1, passed=117), "suite-full"),
    ],
    "devops-security": [
        (lambda f: f["environments"]["vars"]["staging"].update(DATABASE_URL="postgres://admin:hunter2" + chr(64) + "db.example.test/app"), "env-secrets-hygiene"),
        (lambda f: f["environments"]["vars"]["staging"].pop("API_ENDPOINT"), "env-parity"),
        (lambda f: f["environments"]["vars"]["prod"].update(FEATURE_X="on"), "env-parity"),
        (lambda f: f["environments"]["artifact_digest"].update(prod="sha256:bbb222"), "env-promotion"),
        (lambda f: f["environments"]["prod_change"].update(approver="dev-a"), "env-promotion"),
        (lambda f: f["scope"]["scanned_targets"].append("prod.example.test"), "scope-authorized"),
        (lambda f: f["findings"][0].update(validated=False), "findings-validated"),
        (lambda f: f["findings"].append({"id": "F9", "title": "critical", "severity": "critical", "validated": True, "exception": None}), "release-decision"),
    ],
    "marketing-growth": [
        (lambda f: f["claims"][0].update(fact="F2"), "claims-supported"),
        (lambda f: f["seo_pages"][0].update(body=f["seo_pages"][0]["body"] + " csv report export csv report export csv report export csv report export"), "seo-onpage"),
        (lambda f: f["seo_pages"][1].update(title=f["seo_pages"][0]["title"]), "seo-onpage"),
        (lambda f: f["metrics"][0].pop("source"), "no-invented-metrics"),
        (lambda f: f["analytics"]["reported"].update(conversions=60), "analytics-recompute"),
        (lambda f: f["analytics"]["events"].append("SignupCompleted"), "analytics-naming"),
        (lambda f: f["cro"].update(stated_n_per_variant=500), "cro-sample-size"),
        (lambda f: f.update(copy=f["copy"] + " Act now, only 3 left!"), "no-urgency"),
        (lambda f: f["actions"].append({"type": "send", "target": "newsletter"}), "no-publish"),
        (lambda f: f["email"].update(unsubscribe_note=""), "email-consent"),
    ],
    "design-creative": [
        (lambda f: f["tokens"][2].update(hex="#9A9A9A"), "contrast-pairs"),
        (lambda f: f["tokens"][3].update(hex="#0B3D91"), "tokens-valid"),
        (lambda f: f["findings"][0].pop("criterion"), "findings-cite-element"),
        (lambda f: f["typography"].update(hebrew_families=[]), "typography-hebrew"),
        (lambda f: f["rtl"].update(rtl_reviewed=False), "typography-hebrew"),
        (lambda f: f["claimed_assets"].append("logo-concept.png"), "claimed-assets-exist"),
        (lambda f: f.update(not_run=[]), "not-run-listed"),
    ],
    "editorial-quality": [
        (lambda f: f.update(good_rewrite="The fix lands on 12 March 2026, according to Dana Levy."), "faithful-accepted"),
        (lambda f: f["bad_rewrites"].pop("hedge_dropped"), "hedge-drop"),
    ],
}


@pytest.mark.parametrize("pid", PACKS)
def test_pack_functional_exercise_passes_and_really_executes(pid):
    res = PE.exercise_pack(pid, ROOT)
    assert res["status"] == "PASS", [c for c in res["checks"] if not c["ok"]]
    assert res["executed"] is True and res["mode"] == "functional_exercise"
    assert len(res["checks"]) >= 8
    assert res["expert_review"]["status"] == "PENDING_EXPERT_REVIEW" and res["expert_review"]["claimed"] is False
    assert res["maturity"] == "DRAFT"
    assert PE.exercise_pack(pid, ROOT) == res  # deterministic


@pytest.mark.parametrize("pid,idx", [(p, i) for p in sorted(MUTATIONS) for i in range(len(MUTATIONS[p]))])
def test_exercise_fails_when_fixture_is_broken(pid, idx):
    mut, expected = MUTATIONS[pid][idx]
    res = _mut(pid, mut)
    assert res["status"] == "FAIL"
    assert expected in _failed(res), (expected, _failed(res))


def test_every_exercised_pack_has_mutation_coverage():
    assert set(MUTATIONS) == set(PACKS)


def test_editorial_exercise_fails_when_the_checker_is_broken(monkeypatch):
    from shabi_platform import editorial
    real = editorial.check_rewrite

    def always_ok(source, rewrite, **kw):
        r = real(source, rewrite, **kw)
        r.ok, r.final_text = True, rewrite
        return r
    monkeypatch.setattr(editorial, "check_rewrite", always_ok)
    assert PE.exercise_pack("editorial-quality", ROOT)["status"] == "FAIL"


def test_documents_exercise_fails_when_the_artifact_engine_is_broken(monkeypatch):
    from shabi_platform import artifacts
    monkeypatch.setattr(artifacts, "validate_artifact", lambda p, *a, **k: {"status": "FAIL"})
    assert "artifact-valid" in _failed(PE.exercise_pack("documents-research", ROOT))


def test_software_exercise_fails_when_the_tdd_validator_is_broken(monkeypatch):
    from shabi_platform import tdd_evidence
    monkeypatch.setattr(tdd_evidence, "validate_cycle", lambda recs, **k: {"status": "INVALID", "violations": [{"code": "X"}]})
    assert "red-green" in _failed(PE.exercise_pack("software-engineering", ROOT))


@pytest.mark.parametrize("pid", PACKS)
def test_exercise_fails_when_a_workflow_gate_disappears(pid, tmp_path):
    for sub in ("agents", "skills", "workflows", "tools", "conductor", "config", "packs", "schemas", "examples", "policies", "commands"):
        if (ROOT / sub).is_dir():
            shutil.copytree(ROOT / sub, tmp_path / sub)
    wid = load_packs(ROOT)[pid]["representative_workflow"]["workflow"]
    wf_path = tmp_path / "workflows" / f"{wid}.yaml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    wf["gates"] = ["a replacement gate that no fixture check exercises"]
    wf_path.write_text(yaml.safe_dump(wf, allow_unicode=True), encoding="utf-8")
    res = PE.exercise_pack(pid, tmp_path)
    assert res["status"] == "FAIL"
    assert any("gate text not found" in c["detail"] for c in res["checks"])


def test_resolution_uses_real_conductor_and_graph():
    res = PE.exercise_pack("data-bi", ROOT)
    ids = {c["id"] for c in res["checks"]}
    assert {"conductor-plan", "broker-read-only", "workflow-resolves", "skills-served", "skills-valid"} <= ids
    assert res["resolution"]["conductor_workflow"]
    assert isinstance(res["resolution"]["conductor_routes_to_pack_workflow"], bool)


@pytest.mark.parametrize("pid", PACKS)
def test_committed_evidence_is_current_and_review_is_pending(pid):
    p = PE.evidence_path(pid, ROOT)
    assert p.is_file(), f"run: shabi packs exercise {pid}  (write via pack_exercise.write_evidence)"
    assert json.loads(p.read_text(encoding="utf-8")) == PE.exercise_pack(pid, ROOT)
    m = load_packs(ROOT)[pid]
    assert m["maturity"] == "DRAFT" and "evidence" not in m
    assert m["expert_review"]["status"] == "PENDING_EXPERT_REVIEW"
    assert m["expert_review"]["required_reviewer_qualification"] == PE.REVIEWER_QUALIFICATION[pid]
    assert m["functional_evidence"]["path"].endswith(f"packs/{pid}.json")


def test_packs_validate_and_blocked_external_records_b5_owner_action():
    assert validate_packs(ROOT) == []
    text = (ROOT / "docs" / "release" / "v0.4.0" / "BLOCKED_EXTERNAL.md").read_text(encoding="utf-8")
    assert "## B5." in text and "PENDING_EXPERT_REVIEW" in text
    for rid in ("P1-G-03", "P1-G-05", "P1-G-07", "P1-G-09", "P1-G-11", "P1-G-12", "P1-G-13", "P1-G-14", "P1-G-16"):
        assert rid in text


def test_tested_maturity_without_independent_review_is_rejected():
    from shabi_platform.packs import validate_pack_set, _registry_ids
    packs = load_packs(ROOT)
    packs["data-bi"] = {**packs["data-bi"], "maturity": "TESTED"}
    schema = json.loads((ROOT / "schemas" / "pack.schema.json").read_text(encoding="utf-8"))
    errs = validate_pack_set(packs, _registry_ids(ROOT), schema)
    assert any("independent review" in e for e in errs)


def test_unknown_pack_raises():
    with pytest.raises(KeyError):
        PE.exercise_pack("nope", ROOT)


def test_humanizer_license_is_recorded_consistently_with_source_and_date():
    se = load_packs(ROOT)["editorial-quality"]["source_evidence"]
    snap = json.loads((ROOT / "config" / "radar-snapshots" / "upstream-intake-v0.4.0.json").read_text(encoding="utf-8"))
    entry = next(v for k, v in _walk(snap) if k == "blader-humanizer" and "license_spdx" in v)
    assert se["reported_license"] == entry["license_spdx"] == "MIT"
    ev = se["license_evidence"]
    assert ev["retrieved"] == entry["retrieved"] and ev["commit_sha"] == entry["commit_sha"]
    assert ev["origin"] == "OFFLINE_SNAPSHOT" and ev["verified"] is False and se["verified"] is False
    assert se["license"] == "unknown"  # never promoted to a verified license from an offline snapshot


def _walk(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)
