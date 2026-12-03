"""Robust JSON extraction from CLI output that mixes human lines with one JSON document (no brittle split on banner text)."""
from __future__ import annotations

import json
import re


def json_from_output(out: str):
    """Decode the first JSON object/array that starts at the beginning of a line; raises ValueError when none parses."""
    dec = json.JSONDecoder()
    for m in re.finditer(r"(?m)^[{\[]", out):
        try:
            return dec.raw_decode(out[m.start():])[0]
        except ValueError:
            continue
    raise ValueError("no JSON document found in CLI output")
