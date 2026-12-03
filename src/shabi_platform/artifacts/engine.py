"""Artifact lifecycle: spec -> real file under an approved root -> provenance sidecar -> validation report."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from ..schemas import load_json_schema
from . import registry as R
from . import spec as S
from .config import load_config
from .paths import is_link_or_junction, resolve_output, sha256_bytes, sha256_file, write_atomic
from .templates import check_spec_against_template, get_template
from .types import FAIL, FORMAT_LIBS, NO_VISUAL, NOT_AVAILABLE, PASS, ArtifactError, ArtifactResult, NotAvailable, lib_version
from .validate import validate_file

GENERATOR = "shabi_platform.artifacts/1"
DEFAULT_TEMPLATE = {"report": "generic-report", "document": "generic-report", "qa-report": "qa-report", "architecture-doc": "architecture-doc",
                    "requirements-doc": "requirements-doc", "dashboard": "kpi-dashboard", "spreadsheet": "data-workbook", "presentation": "status-deck",
                    "diagram": "flow-diagram", "mindmap": "mind-map"}
DOC_KINDS = {"report", "document", "qa-report", "architecture-doc", "requirements-doc", "dashboard"}


QUARANTINE_DIR = "_quarantine"


def _quarantine(paths: list[Path], root: Path) -> list[Path]:
    """Move files that FAILED validation out of the output tree into ``<root>/_quarantine``; fall back to deleting them."""
    qdir = root / QUARANTINE_DIR
    moved: list[Path] = []
    for p in paths:
        try:
            qdir.mkdir(parents=True, exist_ok=True)
            if is_link_or_junction(qdir):
                raise OSError("quarantine dir is a link")
            dest = qdir / p.name
            n = 1
            while dest.exists():
                dest = qdir / f"{p.stem}.{n}{p.suffix}"
                n += 1
            os.replace(p, dest)
            moved.append(dest)
        except OSError:
            try:
                os.unlink(p)
            except OSError:
                pass
            moved.append(p)  # deleted (or undeletable): report the original location
    return moved


def _slug(title: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", title.strip(), flags=re.UNICODE).strip("-_")[:60]
    return s or "artifact"


def _normalize(kind: str, spec: dict, limits: dict) -> dict:
    if kind in DOC_KINDS:
        return S.normalize_doc(spec, limits)
    if kind == "spreadsheet":
        return S.normalize_workbook(spec, limits)
    if kind == "presentation":
        return S.normalize_deck(spec, limits)
    return S.normalize_graph(spec, limits)


def _tool_versions(fmt: str) -> dict[str, str | None]:
    libs = set(FORMAT_LIBS.get(fmt, ())) | ({"PIL"} if fmt == "pdf" else set())
    v = {m: lib_version(m) for m in sorted(libs)}
    v["python"] = sys.version.split()[0]
    return v


def create_artifact(*, kind: str, fmt: str, spec: dict, out_root, name: str | None = None, template: str | None = None, overwrite: bool = False,
                    created: datetime | None = None, expect: dict | None = None, cfg: dict | None = None) -> ArtifactResult:
    cfg = cfg or load_config()
    limits = cfg["limits"]
    S.check_kind_format(kind, fmt)
    tpl = get_template(template or DEFAULT_TEMPLATE[kind])
    if tpl["kind"] != kind and not (tpl["kind"] in ("report",) and kind in DOC_KINDS):
        raise ArtifactError(f"template {tpl['id']} is for kind {tpl['kind']!r}, not {kind!r}")
    S.check_size(spec, limits)
    problems = check_spec_against_template(tpl, spec, fmt)
    if problems:
        raise ArtifactError("spec does not satisfy template " + tpl["id"] + ": " + "; ".join(problems))
    norm = _normalize(kind, spec, limits)
    entry = R.select_renderer(cfg, kind, fmt)
    if entry is None:
        return ArtifactResult(NOT_AVAILABLE, None, fmt, kind, None, None, {}, None, NO_VISUAL,
                              message=f"NOT_AVAILABLE: no enabled renderer is registered for kind {kind!r} / format {fmt!r} in config/artifacts.yaml; nothing was written")
    miss = R.missing_required_libs(entry)
    if miss:
        return ArtifactResult(NOT_AVAILABLE, None, fmt, kind, None, None, {}, None, NO_VISUAL,
                              message=f"NOT_AVAILABLE: missing optional library {', '.join(miss)} required by renderer {entry['id']} (pip install -e '.[artifacts]'); nothing was written")
    created = created or datetime.now(timezone.utc)
    try:
        data, info, companions = R.render(entry, norm, cfg, created)
    except NotAvailable as exc:
        return ArtifactResult(NOT_AVAILABLE, None, fmt, kind, None, None, {}, None, NO_VISUAL, message=str(exc))
    if len(data) > limits["max_file_bytes"]:
        raise ArtifactError("rendered artifact exceeds max_file_bytes")
    base = name or _slug(norm["title"])
    rel = base if base.lower().endswith("." + fmt) else f"{base}.{fmt}"
    target = resolve_output(out_root, rel)
    comp_targets = [(resolve_output(out_root, rel.rsplit(".", 1)[0] + "." + ext), b) for ext, b in companions]
    version = 1
    side_path = target.with_name(target.name + cfg["output"]["sidecar_suffix"])
    if overwrite and side_path.exists():
        try:
            version = int(json.loads(side_path.read_text(encoding="utf-8")).get("version", 0)) + 1
        except (ValueError, OSError):
            version = 1
    for p, _ in [(target, None), *comp_targets, (side_path, None)]:
        if p.exists() and not overwrite:
            raise ArtifactError(f"file exists and overwrite was not requested: {p.name}")
    write_atomic(target, data, overwrite=overwrite)
    files = [{"path": target.name, "format": fmt, "checksum": sha256_bytes(data), "size": len(data)}]
    for p, b in comp_targets:
        write_atomic(p, b, overwrite=overwrite)
        files.append({"path": p.name, "format": p.suffix[1:], "checksum": sha256_bytes(b), "size": len(b)})
    graph = norm if kind in ("diagram", "mindmap") else None
    exp = dict(expect or {})
    exp.setdefault("direction", norm.get("direction") if kind in DOC_KINDS | {"spreadsheet", "presentation"} else None)
    if exp.get("direction") != "rtl":
        exp.pop("direction", None)
    report = validate_file(target, fmt, exp, graph, cfg)
    vdict = report.to_dict()
    vdict["render_info"] = info
    if fmt in ("svg", "mmd"):
        for c in comp_targets:
            vdict.setdefault("companions", {})[c[0].name] = validate_file(c[0], None, {}, graph, cfg).to_dict()["status"]
    meta = {
        "schema": "shabi-artifact/1", "kind": kind, "format": fmt, "title": norm["title"], "language": norm.get("language", "en"),
        "direction": "rtl" if norm.get("language") == "he" else "ltr", "template": tpl["id"], "version": version, "path": target.name,
        "checksum": {"algorithm": "sha256", "value": files[0]["checksum"]}, "size": len(data),
        "provenance": {"generator": GENERATOR, "inputs_hash": sha256_bytes(S.canonical_json({"kind": kind, "format": fmt, "template": tpl["id"], "spec": norm}).encode("utf-8")),
                       "created": created.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "tool_versions": _tool_versions(fmt)},
        "visual_validation": dict(NO_VISUAL),
    }
    if len(files) > 1:
        meta["companions"] = [{"path": f["path"], "format": f["format"], "checksum": f["checksum"]} for f in files[1:]]
    meta["validation"] = {"status": vdict["status"], "not_verified": vdict["not_verified"]}
    errs = list(Draft202012Validator(load_json_schema("artifact.schema.json")).iter_errors(meta))
    if errs:
        raise ArtifactError("internal error: artifact metadata does not satisfy artifact.schema.json: " + errs[0].message)
    write_atomic(side_path, (json.dumps(meta, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"), overwrite=overwrite)
    status = PASS if vdict["status"] == PASS else FAIL
    msg = "created and validated (structural checks only; visual rendering NOT_VERIFIED)" if status == PASS else "created but validation FAILED; see findings"
    out_path = target
    if status == FAIL:
        out_path = _quarantine([target] + [p for p, _ in comp_targets], Path(out_root))[0]
        msg += f"; the failing file was moved to {QUARANTINE_DIR}/ (only the sidecar report stays) so it cannot be mistaken for a valid artifact"
    return ArtifactResult(status, str(out_path), fmt, kind, files[0]["checksum"], len(data), meta, vdict, dict(NO_VISUAL), files, msg)


def inspect_artifact(path) -> dict[str, Any]:
    """Read the provenance sidecar, verify schema + checksum against the actual file. Detects tampering."""
    path = Path(path)
    cfg = load_config()
    side = path.with_name(path.name + cfg["output"]["sidecar_suffix"])
    out: dict[str, Any] = {"path": str(path), "sidecar": str(side), "file_exists": path.is_file(), "sidecar_exists": side.is_file(), "problems": []}
    if not path.is_file():
        out["problems"].append("artifact file not found")
    if not side.is_file():
        out["problems"].append("provenance sidecar not found")
        return out
    try:
        meta = json.loads(side.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        out["problems"].append(f"sidecar unreadable: {exc}")
        return out
    out["meta"] = meta
    for e in Draft202012Validator(load_json_schema("artifact.schema.json")).iter_errors(meta):
        out["problems"].append(f"sidecar schema: {e.message}")
    if path.is_file():
        actual = sha256_file(path)
        out["checksum_actual"] = actual
        out["checksum_matches"] = actual == (meta.get("checksum") or {}).get("value")
        if not out["checksum_matches"]:
            out["problems"].append("checksum mismatch: the file changed after it was generated")
        if meta.get("path") != path.name:
            out["problems"].append("sidecar path does not match file name")
    for c in meta.get("companions", []):
        cp = path.with_name(c["path"])
        if not cp.is_file() or sha256_file(cp) != c["checksum"]:
            out["problems"].append(f"companion {c['path']} missing or modified")
    out["ok"] = not out["problems"]
    return out


def validate_artifact(path, expect: dict | None = None, spec_graph: dict | None = None) -> dict[str, Any]:
    """Validate the file itself and (when present) its provenance sidecar."""
    path = Path(path)
    rep = validate_file(path, None, expect, spec_graph)
    d = rep.to_dict()
    side = inspect_artifact(path)
    d["provenance"] = {"sidecar_exists": side["sidecar_exists"], "ok": side.get("ok"), "problems": side["problems"]}
    if side["sidecar_exists"] and side["problems"]:
        d["status"] = FAIL
    d["visual_validation"] = dict(NO_VISUAL)
    return d
