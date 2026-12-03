"""Every example project profile must be a schema-valid Project Adapter, and
each must produce a sensible plan for at least one representative task."""
import pytest
import yaml
from shabi_platform.core import validate_manifest, build_plan, platform_root

EXAMPLE_NAMES = [
    "flowproof",
    "mongo-reporting",
    "ai-academy",
    "android-message-reader",
    "sql-metabase-reporting",
    "golden-data-drift",
    "api-batch-runner",
    "web-automation",
    "mobile-automation",
    "agent-platform-self",
]


def _load(name: str) -> dict:
    path = platform_root() / "examples" / name / ".shabi" / "project.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_all_example_profiles_exist_and_are_discovered():
    examples_dir = platform_root() / "examples"
    present = {p.name for p in examples_dir.iterdir() if p.is_dir()}
    for name in EXAMPLE_NAMES:
        assert name in present, f"expected example profile '{name}' under examples/"


@pytest.mark.parametrize("name", EXAMPLE_NAMES)
def test_example_profile_is_schema_valid(name):
    data = _load(name)
    errors = [e for e in validate_manifest(data) if "platform.version is pinned" not in e]
    assert errors == [], f"{name}: {errors}"


@pytest.mark.parametrize("name", EXAMPLE_NAMES)
def test_example_profile_produces_a_plan(name):
    data = _load(name)
    plan = build_plan("Implement a small improvement for this project", data)
    assert plan["workflow"]
    assert "shabi-conductor" in plan["agents"]
    assert "senior-qa" in plan["agents"]
