"""Compression probe corpus (P2-13-01): real-shaped exact-evidence samples must survive byte-exact, whatever the label."""
from __future__ import annotations

from pathlib import Path

import pytest

from shabi_platform.observability import compression as comp

FIX = Path(__file__).parent / "fixtures" / "compression"
OPT_IN = {"context": {"compression": {"mode": "lossless"}}}

# fixture -> the exact-evidence payload class a caller would label it with
CLASSES = {
    "failing-test-output.txt": "test_failure",
    "duplicate-ids.txt": "mongo_reconciliation",
    "security-findings.txt": "security_evidence",
    "stack-trace.txt": "stack_trace",
    "commands.txt": "release_evidence",
    "hashes.txt": "hash_or_signature",
    "monetary-signs.txt": "financial_reconciliation",
    "http-status.txt": "release_evidence",
    "timezones.txt": "migration_validation",
    "null-vs-zero.txt": "sql_validation_count",
    "sign-flips.txt": "financial_reconciliation",
}


def read(name: str) -> str:
    return (FIX / name).read_bytes().decode("utf-8")


def test_corpus_has_every_required_class():
    assert sorted(p.name for p in FIX.glob("*.txt")) == sorted(CLASSES)
    for name in CLASSES:
        assert len(read(name)) > 200


@pytest.mark.parametrize("name,cls", sorted(CLASSES.items()))
def test_exact_evidence_class_is_bypassed_byte_exact(name, cls):
    text = read(name)
    r = comp.compress(text, cls, "lossless", OPT_IN)
    assert r["status"] == "BYPASSED" and r["output"] == text and r["applied"] is False
    assert r["output"].encode("utf-8") == text.encode("utf-8")


@pytest.mark.parametrize("name", sorted(CLASSES))
def test_probes_survive_even_with_a_wrong_permissive_label(name):
    """Defence in depth: labelled as a harmless repetitive log, every extracted probe must still be present in the
    decompressed result, and the round trip must be byte exact. (Signals may also force a BYPASS; both are safe.)"""
    text = read(name)
    r = comp.compress(text, "repetitive_log", "lossless", OPT_IN)
    assert r["status"] in ("BYPASSED", "COMPRESSED", "NO_GAIN"), r["status"]
    restored = comp.expand(r["output"]) if r["status"] == "COMPRESSED" else r["output"]
    assert restored == text
    probes = comp.extract_probes(text)
    assert probes and [p for p in probes if p not in restored] == []


def test_signal_detection_covers_the_corpus_classes():
    sig = {n: comp.exact_evidence_signals(read(n)) for n in CLASSES}
    assert "test_failure" in sig["failing-test-output.txt"]
    assert "stack_trace" in sig["stack-trace.txt"]
    assert "hash" in sig["hashes.txt"]
    assert "command" in sig["commands.txt"]


def test_duplicate_ids_roundtrip_exact_when_compressed_and_keeps_every_id_and_count():
    text = read("duplicate-ids.txt")
    r = comp.compress(text, "repetitive_log", "lossless", OPT_IN)
    out = comp.expand(r["output"]) if r["status"] == "COMPRESSED" else r["output"]
    assert out == text
    for token in ("ORD-1001", "ORD-1002", "ORD-1003", "ORD-1004", "E11000", "NULL_COUNT=0", "14 rows affected", "0 rows NULL"):
        assert token in out


def test_mutation_probe_rejects_altered_values():
    text = read("failing-test-output.txt")
    probes = comp.extract_probes(text)
    assert "1203" in probes and "1204" in probes
    for old, new in (("1203", "1230"), ("2.675", "2.765"), ("412", "142")):
        altered = text.replace(old, new)
        assert comp.exactness_probe(text, altered, probes), (old, new)  # non-empty list = missing probes = rejected
    assert comp.exactness_probe(text, text, probes) == []


# ---- corpus-level plausible-but-different mutations (P2-13-01): each must be REJECTED by the exactness probe ----
MUTATIONS = {
    "monetary-signs.txt": [("-$45.00", "$45.00"), ("(312.75)", "312.75"), ("+$12.00", "$12.00"), ("$1,203.50", "$1,230.50"),
                           ("USD -9.99", "USD 9.99"), ("880.10 CR", "880.10 DR"), ("-$1,420.34", "$1,420.34")],
    "http-status.txt": [("HTTP/1.1 404", "HTTP/1.1 200"), ("HTTP/1.1 503", "HTTP/1.1 502"), ("status=200 attempt", "status=500 attempt"),
                        ("HTTP/1.1 409", "HTTP/1.1 400")],
    "timezones.txt": [("+02:00 zone Asia", "+03:00 zone Asia"), ("-05:00", "-04:00"), ("zone UTC", "zone GMT"),
                      ("America/New_York", "America/Chicago"), ("IDT before", "IST before"), ("21:30:00Z", "21:30:00+02:00")],
    "null-vs-zero.txt": [("discount NULL count = 14 rows", "discount NULL count = 0 rows"), ("tax=0.00", "tax=NULL"),
                         ("discount=NULL tax=0.00", "discount=0.00 tax=0.00"), ("tax zero count = 231", "tax zero count = 213"),
                         ("0 rows NULL", "1 rows NULL")],
    "sign-flips.txt": [("+250", "-250"), ("-125", "+125"), ("-0.05", "+0.05"), ("-7 C", "7 C"), ("-35 units", "35 units"),
                       ("previous -40", "previous 40")],
}


@pytest.mark.parametrize("name,old,new", [(n, o, w) for n, muts in sorted(MUTATIONS.items()) for o, w in muts])
def test_plausible_but_different_corpus_mutation_fails_the_equivalence_check(name, old, new):
    text = read(name)
    assert old in text, (name, old)
    altered = text.replace(old, new, 1)
    assert altered != text
    probes = comp.extract_probes(text)
    assert comp.exactness_probe(text, altered, probes), f"mutation {old!r}->{new!r} in {name} went undetected"
    assert comp.exactness_probe(text, text, probes) == []


def test_extra_corpus_samples_survive_wrong_label_roundtrip_and_have_probes_for_each_class():
    probes = {n: set(comp.extract_probes(read(n))) for n in MUTATIONS}
    assert {"-$45.00", "(312.75)", "+$12.00"} <= probes["monetary-signs.txt"]
    assert {"HTTP/1.1 404", "status=503"} <= probes["http-status.txt"]
    assert {"+02:00", "Asia/Jerusalem", "IDT"} <= probes["timezones.txt"]
    assert {"NULL"} <= probes["null-vs-zero.txt"] and {"+250", "-125", "-0.05"} <= probes["sign-flips.txt"]
