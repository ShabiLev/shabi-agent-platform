"""Cost ledger and budget-pressure policy (spec P): declared-or-UNKNOWN, native vs estimate, observed-usage recalculation,
mandatory gates never dropped, no purchase / provider switch."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest

from shabi_platform.observability import ledger_cost as lc


@pytest.fixture
def home(tmp_path):
    return tmp_path / "obs"


def test_capabilities_default_to_unknown():
    rec = lc.capability_record()
    assert all(rec[f] == lc.UNKNOWN for f in lc.CAPABILITY_FIELDS)
    rec = lc.capability_record(model="m1", quota_remaining_tokens=5000, quota_reset="UNKNOWN")
    assert rec["model"] == "m1" and rec["quota_remaining_tokens"] == 5000 and rec["quota_reset"] == lc.UNKNOWN and rec["speed"] == lc.UNKNOWN


@pytest.mark.parametrize("bad", [{"quota_remaining_tokens": -1}, {"quota_remaining_tokens": True}, {"credits_usd": "lots"},
                                 {"model": "sk-" + "a" * 20}, {"model": "C:/" "Users/x/.aws/credentials"}, {"bogus": 1}])
def test_capability_rejects_bad_or_credential_like_values(bad):
    with pytest.raises(lc.CostLedgerError):
        lc.capability_record(**bad)


def test_usage_record_requires_source_and_observation():
    with pytest.raises(lc.CostLedgerError):
        lc.usage_record(source="guess", input_uncached_tokens=1)
    with pytest.raises(lc.CostLedgerError):
        lc.usage_record(source="native")
    r = lc.usage_record(source="native", model="m", input_uncached_tokens=10, input_cached_tokens=90, output_tokens=5, retries=1)
    assert r["input_cached_tokens"] == 90 and r["wall_clock_ms"] == lc.UNKNOWN and r["label"] == "native-declared"
    assert lc.usage_record(source="estimate", output_tokens=1)["label"] == "offline-fixture"


def test_roundtrip_and_native_estimate_never_mixed(home):
    lc.append(lc.capability_record(model="m", quota_remaining_tokens=1000), home)
    lc.append(lc.usage_record(source="native", model="m", input_uncached_tokens=100, input_cached_tokens=400, output_tokens=50, units_completed=1), home)
    lc.append(lc.usage_record(source="estimate", model="m", input_uncached_tokens=7777), home)
    s = lc.summarize(lc.read(home))
    assert s["usage"]["native"]["input_uncached_tokens"]["value"] == 100 and s["usage"]["native"]["input_cached_tokens"]["value"] == 400
    assert s["usage"]["estimate"]["input_uncached_tokens"]["value"] == 7777
    assert s["usage"]["native"]["cost_usd"]["value"] == lc.UNKNOWN
    assert s["by_model"]["m"]["native_tokens"] == 550 and s["by_model"]["m"]["estimated_tokens"] == 7777
    assert s["capabilities"]["quota_remaining_tokens"] == 1000


def test_garbled_ledger_line_is_skipped_not_guessed(home):
    lc.append(lc.usage_record(source="native", output_tokens=3), home)
    with open(lc.ledger_path(home), "ab") as fh:
        fh.write(b"{not json\n")
    assert len(lc.read(home)) == 1


def test_recalculate_uses_observed_usage_not_a_guess():
    assert lc.recalculate([], remaining_units=5)["status"] == lc.UNKNOWN
    rows = [lc.usage_record(source="native", input_uncached_tokens=900, output_tokens=100, units_completed=2),
            lc.usage_record(source="estimate", input_uncached_tokens=10**6, units_completed=1)]
    r = lc.recalculate(rows, remaining_units=3)
    assert r["basis"] == "native" and r["per_unit_tokens"] == 500 and r["projected_remaining_tokens"] == 1500 and r["confidence"] == "LOW"
    # more observation changes the projection (it is data-driven)
    rows.append(lc.usage_record(source="native", input_uncached_tokens=4000, units_completed=2))
    assert lc.recalculate(rows, remaining_units=3)["projected_remaining_tokens"] > 1500
    est_only = lc.recalculate([lc.usage_record(source="estimate", output_tokens=100, units_completed=1)], remaining_units=2)
    assert est_only["basis"] == "estimate" and "estimate" in est_only["caveat"]
    with pytest.raises(lc.CostLedgerError):
        lc.recalculate([], remaining_units=-1)


def test_pressure_unknown_never_assumes():
    r = lc.budget_pressure(quota_remaining_tokens=None, projected_remaining_tokens=100)
    assert r["status"] == "UNKNOWN" and [a["action"] for a in r["actions"]] == ["record_unknowns"]


def test_pressure_ok_tight_exhausted_and_invariants():
    ok = lc.budget_pressure(quota_remaining_tokens=10000, projected_remaining_tokens=1000)
    assert ok["status"] == "OK" and ok["actions"] == []
    tight = lc.budget_pressure(quota_remaining_tokens=1000, projected_remaining_tokens=850, parallelism=2, context_tokens=10000,
                               current_tier="big", approved_cheaper_tiers=["small"], requested_reductions=["tests", "REVIEW", "context"])
    acts = {a["action"]: a for a in tight["actions"]}
    assert tight["status"] == "TIGHT" and acts["reduce_parallelism"]["to"] == 1 and acts["reduce_context"]["to"] == 5000
    assert acts["advise_cheaper_approved_tier"]["to"] == "small"
    assert [r["requested"] for r in tight["refused_reductions"]] == ["tests", "REVIEW"]
    ex = lc.budget_pressure(quota_remaining_tokens=100, projected_remaining_tokens=100)
    assert ex["status"] == "EXHAUSTED" and "request_operator_decision" in [a["action"] for a in ex["actions"]]
    zero = lc.budget_pressure(quota_remaining_tokens=0, projected_remaining_tokens=5)
    assert zero["status"] == "EXHAUSTED" and zero["ratio"] == "inf"
    for r in (ok, tight, ex, zero):
        assert r["purchase"] == "NEVER" and r["provider_switch"] == "NEVER" and set(r["mandatory"].values()) == {"KEPT"}
        text = json.dumps(r).lower()
        assert "buy" not in text and "upgrade" not in text and "switch_provider" not in text


def test_no_cheaper_tier_declared_means_no_model_change():
    r = lc.budget_pressure(quota_remaining_tokens=100, projected_remaining_tokens=90)
    assert "no_approved_cheaper_tier" in [a["action"] for a in r["actions"]]
    assert "advise_cheaper_approved_tier" not in [a["action"] for a in r["actions"]]


def test_parallelism_never_below_minimum():
    r = lc.budget_pressure(quota_remaining_tokens=100, projected_remaining_tokens=90, parallelism=1)
    assert [a for a in r["actions"] if a["action"] == "reduce_parallelism"][0]["to"] == 1


def test_module_never_reads_auth_files(monkeypatch, home):
    opened = []
    real_open = open

    def spy(file, *a, **k):
        opened.append(str(file))
        return real_open(file, *a, **k)

    monkeypatch.setattr("builtins.open", spy)
    lc.append(lc.capability_record(model="m"), home)
    lc.read(home)
    assert all("cost-ledger.jsonl" in p for p in opened)


def test_cli_add_show_recalc_pressure(home, capsys):
    from shabi_platform import cli
    p = cli.build_parser()

    def run(*argv):
        args = p.parse_args(["cost-ledger", *argv, "--home", str(home)])
        rc = args.func(args)
        return rc, capsys.readouterr().out

    assert run("add", "--capabilities", "--model", "m", "--quota-remaining", "1000")[0] == 0
    assert run("add", "--source", "native", "--input-uncached", "300", "--output", "100", "--units-completed", "2")[0] == 0
    rc, out = run("add", "--output", "5")  # no --source
    assert rc == 1 and "REFUSED" in out
    rc, out = run("show")
    assert json.loads(out)["usage"]["native"]["output_tokens"]["value"] == 100
    rc, out = run("recalc", "--remaining-units", "5")
    assert json.loads(out)["projected_remaining_tokens"] == 1000
    rc, out = run("pressure", "--remaining-units", "5", "--reduce", "tests")
    res = json.loads(out)
    assert res["status"] == "TIGHT" or res["status"] == "EXHAUSTED"
    assert res["refused_reductions"][0]["requested"] == "tests"
