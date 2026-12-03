"""Round 7: 'no registry copies' enforcement (W0-R2-4 / P1-A-02) and the root-cause-analysis skill contract (D3-01)."""
import re
import subprocess
from pathlib import Path

import pytest

from shabi_platform.engineering import debugging as dbg

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_DIRS = ("tools", "skills", "agents", "workflows", "hooks", "policies", "adapters", "commands", "evals", "learning",
                 "runtime", "security", "verification")
# registry.yaml files that legitimately exist (platform root registries and two declared sub-registries)
ALLOWED_SUB_REGISTRIES = {"evals/baselines/registry.yaml", "commands/projects/registry.yaml"}
CONSUMER_ALLOWED = {"project.yaml", "conventions.yaml", "risks.yaml", "overrides.yaml"}


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def test_registry_files_exist_only_at_the_platform_root():
    stray = []
    for f in tracked():
        if f.endswith(("/registry.yaml", "/registry.yml")) or f in ("registry.yaml", "registry.yml"):
            top = f.split("/")[0]
            ok = (f.count("/") == 1 and top in REGISTRY_DIRS) or f in ALLOWED_SUB_REGISTRIES
            if not ok:
                stray.append(f)
    assert stray == [], f"registry copies found outside the platform root: {stray}"


def test_capability_definitions_live_only_in_their_platform_root_directories():
    # tools/*.yaml, skills/*/SKILL.md, agents/*, workflows/* exist only at the root (generated/ holds declared adapter exports)
    stray = []
    for f in tracked():
        parts = f.split("/")
        if parts[0] in ("generated", "docs", "tests", ".github"):
            continue
        for d in ("tools", "skills", "agents", "workflows"):
            if d in parts[1:]:
                stray.append(f)
    assert stray == [], f"capability definitions duplicated outside the platform root: {stray}"


def test_consumer_projects_hold_only_shabi_project_files():
    bad = []
    seen = 0
    for f in tracked():
        parts = f.split("/")
        if ".shabi" in parts:
            seen += 1
            rest = parts[parts.index(".shabi") + 1:]
            if len(rest) != 1 or rest[0] not in CONSUMER_ALLOWED:
                bad.append(f)
    assert seen, "expected example consumer projects with .shabi/project.yaml"
    assert bad == [], f".shabi may hold only {sorted(CONSUMER_ALLOWED)}: {bad}"


def test_consumer_example_projects_contain_no_registry_or_capability_copies():
    for proj in (ROOT / "examples").iterdir():
        if not proj.is_dir():
            continue
        names = {p.name for p in proj.rglob("*") if p.is_file()}
        assert "registry.yaml" not in names, proj
        assert not any(p.name == "SKILL.md" for p in proj.rglob("SKILL.md")), proj


# ------------------------------------------------------------------ D3-01: root-cause-analysis skill contract

SKILL = (ROOT / "skills" / "root-cause-analysis" / "SKILL.md").read_text(encoding="utf-8")

# (element, phrases that must appear in the skill, mutation that the validator must reject, violation code)
ELEMENTS = [
    ("reproduce/trace", [r"reproduce", r"trace"], lambda r: r["reproduction"].update(steps=[]), "NO_REPRODUCTION"),
    ("hypothesis/falsification", [r"hypothes", r"falsif"], lambda r: r["hypotheses"][0].pop("falsification"), "UNFALSIFIED_HYPOTHESIS"),
    ("layer-by-layer input/output evidence", [r"layer", r"input AND output"], lambda r: r.update(trace=r["trace"][:1]), "NO_TRACE"),
    ("scope of impact", [r"scope of impact|impact scope"], lambda r: r.update(impact={"files": [], "consumers": [], "summary": ""}), "NO_IMPACT"),
    ("regression test", [r"regression test", r"RED", r"GREEN"], lambda r: r["regression_test"].pop("red_evidence_ref"), "NO_REGRESSION_TEST"),
    ("escalation after repeated failed fixes", [r"failed fix", r"[Ee]scalat"],
     lambda r: r.update(attempts=[{"id": f"A{i}", "kind": "fix", "hypothesis_id": "H2", "outcome": "fail", "evidence_ref": f"ev/f{i}"}
                                  for i in range(3)]), "ESCALATION_REQUIRED"),
]


def good_record():
    from test_engineering_debugging import good_record as g
    return g()


@pytest.mark.parametrize("element,phrases,mutate,code", ELEMENTS, ids=[e[0] for e in ELEMENTS])
def test_skill_states_each_required_element_and_the_validator_enforces_it(element, phrases, mutate, code):
    for phrase in phrases:
        assert re.search(phrase, SKILL), f"skill does not mention {element!r} ({phrase})"
    record = good_record()
    assert dbg.validate_record(record)["status"] == dbg.VALID
    mutate(record)
    res = dbg.validate_record(record)
    assert res["status"] != dbg.VALID and code in {v["code"] for v in res["violations"]}, (element, res["violations"])


def test_skill_forbids_speculative_production_edits_and_the_validator_rejects_them():
    assert re.search(r"(?i)speculative (production )?edit", SKILL) and "WITHOUT speculative edits to production" in SKILL
    record = good_record()
    record["hypotheses"][0]["falsification"]["kind"] = "production-edit"
    assert "SPECULATIVE_PRODUCTION_EDIT" in {v["code"] for v in dbg.validate_record(record)["violations"]}


def test_skill_requires_at_least_two_layers_and_two_hypotheses():
    assert re.search(r"[Aa]t least two layers", SKILL) and re.search(r"at least two competing hypotheses", SKILL)
