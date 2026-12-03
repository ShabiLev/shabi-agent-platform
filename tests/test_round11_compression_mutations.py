"""P2-13-01 round 11: probe coverage for failing-test names and security severity, and corpus-level plausible-but-different
mutations for the hash, path:line, duplicate-id and security classes. Every mutation must be REJECTED by ``exactness_probe``."""
from __future__ import annotations

from pathlib import Path

import pytest

from shabi_platform.observability import compression as comp

FIX = Path(__file__).parent / "fixtures" / "compression"


def read(name: str) -> str:
    return (FIX / name).read_bytes().decode("utf-8")


MUTATIONS = {
    "failing-test-output.txt": [  # failing-test names: swapped for a near-identical name, every number intact
        ("test_invoice_total_rounds_half_even", "test_invoice_total_rounds_half_odd"),
        ("test_entry_count_matches", "test_entry_count_mismatch"),
        ("tests/test_billing.py:88", "tests/test_billing.py:89"),
    ],
    "security-findings.txt": [  # severity class changes and path:line shifts
        ("[CRITICAL] CWE-89", "[HIGH] CWE-89"),
        ("[HIGH] CVE-2024-3094", "[LOW] CVE-2024-3094"),
        ("[MEDIUM] GHSA", "[INFO] GHSA"),
        ("1 critical, 1 high, 1 medium, 4 low", "1 critical, 1 high, 4 medium, 1 low"),
        ("src/auth/pam.c:211", "src/auth/pam.c:212"),
        ("app/reports/filter.py:130", "app/reports/filter.py:131"),
        ("lib/import.rs:57:9", "lib/import.rs:57:19"),
    ],
    "hashes.txt": [
        ("be76331b95dfc399cd776d2fc68021e0db03cc4f", "be76331b95dfc399cd776d2fc68021e0db03cc4e"),
        ("8ed3f6ad685b959ead7022518e1af76cd816f8e8ec7ccdda1ed4018e8f2223f8", "8ed3f6ad685b959ead7022518e1af76cd816f8e8ec7ccdda1ed4018e8f2223f9"),
        ("parent a295e0bdde1938d1fbfd343e5a3e569e868e1465", "parent a295e0bdde1938d1fbfd343e5a3e569e868e1466"),
        ("tree ff70f4c33de2200b76651bbe1e54aa55fcd77447", "tree ff70f4c33de2200b76651bbe1e54aa55fcd77448"),
    ],
    "stack-trace.txt": [
        ("InvoiceService.java:214", "InvoiceService.java:241"),
    ],
    "duplicate-ids.txt": [  # one duplicate id / code / row count altered in ONE occurrence
        ("order_id=ORD-1002", "order_id=ORD-1020"),
        ("code=E11000", "code=E11001"),
        ("order_id=ORD-1001 status=DUPLICATE_KEY code=E11000 rows=1", "order_id=ORD-1001 status=DUPLICATE_KEY code=E11000 rows=2"),
        ("14 rows affected", "41 rows affected"),
    ],
}


@pytest.mark.parametrize("name,old,new", [(n, o, w) for n, muts in sorted(MUTATIONS.items()) for o, w in muts])
def test_plausible_but_different_mutation_is_rejected_by_the_exactness_probe(name, old, new):
    text = read(name)
    assert old in text, (name, old)
    altered = text.replace(old, new, 1)
    assert altered != text
    probes = comp.extract_probes(text)
    assert comp.exactness_probe(text, altered, probes), f"mutation {old!r}->{new!r} in {name} went undetected"
    assert comp.exactness_probe(text, text, probes) == []


def test_severity_and_failing_test_name_probes_are_extracted():
    sec = set(comp.extract_probes(read("security-findings.txt")))
    assert {"[CRITICAL]", "[HIGH]", "[MEDIUM]", "[LOW]", "1 critical", "4 low"} <= sec
    fail = set(comp.extract_probes(read("failing-test-output.txt")))
    assert {"test_invoice_total_rounds_half_even", "test_entry_count_matches"} <= fail


def test_probe_extraction_with_the_new_classes_stays_linear_on_adversarial_input():
    import time
    for nasty in ("test_" * 40_000, "[" * 80_000, "9 " * 60_000 + "critical", "test_" + "a" * 90_000):
        t = time.perf_counter()
        comp.extract_probes(nasty)
        assert time.perf_counter() - t < 5, nasty[:20]
