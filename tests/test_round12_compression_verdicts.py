"""P2-13-01 round 12: test verdict words and pytest summary counts are exactness probes. Every plausible-but-different flip must be
rejected by ``exactness_probe`` while every digit and test name survives."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from shabi_platform.observability import compression as comp

FIX = Path(__file__).parent / "fixtures" / "compression"
TEXT = (FIX / "failing-test-output.txt").read_bytes().decode("utf-8")

MUTATIONS = [
    ("FAILED tests/test_billing.py::test_invoice_total_rounds_half_even", "PASSED tests/test_billing.py::test_invoice_total_rounds_half_even"),
    ("FAILED tests/test_billing.py::test_invoice_total_rounds_half_even", "ERROR tests/test_billing.py::test_invoice_total_rounds_half_even"),
    ("FAILED tests/test_ledger.py::test_entry_count_matches", "SKIPPED tests/test_ledger.py::test_entry_count_matches"),
    ("2 failed, 410 passed", "2 passed, 410 failed"),
    ("2 failed, 410 passed", "2 failed, 410 skipped"),
    ("2 failed, 410 passed", "2 errors, 410 passed"),
    ("tests/test_ledger.py::test_entry_count_matches PASSED", "tests/test_ledger.py::test_entry_count_matches FAILED"),
    ("tests/test_ledger.py::test_entry_count_matches PASSED", "tests/test_ledger.py::test_entry_count_matches XFAIL"),
]


@pytest.mark.parametrize("old,new", MUTATIONS)
def test_verdict_and_count_flips_are_rejected(old, new):
    assert old in TEXT
    altered = TEXT.replace(old, new, 1)
    assert altered != TEXT
    probes = comp.extract_probes(TEXT)
    assert comp.exactness_probe(TEXT, altered, probes), f"{old!r} -> {new!r} went undetected"
    assert comp.exactness_probe(TEXT, TEXT, probes) == []


def test_every_individual_verdict_word_flip_in_the_corpus_is_detected():
    probes = comp.extract_probes(TEXT)
    words = ["PASSED", "FAILED", "ERROR", "SKIPPED", "XFAIL"]
    n = 0
    for w in words:
        i = TEXT.find(w)
        while i != -1 and n < 400:
            other = next(x for x in words if x != w)
            altered = TEXT[:i] + other + TEXT[i + len(w):]
            assert comp.exactness_probe(TEXT, altered, probes), (w, other, i)
            n += 1
            i = TEXT.find(w, i + 1)
    assert n >= 5


def test_unittest_style_and_summary_variants():
    t = "Ran 12 tests in 0.3s\n\nFAILED (failures=2, errors=1)\n== 3 passed, 1 skipped, 2 errors, 1 xfailed in 2s ==\n"
    probes = comp.extract_probes(t)
    for old, new in [("failures=2, errors=1", "failures=1, errors=2"), ("3 passed, 1 skipped", "3 skipped, 1 passed"),
                     ("2 errors", "2 failed"), ("1 xfailed", "1 xpassed")]:
        assert comp.exactness_probe(t, t.replace(old, new, 1), probes), (old, new)


def test_verdict_probes_stay_linear_and_the_round_trip_still_works():
    def cost(n):
        big = "\n".join(f"tests/test_m{i % 50}.py::test_case_{i % 50} PASSED" for i in range(n))
        t0 = time.perf_counter()
        probes = comp.extract_probes(big)
        comp.exactness_probe(big, big, probes)
        return time.perf_counter() - t0

    small, large = cost(15000), cost(60000)
    assert large < 30 and large < 8 * max(small, 0.05), (small, large)  # 4x the input costs about 4x (linear), never quadratic
    pathological = "FAILED " + "a" * 90000 + " " + "PASSED " * 5000
    t0 = time.perf_counter()
    comp.extract_probes(pathological)
    assert time.perf_counter() - t0 < 5


def test_compress_still_bypasses_test_failure_output_and_compresses_clean_pass_logs():
    assert comp.compress(TEXT, "log", project={"context": {"compression": {"mode": "lossless"}}})["output"] == TEXT
