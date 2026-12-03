"""README inventory counts must equal the loaded registries (round 10: README said 32 workflows, registry has 33)."""
import re

from shabi_platform.registry import load_bundle, platform_root


def test_readme_inventory_counts_match_registry():
    b = load_bundle()
    text = (platform_root() / "README.md").read_text(encoding="utf-8")
    m = re.search(r"(\d+) agents, (\d+) skills, (\d+) governed tools, (\d+) workflows", text)
    assert m, "README inventory row missing"
    assert tuple(map(int, m.groups())) == (len(b.agents), len(b.skills), len(b.tools), len(b.workflows))
