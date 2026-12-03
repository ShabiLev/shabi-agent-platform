"""P2-10-02: a usage record with no source field must never be treated as native."""
from __future__ import annotations

import json

import pytest

from shabi_platform.observability import ledger_cost as lc
from shabi_platform.observability import tokens as tk


def test_token_record_without_source_is_unavailable_not_native():
    r = tk.normalize_record({"input_tokens": 100, "output_tokens": 50, "model": "m1"})
    assert r["source"] == "unavailable" and r["input_tokens"] is None and r["output_tokens"] is None
    assert "never as native" in r["source_note"]
    assert tk.normalize_record({"input_tokens": 1, "source": None})["source"] == "unavailable"


def test_explicit_sources_are_unchanged_and_default_can_be_vouched_for():
    assert tk.normalize_record({"source": "native", "output_tokens": 3})["source"] == "native"
    assert tk.normalize_record({"source": "estimate", "input_tokens": 3})["source"] == "estimate"
    vouched = tk.normalize_record({"output_tokens": 3}, default_source="native")
    assert vouched["source"] == "native" and "source_note" in vouched


def test_report_does_not_count_sourceless_rows_as_native():
    recs = [tk.normalize_record({"input_tokens": 999, "output_tokens": 1}), tk.normalize_record({"source": "native", "output_tokens": 4})]
    rep = tk.build_report(recs, "model")
    groups = rep["aggregation"]["groups"]
    native_out = sum(sec["native"]["metrics"]["output_tokens"]["value"] for sec in groups.values()
                     if isinstance(sec["native"]["metrics"]["output_tokens"]["value"], int))
    native_in = [sec["native"]["metrics"]["input_tokens"]["value"] for sec in groups.values()]
    assert native_out == 4 and all(v == "UNAVAILABLE" for v in native_in)  # the 999 input tokens are not native
    assert sum(sec["unavailable"]["records"] for sec in groups.values()) == 1


def test_ledger_append_of_sourceless_record_stores_unavailable(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([{"input_tokens": 5, "output_tokens": 5, "record_id": "nosrc"}])
    rows = led.read()["records"]
    assert rows[0]["source"] == "unavailable" and rows[0]["output_tokens"] is None


def test_cost_ledger_summary_reports_sourceless_rows_as_unknown_not_native():
    rows = [{"kind": "usage", "model": "m", "input_uncached_tokens": 1000, "output_tokens": 200},  # no source field
            lc.usage_record(source="native", model="m", input_uncached_tokens=10, output_tokens=2)]
    s = lc.summarize(rows)
    assert s["usage"]["unknown"]["records"] == 1
    assert s["usage"]["native"]["records"] == 1 and s["usage"]["native"]["input_uncached_tokens"]["value"] == 10
    g = s["by_model"]["m"]
    assert g["native_tokens"] == 12 and g["unknown_source_tokens"] == 1200 and g["estimated_tokens"] == 0


def test_recalculate_ignores_sourceless_rows_for_native_basis():
    rows = [{"kind": "usage", "model": "m", "input_uncached_tokens": 10**6, "units_completed": 1},
            lc.usage_record(source="native", model="m", input_uncached_tokens=1000, output_tokens=200, units_completed=2)]
    res = lc.recalculate(rows, remaining_units=4)
    assert res["basis"] == "native" and res["projected_remaining_tokens"] == 2400


def test_usage_record_still_requires_an_explicit_source():
    with pytest.raises(lc.CostLedgerError):
        lc.usage_record(source="", model="m")
    with pytest.raises(TypeError):
        lc.usage_record(model="m")  # type: ignore[call-arg]
    json.dumps(lc.usage_record(source="estimate", model="m", input_uncached_tokens=1))
