"""CLI vs MCP comparison harness: DESIGN ONLY. Playwright MCP is not installed or pinned, so this reports NOT_CONNECTED.

The protocol below is deterministic and tiny so a future run is comparable; nothing here launches or contacts anything."""
from __future__ import annotations

PROTOCOL = {
    "schema": "shabi-browser-ab-protocol/1",
    "arms": {"A": "direct Playwright via shabi browser run (stable fallback)", "B": "Playwright MCP server (microsoft/playwright-mcp), pinned version required"},
    "tasks": [
        {"id": "T1-title", "fixture": "tests/fixtures/browser/site/index.html", "goal": "read the h1 text", "expected": "Fixture Home"},
        {"id": "T2-form", "fixture": "tests/fixtures/browser/site/form.html", "goal": "fill #name with 'Ada', click #go, read #out", "expected": "Hello Ada"},
        {"id": "T3-count", "fixture": "tests/fixtures/browser/site/index.html", "goal": "count li elements in #list", "expected": "3"},
    ],
    "metrics": ["correct (exact match with expected)", "tool_calls (count)", "tokens (agent-reported input+output)", "wall_seconds"],
    "rules": ["same loopback fixture server, same viewport 1280x800, same model and prompt template for both arms", "3 repetitions per task per arm; report median and range",
              "a task is correct only on exact expected output; partial answers count as incorrect", "no external navigation, no real accounts, no CDP escalation in either arm",
              "results are recorded as evidence files with sha256; no claim is made before both arms ran"],
}


def status() -> dict:
    return {"status": "NOT_CONNECTED", "reason": "Playwright MCP is not installed or pinned in this repository; no CLI-vs-MCP benchmark has been run",
            "arm_A_available": True, "arm_B_available": False, "protocol": PROTOCOL}
