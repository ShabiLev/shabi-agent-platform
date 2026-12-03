"""P1-O-07: every starter template validates against the project schema and plans in dry-run without touching the filesystem."""
import pytest
import yaml

from shabi_platform.core import build_plan, manifest_schema_errors
from shabi_platform.registry import platform_root

DIR = platform_root() / "templates" / "starters"
NAMES = ["web", "api", "mobile", "data"]


def test_starter_set_is_complete():
    assert sorted(p.stem for p in DIR.glob("*.yaml")) == sorted(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_starter_validates_and_dry_run_plans(name, tmp_path, monkeypatch):
    data = yaml.safe_load((DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    assert manifest_schema_errors(data) == []
    assert "CHANGE_ME" not in str(data) and data["project"]["name"] == f"starter-{name}"
    monkeypatch.chdir(tmp_path)
    plan = build_plan("add a small feature and verify it", data)
    assert plan["workflow"] and plan["gates"]
    assert list(tmp_path.iterdir()) == []  # dry run: nothing written


def test_broken_starter_is_rejected():
    data = yaml.safe_load((DIR / "web.yaml").read_text(encoding="utf-8"))
    del data["project"]
    assert manifest_schema_errors(data)
