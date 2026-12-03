"""Mission Control (W8) non-browser tests: event log, read model, server security, CLI."""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import tracemalloc
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import mc_fixtures as F  # noqa: E402

from shabi_platform.mission_control import eventlog as el  # noqa: E402
from shabi_platform.mission_control.config import McError, McRedactor, load_config, valid_project_id  # noqa: E402
from shabi_platform.mission_control.server import BindRefused, make_server, serve_in_thread  # noqa: E402
from shabi_platform.mission_control.store import MissionControlStore, report_markdown  # noqa: E402


@pytest.fixture
def home(tmp_path):
    return F.make_home(tmp_path)


def _srv(store, **kw):
    httpd = make_server(store, port=0, **kw)
    serve_in_thread(httpd)
    return httpd


@pytest.fixture
def server(home):
    httpd = _srv(home)
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def req(httpd, method="GET", path="/", headers=None, body=None, host="default"):
    port = httpd.server_address[1]
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = dict(headers or {})
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    c.putheader("Host", f"127.0.0.1:{port}" if host == "default" else host) if host is not None else None
    for k, v in h.items():
        c.putheader(k, v)
    if body is not None:
        c.putheader("Content-Length", str(len(body)))
    c.endheaders(body)
    r = c.getresponse()
    data = r.read()
    out = (r.status, dict((k.lower(), v) for k, v in r.getheaders()), data)
    c.close()
    return out


def jget(httpd, path):
    s, h, d = req(httpd, path=path)
    return s, json.loads(d)


# ------------------------------------------------------------------ config / schema / mapping
def test_config_loads_and_pins_otel():
    cfg = load_config()
    assert cfg["otel_genai"]["stability"] == "development"
    assert cfg["otel_genai"]["semconv_version"]
    assert cfg["capture"]["content"] is False
    assert cfg["otel_genai"]["mapping"]["tokens_input"] == "gen_ai.usage.input_tokens"


def test_config_unknown_override_rejected():
    with pytest.raises(McError):
        load_config({"nope": {"a": 1}})


@pytest.mark.parametrize("pid,ok", [("alpha", True), ("a.b-c_d", True), ("", False), ("../x", False), ("A", False), ("a/b", False),
                                    ("con", False), ("nul.txt", False), ("a" * 65, False), ("a\n", False), (None, False)])
def test_project_id_validation(pid, ok):
    assert valid_project_id(pid) is ok


def test_otel_names_mapped(tmp_path):
    log = el.EventLog(tmp_path, "p1")
    log.append([F.ev(1, "usage", project="p1", **{"gen_ai.usage.input_tokens": 5, "gen_ai.usage.output_tokens": 6}, usage_status="known")])
    e = log.read().events[0]
    assert e["attributes"]["tokens_input"] == 5 and e["attributes"]["tokens_output"] == 6


def test_content_attributes_hashed_not_stored(tmp_path):
    log = el.EventLog(tmp_path, "p1")
    secret_prompt = "please summarise my private contract text " * 5
    log.append([F.ev(1, "tool.call", "T1", project="p1", tool_name="Bash", **{"gen_ai.input.messages": secret_prompt, "tool_input": {"a": 1}})])
    raw = (tmp_path / "projects" / "p1" / "events-000001.jsonl").read_text()
    assert "private contract" not in raw
    a = log.read().events[0]["attributes"]
    assert a["gen_ai.input.messages"]["bytes"] == len(secret_prompt.encode()) and len(a["gen_ai.input.messages"]["sha256"]) == 64
    assert set(a["tool_input"]) == {"bytes", "sha256"}


# ------------------------------------------------------------------ redaction
@pytest.mark.parametrize("text,gone", [
    ("key sk-abcdefghijklmnopqrstuvwx", "sk-abcdef"), ("mail me a.b@example.com", "a.b@example.com"),
    ("call +972 54-123-4567", "123-4567"), ("token ghp_abcdefghijklmnopqrstuvwxyz", "ghp_abc"),
    ("Authorization: Bearer abcdefghijklmnopqrstu", "abcdefghijklmnopqrstu"), ("at 8.8.4.4 host", "8.8.4.4"),
    ("in C:\\" "Users\\bob\\proj", "bob"), ("in /" "home/alice/proj", "alice"),
    ("https://user:pass\x40host/x", "user:pass")])
def test_redaction(text, gone):
    assert gone not in McRedactor(load_config()).text(text)


def test_redaction_keeps_dates_and_localhost():
    r = McRedactor(load_config())
    assert "2026-11-28" in r.text("on 2026-11-28") and "127.0.0.1" in r.text("127.0.0.1")


def test_secret_keys_redacted_in_attributes(tmp_path):
    log = el.EventLog(tmp_path, "p1")
    log.append([F.ev(1, "task.action", "T1", project="p1", password="hunter2", api_key="abc", message="m")])
    a = log.read().events[0]["attributes"]
    assert a["password"] == "[REDACTED]" and a["api_key"] == "[REDACTED]"


def test_email_in_message_redacted_in_log(tmp_path):
    log = el.EventLog(tmp_path, "p1")
    log.append([F.ev(1, "error", "T1", project="p1", message="user bob\x40corp.com failed")])
    assert "bob\x40corp.com" not in (tmp_path / "projects" / "p1" / "events-000001.jsonl").read_text()


# ------------------------------------------------------------------ schema validation
@pytest.mark.parametrize("mut", [
    lambda e: e.pop("event_id"), lambda e: e.update(ts="yesterday"), lambda e: e.update(type="bogus"), lambda e: e.update(extra=1),
    lambda e: e.update(session_id="../x"), lambda e: e.update(schema_version=2), lambda e: e.update(task_id="a b"),
    lambda e: e.update(event_id="x\n"), lambda e: e["attributes"].update(state="nope"),
    lambda e: e["attributes"].update(sha="zz"), lambda e: e["attributes"].update(attempt=-1),
])
def test_invalid_events_rejected(tmp_path, mut):
    e = F.ev(1, "task.state", "T1", project="p1", state="running")
    mut(e)
    with pytest.raises(McError):
        el.EventLog(tmp_path, "p1").append([e])
    assert not list((tmp_path / "projects" / "p1").glob("events-*")) if (tmp_path / "projects" / "p1").exists() else True


def test_batch_all_or_nothing(tmp_path):
    log = el.EventLog(tmp_path, "p1")
    with pytest.raises(McError):
        log.append([F.ev(1, "session.start", project="p1"), {"bad": True}])
    assert log.read().events == []


def test_wrong_partition_rejected(tmp_path):
    with pytest.raises(McError):
        el.EventLog(tmp_path, "p1").append([F.ev(1, "session.start", project="p2")])


def test_batch_limit(tmp_path):
    cfg = load_config({"eventlog": {"max_batch_events": 2}})
    with pytest.raises(McError):
        el.EventLog(tmp_path, "p1", cfg).append([F.ev(i, "session.start", project="p1") for i in range(3)])


def test_event_size_limit(tmp_path):
    cfg = load_config({"eventlog": {"max_event_bytes": 200}})
    with pytest.raises(McError):
        el.EventLog(tmp_path, "p1", cfg).append([F.ev(1, "task.action", project="p1", action="x" * 900)])


# ------------------------------------------------------------------ usage honesty
def test_usage_known_requires_numbers(tmp_path):
    with pytest.raises(McError):
        el.EventLog(tmp_path, "p1").append([F.ev(1, "usage", project="p1", usage_status="known")])


def test_usage_numbers_require_status(tmp_path):
    with pytest.raises(McError):
        el.EventLog(tmp_path, "p1").append([F.ev(1, "usage", project="p1", tokens_input=5)])


def test_usage_unavailable_strips_numbers(tmp_path):
    log = el.EventLog(tmp_path, "p1")
    log.append([F.ev(1, "usage", project="p1", usage_status="unavailable", tokens_input=99, cost_usd=9)])
    a = log.read().events[0]["attributes"]
    assert "tokens_input" not in a and "cost_usd" not in a


def test_known_and_estimated_never_summed(home):
    u = home.model("alpha").summary()["usage"]
    assert u["known"]["tokens_input"] == 100 and u["estimated"]["tokens_input"] == 900
    assert u["unavailable_events"] == 1 and u["label"] == "known+estimated"


def test_task_without_usage_is_unavailable(home):
    d = home.model("alpha").task_detail("T3")
    assert d["usage"]["label"] == "estimated"  # T3 has an estimated event
    assert home.model("alpha").task_detail("T1")["usage"]["label"] == "unavailable"


def test_no_usage_events_label_unavailable(tmp_path):
    s = F.make_home(tmp_path, events=False)
    assert s.model("alpha").summary()["usage"]["label"] == "unavailable"


# ------------------------------------------------------------------ event log integrity
def seg(tmp_path, pid="p1"):
    return tmp_path / "projects" / pid / "events-000001.jsonl"


def seeded(tmp_path, n=5):
    log = el.EventLog(tmp_path, "p1")
    log.append([F.ev(i, "task.action", "T1", project="p1", action=f"a{i}") for i in range(1, n + 1)])
    return log


def test_append_and_read_roundtrip(tmp_path):
    r = seeded(tmp_path).read()
    assert len(r.events) == 5 and not r.quarantined and r.chain_gaps == 0


def test_duplicate_event_ids_skipped(tmp_path):
    log = seeded(tmp_path)
    res = log.append([F.ev(1, "task.action", "T1", project="p1", action="dup")])
    assert res == {"accepted": 0, "duplicates": 1} and len(log.read().events) == 5


def test_tampered_event_quarantined(tmp_path):
    log = seeded(tmp_path)
    p = seg(tmp_path)
    lines = p.read_text().split("\n")
    lines[2] = lines[2].replace('"a3"', '"EVIL"')
    p.write_text("\n".join(lines))
    r = log.read()
    assert len(r.events) == 4 and r.quarantined[0]["reason"] == "hash_mismatch" and r.chain_gaps == 1


def test_forged_signature_quarantined(tmp_path):
    log = seeded(tmp_path)
    p = seg(tmp_path)
    lines = p.read_text().split("\n")
    rec = json.loads(lines[1])
    rec["sig"] = "0" * 64
    lines[1] = json.dumps(rec)
    p.write_text("\n".join(lines))
    assert log.read().quarantined[0]["reason"] == "signature_invalid"


def test_garbage_line_quarantined_with_location(tmp_path):
    log = seeded(tmp_path)
    p = seg(tmp_path)
    p.write_text(p.read_text() + "this is not json\n")
    r = log.read()
    q = r.quarantined[0]
    assert q["reason"] == "malformed" and q["line"] == 6 and len(q["sha256"]) == 64 and len(r.events) == 5


def test_deleted_line_is_chain_gap(tmp_path):
    log = seeded(tmp_path)
    p = seg(tmp_path)
    lines = p.read_text().split("\n")
    del lines[2]
    p.write_text("\n".join(lines))
    r = log.read()
    assert len(r.events) == 4 and r.chain_gaps == 1 and not r.quarantined


def test_forged_line_without_key_rejected(tmp_path):
    log = seeded(tmp_path)
    p = seg(tmp_path)
    ev = el.prepare_event(F.ev(99, "task.state", "T1", project="p1", state="verified"))
    import hashlib
    h = hashlib.sha256(b"x|" + el._canon(ev)).hexdigest()
    p.write_text(p.read_text() + json.dumps({"seq": 6, "prev": "x", "event": ev, "hash": h, "sig": "a" * 64}) + "\n")
    assert log.read().quarantined[0]["reason"] == "signature_invalid"


def test_torn_tail_ignored_then_quarantined_on_next_append(tmp_path):
    log = seeded(tmp_path)
    p = seg(tmp_path)
    with open(p, "ab") as f:
        f.write(b'{"seq": 6, "prev": "ab')  # simulated crash mid-write
    r = log.read()
    assert r.partial_tail and len(r.events) == 5 and not r.quarantined
    log.append([F.ev(50, "task.action", "T1", project="p1", action="after crash")])
    r = log.read()
    assert len(r.events) == 6 and len(r.quarantined) == 1 and not r.partial_tail and r.chain_gaps == 0


def test_corrupted_whole_file_does_not_crash_reads(tmp_path):
    seeded(tmp_path)
    seg(tmp_path).write_bytes(os.urandom(2000))
    r = el.EventLog(tmp_path, "p1").read()
    assert r.events == [] and r.quarantined


def test_events_from_other_project_in_partition_quarantined(tmp_path):
    seeded(tmp_path)
    log2 = el.EventLog(tmp_path, "p2")
    log2.append([F.ev(1, "session.start", project="p2")])
    line = seg(tmp_path, "p2").read_text()
    p = seg(tmp_path)
    p.write_text(p.read_text() + line)
    r = el.EventLog(tmp_path, "p1").read()
    assert any(q["reason"] == "foreign_project" for q in r.quarantined)
    assert all(e["project_id"] == "p1" for e in r.events)


def test_rotation_and_retention_by_segments(tmp_path):
    cfg = load_config({"eventlog": {"segment_max_bytes": 600, "max_segments": 3}})
    log = el.EventLog(tmp_path, "p1", cfg)
    for i in range(1, 40):
        log.append([F.ev(i, "task.action", "T1", project="p1", action="x" * 50)])
    segs = log.segments()
    assert 1 < len(segs) <= 3
    r = log.read()
    assert r.events and r.chain_gaps == 0 and not r.quarantined
    assert len(r.events) < 39  # oldest events were dropped by retention


def test_retention_by_age(tmp_path):
    cfg = load_config({"eventlog": {"segment_max_bytes": 300, "max_age_days": 1}})
    log = el.EventLog(tmp_path, "p1", cfg)
    for i in range(1, 6):
        log.append([F.ev(i, "task.action", "T1", project="p1", action="x" * 80)])
    old = log.segments()[0]
    t = old.stat().st_mtime - 5 * 86400
    os.utime(old, (t, t))
    log.append([F.ev(100, "task.action", "T1", project="p1", action="y" * 80)])
    assert old.name not in [s.name for s in log.segments()]


def test_newest_segment_never_deleted(tmp_path):
    cfg = load_config({"eventlog": {"max_segments": 1, "max_age_days": 0.0000001}})
    log = el.EventLog(tmp_path, "p1", cfg)
    log.append([F.ev(1, "session.start", project="p1")])
    log.append([F.ev(2, "session.start", project="p1")])
    assert len(log.read().events) >= 1


def test_concurrent_appenders_no_loss_no_corruption(tmp_path):
    errs = []

    def work(w):
        try:
            log = el.EventLog(tmp_path, "p1")
            for i in range(15):
                log.append([F.ev(w * 100 + i, "task.action", "T1", project="p1", action="c")])
        except Exception as exc:  # pragma: no cover
            errs.append(exc)

    ts = [threading.Thread(target=work, args=(w,)) for w in range(1, 7)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    r = el.EventLog(tmp_path, "p1").read()
    assert not errs and len(r.events) == 90 and not r.quarantined and r.chain_gaps == 0


def test_read_during_append_never_quarantines(tmp_path):
    log = seeded(tmp_path, 1)
    stop = threading.Event()
    bad = []

    def reader():
        while not stop.is_set():
            r = el.EventLog(tmp_path, "p1").read()
            if r.quarantined:
                bad.append(r.quarantined)

    t = threading.Thread(target=reader)
    t.start()
    for i in range(2, 60):
        log.append([F.ev(i, "task.action", "T1", project="p1", action="w")])
    stop.set()
    t.join()
    assert not bad


def test_partition_path_traversal_refused(tmp_path):
    for bad in ("../evil", "a/b", ".."):
        with pytest.raises(McError):
            el.EventLog(tmp_path, bad)


def test_stale_lock_recovered(tmp_path):
    log = seeded(tmp_path, 1)
    lock = log.dir / ".append.lock"
    lock.write_text("x")
    t = lock.stat().st_mtime - 600
    os.utime(lock, (t, t))
    assert log.append([F.ev(9, "session.start", project="p1")])["accepted"] == 1


# ------------------------------------------------------------------ read model
def test_progress_is_verified_over_planned(home):
    p = home.model("alpha").progress()
    assert (p["basis"], p["verified"], p["planned"], p["percent"]) == ("plan", 1, 3, 33.3)
    assert p["plan_changed"] is False


def test_no_plan_means_no_progress_number(tmp_path):
    s = F.make_home(tmp_path, with_plan=False)
    p = s.model("alpha").progress()
    assert p["basis"] == "none" and "percent" not in p


def test_plan_changed_indicator(tmp_path):
    s = F.make_home(tmp_path)
    s.model("alpha")  # records the baseline
    from shabi_platform import plan_lifecycle as pl
    from shabi_platform.execution.evidence import EvidenceStore
    path = tmp_path / "run" / "plan.json"
    store = pl.PlanStore(path, evidence_store=EvidenceStore(path.parent / "evidence"))  # round 8: done-state plans need a trust basis
    plan = store.load()
    plan["tasks"].append({**plan["tasks"][0], "id": "T4", "deps": [], "state": "planned", "attempts": 0, "evidence": {}, "history": []})
    plan["revision"] += 1
    store.save(plan, expected_revision=plan["revision"] - 1)
    m = s.model("alpha")
    assert m.progress()["plan_changed"] is True and m.progress()["planned"] == 4


def test_state_transitions_alone_do_not_flag_plan_changed(tmp_path):
    s = F.make_home(tmp_path)
    s.model("alpha")
    from shabi_platform import plan_lifecycle as pl
    from shabi_platform.execution.evidence import EvidenceStore
    store = pl.PlanStore(tmp_path / "run" / "plan.json", evidence_store=EvidenceStore(tmp_path / "run" / "evidence"))
    cur = store.load()
    nxt = pl.transition_task(cur, "T2", "blocked", expected_revision=cur["revision"], actor="owner-T2", reason="waiting")
    store.save(nxt, expected_revision=cur["revision"])
    assert s.model("alpha").progress()["plan_changed"] is False


def test_plan_state_wins_over_reported_event_state(tmp_path):
    s = F.make_home(tmp_path)
    s.ingest("alpha", [F.ev(80, "task.state", "T3", state="verified")])
    d = s.model("alpha").task_detail("T3")
    assert d["state"] == "planned" and d["state_source"] == "plan" and d["reported_state"] == "verified"


def test_event_only_task_state_labelled_reported(tmp_path):
    s = F.make_home(tmp_path, with_plan=False, events=False)
    s.ingest("alpha", [F.ev(1, "task.state", "X1", state="running", title="Only events")])
    t = s.model("alpha").task_detail("X1")
    assert t["state"] == "running" and t["state_source"] == "reported"


def test_tool_calls_errors_retries_counted(home):
    d = home.model("alpha").task_detail("T2")
    assert d["tool_calls"]["total"] == 2 and d["errors"] == 2 and d["retries"] == 1 and d["current_action"] == "running the parser tests"
    assert d["vcs"] == {"sha": "b" * 40, "pr": "PR-12", "ci": "passed"}


def test_vcs_absent_when_not_in_local_data(home):
    assert home.model("alpha").task_detail("T3")["vcs"] is None


def test_evidence_hash_verification_verified(home):
    d = home.model("alpha").task_detail("T1")
    assert d["evidence"][0]["status"] == "verified" and d["evidence"][0]["executed_sha"] == "a" * 40


def test_evidence_corrupt_detected(tmp_path):
    s = F.make_home(tmp_path)
    ev_dir = tmp_path / "run" / "evidence"
    f = next(ev_dir.glob("*.json"))
    f.write_text('{"tampered": true}')
    assert s.model("alpha").task_detail("T1")["evidence"][0]["status"] == "corrupt"


def test_evidence_missing_detected(tmp_path):
    s = F.make_home(tmp_path)
    next((tmp_path / "run" / "evidence").glob("*.json")).unlink()
    assert s.model("alpha").task_detail("T1")["evidence"][0]["status"] == "missing"


def test_invalid_plan_reported_not_trusted(tmp_path):
    s = F.make_home(tmp_path)
    (tmp_path / "run" / "plan.json").write_text("{not json")
    m = s.model("alpha")
    assert m.src.plan_status == "unreadable" and m.progress()["basis"] == "none"


def test_hand_edited_done_state_without_evidence_flagged_invalid(tmp_path):
    s = F.make_home(tmp_path)
    p = tmp_path / "run" / "plan.json"
    d = json.loads(p.read_text())
    d["tasks"][2]["state"] = "verified"
    p.write_text(json.dumps(d))
    assert s.model("alpha").src.plan_status == "invalid"


def test_signed_plan_signature_states(tmp_path):
    from shabi_platform import plan_lifecycle as pl
    s = F.make_home(tmp_path)
    from shabi_platform.execution import keys
    path = tmp_path / "run" / "plan.json"
    d = json.loads(path.read_text())
    d["_sig"] = keys.sign("plan", {k: v for k, v in d.items()})
    path.write_text(json.dumps(d))
    assert s.model("alpha").progress()["signature"] == "valid"
    d = json.loads((tmp_path / "run" / "plan.json").read_text())
    d["tasks"][0]["title"] = "tampered"
    (tmp_path / "run" / "plan.json").write_text(json.dumps(d))
    assert s.model("alpha").progress()["signature"] == "invalid"


def test_freshness_live_stale_unavailable(tmp_path):
    s = F.make_home(tmp_path)
    m = s.model("alpha")
    assert m.freshness()["status"] == "LIVE"
    import time
    assert m.freshness(now=time.time() + 100000)["status"] == "STALE"
    empty = MissionControlStore(tmp_path / "other")
    empty.registry.register("nothing")
    assert empty.model("nothing").freshness()["status"] == "UNAVAILABLE"


def test_demo_is_flagged_and_separate(tmp_path):
    s = MissionControlStore(tmp_path / "h", demo=True)
    ps = s.projects()
    assert ps[0]["id"] == "demo" and ps[0]["mode"] == "DEMO" and ps[0]["freshness"] == "DEMO"
    assert s.model("demo").report()["mode"] == "DEMO"
    assert not (tmp_path / "h" / "projects").exists()  # nothing written for demo


def test_demo_not_available_without_flag(tmp_path):
    assert MissionControlStore(tmp_path / "h").model("demo") is None


def test_demo_ingest_refused(tmp_path):
    with pytest.raises(McError):
        MissionControlStore(tmp_path / "h", demo=True).ingest("demo", [])


def test_task_list_filters_search_pagination(home):
    m = home.model("alpha")
    assert m.list_tasks(status="running")["total"] == 1
    assert m.list_tasks(q="schema")["items"][0]["id"] == "T1"
    assert m.list_tasks(session="s1")["total"] == 3 or m.list_tasks(session="s1")["total"] >= 1
    pg = m.list_tasks(limit=2, offset=2)
    assert pg["total"] == 3 and len(pg["items"]) == 1
    assert m.list_tasks(q="zzz-none")["total"] == 0


def test_events_pagination(tmp_path):
    s = F.make_home(tmp_path, events=False)
    s.ingest("alpha", [F.ev(i, "tool.call", "T2", tool_name="Edit") for i in range(1, 101)])
    m = s.model("alpha")
    page1 = m.list_events(limit=30)
    assert len(page1["items"]) == 30 and page1["next_before_seq"]
    page2 = m.list_events(limit=30, before_seq=page1["next_before_seq"])
    assert {e["seq"] for e in page1["items"]}.isdisjoint({e["seq"] for e in page2["items"]})


def test_graph_neighbourhood(home):
    g = home.model("alpha").graph_for("T2")
    assert {n["id"] for n in g["nodes"]} == {"T1", "T2", "T3"} and {"from": "T1", "to": "T2"} in g["edges"]


def test_reviews_pending_for_review_needed(tmp_path):
    from shabi_platform import plan_lifecycle as pl
    s = F.make_home(tmp_path, with_plan=False, events=False)
    plan = pl.new_plan("p", str(tmp_path / "root"), [{"id": "R1", "owner": "a", "risk": "high", "reviewer": "b", "acceptance_criteria": ["x"],
                                                       "expected_evidence": ["run"]}])
    path = tmp_path / "run" / "plan.json"
    from shabi_platform.execution.evidence import EvidenceStore
    estore = EvidenceStore(tmp_path / "evidence")
    st = pl.PlanStore(path, evidence_store=estore)  # round 8: review-needed with evidence needs a trust basis
    st.save(plan, expected_revision=None)
    cur = pl.transition_task(plan, "R1", "running", expected_revision=1, actor="a")
    st.save(cur, expected_revision=1)
    ref = estore.put({"task": "R1", "passed": True})
    cur2 = pl.transition_task(cur, "R1", "review-needed", expected_revision=cur["revision"], actor="a", evidence={"run": {"ref": ref, "passed": True}}, evidence_store=estore)
    st.save(cur2, expected_revision=cur["revision"])
    s.registry.register("alpha", plan=str(path))
    d = s.model("alpha").task_detail("R1")
    assert d["review"]["required"] is True and d["review"]["status"] == "pending"


def test_report_json_and_markdown_redacted(tmp_path):
    s = F.make_home(tmp_path)
    s.ingest("alpha", [F.ev(70, "error", "T2", message="contact boss\x40corp.com sk-abcdefghijklmnopqrstuvwx")])
    m = s.model("alpha")
    rep = m.report()
    blob = json.dumps(rep) + report_markdown(rep)
    assert "boss\x40corp.com" not in blob and "sk-abcdefghijklmn" not in blob
    assert rep["schema"].startswith("shabi-mission-control-report") and "| T1 |" in report_markdown(rep)


def test_runtime_hook_events_read_from_runtime_store(tmp_path):
    """Events written by the existing runtime store (hook_dispatcher.forward_runtime_event path) appear in the read model."""
    from shabi_platform.runtime.models import RuntimeEvent
    from shabi_platform.runtime.store import StateStore
    state_root = tmp_path / "rt"
    store = StateStore(state_root, "proj-ns")
    doc = RuntimeEvent(event_type="checkpoint.created", session_id="sess9", project_namespace="proj-ns", payload={}).to_dict()
    store.write("events", doc["event_id"], doc)
    (store.project_root / "events" / "broken.json").write_text("{bad")
    s = MissionControlStore(tmp_path / "h")
    s.registry.register("rt-proj", state_root=str(state_root), namespace="proj-ns")
    m = s.model("rt-proj")
    assert m.hook_counts == {"checkpoint.created": 1} and "sess9" in m.sessions
    assert m.summary()["integrity"]["runtime_unreadable"] == 1 and m.tasks == {}


def test_checkpoints_loaded_with_integrity(tmp_path):
    from shabi_platform.engineering.checkpoint import CheckpointError  # noqa: F401
    import subprocess
    repo = tmp_path / "repo"
    repo.mkdir()
    for a in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t\x40t.t", "commit", "--allow-empty", "-qm", "i"]):
        subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)
    from shabi_platform.engineering.checkpoint import checkpoint_dir, repo_facts, write_checkpoint
    state = tmp_path / "state"
    write_checkpoint(repo, state, label="cp1", gates={"review": "PASS"})
    cdir = checkpoint_dir(state, repo_facts(repo)["top"])
    s = MissionControlStore(tmp_path / "h")
    s.registry.register("cp-proj", checkpoints=str(cdir))
    cps = s.model("cp-proj").src.checkpoints
    assert cps[0]["integrity"] == "verified" and cps[0]["gates"] == {"review": "PASS"}
    f = next(cdir.glob("0*-*.json"))
    f.write_text(f.read_text().replace("cp1", "cp2"))
    assert s.model("cp-proj").src.checkpoints[0]["integrity"] == "failed"


def test_backlog_summary_for_real_backlog(tmp_path):
    from shabi_platform.backlog import default_backlog_path
    s = MissionControlStore(tmp_path / "h")
    s.registry.register("plat", backlog=str(default_backlog_path()))
    b = s.model("plat").summary()["backlog"]
    assert b["summary"]["total"] > 100


def test_projects_isolated_in_model(tmp_path):
    s = F.make_home(tmp_path)
    s.registry.register("beta")
    s.ingest("beta", [F.ev(1, "task.state", "B1", project="beta", state="running", title="beta only")])
    assert "B1" not in s.model("alpha").tasks and "B1" in s.model("beta").tasks
    assert "T1" not in s.model("beta").tasks


def test_large_store_bounded_memory_and_time(tmp_path):
    import time
    s = F.make_home(tmp_path, with_plan=False, events=False)
    for b in range(20):
        s.ingest("alpha", [F.ev(b * 500 + i, "tool.call", f"T{i % 50}", tool_name="Edit") for i in range(500)])
    tracemalloc.start()
    t0 = time.perf_counter()
    m = MissionControlStore(tmp_path / "mc-home").model("alpha")
    page = m.list_tasks(limit=25)
    dt = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(m.src.events) == 10000 and len(page["items"]) == 25
    assert peak < 150 * 1024 * 1024 and dt < 15


def test_cache_invalidated_by_new_events(home):
    before = home.model("alpha").summary()["integrity"]["events"]
    home.ingest("alpha", [F.ev(500, "session.start")])
    assert home.model("alpha").summary()["integrity"]["events"] == before + 1


# ------------------------------------------------------------------ server security
def test_loopback_only_by_default(home):
    with pytest.raises(BindRefused):
        make_server(home, "198.51.100.7", 0)
    with pytest.raises(BindRefused):
        make_server(home, "192.0.2.1", 0)


def test_allow_remote_flag_permits_nonloopback_bind(home):
    # With the flag the refusal is skipped; the bind itself then fails only because the TEST-NET address is not local.
    with pytest.raises(OSError):
        make_server(home, "192.0.2.1", 0, allow_remote=True)


def test_binds_127_0_0_1(server):
    assert server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:80", "127.0.0.1.evil.com", "localhost:1", "", "10.0.0.1:1"])
def test_bad_host_header_rejected(server, host):
    s, _, _ = req(server, path="/api/v1/projects", host=host)
    assert s == 403


def test_missing_host_header_rejected(server):
    s, _, _ = req(server, path="/api/v1/projects", host=None)
    assert s == 403


def test_localhost_host_header_allowed(server):
    p = server.server_address[1]
    assert req(server, path="/api/v1/health", host=f"localhost:{p}")[0] == 200


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "OPTIONS", "HEAD", "TRACE"])
def test_methods_not_allowed(server, method):
    s, h, _ = req(server, method, "/api/v1/projects")
    assert s == 405 and h.get("allow") == "GET"


def test_post_forbidden_when_ingest_disabled(server):
    s, _, d = req(server, "POST", "/api/v1/projects/alpha/ingest", {"Content-Type": "application/json"}, b"{}")
    assert s == 403 and b"read-only" in d


def test_health_reports_read_only(server):
    s, d = jget(server, "/api/v1/health")
    assert d["read_only"] is True and d["ingest_enabled"] is False


@pytest.mark.parametrize("path", ["/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/static/../app.js", "/..%5c..%5cwindows/win.ini",
                                  "/app.js/../../config/mission-control.yaml", "//etc/passwd", "/%00", "/app.py", "/store.py",
                                  "/__init__.py", "/index.html%00.js", "/.."])
def test_path_traversal_and_non_static_not_served(server, path):
    s, h, d = req(server, path=path)
    assert s in (404, 400) and b"mission-control" not in d.lower().replace(b"mission control", b"")


def test_static_files_served_with_headers(server):
    for path, ctype in (("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css")):
        s, h, d = req(server, path=path)
        assert s == 200 and h["content-type"].startswith(ctype) and d
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
        assert "default-src 'self'" in h["content-security-policy"] and "unsafe-inline" not in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"] and h["referrer-policy"] == "no-referrer"


def test_index_has_no_inline_script_or_style():
    html = (Path(__file__).parents[1] / "src/shabi_platform/mission_control/static/index.html").read_text(encoding="utf-8")
    import re
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html) and "style=" not in html and "onclick" not in html
    assert not re.search(r"https?://", html)


def test_frontend_never_uses_unsafe_dom_sinks():
    js = (Path(__file__).parents[1] / "src/shabi_platform/mission_control/static/app.js").read_text(encoding="utf-8")
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"style\"", "http://", "https://"):
        assert bad not in js.replace("http://www.w3.org/2000/svg", ""), bad


def test_api_headers_no_store_and_no_cors(server):
    s, h, _ = req(server, path="/api/v1/projects")
    assert h["cache-control"] == "no-store" and "access-control-allow-origin" not in h
    assert h["content-type"].startswith("application/json")


def test_unknown_route_404_json(server):
    s, h, d = req(server, path="/api/v1/nope")
    assert s == 404 and json.loads(d)["error"] == "not_found"


def test_project_isolation_over_http(tmp_path):
    s = F.make_home(tmp_path)
    s.registry.register("beta")
    s.ingest("beta", [F.ev(1, "task.state", "B1", project="beta", state="running", title="secret-beta-title")])
    h = _srv(s)
    try:
        _, tasks = jget(h, "/api/v1/projects/alpha/tasks")
        assert "B1" not in json.dumps(tasks) and "secret-beta" not in json.dumps(tasks)
        st, _ = jget(h, "/api/v1/projects/alpha/tasks/B1")
        assert st == 404
        for tail in ("summary", "sessions", "events", "report"):
            _, d = jget(h, f"/api/v1/projects/alpha/{tail}")
            assert "secret-beta-title" not in json.dumps(d)
        _, d = jget(h, "/api/v1/projects/beta/tasks")
        assert d["items"][0]["id"] == "B1"
    finally:
        h.shutdown()
        h.server_close()


@pytest.mark.parametrize("pid", ["..", "..%2f", "alpha/../beta", "ALPHA", "nope", "a" * 80, "%2e%2e"])
def test_unknown_or_malicious_project_ids_uniform_404(server, pid):
    s, _, d = req(server, path=f"/api/v1/projects/{pid}/summary")
    assert s == 404


@pytest.mark.parametrize("q", ["limit=0", "limit=100000", "limit=abc", "offset=-1", "status=bogus", "session=a%20b", "q=" + "x" * 300])
def test_bad_query_parameters_400(server, q):
    s, _, d = req(server, path=f"/api/v1/projects/alpha/tasks?{q}")
    assert s == 400


def test_query_string_length_bounded(server):
    s, _, _ = req(server, path="/api/v1/projects/alpha/tasks?q=" + "a" * 2000)
    assert s == 400


def test_limit_is_bounded(server):
    s, d = jget(server, "/api/v1/projects/alpha/tasks?limit=200")
    assert s == 200 and d["limit"] == 200


def test_report_endpoints_attachment(server):
    s, h, d = req(server, path="/api/v1/projects/alpha/report?format=md")
    assert s == 200 and "attachment" in h["content-disposition"] and d.startswith(b"# Mission Control report")
    s, h, d = req(server, path="/api/v1/projects/alpha/report?format=json")
    assert json.loads(d)["mode"] == "LIVE"
    assert req(server, path="/api/v1/projects/alpha/report?format=xml")[0] == 400


def test_xss_payload_is_json_escaped(tmp_path):
    s = F.make_home(tmp_path, with_plan=False, events=False)
    s.ingest("alpha", [F.ev(1, "task.state", "X1", state="running", title="<img src=x onerror=alert(1)>")])
    h = _srv(s)
    try:
        _, _, body = req(h, path="/api/v1/projects/alpha/tasks")
        assert b"<img" not in body and b"\\u003cimg" in body
    finally:
        h.shutdown()
        h.server_close()


# ---- ingestion endpoint (opt-in)
@pytest.fixture
def ingest_server(home):
    h = _srv(home, ingest_token="tok-" + "x" * 30)
    yield h
    h.shutdown()
    h.server_close()


TOK = "tok-" + "x" * 30
JSONH = {"Content-Type": "application/json"}


def _post(h, body, headers=None, path="/api/v1/projects/alpha/ingest"):
    return req(h, "POST", path, headers if headers is not None else {**JSONH, "X-MC-Token": TOK}, body)


def test_ingest_requires_token(ingest_server):
    assert _post(ingest_server, b"{}", JSONH)[0] == 401
    assert _post(ingest_server, b"{}", {**JSONH, "X-MC-Token": "wrong"})[0] == 401


def test_ingest_success_and_visible(ingest_server):
    body = json.dumps({"events": [F.ev(300, "session.start")]}).encode()
    s, _, d = _post(ingest_server, body)
    assert s == 200 and json.loads(d)["accepted"] == 1


def test_ingest_validates_events(ingest_server):
    assert _post(ingest_server, json.dumps({"events": [{"x": 1}]}).encode())[0] == 400
    assert _post(ingest_server, b"not json")[0] == 400


def test_ingest_requires_json_content_type(ingest_server):
    assert _post(ingest_server, b"{}", {"Content-Type": "text/plain", "X-MC-Token": TOK})[0] == 415
    assert _post(ingest_server, b"{}", {"Content-Type": "application/x-www-form-urlencoded", "X-MC-Token": TOK})[0] == 415


def test_ingest_cross_origin_refused(ingest_server):
    assert _post(ingest_server, b"{}", {**JSONH, "X-MC-Token": TOK, "Origin": "http://evil.example"})[0] == 403
    assert _post(ingest_server, b"{}", {**JSONH, "X-MC-Token": TOK, "Sec-Fetch-Site": "cross-site"})[0] == 403


def test_ingest_body_size_limit(ingest_server):
    assert _post(ingest_server, b"{" + b" " * 300000 + b"}")[0] == 413


def test_ingest_length_required(ingest_server):
    port = ingest_server.server_address[1]
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest("POST", "/api/v1/projects/alpha/ingest", skip_accept_encoding=True)
    c.putheader("Content-Type", "application/json")
    c.putheader("X-MC-Token", TOK)
    c.endheaders()
    assert c.getresponse().status == 411


def test_ingest_wrong_partition_rejected(ingest_server):
    s, _, _ = _post(ingest_server, json.dumps({"events": [F.ev(1, "session.start", project="beta")]}).encode())
    assert s == 400


def test_ingest_unknown_route_not_allowed(ingest_server):
    assert _post(ingest_server, b"{}", path="/api/v1/projects/alpha/tasks")[0] == 405
    assert _post(ingest_server, b"{}", path="/exec")[0] == 405


def test_ingest_bad_host_rejected(ingest_server):
    port = ingest_server.server_address[1]
    assert req(ingest_server, "POST", "/api/v1/projects/alpha/ingest", {**JSONH, "X-MC-Token": TOK}, b"{}", host="evil.com")[0] == 403


def test_ingest_get_is_405(ingest_server):
    assert req(ingest_server, path="/api/v1/projects/alpha/ingest")[0] == 405


def test_no_exec_or_shell_routes_exist():
    src = (Path(__file__).parents[1] / "src/shabi_platform/mission_control/server.py").read_text(encoding="utf-8")
    for bad in ("subprocess", "os.system", "shell=True", "exec(", "eval("):
        assert bad not in src


# ------------------------------------------------------------------ CLI
def run_cli(*args, home):
    import io
    import contextlib
    from shabi_platform.cli import build_parser
    ns = build_parser().parse_args(["mission-control", *args, "--home", str(home)] if args[0] != "report" else ["mission-control", *args, "--home", str(home)])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ns.func(ns)
    return rc, buf.getvalue()


def test_cli_status_empty_is_honest(tmp_path):
    rc, out = run_cli("status", home=tmp_path / "h")
    assert rc == 0 and "no projects or events recorded" in out


def test_cli_ingest_register_status_report(tmp_path):
    h = tmp_path / "h"
    f = tmp_path / "ev.jsonl"
    f.write_text("\n".join(json.dumps(F.ev(i, "task.state", "T1", state="running", title="mail a\x40b.com")) for i in range(1, 4)))
    rc, out = run_cli("ingest", str(f), home=h)
    assert rc == 0 and json.loads(out)["accepted"] == 3
    rc, out = run_cli("status", home=h)
    assert "alpha" in out and "events=3" in out
    rc, out = run_cli("report", "--project", "alpha", "--format", "md", home=h)
    assert "a\x40b.com" not in out and "T1" in out
    rc, out = run_cli("report", "--project", "alpha", "--format", "json", home=h)
    assert json.loads(out)["summary"]["project_id"] == "alpha"


def test_cli_ingest_rejects_invalid(tmp_path):
    f = tmp_path / "bad.json"
    f.write_text(json.dumps([{"nope": 1}]))
    with pytest.raises(ValueError):
        run_cli("ingest", str(f), "--project", "alpha", home=tmp_path / "h")


def test_cli_ingest_mixed_projects_rejected(tmp_path):
    f = tmp_path / "m.json"
    f.write_text(json.dumps([F.ev(1, "session.start", project="a1"), F.ev(2, "session.start", project="b1")]))
    with pytest.raises(ValueError):
        run_cli("ingest", str(f), home=tmp_path / "h")


def test_cli_report_unknown_project(tmp_path):
    with pytest.raises(ValueError):
        run_cli("report", "--project", "ghost", home=tmp_path / "h")


def test_cli_serve_refuses_remote_bind(tmp_path):
    from shabi_platform.cli import build_parser
    ns = build_parser().parse_args(["mission-control", "serve", "--host", "192.0.2.1", "--port", "0", "--home", str(tmp_path)])
    assert ns.func(ns) == 2


def test_cli_serve_port_in_use_message(tmp_path, capsys):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    from shabi_platform.cli import build_parser
    ns = build_parser().parse_args(["mission-control", "serve", "--port", str(s.getsockname()[1]), "--home", str(tmp_path)])
    try:
        assert ns.func(ns) == 2
    finally:
        s.close()
    assert "cannot listen" in capsys.readouterr().out


def test_cli_register_derives_id(tmp_path):
    rc, out = run_cli("register", "--project", "myproj", "--name", "Mine", home=tmp_path / "h")
    assert json.loads(out)["name"] == "Mine"
    rc, out = run_cli("status", "--json", home=tmp_path / "h")
    assert json.loads(out)["projects"][0]["id"] == "myproj"


def test_schema_file_is_valid_json_schema():
    import jsonschema
    schema = json.loads((Path(__file__).parents[1] / "schemas/mc-event.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)


# ------------------------------------------------------------------ catalog view (P1-E-12): read-only, same security properties
def _hub_state(tmp_path, entries):
    d = tmp_path / "hubstate"
    d.mkdir(exist_ok=True)
    skills = {}
    for sid, ver, status, lic in entries:
        rec = skills.setdefault(sid, {"current": ver, "versions": {}, "projects": []})
        rec["versions"][ver] = {"version": ver, "status": status, "sha256": "a" * 64, "license": {"value": lic}, "risk": "low",
                                "description": "<b>desc</b> of " + sid}
    (d / "state.json").write_text(json.dumps({"schemaVersion": 1, "skills": skills}), encoding="utf-8")
    return d


def _catalog_server(home, **kw):
    return _srv(home, **kw)


def test_catalog_endpoint_lists_registered_capabilities(server):
    s, c = jget(server, "/api/v1/catalog")
    assert s == 200 and c["read_only"] is True and c["executed"] is False and c["networkAccessed"] is False
    assert c["counts"]["skills"] > 50 and c["counts"]["agents"] > 10 and c["counts"]["workflows"] > 10 and c["counts"]["packs"] >= 1
    ids = {x["id"] for x in c["skills"]}
    assert "task-decomposition" in ids
    a = next(x for x in c["agents"] if x["id"] == "shabi-conductor")
    assert a["version"] == "2" and a["status"] == "REGISTERED" and a["kind"] == "agent" and a["license"]
    assert {x["kind"] for x in c["packs"]} == {"pack"} and all(x["status"] for x in c["packs"])
    assert all(len(x["description"] or "") <= 300 for x in c["skills"] + c["agents"] + c["workflows"] + c["packs"])


def test_catalog_hub_entries_show_quarantine_and_approval_state(home, tmp_path):
    hub = _hub_state(tmp_path, [("evil-skill", "1.0.0", "QUARANTINED", None), ("good-skill", "2.0.0", "APPROVED", "MIT"),
                                ("good-skill", "1.0.0", "REJECTED", "MIT")])
    httpd = _catalog_server(home, catalog_hub_dir=hub)
    try:
        s, c = jget(httpd, "/api/v1/catalog")
    finally:
        httpd.shutdown(); httpd.server_close()
    by = {(e["id"], e["version"]): e for e in c["hub"]["entries"]}
    assert c["hub"]["status"] == "OK" and len(by) == 3
    assert by[("evil-skill", "1.0.0")]["quarantined"] is True and by[("evil-skill", "1.0.0")]["approved"] is False
    assert by[("evil-skill", "1.0.0")]["license"] == "unknown"
    assert by[("good-skill", "2.0.0")]["approved"] is True and by[("good-skill", "2.0.0")]["license"] == "MIT" and by[("good-skill", "2.0.0")]["current"]
    assert by[("good-skill", "1.0.0")]["status"] == "REJECTED" and not by[("good-skill", "1.0.0")]["approved"]
    assert c["counts"]["hub"] == 3


def test_catalog_hub_empty_or_corrupt_is_reported_not_guessed(home, tmp_path):
    empty = tmp_path / "nohub"
    bad = tmp_path / "badhub"
    bad.mkdir()
    (bad / "state.json").write_text("{not json", encoding="utf-8")
    for d, status in ((empty, "EMPTY"), (bad, "UNAVAILABLE")):
        httpd = _catalog_server(home, catalog_hub_dir=d)
        try:
            s, c = jget(httpd, "/api/v1/catalog")
        finally:
            httpd.shutdown(); httpd.server_close()
        assert s == 200 and c["hub"]["status"] == status and c["hub"]["entries"] == []
    assert not empty.exists()  # reading the catalog never creates hub state


def test_catalog_is_read_only_and_has_security_headers(server):
    s, h, d = req(server, path="/api/v1/catalog")
    assert s == 200 and "no-store" in h["cache-control"] and h["x-content-type-options"] == "nosniff"
    assert "script-src 'self'" in h["content-security-policy"] and "'unsafe-inline'" not in h["content-security-policy"]
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        s, h, d = req(server, method=method, path="/api/v1/catalog", headers={"Content-Type": "application/json"}, body=b"{}")
        assert s in (403, 404, 405), method
    assert req(server, path="/api/v1/catalog", host="evil.example:80")[0] == 403  # Host allow-list applies
    assert req(server, path="/api/v1/catalog?x=" + "a" * 2000)[0] == 400


def test_catalog_json_escapes_markup(home, tmp_path):
    hub = _hub_state(tmp_path, [("markup-skill", "1.0.0", "APPROVED", "MIT")])
    httpd = _catalog_server(home, catalog_hub_dir=hub)
    try:
        s, h, d = req(httpd, path="/api/v1/catalog")
    finally:
        httpd.shutdown(); httpd.server_close()
    assert b"<b>" not in d and rb"\u003cb\u003e" in d


def test_catalog_ui_uses_text_content_only_and_no_inline_script():
    static = Path(__file__).parents[1] / "src/shabi_platform/mission_control/static"
    html = (static / "index.html").read_text(encoding="utf-8")
    js = (static / "app.js").read_text(encoding="utf-8")
    assert 'id="catalog-section"' in html and 'id="catalog-btn"' in html and 'aria-expanded="false"' in html
    assert "<script>" not in html and " onclick" not in html and "style=" not in html
    assert "/api/v1/catalog" in js and "function renderCatalog" in js
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert bad not in js


def test_early_rejections_of_requests_with_bodies_never_reset_the_connection(ingest_server):
    """401/403/405/413/415 for a request that still has an unread body must arrive as a clean HTTP response, not as a
    connection reset (the OS resets a socket closed with unread data; the lingering close prevents it)."""
    body = b"{" + b" " * 100_000 + b"}"
    cases = [
        (dict(JSONH, **{"X-MC-Token": "wrong"}), "/api/v1/projects/alpha/ingest", 401),
        (dict(JSONH, **{"X-MC-Token": TOK}), "/exec", 405),
        ({"Content-Type": "text/plain", "X-MC-Token": TOK}, "/api/v1/projects/alpha/ingest", 415),
        (dict(JSONH, **{"X-MC-Token": TOK, "Sec-Fetch-Site": "cross-site"}), "/api/v1/projects/alpha/ingest", 403),
    ]
    for _ in range(15):
        for headers, path, expected in cases:
            assert _post(ingest_server, body, headers, path=path)[0] == expected
