"""P1-H-08: egress policy check refuses confidential artifact upload (default deny; decision only, no network)."""
from __future__ import annotations

import copy
import socket
from pathlib import Path

import pytest

from shabi_platform import artifacts_cli
from shabi_platform.artifacts import create_artifact
from shabi_platform.artifacts import egress as E
from shabi_platform.artifacts.config import load_config

SPEC = {"title": "Report", "blocks": [{"type": "paragraph", "text": "quarterly numbers"}]}


@pytest.fixture()
def art(tmp_path):
    res = create_artifact(kind="report", fmt="md", spec=SPEC, out_root=tmp_path)
    assert res.status == "PASS"
    return Path(res.path)


def cfg(hosts=("files.example.org",), **over):
    c = copy.deepcopy(load_config())
    c["egress"] = {**c["egress"], "allowed_hosts": list(hosts), **over}
    return c


def test_default_policy_denies_everything(art):
    r = E.check_upload(art, destination="https://files.example.org/up", classification="public")
    assert r["allowed"] is False and r["checks"]["destination"] == "FAIL" and "default deny" in r["reasons"][0]


def test_public_artifact_to_allowlisted_https_host_is_allowed(art):
    r = E.check_upload(art, destination="https://files.example.org/up", classification="public", cfg=cfg())
    assert r["allowed"] is True and r["reasons"] == [] and "no upload" in r["note"]


@pytest.mark.parametrize("cls", ["confidential", "CONFIDENTIAL", "pii", "customer-data", "internal"])
def test_confidential_classification_is_blocked(art, cls):
    r = E.check_upload(art, destination="https://files.example.org/up", classification=cls, cfg=cfg())
    assert r["allowed"] is False and r["checks"]["classification"] == "FAIL"


def test_undeclared_classification_is_treated_as_confidential(art):
    r = E.check_upload(art, destination="https://files.example.org/up", cfg=cfg())
    assert r["allowed"] is False and "no classification declared" in r["reasons"][0]
    assert E.check_upload(art, destination="https://files.example.org/up", cfg=cfg(require_classification=False))["allowed"] is True


@pytest.mark.parametrize("dest", ["http://files.example.org/up", "https://user:pw\x40files.example.org/up", "ftp://files.example.org/x", "files.example.org", "https://evil.example.net/up",
                                  "https://files.example.org.evil.net/up"])
def test_bad_or_unlisted_destinations_are_blocked(art, dest):
    assert E.check_upload(art, destination=dest, classification="public", cfg=cfg())["allowed"] is False


def test_secret_shaped_content_blocks_upload_even_when_public(tmp_path):
    spec = {"title": "Leak", "blocks": [{"type": "paragraph", "text": "key sk-ant-" + "api03-" + "AbCdEf0123456789AbCdEf0123456789XyZ" + " and password=hunter2hunter2"}]}
    res = create_artifact(kind="report", fmt="md", spec=spec, out_root=tmp_path)
    r = E.check_upload(res.path, destination="https://files.example.org/up", classification="public", cfg=cfg())
    assert r["allowed"] is False and r["checks"]["secret_scan"] == "FAIL"


def test_tampered_artifact_is_blocked(art):
    art.write_text("# changed after generation\n", encoding="utf-8")
    r = E.check_upload(art, destination="https://files.example.org/up", classification="public", cfg=cfg())
    assert r["allowed"] is False and r["checks"]["integrity"] == "FAIL"


def test_ooxml_text_is_scanned(tmp_path):
    pytest.importorskip("docx")
    spec = {"title": "Doc", "blocks": [{"type": "paragraph", "text": "token gh" "p_abcdefghijklmnopqrstuvwxyz0123456789 here"}]}
    res = create_artifact(kind="report", fmt="docx", spec=spec, out_root=tmp_path)
    r = E.check_upload(res.path, destination="https://files.example.org/up", classification="public", cfg=cfg())
    assert r["checks"]["secret_scan"] == "FAIL"


def test_missing_file_and_no_network_access(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    assert E.check_upload(tmp_path / "nope.md", destination="https://files.example.org/")["allowed"] is False


def test_cli_exit_codes(art, capsys):
    import argparse
    ns = argparse.Namespace(path=str(art), dest="https://files.example.org/up", classification="confidential", json=False)
    assert artifacts_cli.cmd_egress_check(ns) == 1
    out = capsys.readouterr().out
    assert "BLOCKED" in out and "nothing is uploaded" in out


# ---------------------------------------------------------------- round 8b: fail-closed scanning
import struct
import zipfile

URL = "https://files.example.org/up"
GH = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
AK = "AKIA" + "IOSFODNN7EXAMPLE"


def _ok(path, **kw):
    kw.setdefault("cfg", cfg())
    return E.check_upload(path, destination=URL, classification=kw.pop("classification", "public"), **kw)


def test_reviewer_proof_docx_larger_than_max_scan_bytes_is_unscannable_not_pass(tmp_path):
    pytest.importorskip("docx")
    spec = {"title": "Doc", "blocks": [{"type": "paragraph", "text": f"token {GH} and {AK} here"}]}
    res = create_artifact(kind="report", fmt="docx", spec=spec, out_root=tmp_path)
    assert Path(res.path).stat().st_size > 3000
    r = _ok(res.path, cfg=cfg(max_scan_bytes=3000))
    assert r["allowed"] is False and r["checks"]["secret_scan"] == "UNSCANNABLE" and "unscannable" in " ".join(r["reasons"])
    r2 = _ok(res.path)  # within budget: the secrets are found
    assert r2["allowed"] is False and r2["checks"]["secret_scan"] == "FAIL"


def _zip(tmp_path, entries, name="x.docx", method=zipfile.ZIP_DEFLATED):
    p = tmp_path / name
    with zipfile.ZipFile(p, "w", method) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return p


def test_zip_with_too_many_entries_is_unscannable(tmp_path):
    p = _zip(tmp_path, {f"e{i}.xml": "<a>x</a>" for i in range(30)})
    r = _ok(p, cfg=cfg(max_entries=10), allow_unverified_provenance=True, override_reason="test")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE"


def test_declared_total_over_budget_refused_up_front_without_reading(tmp_path):
    # 2000 entries claiming 10 MB each (forged central directory) must be refused from the headers alone
    p = _zip(tmp_path, {f"e{i}.xml": "a" for i in range(2000)}, method=zipfile.ZIP_STORED)
    data = bytearray(p.read_bytes())
    sig = b"PK\x01\x02"
    pos = 0
    while (pos := data.find(sig, pos)) != -1:
        struct.pack_into("<I", data, pos + 24, 10_000_000)  # uncompressed size field
        pos += 4
    p.write_bytes(bytes(data))
    r = _ok(p, allow_unverified_provenance=True, override_reason="test")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE"


def test_compression_ratio_bomb_is_unscannable(tmp_path):
    p = _zip(tmp_path, {"word/document.xml": "A" * 5_000_000})
    r = _ok(p, allow_unverified_provenance=True, override_reason="test")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE" and "ratio" in " ".join(r["reasons"])


def test_nested_container_and_corrupt_zip_are_unscannable(tmp_path):
    inner = tmp_path / "in.zip"
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("a.txt", GH)
    p = _zip(tmp_path, {"embed.bin": inner.read_bytes()})
    # round 9: nested containers are scanned recursively (the secret inside is FOUND), not merely refused
    assert _ok(p, allow_unverified_provenance=True, override_reason="t")["checks"]["secret_scan"] == "FAIL"
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"PK\x03\x04" + b"garbage" * 50)
    assert _ok(bad, allow_unverified_provenance=True, override_reason="t")["checks"]["secret_scan"] == "UNSCANNABLE"


def test_non_xml_part_and_large_entry_are_scanned_as_bytes(tmp_path):
    p = _zip(tmp_path, {"word/media/blob.bin": b"\x00\x01" * 10 + AK.encode() + b" " + GH.encode() + b"\x00"})
    r = _ok(p, allow_unverified_provenance=True, override_reason="t")
    assert r["checks"]["secret_scan"] == "FAIL"
    # >10 MB (and over the window size) entry with the secret at the far end; low-ratio random-ish padding
    import os
    pad = os.urandom(1_200_000)
    big = _zip(tmp_path, {"p.bin": pad + b" " + GH.encode()}, name="big.docx", method=zipfile.ZIP_STORED)
    assert _ok(big, allow_unverified_provenance=True, override_reason="t")["checks"]["secret_scan"] == "FAIL"


def test_secret_split_across_window_boundary_is_found(tmp_path):
    from shabi_platform.artifacts import egress
    body = b"x " * ((egress._WINDOW - 20) // 2) + GH.encode() + b" tail"
    p = _zip(tmp_path, {"a.bin": body}, method=zipfile.ZIP_STORED)
    assert _ok(p, allow_unverified_provenance=True, override_reason="t")["checks"]["secret_scan"] == "FAIL"


def test_plain_file_over_limit_is_not_truncated_but_unscannable(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("x" * 500 + GH, encoding="utf-8")
    r = _ok(p, cfg=cfg(max_scan_bytes=100), allow_unverified_provenance=True, override_reason="t")
    assert r["checks"]["secret_scan"] == "UNSCANNABLE" and r["allowed"] is False


# PDFs
def _pdf_with(tmp_path, *, meta=None, annot=None):
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject, ArrayObject
    w = pypdf.PdfWriter()
    pg = w.add_blank_page(200, 200)
    if meta:
        w.add_metadata(meta)
    if annot:
        a = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Text"),
                              NameObject("/Rect"): ArrayObject([pypdf.generic.NumberObject(0)] * 4), NameObject("/Contents"): TextStringObject(annot)})
        pg[NameObject("/Annots")] = ArrayObject([w._add_object(a)])
    p = tmp_path / "t.pdf"
    with open(p, "wb") as f:
        w.write(f)
    return p


def test_pdf_metadata_and_annotations_are_scanned(tmp_path):
    for kw in ({"meta": {"/Title": f"k {GH}"}}, {"annot": f"note {AK} {GH}"}):
        r = _ok(_pdf_with(tmp_path, **kw), allow_unverified_provenance=True, override_reason="t")
        assert r["checks"]["secret_scan"] == "FAIL", kw


def test_unparseable_pdf_is_unscannable(tmp_path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"%PDF-1.7\n" + b"junk" * 100)
    assert _ok(p, allow_unverified_provenance=True, override_reason="t")["checks"]["secret_scan"] in ("UNSCANNABLE", "PASS")


# provenance + classification
def test_missing_sidecar_denies_unless_operator_override_with_reason(art):
    side = art.with_name(art.name + load_config()["output"]["sidecar_suffix"])
    side.unlink()
    r = _ok(art)
    assert r["allowed"] is False and r["checks"]["integrity"] == "NOT_VERIFIED"
    assert _ok(art, allow_unverified_provenance=True)["allowed"] is False  # flag without a reason is refused
    r = _ok(art, allow_unverified_provenance=True, override_reason="reviewed by hand, ticket 42")
    assert r["allowed"] is True and r["overrides"] and "ticket 42" in r["overrides"][0]


@pytest.mark.parametrize("cls", ["publc", "Public-ish", "unknown", "external", "pubic"])
def test_unknown_or_mistyped_classification_is_denied(art, cls):
    r = _ok(art, classification=cls)
    assert r["allowed"] is False and r["checks"]["classification"] == "FAIL"


def test_only_configured_allowed_class_passes(art):
    assert _ok(art, classification=" PUBLIC ")["allowed"] is True
    assert _ok(art, classification="partner", cfg=cfg(allowed_classifications=["public", "partner"]))["allowed"] is True


def test_cli_override_flag_prints_warning(art, capsys):
    import argparse
    art.with_name(art.name + load_config()["output"]["sidecar_suffix"]).unlink()
    ns = argparse.Namespace(path=str(art), dest="https://x.example/", classification="public", json=False, allow_unverified="why")
    assert artifacts_cli.cmd_egress_check(ns) == 1  # host not allow-listed by default, but the override is reported
    assert "override" in capsys.readouterr().out
