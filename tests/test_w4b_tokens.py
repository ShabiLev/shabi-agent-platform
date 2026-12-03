"""W4b token observability: records, aggregation, ledger, local ingest adapters, Mission Control feed."""
import json
import os

import pytest

from shabi_platform.observability import tokens as tk


def native(**kw):
    base = {"source": "native", "input_tokens": 10, "cached_input_tokens": 5, "output_tokens": 7}
    base.update(kw)
    return base


# ------------------------------------------------------------------ estimator

@pytest.mark.parametrize("text,expected", [("", 0), ("a", 1), ("abcd", 1), ("abcde", 2), ("x" * 400, 100)])
def test_estimator_chars_over_four(text, expected):
    r = tk.estimate_tokens(text)
    assert r["tokens"] == expected and r["source"] == "estimate" and r["method"] == "chars/4"


def test_estimator_rejects_non_text():
    with pytest.raises(tk.TokenError):
        tk.estimate_tokens(123)


def test_estimator_unknown_method():
    with pytest.raises(tk.TokenError):
        tk.estimate_tokens("x", method="nope")


def test_estimator_pluggable_and_still_labelled_estimate():
    tk.register_estimator("words-test", lambda t: len(t.split()))
    r = tk.estimate_tokens("a b c", "words-test")
    assert r["tokens"] == 3 and r["source"] == "estimate"


@pytest.mark.parametrize("bad", ["", "chars4", None])
def test_register_estimator_refuses_bad_names(bad):
    with pytest.raises(tk.TokenError):
        tk.register_estimator(bad, lambda t: 1)


def test_pluggable_estimator_returning_garbage_is_rejected():
    tk.register_estimator("garbage-test", lambda t: -1)
    with pytest.raises(tk.TokenError):
        tk.estimate_tokens("x", "garbage-test")


def test_estimate_bytes():
    assert tk.estimate_bytes(0) == 0 and tk.estimate_bytes(9) == 3 and tk.estimate_bytes(-5) == 0


# --------------------------------------------------------------- normalization

def test_normalize_keeps_unavailable_as_none_not_zero():
    r = tk.normalize_record({"source": "native", "output_tokens": 3})
    assert r["input_tokens"] is None and r["cached_input_tokens"] is None and r["output_tokens"] == 3


def test_normalize_unavailable_source_drops_numbers():
    r = tk.normalize_record({"source": "unavailable", "input_tokens": 99})
    assert all(r[m] is None for m in tk.ALL_METRICS)


@pytest.mark.parametrize("field,value", [("input_tokens", -1), ("input_tokens", 1.5), ("output_tokens", True),
                                         ("cached_input_tokens", "7"), ("cost_usd", -0.1), ("latency_ms", float("nan"))])
def test_normalize_rejects_invalid_numbers(field, value):
    with pytest.raises(tk.TokenError):
        tk.normalize_record(native(**{field: value}))


def test_normalize_reasoning_is_subset_of_output():
    with pytest.raises(tk.TokenError):
        tk.normalize_record(native(reasoning_tokens=8))
    assert tk.normalize_record(native(reasoning_tokens=7))["reasoning_tokens"] == 7


def test_normalize_unknown_source_and_empty_native():
    with pytest.raises(tk.TokenError):
        tk.normalize_record({"source": "guess", "input_tokens": 1})
    with pytest.raises(tk.TokenError):
        tk.normalize_record({"source": "native"})
    with pytest.raises(tk.TokenError):
        tk.normalize_record("not a mapping")


def test_normalize_drops_prompt_and_unknown_keys():
    r = tk.normalize_record(native(prompt="my secret prompt", completion="text", message={"content": "x"}))
    assert "prompt" not in r and "completion" not in r and "my secret prompt" not in json.dumps(r)


def test_normalize_hashes_unsafe_identifiers():
    r = tk.normalize_record(native(agent="someone@example.com", session_id="has spaces here"))
    assert r["agent"].startswith("h:") and r["session_id"].startswith("h:")
    assert "example.com" not in json.dumps(r)


def test_normalize_record_id_is_stable_for_same_content():
    a = tk.normalize_record(native(ts="2026-01-01T00:00:00Z"))
    b = tk.normalize_record(native(ts="2026-02-02T00:00:00Z"))
    assert a["record_id"] == b["record_id"]


def test_normalize_bad_timestamp_replaced_with_now():
    assert tk.normalize_record(native(ts="yesterday"))["ts"].endswith("Z")


# ------------------------------------------------------------- converters

def test_anthropic_usage_classes_are_disjoint():
    r = tk.from_anthropic_usage({"input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 50, "output_tokens": 9})
    assert (r["input_tokens"], r["cached_input_tokens"], r["cache_write_tokens"], r["output_tokens"]) == (2, 100, 50, 9)
    assert tk.total_tokens(r)["value"] == 161


def test_openai_usage_subtracts_cached_from_input():
    r = tk.from_openai_usage({"input_tokens": 14679, "cached_input_tokens": 2432, "output_tokens": 76, "reasoning_output_tokens": 35})
    assert r["input_tokens"] == 12247 and r["cached_input_tokens"] == 2432 and r["reasoning_tokens"] == 35
    assert tk.total_tokens(r)["value"] == 14679 + 76  # equals provider total: no double counting of reasoning


def test_openai_usage_details_variant():
    r = tk.from_openai_usage({"input_tokens": 10, "input_tokens_details": {"cached_tokens": 4}, "output_tokens": 5,
                              "output_tokens_details": {"reasoning_tokens": 2}})
    assert r["input_tokens"] == 6 and r["cached_input_tokens"] == 4 and r["reasoning_tokens"] == 2


def test_openai_cached_cannot_exceed_input():
    with pytest.raises(tk.TokenError):
        tk.from_openai_usage({"input_tokens": 3, "cached_input_tokens": 9, "output_tokens": 1})


def test_total_tokens_unavailable_when_core_missing():
    t = tk.total_tokens(tk.normalize_record({"source": "native", "output_tokens": 4}))
    assert t["value"] == tk.UNAVAILABLE and t["missing"] == ["input_tokens"]


def test_total_tokens_flags_incomplete_not_zero_fill():
    t = tk.total_tokens(tk.normalize_record({"source": "native", "input_tokens": 3, "output_tokens": 4}))
    assert t["value"] == 7 and t["complete"] is False and set(t["missing"]) == {"cached_input_tokens", "cache_write_tokens"}


def test_reasoning_never_added_to_total():
    a = tk.total_tokens(tk.normalize_record(native(reasoning_tokens=0)))
    b = tk.total_tokens(tk.normalize_record(native(reasoning_tokens=7)))
    assert a["value"] == b["value"]


# ------------------------------------------------------------------ aggregation

def _recs():
    return [tk.normalize_record(r) for r in [
        native(task_id="t1", agent="a1", record_id="r1"),
        native(task_id="t1", agent="a2", record_id="r2", input_tokens=1),
        native(task_id="t2", agent="a1", record_id="r3"),
        {"source": "estimate", "task_id": "t1", "input_tokens": 1000, "record_id": "e1"},
        {"source": "unavailable", "task_id": "t2", "record_id": "u1"},
    ]]


def test_aggregate_native_and_estimate_never_mixed():
    g = tk.aggregate(_recs())["groups"]["all"]
    assert g["native"]["metrics"]["input_tokens"]["value"] == 21
    assert g["estimate"]["metrics"]["input_tokens"]["value"] == 1000
    assert "ESTIMATE" in g["estimate"]["label"]


@pytest.mark.parametrize("by,keys", [("task_id", {"t1", "t2"}), ("agent", {"a1", "a2", "(none)"})])
def test_aggregate_group_by(by, keys):
    assert set(tk.aggregate(_recs(), by)["groups"]) == keys


def test_aggregate_rejects_bad_group():
    with pytest.raises(tk.TokenError):
        tk.aggregate([], "prompt")


def test_aggregate_missing_metric_reports_unavailable():
    g = tk.aggregate(_recs())["groups"]["all"]["native"]["metrics"]
    assert g["reasoning_tokens"]["value"] == tk.UNAVAILABLE and g["cost_usd"]["records_reporting"] == 0


def test_aggregate_drops_duplicates_by_record_id():
    recs = _recs() + [_recs()[0]]
    res = tk.aggregate(recs)
    assert res["duplicates_dropped"] == 1 and res["groups"]["all"]["native"]["records"] == 3


def test_aggregate_empty_is_unavailable():
    g = tk.aggregate([])["groups"]["all"]["native"]
    assert g["total_tokens"]["value"] == tk.UNAVAILABLE and g["records"] == 0


# ------------------------------------------------------------------ ledger

def test_ledger_append_read_roundtrip(tmp_path):
    led = tk.TokenLedger(tmp_path)
    res = led.append([native(record_id="a"), native(record_id="b")])
    out = led.read()
    assert res["accepted"] == 2 and out["chain_ok"] and [r["record_id"] for r in out["records"]] == ["a", "b"]


def test_ledger_skips_duplicates_across_appends(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([native(record_id="a")])
    assert led.append([native(record_id="a"), native(record_id="c")]) ["duplicates"] == 1
    assert len(led.read()["records"]) == 2


def test_ledger_detects_tampered_value(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([native(record_id="a"), native(record_id="b")])
    text = led.path.read_text(encoding="utf-8").replace('"input_tokens":10', '"input_tokens":11', 1)
    led.path.write_text(text, encoding="utf-8")
    out = led.read()
    assert out["chain_ok"] is False and out["broken_at_line"] == 1


def test_ledger_detects_deleted_line(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([native(record_id=x) for x in "abc"])
    lines = led.path.read_text(encoding="utf-8").splitlines()
    led.path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    assert led.read()["chain_ok"] is False


def test_ledger_counts_corrupt_lines(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([native(record_id="a")])
    with open(led.path, "ab") as fh:
        fh.write(b"{not json}\n")
    out = led.read()
    assert out["corrupt_lines"] == 1 and out["chain_ok"] is False


def test_ledger_never_stores_prompt_text(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([native(prompt="TOP-SECRET-PROMPT", record_id="p")])
    assert "TOP-SECRET-PROMPT" not in led.path.read_text(encoding="utf-8")


def test_ledger_missing_file_is_empty(tmp_path):
    out = tk.TokenLedger(tmp_path / "none").read()
    assert out["records"] == [] and out["chain_ok"]


def test_ledger_rejects_invalid_record_atomically(tmp_path):
    led = tk.TokenLedger(tmp_path)
    with pytest.raises(tk.TokenError):
        led.append([native(record_id="ok"), native(input_tokens=-1, record_id="bad")])
    assert not led.path.exists()


def test_ledger_home_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_OBS_HOME", str(tmp_path / "x"))
    assert tk.ledger_home() == tmp_path / "x"


# ------------------------------------------------------------- ingest: Claude Code

def _cc_line(mid, rid, out, text="PRIVATE ASSISTANT TEXT", model="claude-x", inp=2, cr=100, cw=50):
    return json.dumps({"type": "assistant", "requestId": rid, "sessionId": "sess-1", "timestamp": "2026-07-01T10:00:00.000Z",
                       "message": {"id": mid, "model": model, "content": [{"type": "text", "text": text}],
                                   "usage": {"input_tokens": inp, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cw,
                                             "output_tokens": out}}})


def test_claude_transcript_parses_numbers_only_and_dedupes(tmp_path):
    f = tmp_path / "abc123.jsonl"
    f.write_text("\n".join([_cc_line("m1", "r1", 10), _cc_line("m1", "r1", 240), _cc_line("m2", "r2", 5),
                            json.dumps({"type": "user", "message": {"content": "USER PRIVATE"}}), "garbage",
                            _cc_line("m3", "r3", 1, model="<synthetic>")]), encoding="utf-8")
    recs = tk.parse_claude_code_transcript(f)
    assert sorted(r["output_tokens"] for r in recs) == [5, 240]
    blob = json.dumps(recs)
    assert "PRIVATE" not in blob and all(r["source"] == "native" and r["origin"] == "claude-code-local-transcript" for r in recs)
    assert recs[0]["cached_input_tokens"] == 100 and recs[0]["cache_write_tokens"] == 50


def test_claude_transcript_skips_invalid_usage(tmp_path):
    f = tmp_path / "abc.jsonl"
    f.write_text(_cc_line("m1", "r1", -4), encoding="utf-8")
    assert tk.parse_claude_code_transcript(f) == []


# ------------------------------------------------------------- ingest: Codex

def _cx(total, last, ts="2026-07-02T10:00:00Z", reasoning=3):
    return json.dumps({"type": "event_msg", "timestamp": ts, "payload": {"type": "token_count", "info": {
        "total_token_usage": {"total_tokens": total},
        "last_token_usage": {"input_tokens": last[0], "cached_input_tokens": last[1], "output_tokens": last[2],
                             "reasoning_output_tokens": reasoning, "cache_write_input_tokens": 0, "total_tokens": last[0] + last[2]}}}})


def test_codex_rollout_uses_last_usage_and_collapses_repeats(tmp_path):
    f = tmp_path / "rollout-2026-07-02T10-00-00-019f46aa-15af-7522-80fd-e4e9145cbc4e.jsonl"
    f.write_text("\n".join([_cx(100, (90, 20, 10)), _cx(100, (90, 20, 10)), _cx(250, (150, 0, 0 + 5)),
                            json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": None}}),
                            json.dumps({"type": "response_item", "payload": {"text": "PRIVATE"}})]), encoding="utf-8")
    recs = tk.parse_codex_rollout(f)
    assert len(recs) == 2 and recs[0]["input_tokens"] == 70 and recs[0]["cached_input_tokens"] == 20
    assert "PRIVATE" not in json.dumps(recs) and recs[0]["origin"] == "codex-local-rollout"
    assert recs[0]["session_id"].endswith("e4e9145cbc4e")


def test_codex_reasoning_greater_than_output_record_skipped(tmp_path):
    f = tmp_path / "rollout-x.jsonl"
    f.write_text(_cx(5, (4, 0, 1), reasoning=9), encoding="utf-8")
    assert tk.parse_codex_rollout(f) == []


@pytest.mark.parametrize("name", ["auth.jsonl", "credentials.jsonl", "my-token.jsonl", "secret_store.jsonl", "api-key.jsonl"])
def test_ingest_refuses_credential_looking_files(tmp_path, name):
    f = tmp_path / name
    f.write_text("{}", encoding="utf-8")
    for fmt in tk.ADAPTERS:
        with pytest.raises(tk.TokenError):
            tk.ingest_log(fmt, f)


def test_ingest_refuses_non_jsonl_and_missing(tmp_path):
    f = tmp_path / "auth.json"
    f.write_text("{}", encoding="utf-8")
    with pytest.raises(tk.TokenError):
        tk.ingest_log("codex", f)
    with pytest.raises(tk.TokenError):
        tk.ingest_log("codex", tmp_path / "missing.jsonl")


def test_ingest_unknown_format_is_not_verified():
    with pytest.raises(tk.TokenError, match="NOT_VERIFIED"):
        tk.ingest_log("gemini-cli", "x.jsonl")


@pytest.mark.parametrize("fmt", ["claude-code", "codex"])
def test_format_status_is_not_verified(fmt):
    assert "NOT_VERIFIED" in tk.FORMAT_STATUS[fmt]


# ------------------------------------------------------------- mission control

def test_mission_control_event_mapping_statuses():
    recs = [tk.normalize_record(native(record_id="k1", reasoning_tokens=2, session_id="s1", task_id="t1")),
            tk.normalize_record({"source": "estimate", "input_tokens": 9, "record_id": "e1"}),
            tk.normalize_record({"source": "unavailable", "record_id": "u1"})]
    evs = tk.to_mission_control_events(recs, "proj")
    assert [e["attributes"]["usage_status"] for e in evs] == ["known", "estimated", "unavailable"]
    assert evs[0]["attributes"]["tokens_input"] == 10 and evs[0]["attributes"]["reasoning_tokens"] == 2
    assert "tokens_input" not in evs[2]["attributes"] and evs[0]["task_id"] == "t1"


def test_mission_control_native_without_numbers_downgrades_to_unavailable():
    ev = tk.to_mission_control_events([tk.normalize_record({"source": "native", "tool_calls": 3, "record_id": "z"})], "proj")[0]
    assert ev["attributes"]["usage_status"] == "unavailable"


def test_feed_mission_control_through_public_ingest(tmp_path):
    from shabi_platform.mission_control.eventlog import EventLog
    recs = [tk.normalize_record(native(record_id="mc1", session_id="s1")), tk.normalize_record(native(record_id="mc2", session_id="s1"))]
    res = tk.feed_mission_control(recs, "w4b-test", tmp_path)
    assert res["accepted"] == 2
    again = tk.feed_mission_control(recs, "w4b-test", tmp_path)
    assert again["accepted"] == 0 and again["duplicates"] == 2
    read = EventLog(tmp_path, "w4b-test").read()
    assert len(read.events) == 2 and not read.quarantined
    assert all(e["type"] == "usage" for e in read.events)


def test_build_report_labels():
    rep = tk.build_report([tk.normalize_record(native(record_id="x"))])
    assert any("UNAVAILABLE" in n for n in rep["notes"]) and rep["result_type"] == "observability-report"


def test_report_cli_prints_unavailable_and_estimates_separately(tmp_path, capsys):
    from shabi_platform.cli import build_parser
    f = tmp_path / "recs.json"
    f.write_text(json.dumps([native(record_id="n1", cached_input_tokens=None), {"source": "estimate", "input_tokens": 77, "record_id": "e1"}]))
    args = build_parser().parse_args(["token-report", "--records", str(f)])
    assert args.func(args) == 0
    out = capsys.readouterr().out
    assert "UNAVAILABLE" in out and "ESTIMATE" in out and "NATIVE" in out


def test_ingest_cli_end_to_end(tmp_path, capsys):
    from shabi_platform.cli import build_parser
    f = tmp_path / "s1.jsonl"
    f.write_text(_cc_line("m1", "r1", 12), encoding="utf-8")
    home = tmp_path / "led"
    args = build_parser().parse_args(["token-ingest", "--format", "claude-code", str(f), "--ledger-home", str(home)])
    assert args.func(args) == 0
    assert __import__("cliout").json_from_output(capsys.readouterr().out)["ledger"]["accepted"] == 1
    args = build_parser().parse_args(["token-report", "--ledger-home", str(home), "--json"])
    assert args.func(args) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["ledger"]["chain_ok"] and rep["aggregation"]["groups"]["all"]["native"]["metrics"]["output_tokens"]["value"] == 12


def test_metric_record_carries_every_listed_field_and_unavailable_stays_none():
    """P2-10-01: input, output, cache read/write, reasoning, per-tool context cost, repeated reads, large outputs, cost,
    latency, actual model/provider, compression/retrieval applied."""
    full = tk.normalize_record({"source": "native", "provider": "p", "model": "m", "input_tokens": 1, "output_tokens": 2,
                                    "cached_input_tokens": 3, "cache_write_tokens": 4, "reasoning_tokens": 1, "tool_tokens": 5,
                                    "repeated_reads": 2, "large_outputs": 1, "cost_usd": 0.1, "latency_ms": 9,
                                    "compression_applied": "none", "retrieval_applied": "progressive"})
    for k in ("input_tokens", "output_tokens", "cached_input_tokens", "cache_write_tokens", "reasoning_tokens", "tool_tokens",
              "repeated_reads", "large_outputs", "cost_usd", "latency_ms", "provider", "model", "compression_applied", "retrieval_applied"):
        assert full[k] is not None, k
    sparse = tk.normalize_record({"source": "native", "input_tokens": 1})
    assert sparse["repeated_reads"] is None and sparse["large_outputs"] is None and sparse["tool_tokens"] is None
    assert tk.normalize_record({"source": "unavailable", "repeated_reads": 4})["repeated_reads"] is None
    with pytest.raises(tk.TokenError):
        tk.normalize_record({"source": "native", "large_outputs": -1})
