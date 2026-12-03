"""P2-13-01 (round 14): the finite, versioned probe corpus. One plausible-but-different edit per class must be rejected by the probes;
the unmodified text must pass; the probe regexes must stay linear. HONEST SCOPE: the enumerated classes only, not every semantic edit."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from shabi_platform.observability import compression as comp

FIX = Path(__file__).parent / "fixtures" / "compression" / "probe_corpus_v2.json"
CORPUS = json.loads(FIX.read_text(encoding="utf-8"))
OPT_IN = {"context": {"compression": {"mode": "lossless"}}}


def test_corpus_is_versioned_and_every_new_class_has_cases():
    assert CORPUS["version"] == comp.PROBE_CORPUS_VERSION == "4"
    classes = {c["class"] for c in CORPUS["cases"]}
    new = {"unittest_verdict", "prose_severity", "prose_counts", "exception_name", "file_name", "endpoint", "alnum_id"}
    assert new <= classes and new <= set(comp.PROBE_PATTERNS)


@pytest.mark.parametrize("case", CORPUS["cases"], ids=[f"{c['class']}-{i}" for i, c in enumerate(CORPUS["cases"])])
def test_plausible_but_different_edit_is_detected_and_the_original_passes(case):
    probes = comp.extract_probes(case["original"])
    assert comp.exactness_probe(case["original"], case["original"], probes) == []
    assert case["altered"] != case["original"]
    assert comp.exactness_probe(case["original"], case["altered"], probes), f"undetected: {case}"


def test_each_corpus_class_is_carried_by_its_own_pattern():
    """The class named in the case is the pattern that fires (not an accident of a neighbouring pattern)."""
    for c in (c for c in CORPUS["cases"] if c["class"] != "token_boundary"):
        assert comp.PROBE_PATTERNS[c["class"]].search(c["original"]), c


def test_the_eleven_spec_classes_map_to_existing_patterns():
    assert len(comp.SPEC_PROBE_CLASSES) == 11
    for name, pats in comp.SPEC_PROBE_CLASSES.items():
        assert pats and all(p in comp.PROBE_PATTERNS for p in pats), name


def test_a_failed_probe_rejects_compression_and_returns_the_original(monkeypatch):
    text = "line one\n" + "same line here\n" * 60 + "test_a ... ok\n"
    real_expand = comp.expand
    monkeypatch.setattr(comp, "expand", lambda out: real_expand(out).replace("... ok", "... FAIL"))
    r = comp.compress(text, "repetitive_log", "lossless", OPT_IN)
    assert r["status"] in ("REJECTED", "BYPASSED") and r["output"] == text and r["applied"] is False


def test_compressed_result_reports_the_corpus_version_and_truncation_flag():
    text = "a repeated build line\n" * 40 + "tail\n"
    r = comp.compress(text, "repetitive_log", "lossless", OPT_IN)
    assert r["status"] == "COMPRESSED"
    assert r["probe_corpus_version"] == comp.PROBE_CORPUS_VERSION and r["probes_truncated"] is False


@pytest.mark.parametrize("hostile", ["a" * 40_000, "ab1-" * 10_000, "x." * 20_000, "/api/" * 8_000, "test_ok ... " * 4_000, "1" * 40_000],
                         ids=["alpha-run", "id-run", "dot-run", "api-run", "dots-run", "digit-run"])
def test_new_probe_patterns_stay_linear_on_hostile_input(hostile):
    t0 = time.perf_counter()
    comp.extract_probes(hostile)
    assert time.perf_counter() - t0 < 5.0
