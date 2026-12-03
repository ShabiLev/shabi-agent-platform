"""Round 6 review regressions (evidence refs, token ledger, Mission Control server, browser governance).
Each test feeds the reviewer's input. Secret-shaped literals are concatenated (repository secret scan stays clean).
NOTE: test names avoid credential words because pytest's tmp_path embeds them in a parent directory name that the
token-log path guard rightly refuses."""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import tracemalloc
from argparse import Namespace
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import mc_fixtures as F  # noqa: E402

from shabi_platform import evidence_refs as er  # noqa: E402
from shabi_platform.browser import ScenarioError, load_scenario, visual  # noqa: E402
from shabi_platform.browser.redact import redact_text as browser_redact  # noqa: E402
from shabi_platform.mission_control.config import McError, load_config  # noqa: E402
from shabi_platform.mission_control.server import BindRefused, make_server, serve_in_thread  # noqa: E402
from shabi_platform.mission_control.store import MissionControlStore, report_markdown  # noqa: E402
from shabi_platform.observability import tokens as tk  # noqa: E402

GHP = "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
ALL_IF = "0.0." + "0.0"  # all interfaces (concatenated: the repository scan flags the literal)
ANT = "sk-" + "ant-api03-" + "AbCdEfGhIjKlMnOpQrStUvWx"
PEM_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" + "KcwggSjAgEAAoIBAQC7"


# ====================================================================== evidence refs (#9)
@pytest.fixture
def store(tmp_path):
    return er.EvidenceRefStore(tmp_path / "evr")


@pytest.mark.parametrize("doc", ['{"versions":[]}', '{"versions":"abc"}', '{"versions":[{"version":1}]}', "[]", '{"versions":[null]}', "not json"])
def test_exists_survives_corrupt_name_files(store, doc):
    store.names.mkdir(parents=True)
    (store.names / "n.json").write_text(doc, encoding="utf-8")
    assert store.exists("n") is False and store.exists("n@1") is False
    with pytest.raises(er.EvidenceRefError):
        store.get("n")
    assert store.list(name="n") in ([], store.list(name="n"))  # never raises


def test_put_survives_corrupt_name_file_and_continues_versions(store):
    store.names.mkdir(parents=True)
    (store.names / "n.json").write_text('{"versions":[]}', encoding="utf-8")
    assert store.put("one", name="n")["version"] == 1


def test_concurrent_bind_name_yields_unique_contiguous_versions(store):
    results, errors = [], []

    def work(i):
        try:
            for j in range(4):
                results.append(store.put(f"content-{i}-{j}", name="shared")["version"])
        except Exception as exc:  # pragma: no cover - the assertion below reports it
            errors.append(repr(exc))

    ts = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    assert sorted(results) == list(range(1, 25))  # no lost update, no duplicate version
    doc = json.loads((store.names / "shared.json").read_text(encoding="utf-8"))
    assert [v["version"] for v in doc["versions"]] == list(range(1, 25))
    assert not (store.names / ".names.lock").exists()  # lock released


def test_release_lock_never_deletes_someone_elses_lock(store, tmp_path):
    lock = tmp_path / "x.lock"
    lock.write_text("1 othernonce", encoding="ascii")
    er.EvidenceRefStore._release_lock(str(lock), "mynonce")
    assert lock.exists()
    er.EvidenceRefStore._release_lock(str(lock), "othernonce")
    assert not lock.exists()


def test_exists_documents_hash_not_truth():
    assert "NOT that the claim" in er.__doc__ and "MATCHING HASH" in er.__doc__


# ---- evidence redaction via the shared module
@pytest.mark.parametrize("text,secret", ids=lambda v: "c", argvalues=[
    ('{"password":"hunter2hunter2"}', "hunter2hunter2"), ("Authorization: Basic dXNlcjpwYXNz" + "d29yZA==", "dXNlcjpwYXNz"),
    ("-----BEGIN " + "PRIVATE KEY-----\n" + PEM_BODY + "\n-----END " + "PRIVATE KEY-----", PEM_BODY),
    ("amqp://" + "u:Sup3rS3cretPw@mq:5672/", "Sup3rS3cretPw"), ("https://x/?access_token=" + "abc123DEF456", "abc123DEF456"),
    ("Cookie: sessionid=abc123xyz", "abc123xyz"), ('secret="my pass phrase"', "my pass phrase"), (GHP, GHP), (ANT, ANT),
])
def test_evidence_put_redacts_with_shared_patterns(store, text, secret):
    rec = store.put(text, kind="log")
    blob, _ = store.get(rec["ref"])
    assert secret.encode() not in blob and rec["redacted"] and secret not in rec["summary"]
    with pytest.raises(er.EvidenceRefError):
        store.put(text, kind="log", on_secret="refuse")


def test_evidence_keeps_commit_ids_and_sha256_digests(store):
    text = "commit " + "a" * 40 + " sha256 " + "b" * 64
    rec = store.put(text, kind="log")
    assert store.get(rec["ref"])[0] == text.encode() and not rec["redacted"]


@pytest.mark.parametrize("enc", ["utf-16", "utf-16-le", "utf-16-be", "utf-8-sig"])
def test_evidence_decodes_utf16_and_bom_before_redacting(store, enc):
    secret = "hunter2hunter2"
    blob_in = ("password=" + secret + "\nok").encode(enc)
    rec = store.put(blob_in, kind="log")
    blob, _ = store.get(rec["ref"])
    assert secret.encode() not in blob and secret.encode("utf-16-le") not in blob and rec["redacted"]
    with pytest.raises(er.EvidenceRefError):
        store.put(blob_in, kind="log", on_secret="refuse")


def test_evidence_binary_is_hash_only_or_refused(store):
    data = bytes(range(256)) + b"\x00password=hunter2hunter2"
    rec = store.put(data, kind="file")
    assert rec["hash_only"] and not (store.objects / rec["sha256"]).exists()
    assert store.exists(rec["ref"]) is False and "hash-only" in store.verify(rec["ref"])["problems"][0]
    with pytest.raises(er.EvidenceRefError):
        store.get(rec["ref"])
    with pytest.raises(er.EvidenceRefError, match="binary"):
        store.put(data, kind="file", on_secret="refuse")
    kept = store.put(data, kind="file", binary="store")
    assert store.get(kept["ref"])[0] == data
    with pytest.raises(er.EvidenceRefError):
        store.put(data, binary="bogus")


# ====================================================================== tokens (#7)
@pytest.mark.parametrize("model", [GHP, ANT, "AK" + "IA" + "IOSFODNN7EXAMPLE", "xo" + "xb-1234567890-AbCdEfGhIjKl"], ids=["ghp", "ant", "aws", "slack"])
def test_safe_id_hashes_secret_shaped_ids(model):
    rec = tk.normalize_record({"source": "native", "input_tokens": 1, "model": model, "session_id": model, "agent": model})
    for k in ("model", "session_id", "agent"):
        assert rec[k].startswith("h:") and model not in rec[k]
    assert tk.normalize_record({"source": "native", "input_tokens": 1, "model": "claude-sonnet-4-5"})["model"] == "claude-sonnet-4-5"


@pytest.mark.parametrize("metric", list(tk.ALL_METRICS))
@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan")])
def test_non_finite_numbers_rejected_for_every_metric(metric, bad):
    with pytest.raises(tk.TokenError):
        tk.normalize_record({"source": "native", "input_tokens": 1, metric: bad})


def test_json_infinity_literal_in_a_log_is_rejected(tmp_path):
    p = tmp_path / "t.jsonl"
    line = ('{"type":"assistant","requestId":"r","message":{"id":"m","model":"m1","usage":{"input_tokens":1,"output_tokens":Infinity}}}\n')
    p.write_text(line, encoding="utf-8")
    assert tk.ingest_log("claude-code", p) == []


def test_over_long_lines_are_bounded_and_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(tk, "MAX_LINE_BYTES", 64 * 1024)
    p = tmp_path / "t.jsonl"
    good = '{"type":"assistant","requestId":"r","message":{"id":"m","model":"m1","usage":{"input_tokens":3,"output_tokens":4}}}\n'
    with open(p, "wb") as fh:
        fh.write(good.encode())
        fh.write(b'{"x":"' + b"a" * (20 * 1024 * 1024) + b'"}\n')  # 20 MB single line
        fh.write(good.replace('"m"', '"m2"').encode())
    tracemalloc.start()
    out = tk.ingest_log("claude-code", p)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert len(out) == 2 and peak < 4 * 1024 * 1024, peak


def test_ledger_over_long_line_counts_as_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(tk, "MAX_LEDGER_LINE_BYTES", 4096)
    led = tk.TokenLedger(tmp_path)
    led.append([{"source": "native", "input_tokens": 1}])
    with open(led.path, "ab") as fh:
        fh.write(b"x" * 1_000_000 + b"\n")
    r = led.read()
    assert r["corrupt_lines"] == 1 and len(r["records"]) == 1 and not r["chain_ok"]


def test_deeply_nested_json_does_not_crash_ingest_or_ledger(tmp_path):
    p = tmp_path / "t.jsonl"
    good = '{"type":"assistant","requestId":"r","message":{"id":"m","model":"m1","usage":{"input_tokens":3,"output_tokens":4}}}\n'
    p.write_bytes(b"[" * 200_000 + b"\n" + good.encode())
    assert len(tk.ingest_log("claude-code", p)) == 1
    codex = tmp_path / "rollout-1.jsonl"
    codex.write_bytes(b"[" * 200_000 + b"\n")
    assert tk.ingest_log("codex", codex) == []
    led = tk.TokenLedger(tmp_path / "led")
    led.append([{"source": "native", "input_tokens": 1}])
    with open(led.path, "ab") as fh:
        fh.write(b"[" * 200_000 + b"\n")
    assert led.read()["corrupt_lines"] == 1


def test_ledger_rejects_wrong_typed_entries(tmp_path):
    led = tk.TokenLedger(tmp_path)
    led.append([{"source": "native", "input_tokens": 1}])
    with open(led.path, "ab") as fh:
        fh.write(b'{"seq":"x","prev":1,"record":[],"hash":2}\n')
    assert led.read()["corrupt_lines"] == 1 and led.append([{"source": "native", "input_tokens": 2}])["accepted"] == 1


@pytest.mark.parametrize("parts", [(".ssh",), ("secrets",), ("credentials",), (".aws",), ("auth",), ("project", "cookies")])
def test_log_path_refuses_credential_looking_parent_directories(tmp_path, parts):
    d = tmp_path.joinpath(*parts)
    d.mkdir(parents=True)
    p = d / "t.jsonl"
    p.write_text("{}\n", encoding="utf-8")
    with pytest.raises(tk.TokenError, match="credential store"):
        tk.ingest_log("claude-code", p)


def _make_link(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        return r.returncode == 0
    return False


def test_log_path_refuses_symlink_or_junction_parent(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "t.jsonl").write_text("{}\n", encoding="utf-8")
    link = tmp_path / "linked"
    if not _make_link(link, real):
        pytest.skip("cannot create a symlink/junction here")
    with pytest.raises(tk.TokenError, match="symbolic link or junction"):
        tk.ingest_log("claude-code", link / "t.jsonl")
    assert tk.ingest_log("claude-code", real / "t.jsonl") == []  # the real path is fine


# ====================================================================== mission control (#4, #11)
@pytest.fixture
def home(tmp_path):
    return F.make_home(tmp_path)


def _get(port, path, headers=None):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, body


@pytest.mark.parametrize("host", ["evil.example.com", "localhost.evil.com", "my-nas", "0x7f.1", "a.b"])
def test_allow_remote_refuses_hostnames_before_binding(home, host):
    with pytest.raises(BindRefused, match="IP literal"):
        make_server(home, host, 0, allow_remote=True)
    with pytest.raises(BindRefused):
        make_server(home, host, 0)


def test_remote_bind_requires_read_token_for_gets_but_not_static_assets(home):
    h = make_server(home, ALL_IF, 0, allow_remote=True)
    serve_in_thread(h)
    try:
        port = h.server_address[1]
        tok = h.read_token
        assert tok and len(tok) >= 32
        assert _get(port, "/api/v1/projects")[0] == 401
        assert _get(port, "/api/v1/health")[0] == 401
        assert _get(port, "/api/v1/projects", {"X-MC-Read-Token": "wrong" * 8})[0] == 401
        assert _get(port, "/api/v1/projects", {"X-MC-Read-Token": tok})[0] == 200
        assert _get(port, "/api/v1/projects", {"Authorization": "Bearer " + tok})[0] == 200
        assert _get(port, "/api/v1/projects/alpha/summary", {"X-MC-Read-Token": tok})[0] == 200
        assert _get(port, "/")[0] == 200  # static assets carry no project data
    finally:
        h.shutdown()
        h.server_close()


def test_remote_bind_accepts_explicit_read_token_and_loopback_has_none(home):
    h = make_server(home, ALL_IF, 0, allow_remote=True, read_token="r" * 40)
    try:
        assert h.read_token == "r" * 40
    finally:
        h.server_close()
    h = make_server(home, "127.0.0.1", 0, read_token="ignored" * 6)
    serve_in_thread(h)
    try:
        assert h.read_token is None and _get(h.server_address[1], "/api/v1/projects")[0] == 200
    finally:
        h.shutdown()
        h.server_close()


def test_serve_never_prints_tokens_and_writes_owner_only_files(home, tmp_path, monkeypatch, capsys):
    from shabi_platform import mission_control_cli as cli
    from shabi_platform.mission_control import server as srv
    seen = {}

    class FakeHttpd:
        server_address = (ALL_IF, 1)

        def __init__(self, ingest_token):
            self.read_token = "R" + "x" * 40
            seen["ingest"] = ingest_token

        def serve_forever(self, poll_interval=0.25):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(srv, "make_server", lambda store, host, port, **kw: FakeHttpd(kw["ingest_token"]))
    args = Namespace(port=1, host=ALL_IF, enable_ingest=True, allow_remote=True, allowed_host=None, demo=False, home=str(tmp_path / "h2"))
    assert cli.cmd_serve(args) == 0
    out = capsys.readouterr().out
    assert seen["ingest"] and seen["ingest"] not in out and ("R" + "x" * 40) not in out
    assert "PLAIN HTTP" in out and "no TLS" in out
    ip, rp = tmp_path / "h2" / "ingest-token", tmp_path / "h2" / "read-token"
    assert ip.read_text() == seen["ingest"] and rp.read_text() == "R" + "x" * 40
    assert str(ip) in out and str(rp) in out
    if os.name != "nt":
        assert oct(ip.stat().st_mode & 0o777) == "0o600" and oct(rp.stat().st_mode & 0o777) == "0o600"


def test_secret_file_is_replaced_not_followed(tmp_path):
    from shabi_platform.mission_control_cli import write_secret_file
    p = tmp_path / "t"
    write_secret_file(p, "one")
    write_secret_file(p, "two")
    assert p.read_text() == "two"


def test_markdown_report_escapes_registry_values(home):
    rep = home.model("alpha").report()
    evil = "x|y\n# injected heading <img src=x onerror=1> [l](http://e/) `c`"
    rep["summary"]["name"] = evil
    rep["mode"] = evil
    rep["summary"]["freshness"]["reason"] = evil
    rep["tasks"][0]["owner"] = evil
    rep["tasks"][0]["id"] = evil
    md = report_markdown(rep)
    import re
    unescaped = re.compile(r"(?<!\\)[<>\[\]`]")
    assert not [ln for ln in md.splitlines() if "injected" in ln and unescaped.search(ln)]  # no live HTML, link or code markup
    assert "\n# injected" not in md and [ln for ln in md.splitlines() if ln.startswith("# ")] == [md.splitlines()[0]]
    assert md.splitlines()[0].startswith("# Mission Control report: x\\|y \\# injected")
    rows = [ln for ln in md.splitlines() if ln.startswith("| ") and "injected" in ln]
    assert rows and all(ln.count("|") - ln.count("\\|") == 8 for ln in rows)  # 7 cells => 8 unescaped pipes


def test_project_count_is_capped_per_home(tmp_path):
    cfg = load_config({"eventlog": {"max_projects": 2}})
    s = MissionControlStore(tmp_path / "h", config=cfg)
    s.ingest("p1", [F.ev(1, "session.start", project="p1")])
    s.ingest("p2", [F.ev(1, "session.start", project="p2")])
    with pytest.raises(McError, match="project limit"):
        s.ingest("p3", [F.ev(1, "session.start", project="p3")])
    with pytest.raises(McError, match="project limit"):
        s.registry.register("p3")
    assert s.ingest("p1", [F.ev(2, "session.end", project="p1")])["accepted"] == 1  # existing projects keep working
    s.registry.register("p1", name="renamed")  # re-registering an existing project is not growth


def test_slow_drip_ingest_post_hits_the_total_deadline(tmp_path):
    cfg = load_config({"server": {"ingest_deadline_seconds": 1.0, "request_timeout_seconds": 5}})
    store = F.make_home(tmp_path, config=cfg)
    tok = "tok-" + "x" * 30
    h = make_server(store, port=0, ingest_token=tok)
    serve_in_thread(h)
    try:
        s = socket.create_connection(("127.0.0.1", h.server_address[1]), timeout=10)
        port = h.server_address[1]
        s.sendall((f"POST /api/v1/projects/alpha/ingest HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
                   f"X-MC-Token: {tok}\r\nContent-Length: 200\r\n\r\n").encode())
        t0 = time.monotonic()
        got = b""
        try:
            for _ in range(40):
                s.sendall(b" ")  # one byte per 0.3 s: always inside the 5 s per-recv timeout
                time.sleep(0.3)
                s.settimeout(0.01)
                try:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    got += chunk
                    break
                except (socket.timeout, BlockingIOError):
                    pass
        except OSError:
            pass
        assert time.monotonic() - t0 < 4.0, "server kept the slow-drip connection open past the total deadline"
        assert b"400" in got or got == b"" or b"deadline" in got
        s.close()
    finally:
        h.shutdown()
        h.server_close()


def test_log_tail_truncation_is_not_detectable_documented_limitation(tmp_path):
    store = F.make_home(tmp_path, with_plan=False, events=False)
    store.ingest("alpha", [F.ev(i, "task.action", "T1", project="alpha", message="m") for i in range(1, 4)])
    seg = next((tmp_path / "mc-home" / "projects" / "alpha").glob("events-*.jsonl"))
    lines = seg.read_bytes().splitlines(keepends=True)
    seg.write_bytes(b"".join(lines[:-1]))  # drop the newest event: no external anchor exists to notice
    r = MissionControlStore(tmp_path / "mc-home").model("alpha")
    assert r.summary()["integrity"]["chain_gaps"] == 0 and r.summary()["integrity"]["events"] == 2
    doc = (Path(__file__).resolve().parents[1] / "docs" / "MISSION_CONTROL.md").read_text(encoding="utf-8")
    assert "truncation" in doc and "not detectable" in doc


# ====================================================================== browser (#2, #5, #9)
BASE = {"id": "t-one", "version": 1, "description": "a scenario", "target": {"url": "http://127.0.0.1:9/"}, "allowed_hosts": ["127.0.0.1:9"],
        "steps": [{"action": "goto", "path": "/index.html"}]}


def _write(tmp_path, data):
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def test_browser_redaction_of_basic_and_json_credentials():
    out = browser_redact("Authorization: Basic dXNlcjpwYXNz" + "d29yZA== " + '{"password":"hunter2hunter2"}')
    assert "dXNlcjpwYXNz" not in out and "Basic" not in out and "hunter2hunter2" not in out


def test_browser_redaction_redacts_before_truncating():
    secret = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
    out = browser_redact("x" * 380 + " " + secret, limit=400)
    assert secret[:8] not in out and "sk-A1b2" not in out


@pytest.mark.parametrize("url", ["http://127.0.0.1:9\x40evil.com/", "http://127.0.0.1:9\\\x40evil.com/", "http://evil.com\\\x40127.0.0.1:9/",
                                 "http://user@127.0.0.1:9/", "http://127.0.0.1:9/a@b", "http://127.0.0.1:9/a\\b", "http://127.0.0.1:9/ x",
                                 "http://127.0.0.1:0/", "http://127.0.0.1:65536/", "http://127.0.0.1:99999/", "http://127.0.0.1:-1/"])
def test_scenario_rejects_host_confusion_and_bad_ports(tmp_path, url):
    with pytest.raises(ScenarioError):
        load_scenario(_write(tmp_path, {**BASE, "target": {"url": url}}))


@pytest.mark.parametrize("hosts", [["127.0.0.1"], ["localhost"], ["127.0.0.1:0"], ["127.0.0.1:65536"], ["127.0.0.1:99999"], ["evil.com:80"]])
def test_allowed_hosts_need_explicit_valid_port_and_loopback(tmp_path, hosts):
    with pytest.raises(ScenarioError):
        load_scenario(_write(tmp_path, {**BASE, "allowed_hosts": hosts}))


def test_target_url_must_be_listed_with_its_port(tmp_path):
    with pytest.raises(ScenarioError, match="explicit port"):
        load_scenario(_write(tmp_path, {**BASE, "target": {"url": "http://127.0.0.1:8080/"}}))  # another loopback port: no implicit allowance
    sc = load_scenario(_write(tmp_path, {**BASE, "target": {"url": "http://127.0.0.1:8080/"}, "allowed_hosts": ["127.0.0.1:8080", "localhost:9"]}))
    assert sc["target"]["url"].endswith(":8080/")


def test_goto_path_rejects_backslash_and_protocol_relative(tmp_path):
    for bad in ("/a\\b", "//evil.com/x", "/a\x01b"):
        with pytest.raises(ScenarioError):
            load_scenario(_write(tmp_path, {**BASE, "steps": [{"action": "goto", "path": bad}]}))


def test_chromium_launch_args_disable_webrtc_and_dns_prefetch():
    from shabi_platform.browser import runner
    args = runner.CHROMIUM_ARGS
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in args and "--webrtc-ip-handling-policy=disable_non_proxied_udp" in args
    assert any("dns-prefetch" in a or "NetworkPrediction" in a for a in args)


def test_runner_passes_the_args_to_chromium_only(tmp_path):
    pytest.importorskip("playwright.sync_api")
    from shabi_platform.browser import runner
    calls = {}

    class Launcher:
        def __init__(self, name):
            self.name = name

        def launch(self, **kw):
            calls[self.name] = kw
            raise RuntimeError("doesn't exist: not installed")

    class FakePw:
        chromium, firefox = Launcher("chromium"), Launcher("firefox")

    d = tmp_path / "site"
    d.mkdir()
    sc = load_scenario(_write(tmp_path, {**BASE, "target": {"dir": "site"}, "allowed_hosts": [], "browsers": ["chromium", "firefox"]}))
    doc = runner.run_scenario(sc, evidence_dir=tmp_path / "ev", pw=FakePw())
    assert calls["chromium"]["args"] == runner.CHROMIUM_ARGS and "args" not in calls["firefox"] and doc["status"] == "PARTIAL"


def test_runner_origin_gate_has_no_any_port_entries():
    src = (Path(__file__).resolve().parents[1] / "src" / "shabi_platform" / "browser" / "runner.py").read_text(encoding="utf-8")
    assert "(p.hostname, None)" not in src and "int(pp) if pp else None" not in src


# ---- baselines: reviewer identity, HMAC attestation, atomic + link-safe writes
pil = pytest.importorskip("PIL")


def _png(path, color=(10, 20, 30)):
    from PIL import Image
    Image.new("RGB", (20, 10), color).save(path)
    return path


def _wb(d, shots, **kw):
    base = dict(reason="initial reviewed baseline", reviewer="qa-lead", scenario_sha="0" * 64, versions={}, actor="dev-bot")
    base.update(kw)
    return visual.write_baselines(d, shots, **base)


def test_baseline_reviewer_must_differ_from_actor_or_confirm(tmp_path):
    shot = _png(tmp_path / "s.png")
    with pytest.raises(visual.BaselineError, match="same identity"):
        _wb(tmp_path / "bl", {"k": shot}, reviewer="Dev-Bot", actor="dev-bot")  # case-insensitive
    assert not (tmp_path / "bl" / "baseline.json").exists()
    man = _wb(tmp_path / "bl", {"k": shot}, reviewer="dev-bot", actor="dev-bot", confirm=True)
    h = man["history"][-1]
    assert h["self_review_confirmed"] is True and h["actor"] == "dev-bot" and h["reviewer"] == "dev-bot"
    man = _wb(tmp_path / "bl", {"k": shot})
    assert man["history"][-1]["self_review_confirmed"] is False and man["history"][-1]["actor"] == "dev-bot"


def test_baseline_default_actor_is_the_os_user(tmp_path, monkeypatch):
    monkeypatch.setenv("USERNAME", "alice")
    monkeypatch.setenv("USER", "alice")
    shot = _png(tmp_path / "s.png")
    with pytest.raises(visual.BaselineError):
        visual.write_baselines(tmp_path / "bl", {"k": shot}, reason="a sufficiently long reason", reviewer="alice", scenario_sha="0" * 64, versions={})


def test_update_baselines_checks_reviewer_before_running_anything(tmp_path):
    from shabi_platform.browser.runner import update_baselines
    sc = load_scenario(_write(tmp_path, {**BASE, "target": {"dir": "site"}, "allowed_hosts": []}))
    with pytest.raises(visual.BaselineError, match="same identity"):
        update_baselines(sc, baseline_root=tmp_path, evidence_dir=tmp_path / "ev", reason="a long enough reason", reviewer="me", actor="me")
    assert not (tmp_path / "ev").exists()


def test_cli_baseline_has_actor_and_confirm_flags():
    from shabi_platform.cli import build_parser
    a = build_parser().parse_args(["browser", "baseline", "x.yaml", "--reason", "long enough reason", "--reviewer", "r", "--actor", "a", "--confirm"])
    assert a.actor == "a" and a.confirm is True
    b = build_parser().parse_args(["browser", "baseline", "x.yaml", "--reason", "long enough reason", "--reviewer", "r"])
    assert b.actor is None and b.confirm is False


def test_baseline_manifest_is_hmac_attested_and_edit_detected(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    d = tmp_path / "bl"
    _wb(d, {"k": _png(tmp_path / "s.png")})
    assert (d / "baseline.json.hmac").is_file()
    assert visual.check_baseline(d, "k")[1] is None
    # attacker swaps the image AND rewrites the manifest checksum to match: only the HMAC notices
    other = _png(tmp_path / "o.png", (200, 1, 2))
    (d / "k.png").write_bytes(other.read_bytes())
    man = json.loads((d / "baseline.json").read_text(encoding="utf-8"))
    import hashlib
    man["files"]["k.png"]["sha256"] = hashlib.sha256(other.read_bytes()).hexdigest()
    (d / "baseline.json").write_text(json.dumps(man, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    p, why = visual.check_baseline(d, "k")
    assert p is None and why.startswith("BASELINE_TAMPERED") and "HMAC" in why


def test_committed_baselines_without_sidecar_still_verify_by_checksum(tmp_path):
    d = tmp_path / "bl"
    _wb(d, {"k": _png(tmp_path / "s.png")})
    (d / "baseline.json.hmac").unlink()  # committed baselines carry no per-user attestation
    assert visual.check_baseline(d, "k")[1] is None


def test_baseline_write_is_atomic_and_leaves_no_temp_files(tmp_path):
    d = tmp_path / "bl"
    _wb(d, {"k": _png(tmp_path / "s.png")})
    _wb(d, {"k": _png(tmp_path / "s2.png", (9, 9, 9))}, reviewer="other-qa")
    assert sorted(p.name for p in d.iterdir() if p.name.endswith(".tmp")) == []


def test_baseline_write_does_not_follow_planted_symlink(tmp_path):
    d = tmp_path / "bl"
    d.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("precious", encoding="utf-8")
    try:
        os.symlink(victim, d / "k.png")
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks here")
    with pytest.raises(visual.BaselineError, match="symbolic link"):
        _wb(d, {"k": _png(tmp_path / "s.png")})
    assert victim.read_text(encoding="utf-8") == "precious"
    assert visual.check_baseline(d, "k")[1].startswith("BASELINE_TAMPERED") or visual.check_baseline(d, "k")[0] is None


def test_baseline_refuses_symlinked_baseline_directory_and_screenshot(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    shot = _png(tmp_path / "s.png")
    if _make_link(link, real):
        with pytest.raises(visual.BaselineError, match="directory"):
            _wb(link / "bl", {"k": shot}) if False else _wb(link, {"k": shot})
    shot_link = tmp_path / "shot-link.png"
    try:
        os.symlink(shot, shot_link)
    except (OSError, NotImplementedError):
        return
    with pytest.raises(visual.BaselineError, match="screenshot"):
        _wb(tmp_path / "bl2", {"k": shot_link})
