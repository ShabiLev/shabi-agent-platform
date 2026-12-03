"""P2-8.1-04: graph edges are compared to source lines; unsupported edges are rejected. Synthetic graph fixture (no live graph, B1)."""
from __future__ import annotations

from shabi_platform.context_policy import verify_graph_edge, verify_graph_edges

SRC = {"app/a.py": "import b\n\ndef run():\n    # helper() is mentioned only in a comment\n    return b.helper_two(1)\n\n"
                   "def go():\n    return helper(2)\n"}
GOOD = {"kind": "CALLS", "source_file": "app/a.py", "source_line": 8, "target_symbol": "helper"}


def test_supported_edge_matches_the_source_line():
    assert verify_graph_edge({**GOOD, "source_line": 8}, SRC)["status"] == "SUPPORTED"


def test_edge_whose_symbol_is_not_on_the_line_is_rejected():
    assert verify_graph_edge({**GOOD, "source_line": 5}, SRC)["status"] == "UNSUPPORTED"  # helper_two is a different identifier
    assert verify_graph_edge({**GOOD, "target_symbol": "ghost"}, SRC)["status"] == "UNSUPPORTED"


def test_comment_only_mention_does_not_support_an_edge():
    assert verify_graph_edge({**GOOD, "source_line": 4}, SRC)["status"] == "UNSUPPORTED"


def test_tolerance_allows_an_off_by_one_graph_line_but_zero_does_not():
    off = {**GOOD, "source_line": 7}
    assert verify_graph_edge(off, SRC)["status"] == "UNSUPPORTED"
    assert verify_graph_edge(off, SRC, tolerance=1)["status"] == "SUPPORTED"


def test_out_of_range_missing_file_and_malformed_edges():
    assert verify_graph_edge({**GOOD, "source_line": 99}, SRC)["status"] == "UNSUPPORTED"
    assert verify_graph_edge({**GOOD, "source_file": "nope.py"}, SRC)["status"] == "NOT_VERIFIED"
    assert verify_graph_edge({"kind": "CALLS"}, SRC)["status"] == "NOT_VERIFIED"
    assert verify_graph_edge({**GOOD, "source_line": True}, SRC)["status"] == "NOT_VERIFIED"


def test_batch_is_usable_only_when_every_edge_is_supported_and_non_empty():
    ok = verify_graph_edges([{**GOOD, "source_line": 8}], SRC)
    assert ok["usable"] and not ok["rejected"]
    mixed = verify_graph_edges([{**GOOD, "source_line": 8}, {**GOOD, "target_symbol": "ghost"}], SRC)
    assert not mixed["usable"] and len(mixed["rejected"]) == 1
    assert not verify_graph_edges([], SRC)["usable"]
