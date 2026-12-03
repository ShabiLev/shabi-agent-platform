"""P1-H-01: the artifact engine selects renderers from the config/artifacts.yaml registry, not from hard-coded branches."""
from __future__ import annotations

import copy
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from shabi_platform.artifacts import ArtifactError, create_artifact
from shabi_platform.artifacts import registry as R
from shabi_platform.artifacts.config import load_config

FIX = Path(__file__).resolve().parent / "fixtures" / "artifacts"
sys.path.insert(0, str(FIX))
CREATED = datetime(2026, 1, 1, tzinfo=timezone.utc)
SPEC = {"title": "Reg", "blocks": [{"type": "paragraph", "text": "hello registry"}]}


def _entry(**kw):
    e = {"id": "synthetic", "formats": ["md"], "kinds": ["report"], "module": "synthetic_renderer", "function": "render", "enabled": True,
         "required_libs": [], "license": "test fixture, no third-party code"}
    e.update(kw)
    return e


def _cfg(entries, prefixes=("shabi_platform.artifacts.", "synthetic_renderer")):
    cfg = copy.deepcopy(load_config())
    cfg["renderers"] = entries
    cfg["renderer_module_prefixes"] = list(prefixes)
    return cfg


def _make(tmp_path, cfg, fmt="md"):
    return create_artifact(kind="report", fmt=fmt, spec=SPEC, out_root=tmp_path, created=CREATED, cfg=cfg)


def test_shipped_registry_is_valid_and_covers_every_kind_format():
    cfg = load_config()
    assert R.validate_registry(cfg) == []
    from shabi_platform.artifacts.types import KIND_FORMATS
    for kind, fmts in KIND_FORMATS.items():
        for f in fmts:
            assert R.select_renderer(cfg, kind, f), (kind, f)
    assert all(e["license"] for e in cfg["renderers"])


def test_engine_has_no_hardcoded_format_dispatch():
    src = (Path(R.__file__).parent / "engine.py").read_text(encoding="utf-8")
    assert 'fmt == "docx"' not in src and "def _render" not in src and "render_docx" not in src


def test_synthetic_renderer_registered_by_yaml_only(tmp_path):
    cfg = yaml.safe_load(yaml.safe_dump(_cfg([_entry()])))  # round-trip: pure data
    res = _make(tmp_path, cfg)
    assert res.status == "PASS", res.message
    assert "SYNTHETIC-RENDERER" in Path(res.path).read_text(encoding="utf-8")
    assert res.validation["render_info"] == {"synthetic": True}


def test_disabled_renderer_is_not_available_and_writes_nothing(tmp_path):
    res = _make(tmp_path, _cfg([_entry(enabled=False)]))
    assert res.status == "NOT_AVAILABLE" and res.path is None and "no enabled renderer" in res.message
    assert not any(tmp_path.iterdir())


def test_unregistered_kind_format_is_not_available(tmp_path):
    res = _make(tmp_path, _cfg([_entry(formats=["html"])]))
    assert res.status == "NOT_AVAILABLE" and not any(tmp_path.iterdir())


def test_missing_required_library_is_not_available(tmp_path):
    res = _make(tmp_path, _cfg([_entry(required_libs=["definitely_not_installed_lib"])]))
    assert res.status == "NOT_AVAILABLE" and "definitely_not_installed_lib" in res.message and not any(tmp_path.iterdir())


def test_first_enabled_entry_wins(tmp_path):
    res = _make(tmp_path, _cfg([_entry(id="off", enabled=False, function="not_bytes"), _entry(id="on")]))
    assert res.status == "PASS"


@pytest.mark.parametrize("patch,needle", [
    ({"module": "os"}, "outside renderer_module_prefixes"),
    ({"enabled": "yes"}, "enabled must be"),
    ({"license": ""}, "license note is required"),
    ({"formats": ["exe"]}, "unknown formats"),
    ({"kinds": []}, "kinds must be"),
    ({"function": "bad name"}, "module/function"),
])
def test_invalid_registry_fails_loudly(tmp_path, patch, needle):
    with pytest.raises(ArtifactError, match=needle):
        _make(tmp_path, _cfg([_entry(**patch)]))


def test_duplicate_ids_and_missing_keys_and_empty_registry():
    assert any("duplicate id" in p for p in R.validate_registry(_cfg([_entry(), _entry()])))
    e = _entry()
    del e["license"]
    assert any("missing 'license'" in p for p in R.validate_registry(_cfg([e])))
    assert R.validate_registry(_cfg([])) == ["renderers: must be a non-empty list"]


def test_non_bytes_renderer_is_rejected(tmp_path):
    with pytest.raises(ArtifactError, match="did not return bytes"):
        _make(tmp_path, _cfg([_entry(function="not_bytes")]))
    assert not any(tmp_path.iterdir())


def test_builtin_md_through_registry_still_works(tmp_path):
    res = _make(tmp_path, load_config())
    assert res.status == "PASS" and Path(res.path).suffix == ".md"
