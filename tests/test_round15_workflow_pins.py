"""P2-44-01 (locally verifiable part): every third-party GitHub Action is pinned to a full commit SHA and the default token is read-only."""
import re
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def test_every_action_is_pinned_to_a_full_commit_sha():
    found = 0
    for f in sorted(WF.glob("*.yml")):
        for use in re.findall(r"uses:\s*(\S+)", f.read_text(encoding="utf-8")):
            found += 1
            assert re.search(r"@[0-9a-f]{40}$", use), f"{f.name}: {use} is not pinned to a commit SHA"
    assert found >= 5


def test_default_token_is_read_only():
    for f in sorted(WF.glob("*.yml")):
        doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        assert doc.get("permissions") == {"contents": "read"}, f.name
