"""A renderer that exists ONLY as a YAML registry entry in tests (proves the engine has no hard-coded format dispatch)."""
from __future__ import annotations


def render(norm, cfg, created):
    body = "# SYNTHETIC-RENDERER\n\n" + "\n".join(f"- {b.get('text', '')}" for b in norm["blocks"] if b["type"] == "paragraph") + "\n"
    return body.encode("utf-8"), {"synthetic": True}


def not_bytes(norm, cfg, created):
    return "text, not bytes"
