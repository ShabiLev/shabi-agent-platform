"""Artifact Engine configuration (config/artifacts.yaml) with safe defaults."""
from __future__ import annotations

import copy
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "output": {"default_root": ".shabi-artifacts", "overwrite": False, "sidecar_suffix": ".artifact.json"},
    "limits": {"max_spec_bytes": 2_000_000, "max_blocks": 5000, "max_rows": 50_000, "max_sheets": 20, "max_slides": 200, "max_nodes": 300,
               "max_edges": 1000, "max_text_chars": 100_000, "max_file_bytes": 20_000_000, "max_zip_entries": 2000,
               "max_zip_uncompressed_bytes": 100_000_000, "max_zip_ratio": 200, "max_zip_entry_bytes": 50_000_000},
    "html": {"allow_external_links": True, "allow_data_images": True, "max_data_image_bytes": 200_000},
    "placeholders": [r"\{\{", r"\}\}", r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b", r"Lorem ipsum", r"\[citation needed\]", r"<placeholder>"],
    "media": {"provider": "not-connected"},
    "renderers": [],                       # filled from config/artifacts.yaml; an empty/invalid registry fails loudly at create time
    "renderer_module_prefixes": ["shabi_platform.artifacts."],
    "egress": {"allowed_hosts": [], "blocked_classifications": ["confidential", "restricted", "secret", "internal", "pii", "customer-data"],
               "require_classification": True, "max_scan_bytes": 20_000_000},
}


def load_config(path=None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    try:
        if path is None:
            from ..registry import platform_root
            path = platform_root() / "config" / "artifacts.yaml"
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except (OSError, FileNotFoundError):
        return cfg
    for k, v in data.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        elif k in cfg:
            cfg[k] = v
    return cfg
