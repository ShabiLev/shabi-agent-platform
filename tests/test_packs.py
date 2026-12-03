"""Deterministic tests for Professional Domain Packs (schema, references, graph, selection, dry-run)."""
from __future__ import annotations

import copy
import json

import pytest

from shabi_platform.packs import (
    _registry_ids,
    load_packs,
    pack_dry_run,
    select_packs,
    validate_pack_set,
    validate_packs,
)
from shabi_platform.registry import platform_root
from shabi_platform.schemas import validate_skill_markdown

ROOT = platform_root()
REQUIRED_PACKS = [
    "software-engineering", "quality-engineering", "data-bi", "devops-security", "product-management",
    "marketing-growth", "documents-research", "design-creative", "business-finance", "customer-success",
    "operations", "ai-learning", "editorial-quality",
]
SCHEMA = json.loads((ROOT / "schemas" / "pack.schema.json").read_text(encoding="utf-8"))
REFS = _registry_ids(ROOT)


@pytest.fixture(scope="module")
def packs():
    return load_packs(ROOT)


def _check(packs_dict):
    return validate_pack_set(packs_dict, REFS, SCHEMA)


def _mini(pid="a", **over):
    m = copy.deepcopy(load_packs(ROOT)["operations"])
    m["id"] = pid
    m.update(over)
    return m


def test_all_required_packs_present(packs):
    assert set(REQUIRED_PACKS) <= set(packs)


@pytest.mark.parametrize("pid", REQUIRED_PACKS)
def test_each_pack_validates(packs, pid):
    assert _check({pid: packs[pid]}) == []


def test_full_validate_packs_clean():
    assert validate_packs(ROOT) == []


@pytest.mark.parametrize("pid", REQUIRED_PACKS)
def test_each_pack_maturity_is_honest_and_license_unverified(packs, pid):
    # W6: maturity is no longer uniformly DRAFT. TESTED is allowed only when every gap is closed (gaps == []);
    # any pack that still lists a gap must remain DRAFT. External-source licenses stay unverified.
    m = packs[pid]
    assert m["maturity"] in ("DRAFT", "TESTED")
    if m["maturity"] == "TESTED":  # TESTED needs empty gaps AND a recorded independent-review evidence list
        assert m["gaps"] == [] and m.get("evidence")
    elif m["gaps"] == []:  # DRAFT with no gaps must say plainly that only structure was validated
        assert any("Structural validation only" in r for r in m["risks"])
    assert m["source_evidence"]["license"] == "unknown" and m["source_evidence"]["verified"] is False


def test_filename_matches_id():
    for path in (ROOT / "packs").glob("*.yaml"):
        assert json.dumps(path.stem) and load_packs(ROOT)[path.stem]["id"] == path.stem


def test_negative_missing_agent_ref():
    assert any("unknown agent" in e for e in _check({"a": _mini(agents=["no-such-agent"])}))


def test_negative_missing_skill_ref():
    assert any("unknown skill" in e for e in _check({"a": _mini(skills=["no-such-skill"])}))


def test_negative_missing_workflow_ref():
    errs = _check({"a": _mini(workflows=["nope"], representative_workflow={"workflow": "nope"})})
    assert any("unknown workflow" in e for e in errs)
    assert any("representative_workflow" in e for e in errs)


def test_negative_unknown_tool():
    assert any("unknown tool" in e for e in _check({"a": _mini(optional_tools=["ghost-tool"])}))


def test_negative_cycle():
    a, b = _mini("a", dependencies=["b"]), _mini("b", dependencies=["a"])
    assert any("cycle" in e for e in _check({"a": a, "b": b}))


def test_negative_unknown_dependency():
    assert any("unknown dependency" in e for e in _check({"a": _mini(dependencies=["zzz"])}))


def test_negative_self_dependency():
    assert any("depends on itself" in e for e in _check({"a": _mini(dependencies=["a"])}))


def test_negative_invalid_maturity():
    assert _check({"a": _mini(maturity="PRODUCTION_PROVEN")})


@pytest.mark.parametrize("field", ["verified_expertise", "auto_execute", "guaranteed_results", "certified"])
def test_negative_fabricated_claim_fields(field):
    assert _check({"a": _mini(**{field: True})})


def test_negative_unverified_source_with_claimed_license():
    m = _mini()
    m["source_evidence"] = {"origin": "somewhere", "license": "MIT", "verified": False, "notes": ""}
    assert any("license 'unknown'" in e for e in _check({"a": m}))


def test_negative_dry_run_false_rejected():
    assert _check({"a": _mini(representative_workflow={"dry_run": False, "plan": ["one", "two"]})})


def test_negative_missing_required_field():
    m = _mini()
    del m["risks"]
    assert _check({"a": m})


def test_negative_auto_publish_true_rejected():
    m = _mini()
    m["permissions"]["auto_publish"] = True
    assert _check({"a": m})


def test_removal_independence_real_packs(packs):
    for removed in packs:
        remaining = {k: v for k, v in packs.items() if k != removed}
        assert _check(remaining) == [], f"removing {removed} breaks others"


def test_removal_independence_detects_hard_dependency():
    a, b = _mini("a"), _mini("b", dependencies=["a"])
    assert any("independence" in e for e in _check({"a": a, "b": b}))


def test_real_packs_have_no_hard_dependencies(packs):
    assert all(m["dependencies"] == [] for m in packs.values())


def test_select_by_trigger_tags():
    assert "data-bi" in select_packs(["sql"], ROOT)
    assert "customer-success" in select_packs(["support"], ROOT)
    assert select_packs(["zz-no-such-tag"], ROOT) == []


def test_select_is_deterministic_and_ranked():
    first = select_packs(["metabase", "sql", "reporting"], ROOT)
    assert first == select_packs(["reporting", "sql", "metabase"], ROOT)
    assert first[0] == "data-bi"


def test_select_case_insensitive():
    assert "marketing-growth" in select_packs(["SEO"], ROOT)


def test_dry_run_never_claims_execution(packs):
    for pid in packs:
        plan = pack_dry_run(pid, ROOT)
        assert plan["executed"] is False and plan["mode"] == "dry_run"
        assert "plan only" in plan["statement"] and plan["steps"]
        assert plan == pack_dry_run(pid, ROOT)


def test_dry_run_uses_workflow_steps():
    # W6: the software-engineering representative workflow is now the requirements-to-tdd workflow.
    plan = pack_dry_run("software-engineering", ROOT)
    assert plan["plan_source"] == "workflow:requirements-to-tdd"


def test_dry_run_unknown_pack():
    with pytest.raises(KeyError):
        pack_dry_run("nope", ROOT)


def test_data_bi_read_only(packs):
    assert packs["data-bi"]["permissions"]["write_access"] == "read-only"


def test_business_finance_no_transactions(packs):
    assert packs["business-finance"]["permissions"]["financial_transactions"] is False


def test_marketing_no_auto_publish(packs):
    p = packs["marketing-growth"]["permissions"]
    assert p["auto_publish"] is False and p["auto_send"] is False


def test_customer_success_send_requires_approval(packs):
    p = packs["customer-success"]["permissions"]
    assert p["auto_send"] is False and p["send_requires_explicit_approval"] is True


def test_all_packs_never_auto_send_or_transact(packs):
    for m in packs.values():
        p = m["permissions"]
        assert p["auto_send"] is False and p["auto_publish"] is False and p["financial_transactions"] is False
        assert p["authorized_targets_only"] is True


def test_quality_engineering_retains_independent_review(packs):
    assert packs["quality-engineering"]["permissions"]["independent_review_required"] is True


def test_marketing_source_not_blanket_installed(packs):
    src = packs["marketing-growth"]["source_evidence"]
    assert "marketingskills" in src["origin"] and src["verified"] is False


def test_draft_packs_declare_gaps_and_tested_packs_have_none(packs):
    # W6: replaces the old "packs without skills" test; marketing, customer-success and editorial now have real workflows.
    for pid, m in packs.items():
        if m["maturity"] == "DRAFT":
            assert m["gaps"] or any("Structural validation only" in r for r in m["risks"]), pid
        else:
            assert m["gaps"] == [] and "workflow" in m["representative_workflow"], pid


def test_editorial_skill_registered_referenced_and_valid(packs):
    # W6: the editorial skill is now registered and referenced (it was authored-but-unregistered before).
    text = (ROOT / "skills" / "communication-editorial-quality" / "SKILL.md").read_text(encoding="utf-8")
    assert validate_skill_markdown("communication-editorial-quality", text) == []
    assert "communication-editorial-quality" in REFS["skills"]
    assert "communication-editorial-quality" in packs["editorial-quality"]["skills"]
    assert not any("NOT registered" in g for g in packs["editorial-quality"]["gaps"])


def test_editorial_skill_preserves_fidelity_rules_and_no_bypass():
    text = (ROOT / "skills" / "communication-editorial-quality" / "SKILL.md").read_text(encoding="utf-8")
    low = text.lower()
    for needle in ("numbers", "quotation", "identifier", "right-to-left", "safe fallback", "hebrew"):
        assert needle in low
    assert "not promised" in low or "no such outcome is promised" in low


def test_tested_maturity_requires_empty_gaps_and_independent_review_evidence():
    ok = {"kind": "independent-review", "reviewer": "reviewer-x", "ref": "review-1", "date": "2026-11-28"}
    assert any("evidence" in e for e in _check({"a": _mini(maturity="TESTED")}))
    assert any("empty gaps" in e for e in _check({"a": _mini(maturity="TESTED", gaps=["some real gap"], evidence=[ok])}))
    assert _check({"a": _mini(maturity="TESTED", evidence=[ok])}) == []
    assert _check({"a": _mini(maturity="TESTED", evidence=[{"kind": "self", "reviewer": "me", "ref": "x", "date": "2026"}])})


# ---- P1-G-01: `tests` and `triggers` are enforced; P1-G-02: load/remove; P1-G-15: one implementation per capability
from shabi_platform.packs import dependency_closure, load_pack, remove_pack


@pytest.mark.parametrize("field", ["tests", "triggers"])
def test_negative_missing_tests_or_triggers_field(field):
    m = _mini()
    del m[field]
    assert any(field in e for e in _check({"a": m}))


def test_negative_empty_triggers_and_bad_tests_entries():
    assert _check({"a": _mini(triggers={"tags": []})})
    assert _check({"a": _mini(tests=[])})
    assert _check({"a": _mini(tests=["scripts/run.sh"])})


def test_declared_test_files_exist_in_the_repository(packs):
    """Checked here (a source checkout), not in validate_packs: installed packages and factory sandboxes ship no tests/ directory."""
    for pid, m in packs.items():
        assert m["tests"], pid
        for rel in m["tests"]:
            assert (ROOT / rel).is_file(), (pid, rel)


def _chain_packs():
    c = _mini("c")
    b = _mini("b", dependencies=["c"])
    a = _mini("a", dependencies=["b"])
    solo = _mini("solo")
    return {"a": a, "b": b, "c": c, "solo": solo}


def test_load_pulls_only_declared_dependencies_dependencies_first():
    assert dependency_closure("a", _chain_packs()) == ["c", "b", "a"]
    assert dependency_closure("solo", _chain_packs()) == ["solo"]
    assert load_pack("operations")["loaded"] == ["operations"]  # real pack: no hard deps, nothing else pulled
    with pytest.raises(KeyError):
        dependency_closure("nope", _chain_packs())


def test_load_rejects_cycle_and_unknown_dependency():
    cyc = {"a": _mini("a", dependencies=["b"]), "b": _mini("b", dependencies=["a"])}
    with pytest.raises(ValueError, match="cycle"):
        dependency_closure("a", cyc)
    with pytest.raises(KeyError):
        dependency_closure("a", {"a": _mini("a", dependencies=["ghost"])})


def test_remove_one_pack_leaves_the_others_valid(packs):
    for pid in packs:
        res = remove_pack(pid, packs, REFS, SCHEMA)
        assert res["valid"] is True and pid not in res["remaining"] and len(res["remaining"]) == len(packs) - 1, (pid, res["errors"])
    assert len(packs) == 13  # removal is pure: nothing was mutated


def test_remove_reports_a_dependent_instead_of_leaving_it_broken():
    res = remove_pack("c", _chain_packs(), REFS, SCHEMA)
    assert res["valid"] is False and any("unknown dependency 'c'" in e for e in res["errors"])


def test_skill_in_two_packs_resolves_to_one_registry_entry(packs):
    from collections import Counter
    use = Counter(s for m in packs.values() for s in m["skills"])
    shared = sorted(s for s, n in use.items() if n > 1)
    assert shared, "expected at least one skill shared by two packs"
    registry_ids = [e if isinstance(e, str) else e["id"]
                    for e in __import__("yaml").safe_load((ROOT / "skills" / "registry.yaml").read_text(encoding="utf-8"))["skills"]]
    for s in shared:
        assert registry_ids.count(s) == 1, s


def test_duplicate_registry_entry_is_an_error(tmp_path):
    import shutil
    for sub in ("packs", "schemas", "agents", "skills", "workflows", "tools"):
        shutil.copytree(ROOT / sub, tmp_path / sub, ignore=shutil.ignore_patterns("__pycache__"))
    reg = tmp_path / "skills" / "registry.yaml"
    data = __import__("yaml").safe_load(reg.read_text(encoding="utf-8"))
    data["skills"].append(data["skills"][0])
    reg.write_text(__import__("yaml").safe_dump(data), encoding="utf-8")
    (tmp_path / "tests").mkdir()
    for rel in ("test_packs.py", "test_pack_functional.py"):
        (tmp_path / "tests" / rel).write_text("", encoding="utf-8")
    assert any("duplicate id" in e for e in validate_packs(tmp_path))


@pytest.mark.parametrize("pid,needle", [
    ("marketing-growth", "SEO"), ("documents-research", "Visual rendering"), ("design-creative", "brand"),
])
def test_known_capability_gaps_are_declared_not_claimed(packs, pid, needle):
    """P1-G-08/09/10: the pack stays DRAFT and lists the capability it cannot back as a declared gap. (P1-G-04/06 closed: the
    database/UI-visual and environment-management skills exist; see test_pack_functional.GAP_CLOSED.)"""
    assert packs[pid]["maturity"] == "DRAFT"
    assert any(needle.casefold() in g.casefold() for g in packs[pid]["gaps"]), packs[pid]["gaps"]
