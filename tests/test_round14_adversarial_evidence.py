from pathlib import Path

from shabi_platform import adversarial_evidence as ae

ROOT = Path(__file__).resolve().parents[1]


def test_matrix_rows_are_parsed_with_their_tests():
    cases = ae.matrix_cases(ROOT)
    assert len(cases) >= 22 and all(c["tests"] for c in cases) and cases[21]["case"] == 22
    assert any("exhausts_retries_blocks_dependants" in t for t in cases[21]["tests"])


def test_parametrized_tests_pass_only_if_every_parameter_passed():
    out = {"tests/x.py::test_a[1]": "passed", "tests/x.py::test_a[2]": "failed", "tests/x.py::test_b": "passed"}
    assert ae._agg(out, "tests/x.py::test_a") == "failed" and ae._agg(out, "tests/x.py::test_b") == "passed"
    assert ae._agg(out, "tests/x.py::test_c") == "not_run"
