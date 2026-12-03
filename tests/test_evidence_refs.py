"""Shared content-addressed, versioned evidence references (spec I)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from shabi_platform import evidence_refs as er
from shabi_platform import plan_lifecycle as pl
from shabi_platform.execution.evidence import EvidenceStore

SECRET = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1"


@pytest.fixture
def store(tmp_path):
    return er.EvidenceRefStore(tmp_path / "evr")


def test_put_get_verify_list(store):
    rec = store.put("diff --git a/x b/x\n+new\n", kind="diff", source_commit="a" * 40)
    assert rec["ref"] == "sha256:" + hashlib.sha256(b"diff --git a/x b/x\n+new\n").hexdigest()
    assert rec["size"] == 24 and rec["kind"] == "diff" and rec["source_commit"] == "a" * 40 and rec["created"].endswith("Z")
    blob, meta = store.get(rec["ref"])
    assert blob == b"diff --git a/x b/x\n+new\n" and meta["sha256"] == rec["sha256"]
    assert store.verify(rec["ref"])["ok"] and store.exists(rec["ref"])
    assert [r["sha256"] for r in store.list(kind="diff")] == [rec["sha256"]] and store.list(kind="log") == []


def test_put_is_idempotent_and_content_addressed(store):
    a = store.put("same", kind="log")
    b = store.put("same", kind="log")
    assert a["ref"] == b["ref"] and len(list(store.objects.iterdir())) == 1


def test_versions_by_name(store):
    v1 = store.put("one", kind="report", name="report")
    again = store.put("one", kind="report", name="report")
    v2 = store.put("two", kind="report", name="report")
    assert (v1["version"], again["version"], v2["version"]) == (1, 1, 2) and v2["handle"] == "report@2"
    assert store.get("report@1")[0] == b"one" and store.get("report@2")[0] == b"two" and store.get("report")[0] == b"two"
    assert [r["version"] for r in store.list(name="report")] == [1, 2]
    with pytest.raises(er.EvidenceRefError):
        store.get("report@9")
    with pytest.raises(er.EvidenceRefError):
        store.get("nope@1")


def test_summary_is_redacted_and_truncated(store):
    rec = store.put("x" * 5000, kind="log", summary="token " + SECRET + " " + "y" * 1000)
    assert SECRET not in rec["summary"] and len(rec["summary"]) <= er.SUMMARY_CHARS


def test_secret_content_redacted_by_default(store):
    rec = store.put(f"line\nAPI_KEY={SECRET}\n", kind="log")
    blob, _ = store.get(rec["ref"])
    assert rec["redacted"] and rec["redactions"] >= 1 and SECRET.encode() not in blob and b"[REDACTED]" in blob


def test_secret_content_refused_on_request(store):
    with pytest.raises(er.EvidenceRefError, match="secret"):
        store.put(SECRET, kind="log", on_secret="refuse")
    assert not list(store.objects.glob("*")) if store.objects.exists() else True


@pytest.mark.parametrize("kw", [{"kind": "weird"}, {"name": "../escape"}, {"name": "a/b"}, {"source_commit": "xyz"}, {"on_secret": "x"}])
def test_put_validation(store, kw):
    with pytest.raises(er.EvidenceRefError):
        store.put("data", **{"kind": "log", **kw})


def test_size_limit(store):
    with pytest.raises(er.EvidenceRefError, match="larger"):
        store.put(b"x" * 20, kind="file", max_bytes=10)


def test_tamper_detection_and_missing(store):
    rec = store.put("original", kind="file")
    (store.objects / rec["sha256"]).write_bytes(b"tampered")
    v = store.verify(rec["ref"])
    assert not v["ok"] and "tampered" in v["problems"][0] and not store.exists(rec["ref"])
    with pytest.raises(er.EvidenceRefError, match="corrupt"):
        store.get(rec["ref"])
    (store.objects / rec["sha256"]).unlink()
    assert store.verify(rec["ref"])["problems"] == ["object missing"]
    assert not store.verify("sha256:" + "0" * 64)["ok"] and not store.verify("garbage")["ok"]


def test_metadata_tamper_detected(store):
    rec = store.put("abc", kind="file")
    mp = store.meta / f"{rec['sha256']}.json"
    meta = json.loads(mp.read_text(encoding="utf-8"))
    meta["size"] = 999
    mp.write_text(json.dumps(meta), encoding="utf-8")
    assert "size" in " ".join(store.verify(rec["ref"])["problems"])


def test_binary_blob_roundtrip(store):
    rec = store.put(bytes(range(256)), kind="file", binary="store")  # explicit opt-in: unscanned binary is stored
    assert store.get(rec["ref"])[0] == bytes(range(256)) and "binary" in rec["summary"]


def test_works_as_plan_lifecycle_evidence_store(store, tmp_path):
    rec = store.put("test output ok", kind="test-output")
    ev = {"tests": {"passed": True, "ref": rec["ref"]}}
    assert pl.verify_evidence_refs(str(tmp_path), ev, store, require_resolvable=True) == []
    bad = {"tests": {"passed": True, "ref": "sha256:" + "e" * 64}}
    assert pl.verify_evidence_refs(str(tmp_path), bad, store, require_resolvable=True)


def test_resolve_reads_execution_evidence_store_read_only(store, tmp_path):
    ex = EvidenceStore(tmp_path / "exec-evidence")
    ref = ex.put({"outcome": "passed"})
    before = sorted(p.name for p in (tmp_path / "exec-evidence").iterdir())
    r = er.resolve(ref, store, ex)
    assert r["ok"] and r["source"] == "execution-evidence"
    assert sorted(p.name for p in (tmp_path / "exec-evidence").iterdir()) == before
    mine = store.put("mine", kind="file")
    assert er.resolve(mine["ref"], store, ex)["source"] == "evidence-refs"
    assert not er.resolve("sha256:" + "9" * 64, store, ex)["ok"] and not er.resolve("sha256:" + "9" * 64, store)["ok"]


def test_mission_control_event_and_ingest(store, tmp_path):
    from shabi_platform.mission_control.eventlog import prepare_event
    from shabi_platform.mission_control.store import MissionControlStore
    rec = store.put("log body", kind="log", name="build-log", source_commit="b" * 40)
    ev = er.to_mission_control_event(rec, "proj1", "sess-1", "T1")
    assert ev["type"] == "evidence" and ev["attributes"]["evidence_sha256"] == rec["sha256"] and ev["attributes"]["sha"] == "b" * 40
    assert ev["attributes"]["evidence_ref"].startswith("log:build-log@1")
    prepare_event(ev)  # schema-valid, redacted, bounded
    res = er.feed_mission_control([rec], "proj1", "sess-1", "T1", home=tmp_path / "mc")
    assert res and MissionControlStore(tmp_path / "mc") is not None


def test_symlinked_store_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "evr"
    from linkutil import make_dir_link
    if make_dir_link(link, real) is None:
        pytest.skip("neither a symlink nor a junction can be created here")
    s = er.EvidenceRefStore(tmp_path)
    s.root = link
    s.objects, s.meta, s.names = link / "objects", link / "meta", link / "names"
    with pytest.raises(er.EvidenceRefError, match="symbolic"):
        s.put("x", kind="file")


def test_cli_put_get_verify_list(tmp_path, capsys, monkeypatch):
    from shabi_platform import cli
    p = cli.build_parser()
    f = tmp_path / "a.diff"
    f.write_bytes(b"hello diff\n")
    home = str(tmp_path / "h")

    def run(*argv):
        a = p.parse_args(["evidence", *argv, "--home", home])
        rc = a.func(a)
        return rc, capsys.readouterr().out

    rc, out = run("put", "--file", str(f), "--kind", "diff", "--name", "chg")
    rec = json.loads(out)
    assert rc == 0 and rec["handle"] == "chg@1"
    assert run("verify", rec["ref"])[0] == 0
    rc, out = run("get", "chg@1", "--meta-only")
    assert json.loads(out)["size"] == 11
    assert run("list", "--kind", "diff")[0] == 0
    (Path(home) / "evidence-refs" / "objects" / rec["sha256"]).write_bytes(b"x")
    assert run("verify", rec["ref"])[0] == 1
    assert run("get", "sha256:" + "0" * 64)[0] == 1
    assert run("verify")[0] == 1
    rc, out = run("put", "--file", str(tmp_path / "missing"), "--kind", "diff")
    assert rc == 1 and "REFUSED" in out
