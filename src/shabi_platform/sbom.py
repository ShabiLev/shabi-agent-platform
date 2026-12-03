"""Supply-chain inventory (spec O): CycloneDX 1.5 SBOM + third-party license inventory.

Everything here is generated from facts the repository already records:

* Python components come from ``pyproject.toml`` (``dependencies`` + every optional extra) and their
  transitive requirements as installed in the current environment (exact versions via
  ``importlib.metadata``; licenses from the package metadata; hashes only where the intake record
  ``docs/release/v0.4.0/intake/artifact-libs.md`` lists exactly one PyPI file hash for that pinned version).
* Governed external capabilities come from ``tools/registry.yaml`` / ``tools/<id>.yaml`` and the intake
  records (``intake/dispositions.yaml``). They are NOT installed dependencies; they are listed as
  components with ``shabi:kind = external-capability`` so reviewers see their recorded license/provenance/
  disposition next to the real dependencies.
* Adopted upstream concepts come from ``intake/upstream-sources.yaml``.

Honesty rules: no network access; no legal conclusions (risk flags are heuristics that tell a human where
to look); NOASSERTION/unknown stays unknown; the SBOM carries no timestamp so repeated runs in one
environment are byte-identical. The CycloneDX JSON schema is not vendored, so ``validate_sbom`` performs
structural checks of the 1.5 required fields (stated in its result) rather than full schema validation.
"""
from __future__ import annotations

import json
import subprocess
import re
import tomllib
import uuid
from importlib import metadata as _md
from pathlib import Path
from typing import Any

import yaml

from .registry import platform_root

SPEC_VERSION = "1.5"
NAMESPACE = uuid.UUID("6f1d3c52-0c3e-4d6e-9a4b-5a6f1b7d2c10")
INTAKE_DIR = Path("docs") / "release" / "v0.4.0" / "intake"
SBOM_RELDIR = Path("docs") / "release" / "v0.4.0" / "sbom"
SBOM_FILENAME = "shabi-agent-platform.cdx.json"
TPL_RELPATH = Path("docs") / "THIRD_PARTY_LICENSES.md"
HASH_LEN = {"SHA-256": 64, "SHA-1": 40, "SHA-512": 128}

# CycloneDX 1.5 "license.id" only accepts SPDX identifiers; anything else must use "name".
_SPDX_SIMPLE = {
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0", "PSF-2.0", "HPND", "MIT-CMU", "Unlicense",
    "PolyForm-Noncommercial-1.0.0", "GPL-3.0-only", "GPL-3.0-or-later", "AGPL-3.0-only", "AGPL-3.0-or-later",
    "LGPL-3.0-only", "LGPL-3.0-or-later",
}
_EXPR_OPS = re.compile(r"\s(?:AND|OR|WITH)\s")
_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


class SbomError(ValueError):
    pass


# ------------------------------------------------------------------ license risk heuristics
_NONCOMMERCIAL = re.compile(r"non[\s_-]?commercial|polyform-noncommercial|\bnc\b|by-nc|\bnc-")
_RESTRICTED_MARKERS = re.compile(
    r"\bsspl\b|server[\s_-]+side[\s_-]+public|\bbusl\b|\bbsl[-\s]?1\.1|business[\s_-]+source|\belastic|commons[\s_-]+clause|"
    r"confluent[\s_-]+community|source[\s_-]+available|redis[\s_-]+source|\brsal\b|fair[\s_-]?code|sustainable[\s_-]+use|"
    r"\bsul-1|functional[\s_-]+source|\bfsl-1")
_STRONG_COPYLEFT = re.compile(r"agpl|affero|\bgpl|(?<!lesser )(?<!library )general public licen[sc]e")
_WEAK_COPYLEFT = re.compile(r"lgpl|lesser general|library general|\bmpl|mozilla public|\bepl\b|eclipse public|\bcddl\b")
_PERMISSIVE_TOKENS = re.compile(
    r"^(?:mit(?:-0|-cmu)?|mit license|the mit license|expat|apache[-\s]?2(?:\.0)?|apache(?:[-\s]license)?[-\s]?(?:version[-\s]?)?2(?:\.0)?|"
    r"apache software license|apache license|bsd|bsd license|bsd[-\s]?[23][-\s]?clause(?:[-\s]license)?|[23][-\s]clause bsd(?: license)?|"
    r"new bsd license|simplified bsd license|bsd-3-clause-clear|0bsd|isc|isc license(?: \(iscl\))?|zlib|zlib license|unlicense|the unlicense|"
    r"cc0-1\.0|cc0|psf|psf-2\.0|python software foundation license|python-2\.0|python license|hpnd|hpnd-sell-variant|hpnd|blueoak-1\.0\.0|"
    r"wtfpl|public domain|bsl-1\.0|boost software license(?: 1\.0)?|pil|historical permission notice and disclaimer \(hpnd\)|curl|x11|ncsa)$")


def _permissive_expression(text: str) -> bool:
    """True only when EVERY operand of an SPDX-like expression is an allowlisted permissive license."""
    parts = [p.strip().strip("()").strip() for p in re.split(r"\s+(?:and|or|with)\s+|[;,/()]|\s+\+\s+", text.lower()) if p.strip().strip("()").strip()]
    parts = [re.sub(r"[\s]+", " ", p) for p in parts]
    return bool(parts) and all(_PERMISSIVE_TOKENS.match(p) for p in parts)


def license_risk(spdx: str | None, restriction: str | None = None) -> str:
    """Heuristic label: ``COPYLEFT-STRONG`` (GPL/AGPL, also spelled out), ``COPYLEFT-WEAK`` (LGPL/MPL), ``NONCOMMERCIAL`` (CC-BY-NC,
    PolyForm-NC, "non-commercial" phrases), ``RESTRICTED`` (SSPL, BUSL/Business Source, Elastic, Commons Clause, Confluent
    Community, other source-available terms, or a recorded restriction), ``UNKNOWN`` (NOASSERTION/empty/anything not on the
    permissive allowlist) or ``PERMISSIVE-LIKELY`` (every operand is an allowlisted permissive SPDX id or its common PyPI
    spelling). The default is UNKNOWN, never permissive. A pointer for human/legal review, never a legal conclusion."""
    text = f"{spdx or ''} {restriction or ''}".lower()
    if _NONCOMMERCIAL.search(text):
        return "NONCOMMERCIAL"
    if _STRONG_COPYLEFT.search(text):
        return "COPYLEFT-STRONG"
    if _WEAK_COPYLEFT.search(text):
        return "COPYLEFT-WEAK"
    if _RESTRICTED_MARKERS.search(text):
        return "RESTRICTED"
    if not (spdx or "").strip() or (spdx or "").strip().upper() in ("NOASSERTION", "UNKNOWN", "NONE"):
        return "UNKNOWN"
    if restriction and restriction.strip().lower() not in ("none", "unknown", ""):
        return "RESTRICTED"
    return "PERMISSIVE-LIKELY" if _permissive_expression(str(spdx)) else "UNKNOWN"


_MD_SPECIAL = re.compile(r"([\\`*\[\]<>|!&~])")
_MD_CTRL = re.compile("[" + "".join(chr(c) for c in list(range(0, 32)) + list(range(127, 160))) + "]")


def md_code(value: Any, limit: int = 120) -> str:
    """Content for an inline code span (``...``): control characters removed and backticks neutralised so it cannot be closed early."""
    return _MD_CTRL.sub(" ", str(value))[:limit].replace("`", "'")


def md_cell(value: Any, limit: int = 200) -> str:
    """Escape package/capability metadata for a Markdown table cell: no newline, pipe, link, image, HTML or heading can survive."""
    t = _MD_CTRL.sub(" ", str(value))[:limit]
    return _MD_SPECIAL.sub(lambda m: "\\" + m.group(1), t).strip()


def _license_entry(spdx: str | None) -> dict | None:
    s = (spdx or "").strip()
    if not s or s.upper() in ("NOASSERTION", "UNKNOWN"):
        return None
    if _EXPR_OPS.search(" " + s + " "):
        return {"expression": s}
    if s in _SPDX_SIMPLE:
        return {"license": {"id": s}}
    return {"license": {"name": s}}


# ------------------------------------------------------------------ python dependencies
def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _req_name(req: str) -> str:
    m = _NAME_RE.match(req)
    if not m:
        raise SbomError(f"cannot parse requirement {req!r}")
    return m.group(1)


def declared_dependencies(root: Path) -> list[dict]:
    """``[{name, spec, scope}]`` from pyproject (scope = ``runtime`` or ``extra:<name>``)."""
    p = root / "pyproject.toml"
    if not p.is_file():
        raise SbomError("pyproject.toml not found (run from a source checkout)")
    proj = tomllib.loads(p.read_text(encoding="utf-8")).get("project", {})
    out = [{"name": _req_name(r), "spec": r.strip(), "scope": "runtime"} for r in proj.get("dependencies", [])]
    for extra, reqs in (proj.get("optional-dependencies") or {}).items():
        out += [{"name": _req_name(r), "spec": r.strip(), "scope": f"extra:{extra}"} for r in reqs]
    return out


def _marker_ok(req: str) -> bool:
    """Include a transitive requirement unless it is extra-only or its environment marker is false here."""
    if ";" not in req:
        return True
    marker = req.split(";", 1)[1]
    if "extra" in marker:
        return False
    try:
        from packaging.markers import Marker
        return bool(Marker(marker.strip()).evaluate())
    except Exception:  # packaging absent/unparseable: keep it (over-reporting beats silent omission)
        return True


def _dist(name: str):
    try:
        return _md.distribution(name)
    except _md.PackageNotFoundError:
        return None


def _dist_license(dist) -> str | None:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr.strip()
    lic = (meta.get("License") or "").strip()
    if lic and len(lic) <= 80 and "\n" not in lic:
        return lic
    classes = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    classes = [c for c in classes if c and c.lower() != "osi approved"]
    return " OR ".join(classes) if classes else None


def _intake_hashes(root: Path) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """``{(normalized name, version): [(file, sha256)]}`` parsed from artifact-libs.md pins."""
    p = root / INTAKE_DIR / "artifact-libs.md"
    if not p.is_file():
        return {}
    out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    cur: tuple[str, str] | None = None
    for line in p.read_text(encoding="utf-8").splitlines():
        h = re.match(r"^###\s+([A-Za-z0-9._-]+)==([0-9][^\s]*)\s*$", line)
        if h:
            cur = (_norm(h.group(1)), h.group(2))
            out.setdefault(cur, [])
            continue
        m = re.match(r"^-\s+`([^`]+)`\s+sha256\s+`([0-9a-f]{64})`", line)
        if m and cur:
            out[cur].append((m.group(1), m.group(2)))
    return out


def python_components(root: Path) -> tuple[list[dict], list[dict]]:
    """Return ``(components, dependency_edges)`` for declared + transitive installed dependencies."""
    declared = declared_dependencies(root)
    hashes = _intake_hashes(root)
    comps: dict[str, dict] = {}
    edges: dict[str, set[str]] = {}
    queue = [(d["name"], d["spec"], d["scope"], None) for d in declared]
    seen: set[str] = set()
    while queue:
        name, spec, scope, parent = queue.pop(0)
        key = _norm(name)
        ref = f"pkg:pypi/{key}"
        if parent:
            edges.setdefault(parent, set()).add(ref)
        if key in comps:
            scopes = set(comps[key]["_scopes"]) | {scope}
            comps[key]["_scopes"] = sorted(scopes)
            if key in seen:
                continue
        dist = _dist(name)
        pin = re.search(r"==\s*([0-9][^\s,;]*)", spec or "")
        version = dist.version if dist else (pin.group(1) if pin else None)
        c = comps.setdefault(key, {"_scopes": [scope]})
        c.update({"type": "library", "bom-ref": ref, "name": (dist.metadata["Name"] if dist else name)})
        if version:
            c["version"] = version
            c["purl"] = f"pkg:pypi/{key}@{version}"
        lic_text = _dist_license(dist) if dist else None
        entry = _license_entry(lic_text)
        if entry:
            c["licenses"] = [entry]
        props = [{"name": "shabi:kind", "value": "python-dependency"},
                 {"name": "shabi:declared-spec", "value": spec or "(transitive)"},
                 {"name": "shabi:license-risk", "value": license_risk(lic_text)},
                 {"name": "shabi:installed", "value": "true" if dist else "false"}]
        if lic_text:
            props.append({"name": "shabi:license-text-source", "value": lic_text})
        files = hashes.get((key, version or ""), [])
        if len(files) == 1:
            c["hashes"] = [{"alg": "SHA-256", "content": files[0][1]}]
        else:
            props += [{"name": f"shabi:pypi-sha256:{f}", "value": h} for f, h in files]
        c["_props"] = props
        if not dist:
            c["_props"].append({"name": "shabi:note", "value": "not installed in this environment; version taken from the pin if any"})
        seen.add(key)
        if dist:
            for r in dist.requires or []:
                if _marker_ok(r):
                    queue.append((_req_name(r), r.split(";")[0].strip(), "transitive", ref))
    out = []
    for key in sorted(comps):
        c = dict(comps[key])
        scopes = c.pop("_scopes")
        props = c.pop("_props")
        props.append({"name": "shabi:scope", "value": ",".join(sorted(scopes))})
        c["properties"] = props
        c["scope"] = "optional" if all(s.startswith("extra:") for s in scopes) else "required"
        out.append(c)
    dep_edges = [{"ref": ref, "dependsOn": sorted(tgt)} for ref, tgt in sorted(edges.items())]
    return out, dep_edges


# ------------------------------------------------------------------ governed external capabilities
def _load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def capability_records(root: Path) -> list[dict]:
    """One record per tool in the governed registry, enriched with intake dispositions."""
    reg = _load(root / "tools" / "registry.yaml").get("tools") or []
    ids = list(reg)
    for p in sorted((root / "tools").glob("*.yaml")):  # governed candidates present on disk but not in the active registry
        if p.stem != "registry" and p.stem not in ids:
            ids.append(p.stem)
    intake: dict[str, dict] = {}
    ip = root / INTAKE_DIR / "dispositions.yaml"
    if ip.is_file():
        intake = {t["id"]: t for t in _load(ip).get("tools") or [] if isinstance(t, dict) and t.get("id")}
    recs = []
    for tid in ids:
        data = _load(root / "tools" / f"{tid}.yaml")
        gov = data.get("governance") or {}
        lic = gov.get("license") or {}
        ik = intake.get(tid, {})
        spdx = ik.get("license_spdx") or lic.get("spdx") or "NOASSERTION"
        restriction = ik.get("license_restriction") or lic.get("restriction") or "unknown"
        recs.append({
            "id": tid, "in_registry": tid in reg, "spdx": str(spdx), "restriction": str(restriction),
            "trust_tier": gov.get("trust_tier"), "maturity": gov.get("maturity"),
            "verification_status": gov.get("verification_status"), "tested_version": gov.get("tested_version"),
            "source_repository": ik.get("repo_url") or gov.get("source_repository"),
            "disposition": ik.get("disposition"), "intake_version": ik.get("version"),
            "commit_sha": ik.get("commit_sha"), "locality": gov.get("locality"), "data_egress": gov.get("data_egress"),
            "risk": license_risk(str(spdx), str(restriction)),
        })
    return recs


def upstream_records(root: Path) -> list[dict]:
    p = root / INTAKE_DIR / "upstream-sources.yaml"
    return list(_load(p).get("sources") or []) if p.is_file() else []


def _capability_component(r: dict) -> dict:
    c: dict[str, Any] = {"type": "application", "bom-ref": f"shabi:external-capability/{r['id']}", "name": r["id"]}
    ver = r.get("tested_version") or r.get("intake_version")
    if ver:
        c["version"] = str(ver)
    entry = _license_entry(r["spdx"])
    if entry:
        c["licenses"] = [entry]
    if r.get("source_repository"):
        c["externalReferences"] = [{"type": "vcs", "url": str(r["source_repository"])}]
    props = [("shabi:kind", "external-capability"), ("shabi:in-active-registry", str(r["in_registry"]).lower()),
             ("shabi:license-spdx-recorded", r["spdx"]), ("shabi:license-restriction", r["restriction"]),
             ("shabi:license-risk", r["risk"]), ("shabi:trust-tier", r["trust_tier"]),
             ("shabi:verification-status", r["verification_status"]), ("shabi:disposition", r["disposition"]),
             ("shabi:commit-sha", r["commit_sha"]), ("shabi:locality", r["locality"]), ("shabi:data-egress", r["data_egress"])]
    c["properties"] = [{"name": k, "value": str(v)} for k, v in props if v not in (None, "")]
    c["description"] = ("Governed external capability, not an installed dependency of this package; "
                        "recorded license/provenance/disposition come from tools/*.yaml and the intake records.")
    return c


# ------------------------------------------------------------------ SBOM
def _version(root: Path) -> str:
    return (root / "VERSION").read_text(encoding="utf-8").strip()


def source_commit(root: Path) -> str:
    """The git commit the SBOM was generated from (HEAD), or NOT_RECORDED. The commit that later adds the regenerated file is a
    descendant, so a committed SBOM can only ever name an ancestor of the commit that carries it."""
    try:
        cp = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return "NOT_RECORDED"
    out = cp.stdout.strip()
    return out if cp.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", out) else "NOT_RECORDED"


def build_sbom(root: Path | None = None) -> dict:
    root = Path(root) if root else platform_root()
    py, edges = python_components(root)
    caps = [_capability_component(r) for r in capability_records(root)]
    version = _version(root)
    main_ref = "pkg:pypi/shabi-agent-platform"
    comps = py + caps
    deps = [{"ref": main_ref, "dependsOn": sorted(c["bom-ref"] for c in py if "required" == c.get("scope") and
                                                  any(p["name"] == "shabi:scope" and "runtime" in p["value"] for p in c["properties"]))}]
    deps += edges
    deps += [{"ref": c["bom-ref"], "dependsOn": []} for c in caps]
    body = {
        "bomFormat": "CycloneDX", "specVersion": SPEC_VERSION, "version": 1,
        "metadata": {
            "tools": {"components": [{"type": "application", "name": "shabi sbom", "version": version,
                                      "group": "shabi_platform"}]},
            "component": {"type": "application", "bom-ref": main_ref, "name": "shabi-agent-platform", "version": version,
                          "description": "Central capability platform (private repository; no public license granted)."},
            "properties": [
                {"name": "shabi:generated-by", "value": "shabi sbom (shabi_platform.sbom)"},
                {"name": "shabi:timestamp", "value": "omitted for reproducibility"},
                {"name": "shabi:source-commit", "value": source_commit(root)},
                {"name": "shabi:version-note", "value": (
                    f"component version is the VERSION file ({version}); the v0.4.0 bump is deferred to release (P2-42-01), so this "
                    "inventory describes the release-candidate tree under the pre-bump version string" if version != "0.4.0"
                    else "component version equals the release version")},
                {"name": "shabi:scope-note", "value": "python-dependency components list installed versions for the generating "
                                                      "environment; external-capability components are governed candidates, not installed."},
            ],
        },
        "components": comps, "dependencies": deps,
    }
    digest = uuid.uuid5(NAMESPACE, json.dumps(body, sort_keys=True))
    return {"bomFormat": "CycloneDX", "specVersion": SPEC_VERSION, "serialNumber": f"urn:uuid:{digest}", **{k: v for k, v in body.items() if k not in ("bomFormat", "specVersion")}}


def validate_sbom(bom: dict) -> list[str]:
    """Structural validation of the CycloneDX 1.5 required/shape rules this generator relies on.
    NOT a full JSON-schema validation (the schema is not vendored); returns a list of problems."""
    errs: list[str] = []
    if bom.get("bomFormat") != "CycloneDX":
        errs.append("bomFormat must be 'CycloneDX'")
    if bom.get("specVersion") != SPEC_VERSION:
        errs.append(f"specVersion must be {SPEC_VERSION}")
    if not isinstance(bom.get("version"), int) or bom["version"] < 1:
        errs.append("version must be an integer >= 1")
    if not re.match(r"^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", str(bom.get("serialNumber", ""))):
        errs.append("serialNumber must be a urn:uuid")
    refs: set[str] = set()
    main = (bom.get("metadata") or {}).get("component") or {}
    if main.get("bom-ref"):
        refs.add(main["bom-ref"])
    types = {"application", "framework", "library", "container", "platform", "operating-system", "device", "device-driver",
             "firmware", "file", "machine-learning-model", "data"}
    for i, c in enumerate(bom.get("components") or []):
        where = f"components[{i}]"
        if c.get("type") not in types:
            errs.append(f"{where}: invalid type {c.get('type')!r}")
        if not c.get("name"):
            errs.append(f"{where}: name required")
        ref = c.get("bom-ref")
        if ref:
            if ref in refs:
                errs.append(f"{where}: duplicate bom-ref {ref}")
            refs.add(ref)
        for h in c.get("hashes") or []:
            if h.get("alg") not in HASH_LEN or not re.fullmatch(r"[0-9a-f]{%d}" % HASH_LEN.get(h.get("alg"), 0), str(h.get("content"))):
                errs.append(f"{where}: malformed hash")
        for lic in c.get("licenses") or []:
            if not (("expression" in lic) ^ ("license" in lic)):
                errs.append(f"{where}: license entry needs exactly one of expression/license")
            elif "license" in lic and not (("id" in lic["license"]) ^ ("name" in lic["license"])):
                errs.append(f"{where}: license needs exactly one of id/name")
        for p in c.get("properties") or []:
            if not isinstance(p.get("name"), str) or not isinstance(p.get("value"), str):
                errs.append(f"{where}: property name/value must be strings")
    for d in bom.get("dependencies") or []:
        if d.get("ref") not in refs:
            errs.append(f"dependencies: unknown ref {d.get('ref')}")
        for t in d.get("dependsOn") or []:
            if t not in refs:
                errs.append(f"dependencies: {d.get('ref')} -> unknown ref {t}")
    return errs


# ------------------------------------------------------------------ THIRD_PARTY_LICENSES.md
def render_third_party_licenses(root: Path | None = None, bom: dict | None = None) -> str:
    root = Path(root) if root else platform_root()
    bom = bom or build_sbom(root)
    py = [c for c in bom["components"] if any(p["name"] == "shabi:kind" and p["value"] == "python-dependency" for p in c["properties"])]
    caps = capability_records(root)
    ups = upstream_records(root)

    def prop(c, n):
        return next((p["value"] for p in c["properties"] if p["name"] == n), "")

    def lic(c):
        e = (c.get("licenses") or [{}])[0]
        return e.get("expression") or (e.get("license") or {}).get("id") or (e.get("license") or {}).get("name") or "NOASSERTION"

    L = ["<!-- Generated by `shabi sbom` (shabi_platform.sbom.render_third_party_licenses). Do not edit by hand. -->",
         "# Third-party license inventory", "",
         "This file lists what the repository records about third-party licenses. It is an inventory, not legal advice "
         "and not a license grant: the project itself has NO public license (`LICENSE` is an all-rights-reserved "
         "placeholder) and the repository is private. Versions of Python packages are the ones installed where this file "
         "was generated; the CycloneDX SBOM is at `docs/release/v0.4.0/sbom/shabi-agent-platform.cdx.json`.", "",
         "## License risk flags (heuristic, for human review)", ""]
    risky = [(f"python package `{md_code(c['name'])}` {md_cell(c.get('version', ''))}", md_cell(lic(c)), md_cell(prop(c, "shabi:license-risk"))) for c in py
             if prop(c, "shabi:license-risk") not in ("PERMISSIVE-LIKELY",)]
    risky += [(f"governed capability `{md_code(r['id'])}`" + ("" if r["in_registry"] else " (not in active registry)"),
               f"{md_cell(r['spdx'])} ({md_cell(r['restriction'])})", md_cell(r["risk"])) for r in caps if r["risk"] not in ("PERMISSIVE-LIKELY",)]
    pend = [x for x in risky if x[2] in ("COPYLEFT-STRONG", "NONCOMMERCIAL", "COPYLEFT-WEAK", "RESTRICTED")]
    unk = [x for x in risky if x[2] == "UNKNOWN"]
    if pend:
        L += ["| Item | Recorded license | Flag |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in pend] + [""]
    else:
        L += ["No copyleft, non-commercial or restricted licenses recorded.", ""]
    L += [f"{len(unk)} further item(s) have an UNKNOWN license (NOASSERTION): they were not verified and must not be assumed "
          "permissive. Capabilities flagged above are governed candidates that are blocked or disabled by policy "
          "(see `docs/TOOL_GOVERNANCE.md`); none is bundled or executed by this package.", "",
          "## Python dependencies", "",
          "| Package | Version | License (package metadata) | Scope | Hash recorded |", "|---|---|---|---|---|"]
    for c in py:
        L.append(f"| {md_cell(c['name'])} | {md_cell(c.get('version', 'n/a'))} | {md_cell(lic(c))} | {md_cell(prop(c, 'shabi:scope'))} | "
                 f"{'sha256' if c.get('hashes') else 'no'} |")
    L += ["", "## Governed external capabilities", "",
          "Candidates and tools in `tools/*.yaml`. None of these are bundled; `NOASSERTION` means the license was not verified.", "",
          "| Capability | Recorded license | Restriction | Trust tier | Disposition | Flag |", "|---|---|---|---|---|---|"]
    for r in caps:
        L.append(f"| {md_cell(r['id'])} | {md_cell(r['spdx'])} | {md_cell(r['restriction'])} | {md_cell(r['trust_tier'] or '-')} | "
                 f"{md_cell(r['disposition'] or '-')} | {md_cell(r['risk'])} |")
    L += ["", "## Adopted upstream concepts and required notices", "",
          "Source of truth: `docs/release/v0.4.0/intake/upstream-sources.yaml` and `superpowers-dispositions.yaml`. "
          "Dispositions: `adopt-with-license` and `adopt-concept` mean ideas or (with license) selected text may be used; "
          "`evaluate-only` and `blocked` mean nothing is used.", "",
          "### obra/superpowers (MIT)", "",
          "The engineering layer (TDD evidence, systematic debugging, subagent dispatch, review roles, worktrees, hooks) "
          "adopts ideas from the Superpowers skill set, MIT License, Copyright 2025 Jesse Vincent "
          "(https://github.com/obra/superpowers, commit `22f0b463e7a5e579904dd6211a520321035526f7`). "
          "The intake records that NO upstream text is copied; capabilities are independently authored. If upstream text is "
          "ever copied, the MIT copyright notice and permission text must be retained alongside it. "
          "No trademark or endorsement claim is made.", ""]
    adopted = [u for u in ups if u.get("disposition") in ("adopt-with-license", "adopt-concept")]
    L += ["| Source | License | Disposition | Notices to preserve |", "|---|---|---|---|"]
    for u in adopted:
        notes = "; ".join(str(n) for n in (u.get("preserved_notices") or [])) or "-"
        L.append(f"| {md_cell(u['source'])} | {md_cell(str(u.get('license_spdx', '?'))[:60])} | {md_cell(u['disposition'])} | {md_cell(notes)} |")
    other = [u for u in ups if u not in adopted]
    L += ["", f"{len(other)} further upstream sources are `evaluate-only` or `blocked` (listed in the intake file); "
          "no code, text or assets from them are included.", ""]
    return "\n".join(L).rstrip() + "\n"


def write_outputs(root: Path | None = None, out_dir: Path | None = None, tpl_path: Path | None = None) -> dict:
    root = Path(root) if root else platform_root()
    bom = build_sbom(root)
    errs = validate_sbom(bom)
    if errs:
        raise SbomError("generated SBOM failed structural validation: " + "; ".join(errs[:5]))
    out_dir = Path(out_dir) if out_dir else root / SBOM_RELDIR
    out_dir.mkdir(parents=True, exist_ok=True)
    sbom_path = out_dir / SBOM_FILENAME
    sbom_path.write_text(json.dumps(bom, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    tpl = Path(tpl_path) if tpl_path else root / TPL_RELPATH
    tpl.parent.mkdir(parents=True, exist_ok=True)
    tpl.write_text(render_third_party_licenses(root, bom), encoding="utf-8", newline="\n")
    return {"sbom": str(sbom_path), "licenses": str(tpl), "components": len(bom["components"])}
