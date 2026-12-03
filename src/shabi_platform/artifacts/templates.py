"""Template discovery with validated metadata (templates/*.yaml, schemas/artifact-template.schema.json)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from ..schemas import load_json_schema
from .types import KIND_FORMATS, ArtifactError

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def _validate(data: Any, name: str) -> dict:
    errs = sorted(Draft202012Validator(load_json_schema("artifact-template.schema.json")).iter_errors(data), key=lambda e: list(e.path))
    if errs:
        raise ArtifactError(f"invalid template {name}: " + "; ".join(f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errs[:5]))
    for f in data["formats"]:
        if f not in KIND_FORMATS[data["kind"]]:
            raise ArtifactError(f"invalid template {name}: format {f!r} is not valid for kind {data['kind']!r}")
    if data["id"] != Path(name).stem:
        raise ArtifactError(f"invalid template {name}: id {data['id']!r} must match the file name")
    return data


def discover(directory: Path | None = None) -> dict[str, dict]:
    """Load and validate every template. A malformed template fails loudly instead of being skipped."""
    d = Path(directory) if directory else TEMPLATE_DIR
    out: dict[str, dict] = {}
    for p in sorted(d.glob("*.yaml")):
        with open(p, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        t = _validate(data, p.name)
        if t["id"] in out:
            raise ArtifactError(f"duplicate template id {t['id']}")
        out[t["id"]] = t
    return out


def get_template(template_id: str, directory: Path | None = None) -> dict:
    t = discover(directory)
    if template_id not in t:
        raise ArtifactError(f"unknown template {template_id!r}; known: {', '.join(sorted(t))}")
    return t[template_id]


def check_spec_against_template(tpl: dict, spec: dict, fmt: str) -> list[str]:
    """Return human-readable problems (empty when the spec satisfies the template)."""
    problems: list[str] = []
    if fmt not in tpl["formats"]:
        problems.append(f"template {tpl['id']} supports formats {tpl['formats']}, not {fmt!r}")
    lang = spec.get("language", "en")
    if lang not in tpl["languages"]:
        problems.append(f"template {tpl['id']} does not support language {lang!r}")
    req = (tpl.get("required_sections") or {}).get(lang)
    if req and tpl["input"] == "blocks":
        have = {b.get("text", "").strip().casefold() for b in spec.get("blocks", []) if isinstance(b, dict) and b.get("type") == "heading"}
        missing = [s for s in req if s.casefold() not in have]
        if missing:
            problems.append("missing required sections: " + ", ".join(missing))
    if tpl["id"] == "kpi-dashboard" and not any(isinstance(b, dict) and b.get("type") == "kpi" for b in spec.get("blocks", [])):
        problems.append("kpi-dashboard requires at least one 'kpi' block")
    if tpl["id"] == "mind-map" and "root" not in spec:
        problems.append("mind-map requires 'root' (nested tree)")
    if tpl["id"] == "flow-diagram" and "nodes" not in spec:
        problems.append("flow-diagram requires 'nodes' and 'edges'")
    return problems
