"""Versioned converters into (and out of) Shabi skill import candidates (spec Part I section E).

Inputs (all STATIC; nothing is executed, imported, installed or enabled; no network):
  (a) ``agent-skills``   an Agent Skills spec folder (https://agentskills.io/specification: SKILL.md frontmatter)
  (b) ``upstream-skill`` an upstream skill folder (SKILL.md + references/ scripts/ assets/)
  (c) ``plugin``         a Claude-Code-style plugin (``.claude-plugin/plugin.json`` listing skills/commands/agents)

Every skill found goes through ``skillhub.inspect_skill`` (path containment, symlinks, injection, shadowing,
license, scripts, ...). Plugin components that carry code (hooks, MCP servers, scripts) are QUARANTINED here and
are never import-ready. A candidate is a description for ``shabi hub import`` / human review; ACCEPT_FOR_REVIEW is
not safety and not activation.

Export: ``export_agent_skill`` writes a portable Agent Skills folder from a Shabi skill and validates it against the
specification rules (name charset/length, description <= 1024 chars, directory match, compatibility <= 500).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from . import skillhub as hub

CONVERTER_VERSION = "1.0.0"
FORMATS = ("agent-skills", "upstream-skill", "plugin")
SPEC_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
PLAIN_ASSET_BLOCK = hub.SCRIPT_EXTENSIONS | hub.BINARY_EXTENSIONS
MAX_COMPONENT_BYTES = 200_000


class ConvertError(ValueError):
    pass


REFERENCE_VALIDATOR_COMMAND = "skills-ref validate <skill-directory>"


def reference_validator_status() -> dict[str, Any]:
    """The external agentskills reference validator is NEVER run or installed by the platform (nothing third-party is executed
    without operator review). The local conformance validator below implements the recorded specification rules; agreement with
    the external validator is NOT_VERIFIED until an operator runs the command and records the result."""
    import shutil
    found = shutil.which("skills-ref")
    return {"status": "NOT_VERIFIED", "reason": "external reference validator not run by the platform" + ("" if found else " and not installed here"),
            "installed": bool(found), "command": REFERENCE_VALIDATOR_COMMAND,
            "operator_action": "review and install the agentskills reference validator (skills-ref) yourself, then run the command for each exported skill and record the result"}


# ------------------------------------------------------------------ specification validation

def validate_agent_skill(path: str | Path) -> dict[str, Any]:
    """Strict Agent Skills spec check of a folder (read-only): frontmatter, name rules, directory match, lengths."""
    root = Path(path)
    errors: list[str] = []
    skill_md = root / "SKILL.md"
    if not root.is_dir() or hub._is_link(root):
        return {"valid": False, "errors": ["path is not a regular directory"], "spec": "agentskills.io/specification"}
    if not skill_md.is_file() or hub._is_link(skill_md):
        return {"valid": False, "errors": ["SKILL.md is missing"], "spec": "agentskills.io/specification"}
    try:
        text = skill_md.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {"valid": False, "errors": ["SKILL.md is not readable UTF-8"], "spec": "agentskills.io/specification"}
    front, err = hub.parse_frontmatter(text)
    if err:
        return {"valid": False, "errors": [err], "spec": "agentskills.io/specification"}
    errors.extend(hub.validate_skill_name(front.get("name"), root.name))
    desc = front.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append("description is required and must be a non-empty string")
    elif len(desc) > hub.MAX_DESCRIPTION_LEN:
        errors.append(f"description exceeds {hub.MAX_DESCRIPTION_LEN} characters")
    compat = front.get("compatibility")
    if compat is not None and (not isinstance(compat, str) or not compat.strip() or len(compat) > hub.MAX_COMPAT_LEN):
        errors.append(f"compatibility must be a 1-{hub.MAX_COMPAT_LEN} character string")
    lic = front.get("license")
    if lic is not None and not isinstance(lic, str):
        errors.append("license must be a string")
    meta = front.get("metadata")
    if meta is not None and (not isinstance(meta, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in meta.items())):
        errors.append("metadata must be a mapping of strings to strings")
    at = front.get("allowed-tools")
    if at is not None and not isinstance(at, str):
        errors.append("allowed-tools must be a space-separated string")
    unknown = sorted(set(map(str, front)) - SPEC_KEYS)
    return {"valid": not errors, "errors": errors, "unknown_frontmatter_keys": unknown, "spec": "agentskills.io/specification",
            "validator": "local-conformance", "reference_validator": reference_validator_status()}


# ------------------------------------------------------------------ candidates

def _candidate(source_format: str, path: Path, report: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    name = report.get("name")
    checksum = report.get("checksum")
    quarantined = report["disposition"] != hub.ACCEPT
    cand = {
        "converter": {"format": source_format, "version": CONVERTER_VERSION},
        "candidate_id": hashlib.sha256(f"{source_format}|{name}|{checksum}".encode()).hexdigest()[:16],
        "name": name, "description": report.get("description"), "source_path": str(path),
        "license": report.get("license"), "checksum": checksum, "disposition": report["disposition"],
        "quarantined": quarantined, "import_ready": not quarantined, "reasons": report.get("reasons", []),
        "warnings": report.get("warnings", []), "inventory": _inventory(report),
        "shabi_skill": {"id": name, "path": f"{name}/SKILL.md"} if name and not hub.validate_skill_name(name) else None,
        "enabled": False, "executed": False, "networkAccessed": False,
        "next": "review, then 'shabi hub import' (quarantine copy); conversion never installs or enables",
    }
    if extra:
        cand.update(extra)
    return cand


def _inventory(report: dict[str, Any]) -> dict[str, list[str]]:
    inv: dict[str, list[str]] = {"skill_md": [], "references": [], "scripts": [], "assets": [], "other": []}
    for f in report.get("files", []):
        rel = f["path"] if isinstance(f, dict) else str(f)
        top = rel.split("/", 1)[0].casefold()
        if rel == "SKILL.md":
            inv["skill_md"].append(rel)
        elif top == "references":
            inv["references"].append(rel)
        elif top == "scripts" or Path(rel).suffix.casefold() in PLAIN_ASSET_BLOCK:
            inv["scripts"].append(rel)
        elif top == "assets":
            inv["assets"].append(rel)
        else:
            inv["other"].append(rel)
    return inv


def convert_agent_skill(path: str | Path, *, bundle: Any | None = None, registry_root: Path | None = None) -> dict[str, Any]:
    """(a) Agent Skills spec folder -> candidate. Spec violations quarantine the candidate."""
    p = Path(path)
    report = hub.inspect_skill(p, registry_root=registry_root, bundle=bundle)
    spec = validate_agent_skill(p)
    cand = _candidate("agent-skills", p, report, {"spec_validation": spec})
    if not spec["valid"] and cand["disposition"] == hub.ACCEPT:
        cand.update(disposition=hub.QUARANTINE, quarantined=True, import_ready=False)
        cand["reasons"] = cand["reasons"] + [{"code": "spec_invalid", "severity": "quarantine", "message": "; ".join(spec["errors"])}]
    return cand


def convert_upstream_skill(path: str | Path, *, bundle: Any | None = None, registry_root: Path | None = None) -> dict[str, Any]:
    """(b) upstream skill folder (SKILL.md + references/scripts/assets) -> candidate. Scripts are inventoried; the hub
    inspection decides the disposition (executable content is a blocking finding there)."""
    p = Path(path)
    report = hub.inspect_skill(p, registry_root=registry_root, bundle=bundle)
    cand = _candidate("upstream-skill", p, report)
    scripts = cand["inventory"]["scripts"]
    if scripts and cand["disposition"] == hub.ACCEPT:
        cand.update(disposition=hub.QUARANTINE, quarantined=True, import_ready=False)
        cand["reasons"] = cand["reasons"] + [{"code": "contains_scripts", "severity": "quarantine",
                                              "message": f"{len(scripts)} script/executable file(s) require sandbox review"}]
    spec = validate_agent_skill(p)
    cand["spec_validation"] = {"valid": spec["valid"], "errors": spec["errors"]}
    return cand


def _contained(root: Path, rel: str) -> Path | None:
    """Resolve a manifest-relative path strictly inside ``root`` without following links; None if unsafe."""
    if not isinstance(rel, str) or not rel or hub._unsafe_relative(rel) or "\x00" in rel:
        return None
    target = root
    for part in re.split(r"[\\/]+", rel):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        target = target / part
        if hub._is_link(target):
            return None
    try:
        real = target.resolve()
        real.relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return real


def _component_refs(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def _doc_component(kind: str, root: Path, rel: str) -> dict[str, Any]:
    comp: dict[str, Any] = {"kind": kind, "path": rel, "disposition": hub.ACCEPT, "reasons": [], "executed": False}
    target = _contained(root, rel)
    if target is None:
        comp.update(disposition=hub.REJECT, reasons=[{"code": "path_traversal", "message": "component path escapes the plugin root or is a link"}])
        return comp
    files = [target] if target.is_file() else _plain_files(target) if target.is_dir() else []
    if not files:
        comp.update(disposition=hub.QUARANTINE, reasons=[{"code": "missing_component", "message": "declared component does not exist"}])
        return comp
    texts: dict[str, str] = {}
    issues: list[dict[str, Any]] = []
    for f in files[:50]:
        relf = f.relative_to(root.resolve()).as_posix()
        if f.suffix.casefold() in PLAIN_ASSET_BLOCK:
            comp["disposition"] = hub.QUARANTINE
            comp["reasons"].append({"code": "contains_scripts", "message": f"{relf} is executable/script content"})
            continue
        try:
            if f.stat().st_size > MAX_COMPONENT_BYTES:
                comp["disposition"] = hub.QUARANTINE
                comp["reasons"].append({"code": "oversized", "message": f"{relf} exceeds {MAX_COMPONENT_BYTES} bytes"})
                continue
            texts[relf] = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            comp["disposition"] = hub.QUARANTINE
            comp["reasons"].append({"code": "unreadable", "message": f"{relf} is not readable UTF-8 text"})
    hub._content_checks(texts, issues, {"externalEndpoints": []})
    for i in issues:
        if i["severity"] in (hub.REJECT.lower(), hub.QUARANTINE.lower()):
            comp["reasons"].append({"code": i["code"], "message": i["message"]})
            if i["severity"] == hub.REJECT.lower():
                comp["disposition"] = hub.REJECT
            elif comp["disposition"] == hub.ACCEPT:
                comp["disposition"] = hub.QUARANTINE
    return comp


def convert_plugin(path: str | Path, *, bundle: Any | None = None, registry_root: Path | None = None) -> dict[str, Any]:
    """(c) plugin manifest -> candidates for each skill, plus reference-only command/agent components. Hooks, MCP
    servers and scripts are QUARANTINED components and never import-ready."""
    p = Path(path)
    report = hub.inspect_plugin(p, registry_root=registry_root, bundle=bundle)
    root = Path(report["path"])
    manifest: dict[str, Any] = {}
    for cand_path in (root / ".claude-plugin" / "plugin.json", root / "plugin.json"):
        if cand_path.is_file() and not hub._is_link(cand_path):
            try:
                loaded = json.loads(cand_path.read_text(encoding="utf-8"))
                manifest = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError):
                manifest = {}
            break
    skills: list[dict[str, Any]] = []
    components: list[dict[str, Any]] = []
    skill_refs = _component_refs(manifest.get("skills")) or (["skills"] if (root / "skills").is_dir() else [])
    for ref in skill_refs:
        base = _contained(root, ref)
        if base is None:
            components.append({"kind": "skills", "path": ref, "disposition": hub.REJECT, "executed": False,
                               "reasons": [{"code": "path_traversal", "message": "skills path escapes the plugin root or is a link"}]})
            continue
        dirs = [base] if (base / "SKILL.md").is_file() else (sorted(d for d in base.iterdir() if d.is_dir() and not hub._is_link(d) and (d / "SKILL.md").is_file()) if base.is_dir() else [])
        if not dirs:
            components.append({"kind": "skills", "path": ref, "disposition": hub.QUARANTINE, "executed": False,
                               "reasons": [{"code": "missing_component", "message": "no skill folder with SKILL.md found"}]})
        for d in dirs:
            skills.append(convert_upstream_skill(d, bundle=bundle, registry_root=registry_root))
    for key in ("commands", "agents"):
        for ref in _component_refs(manifest.get(key)):
            components.append(_doc_component(key, root, ref))
    for key, label in (("hooks", "hook"), ("mcpServers", "mcp-server")):
        if manifest.get(key) is not None:
            components.append({"kind": key, "path": None, "disposition": hub.QUARANTINE, "executed": False,
                               "reasons": [{"code": "executes_code_when_enabled",
                                            "message": f"plugin declares {label} component(s); never run or imported by the hub"}]})
    for scripts_dir in ("scripts", "bin", "hooks"):
        d = root / scripts_dir
        if d.is_dir() and not hub._is_link(d) and not any(c.get("kind") == scripts_dir for c in components):
            components.append({"kind": scripts_dir, "path": scripts_dir, "disposition": hub.QUARANTINE, "executed": False,
                               "reasons": [{"code": "contains_scripts", "message": f"plugin ships a '{scripts_dir}/' directory of executable content"}]})
    worst = [report["disposition"]] + [c["disposition"] for c in components]
    disposition = hub.REJECT if hub.REJECT in worst else (hub.QUARANTINE if hub.QUARANTINE in worst else hub.ACCEPT)
    return {"converter": {"format": "plugin", "version": CONVERTER_VERSION}, "name": report.get("name"), "version": manifest.get("version"),
            "source_path": str(root), "plugin_disposition": disposition, "plugin_report": {k: report.get(k) for k in ("disposition", "reasons", "warnings", "license", "permissions", "checksum")},
            "skills": skills, "components": components,
            "import_ready_skills": [s["name"] for s in skills if s["import_ready"] and disposition == hub.ACCEPT],
            "quarantined_components": [c for c in components if c["disposition"] != hub.ACCEPT],
            "enabled": False, "executed": False, "networkAccessed": False,
            "note": "plugin skills are import candidates only when the whole plugin is ACCEPT_FOR_REVIEW; code-bearing components stay quarantined"}


def convert(path: str | Path, fmt: str, **kw: Any) -> dict[str, Any]:
    if fmt == "agent-skills":
        return convert_agent_skill(path, **kw)
    if fmt == "upstream-skill":
        return convert_upstream_skill(path, **kw)
    if fmt == "plugin":
        return convert_plugin(path, **kw)
    raise ConvertError(f"unknown format {fmt!r}; expected one of {FORMATS}")


# ------------------------------------------------------------------ export

def _plain_files(base: Path) -> list[Path]:
    """Every regular file under ``base`` WITHOUT entering a symlink/junction/reparse-point directory (pruned at every level, so no
    parent of a returned file is a link) and without returning link files. ``Path.rglob`` would descend into a Windows junction."""
    out: list[Path] = []
    if not base.is_dir() or hub._is_link(base):
        return out
    for root, dirs, files in os.walk(base, topdown=True, followlinks=False):
        rp = Path(root)
        dirs[:] = sorted(d for d in dirs if not hub._is_link(rp / d))
        out += [rp / f for f in sorted(files) if not hub._is_link(rp / f)]
    return sorted(out)


def export_agent_skill(skill_dir: str | Path, out_root: str | Path, *, name: str | None = None, description: str | None = None,
                       license: str | None = None, compatibility: str | None = None, metadata: dict[str, str] | None = None) -> dict[str, Any]:
    """Write ``<out_root>/<name>/`` as a portable Agent Skills folder from a Shabi skill folder and validate it.
    Never overwrites: the target must not exist. References/assets are copied only when they are plain, non-link,
    non-executable files. Nothing is deleted."""
    src = Path(skill_dir)
    md = src / "SKILL.md"
    if not src.is_dir() or hub._is_link(src) or not md.is_file() or hub._is_link(md):
        raise ConvertError("skill_dir must be a regular folder containing SKILL.md")
    text = md.read_text(encoding="utf-8")
    front, _ = hub.parse_frontmatter(text)
    body = text
    if front is not None:
        end = text.lstrip("﻿").splitlines()
        idx = next(i for i in range(1, len(end)) if end[i].strip() == "---")
        body = "\n".join(end[idx + 1:]).lstrip("\n")
    else:
        front = {}
    final_name = name or front.get("name") or src.name
    final_desc = (description or front.get("description") or hub._skill_description(text) or "").strip()
    fm: dict[str, Any] = {"name": final_name, "description": " ".join(final_desc.split())}
    lic = license or front.get("license")
    if lic:
        fm["license"] = lic
    comp = compatibility or front.get("compatibility")
    if comp:
        fm["compatibility"] = comp
    meta = metadata or front.get("metadata")
    if meta:
        fm["metadata"] = {str(k): str(v) for k, v in meta.items()}
    errors = hub.validate_skill_name(final_name)
    if not fm["description"]:
        errors.append("description is required")
    elif len(fm["description"]) > hub.MAX_DESCRIPTION_LEN:
        errors.append(f"description exceeds {hub.MAX_DESCRIPTION_LEN} characters")
    if errors:
        return {"exported": False, "valid": False, "errors": errors, "path": None}
    import yaml
    target = Path(out_root) / final_name
    if target.exists():
        raise ConvertError(f"target already exists, refusing to overwrite: {target}")
    out_text = "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=10_000).strip() + "\n---\n\n" + body.lstrip("\n")
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text(out_text, encoding="utf-8", newline="\n")
    copied: list[str] = []
    skipped: list[str] = []
    for sub in ("references", "assets"):
        d = src / sub
        if not d.is_dir() or hub._is_link(d):
            continue
        for f in _plain_files(d):
            if not f.is_file():
                continue
            rel = f.relative_to(src).as_posix()
            if hub._is_link(f) or f.suffix.casefold() in PLAIN_ASSET_BLOCK or f.stat().st_size > hub.MAX_FILE_BYTES or len(copied) >= hub.MAX_FILES:
                skipped.append(rel)
                continue
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(f.read_bytes())
            copied.append(rel)
    spec = validate_agent_skill(target)
    return {"exported": spec["valid"], "valid": spec["valid"], "errors": spec["errors"], "path": str(target), "copied": copied,
            "skipped_unsafe": skipped, "spec": spec["spec"], "converter_version": CONVERTER_VERSION}


__all__ = ["CONVERTER_VERSION", "FORMATS", "ConvertError", "validate_agent_skill", "convert", "convert_agent_skill",
           "convert_upstream_skill", "convert_plugin", "export_agent_skill"]
