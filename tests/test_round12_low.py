"""Round 12 LOW findings: risk normalisation in the source-verification gate, checkpoint handoff suffix, more destructive-git forms (ADVISORY)."""
import pytest

from shabi_platform import context_policy as cp
from shabi_platform import plan_lifecycle as pl
from shabi_platform.engineering import checkpoint as ck
from shabi_platform.engineering import gitcmd

CLAIM = {"kind": "calls", "source_file": "missing.py", "source_line": 1, "target_symbol": "f"}


@pytest.mark.parametrize("risk", ["high", "HIGH", " High ", "critical", "Critical", "bogus", None, 5])
def test_unverified_index_claim_blocks_for_high_unknown_or_missing_risk(tmp_path, risk):
    task = {"id": "t", "index_claims": [CLAIM]}
    if risk is not None:
        task["risk"] = risk
    assert pl.index_claim_problems(str(tmp_path), task), risk


@pytest.mark.parametrize("risk", ["low", "LOW", " Medium "])
def test_low_medium_risk_any_case_is_not_gated(tmp_path, risk):
    assert pl.index_claim_problems(str(tmp_path), {"id": "t", "risk": risk, "index_claims": [CLAIM]}) == []


def test_risk_rule_matches_context_policy():
    for r in ("low", "LOW", "Medium", "high", "HIGH", "x", None, 3):
        assert cp.normalize_risk(r) in cp.RISK_VALUES
        assert (cp.source_verification_gate(r, [], {})["required"]) == (cp.normalize_risk(r) == "high")


def test_write_handoff_requires_json_suffix(tmp_path):
    p = tmp_path / "checkpoint.txt"
    p.write_text("{}", encoding="utf-8")
    with pytest.raises(ck.CheckpointError, match="json"):
        ck.write_handoff(p)


@pytest.mark.parametrize("cmd", [
    "git -c alias.x=!rm\\ -rf\\ . x", "git config alias.nuke '!rm -rf .'", "git reset --keep HEAD~1", "git rebase -i HEAD~3", "git rebase --root",
    "git branch -m a b", "git branch --move a b",
    "git submodule deinit -f x", "git submodule deinit --all", "git update-index --force-remove f", "git replace -d abc", "git prune",
])
def test_more_destructive_forms_are_reported(cmd):
    assert gitcmd.destructive_reason(cmd), cmd


@pytest.mark.parametrize("cmd", ["git stash", "git stash push f.txt", "git rebase main", "git config user.name x", "git prune -n", "git submodule update"])
def test_neighbouring_safe_forms_stay_allowed(cmd):
    assert gitcmd.destructive_reason(cmd) is None, cmd
