"""Harness support matrix (spec K) and public-readiness audit (spec O).

Both functions are read-only and offline. The audit never prints matched
secret values or matched personal data: only file:line and rule name.
"""
from __future__ import annotations

import yaml

import re
import subprocess
from pathlib import Path

from .registry import load_yaml, platform_root

FEATURES = ("skills", "commands", "hooks_events", "tool_policy", "delegation", "state", "checkpoints_resume")
STATUSES = ("ENFORCED", "INSTRUCTION_BACKED", "PARTIAL", "EXPORT_ONLY", "UNSUPPORTED", "NOT_CONNECTED", "NOT_VERIFIED")
REQUIRED_NATIVE_HARNESSES = 3
MAX_LINE_CHARS = 2000
NATIVE_EVIDENCE_DIR = "tests/native"  # no real native evidence exists in this repo

# adapter-registry feature value -> matrix status (never ENFORCED from a registry alone).
_FEATURE_MAP = {
    "NATIVE": "PARTIAL",  # layout generated; native behaviour not verified by a real host test
    "ADAPTER_BACKED": "INSTRUCTION_BACKED",
    "INSTRUCTION_BACKED": "INSTRUCTION_BACKED",
    "PARTIAL": "PARTIAL",
    "REFERENCE_ONLY": "EXPORT_ONLY",
    "UNSUPPORTED": "UNSUPPORTED",
}


def _native_evidence_exists(root: Path, harness: str) -> bool:
    """True ONLY for a verified live record (see ``native_live``): a signed, execution-bound record with an independent reviewer
    authorization. A hand-written ``evidence.yaml`` with ``result: PASS`` is NOT evidence and returns False."""
    return _native_status(root, harness)["level"] == "VERIFIED"


PARTIAL_CONFIG_ONLY = "PARTIAL_CONFIG_ONLY"


def harness_list(root: Path | None = None) -> tuple[tuple[str, str], ...]:
    """(id, label) pairs derived from data: adapters/registry.yaml entries (label field), then the documented
    not-yet-adapted harnesses from config/public-readiness.yaml, with export-only adapters last."""
    root = Path(root) if root else platform_root()
    reg = load_yaml(root / "adapters" / "registry.yaml").get("adapters") or {}
    cfg_path = root / "config" / "public-readiness.yaml"
    cfg = load_yaml(cfg_path) if cfg_path.is_file() else {}
    adapted = [(h, str(a.get("label") or h)) for h, a in reg.items() if not a.get("export_only")]
    exports = [(h, str(a.get("label") or h)) for h, a in reg.items() if a.get("export_only")]
    pending = []
    for item in cfg.get("not_yet_adapted_harnesses") or []:
        if isinstance(item, dict) and item.get("id") and item["id"] not in reg:
            pending.append((str(item["id"]), str(item.get("name") or item["id"])))
    return tuple(adapted + pending + exports)


def _is_export_only(adapter: dict | None) -> bool:
    return bool(adapter and adapter.get("export_only"))


def _native_status(root: Path, harness: str) -> dict:
    """Native verification level from tests/native/<harness>/evidence.yaml.

    VERIFIED              a live record that ``native_live`` verifies (platform-signed, bound to harness version/binary hash, execution id,
                          code-tree identity and artifact hashes) AND signed by a pinned independent reviewer. A hand-written
                          ``result: PASS`` is rejected. Never produced by native_verify.
    PARTIAL_CONFIG_ONLY   result PARTIAL: every recorded check passed, scope is the config surface only and
                          ``live_session`` is NOT_EXECUTED. Counts for NOTHING toward the launch claim.
    NOT_VERIFIED          anything else (missing, malformed, FAIL, empty/failed checks)."""
    from .native_live import VERIFIED as LIVE_VERIFIED, harness_live_level
    live = harness_live_level(root, harness)
    if live["level"] == LIVE_VERIFIED:  # the ONLY route to VERIFIED: a verified live record with independent authorization
        return {"level": "VERIFIED", "tested_version": live["tested_version"], "date": live["date"], "live_record": live.get("record"),
                "authorization": "independent_reviewer_signature"}
    manifest = root / NATIVE_EVIDENCE_DIR / harness / "evidence.yaml"
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return {"level": "NOT_VERIFIED", "live_record": live["level"]}
    if not isinstance(data, dict) or data.get("harness") != harness or not data.get("tested_version") or not data.get("date"):
        return {"level": "NOT_VERIFIED", "live_record": live["level"]}
    if data.get("result") == "PASS":
        # A typed PASS is self-attestation. It never establishes native verification and is reported as rejected.
        return {"level": "NOT_VERIFIED", "rejected": "evidence.yaml result: PASS is not backed by a verified live record", "live_record": live["level"],
                "live_reasons": list(live.get("reasons", []))[:3]}
    checks = data.get("checks")
    if (data.get("result") == "PARTIAL" and data.get("scope") == "config_surface_only"
            and data.get("live_session") == "NOT_EXECUTED" and isinstance(checks, list) and checks
            and all(isinstance(c, dict) and c.get("result") == "PASS" for c in checks)):
        return {"level": PARTIAL_CONFIG_ONLY, "tested_version": str(data["tested_version"]), "date": str(data["date"]),
                "checks_passed": len(checks)}
    return {"level": "NOT_VERIFIED"}


def _host_probe(root: Path) -> dict:
    try:
        data = yaml.safe_load((root / NATIVE_EVIDENCE_DIR / "host-probe.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return {}
    return (data.get("harnesses") or {}) if isinstance(data, dict) else {}


def _cell(value) -> dict:
    status = _FEATURE_MAP.get(str(value), "NOT_VERIFIED") if value else "NOT_VERIFIED"
    return {"status": status, "evidence": "contract-fixture" if status != "NOT_VERIFIED" else "adapter-definition",
            "registry_value": value}


def harness_matrix(root: Path | None = None) -> dict:
    """Derive the support matrix from adapters/registry.yaml."""
    root = Path(root) if root else platform_root()
    reg = load_yaml(root / "adapters" / "registry.yaml").get("adapters") or {}
    rows = []
    probe = _host_probe(root)
    for hid, label in harness_list(root):
        adapter = reg.get(hid)
        native = _native_status(root, hid)
        native_verified = native["level"] == "VERIFIED"
        if adapter is None:
            feats = {f: {"status": "NOT_CONNECTED", "evidence": "adapter-definition"} for f in FEATURES}
            notes = ["No adapter is defined in adapters/registry.yaml."]
        else:
            af = adapter.get("features") or {}
            events = adapter.get("event_mappings") or {}
            feats = {"skills": _cell(af.get("skills")), "commands": _cell(af.get("commands"))}
            hooks = _cell(af.get("hooks"))
            if events and hooks["status"] != "UNSUPPORTED":
                hooks["status"] = "PARTIAL"  # event mapping contract only; no dispatcher
            feats["hooks_events"] = hooks
            # Tool policy and delegation are not adapter features: policy is checked by the
            # platform, not enforced by the host.
            feats["tool_policy"] = {"status": "EXPORT_ONLY" if _is_export_only(adapter) else "INSTRUCTION_BACKED",
                                    "evidence": "adapter-definition"}
            feats["delegation"] = {"status": "UNSUPPORTED" if _is_export_only(adapter) else "NOT_VERIFIED",
                                   "evidence": "adapter-definition"}
            feats["state"] = _cell(af.get("sessions"))
            feats["checkpoints_resume"] = _cell(af.get("checkpoints"))
            notes = list(adapter.get("unsupported") or [])
        if not native_verified:
            for c in feats.values():
                if c["status"] == "ENFORCED":  # defensive: no claim without native evidence
                    c["status"] = "NOT_VERIFIED"
        rows.append({
            "id": hid, "name": label, "adapter_defined": adapter is not None,
            "native_verified": native_verified, "native_verification": native["level"],
            "tested_version": native.get("tested_version"), "native_checks_passed": native.get("checks_passed", 0),
            "host_probe": probe.get(hid), "features": feats, "notes": notes,
            "fallback": "PLAN_ONLY / reference export / manual verification",
        })
    verified = sum(1 for r in rows if r["native_verified"])
    partial = sum(1 for r in rows if r["native_verification"] == PARTIAL_CONFIG_ONLY)
    return {
        "harnesses": rows, "features": list(FEATURES), "statuses": list(STATUSES),
        "native_verified_count": verified, "native_partial_config_only_count": partial,
        "native_required_for_public_launch": REQUIRED_NATIVE_HARNESSES,
        "public_launch_claim_allowed": verified >= REQUIRED_NATIVE_HARNESSES,
        "statement": (f"{verified} of {len(rows)} harnesses have real native test evidence (live session); "
                      f"{partial} have config-surface-only evidence (installed version probed, no live session). "
                      f"Public launch requires {REQUIRED_NATIVE_HARNESSES} fully verified. Markdown export and "
                      "contract fixtures are not native verification."),
    }


def render_matrix_markdown(matrix: dict) -> str:
    cols = matrix["features"]
    lines = ["| Harness | native_verified | " + " | ".join(cols) + " |",
             "|---|---|" + "---|" * len(cols)]
    for r in matrix["harnesses"]:
        cells = [r["features"][c]["status"] for c in cols]
        nv = r["native_verification"] if r.get("native_verification") == PARTIAL_CONFIG_ONLY else str(r["native_verified"]).lower()
        lines.append(f"| {r['name']} | {nv} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def render_support_doc(matrix: dict) -> str:
    """docs/HARNESS_SUPPORT.md content derived from the matrix (regenerate with ``shabi harness-matrix --doc``)."""
    rows = matrix["harnesses"]
    out = ["<!-- Generated by shabi_platform.readiness.render_support_doc() from adapters/registry.yaml and tests/native/*. Do not edit by hand. -->",
           "# Harness support matrix", "",
           "Derived from the adapter definitions in `adapters/registry.yaml`, contract fixtures and "
           "`tests/native/<harness>/evidence.yaml`. Markdown export and contract fixtures are **not** native verification.", "",
           matrix["statement"], "",
           "`native_verified` is `true` only with a live native session (never produced by the platform's own probes). "
           "`PARTIAL_CONFIG_ONLY` means: the installed version's CLI surface and the names our adapters generate were "
           "checked with safe `--version`/`--help`/listing probes and static binary scans; **no live session ran** "
           "(it needs operator opt-in and consumes paid usage).", "",
           render_matrix_markdown(matrix), "",
           "## Status meanings", "",
           "- ENFORCED: the host enforces the behavior and a native test proves it (currently none).",
           "- INSTRUCTION_BACKED: delivered as instructions the model is asked to follow; not enforced.",
           "- PARTIAL: contract or layout exists; behavior not verified in a live host.",
           "- EXPORT_ONLY: portable Markdown/reference export only.",
           "- UNSUPPORTED: not available for this harness.",
           "- NOT_CONNECTED: no adapter defined.",
           "- NOT_VERIFIED: no evidence either way.", "",
           "## Per-harness status", ""]
    for r in rows:
        out.append(f"### {r['name']}")
        out.append(f"- adapter defined: {r['adapter_defined']}; native_verified: {str(r['native_verified']).lower()}; "
                   f"native_verification: {r['native_verification']}")
        if r.get("tested_version"):
            out.append(f"- tested version (config surface): {r['tested_version']} ({r['native_checks_passed']} checks passed; live session NOT executed)")
        hp = r.get("host_probe")
        if hp:
            state = "installed" if hp.get("installed") else "not installed"
            out.append(f"- host probe: {state}" + (f", version {hp['version']}" if hp.get("version") else "")
                       + (f" ({hp['reason']})" if hp.get("reason") else ""))
        out.append(f"- fallback: {r['fallback']}")
        out += [f"- {n}" for n in r["notes"]]
        out.append("")
    out += ["## Public launch", "",
            f"Fully verified harnesses: {matrix['native_verified_count']} of {matrix['native_required_for_public_launch']} required. "
            "Public readiness is incomplete: a third natively verified harness and live Claude/Codex sessions are still missing.", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- public readiness

def _secret_rules() -> list[tuple[str, re.Pattern]]:
    # Built by concatenation so this file never contains a literal secret-shaped string.
    return [
        ("private-key-block", re.compile("-----BEGIN " + r"(?:[A-Z]+ )?PRIVATE" + " KEY-----")),
        ("aws-access-key-id", re.compile(r"\bAK" + r"IA[0-9A-Z]{16}\b")),
        ("github-token", re.compile(r"\bgh[pousr]_" + r"[A-Za-z0-9]{30,}\b")),
        ("slack-token", re.compile(r"\bxox[abprs]-" + r"[A-Za-z0-9-]{10,}")),
        ("generic-credential-assignment", re.compile(
            r"(?i)\b\w{0,40}(?:api[_-]?key|secret|tok" + r"en|pass" + r"word)\w{0,40}\s*[:=]\s*['\"][A-Za-z0-9_./+=-]{16,}['\"]")),
        ("connection-string-credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@[^/\s]+")),
    ]


_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def _git(root: Path, args: list[str], timeout: int = 30) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, shell=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _list_files(root: Path, cfg: dict) -> tuple[list[str], str]:
    out = _git(root, ["ls-files", "-z"])
    source = "git-ls-files"
    if out is None:
        source = "directory-walk"
        names: list[str] = []
        if root.is_dir():
            for p in root.rglob("*"):
                if len(names) >= cfg["max_files"]:
                    break
                if p.is_file() and ".git" not in p.relative_to(root).parts:
                    names.append(p.relative_to(root).as_posix())
    else:
        names = [n for n in out.split("\0") if n]
        # Readiness is about what would be PUBLISHED, i.e. tracked files. Counting untracked local files made the
        # numbers differ between a developer checkout and a clean CI checkout (and a committed summary could never
        # match both). Opt in with `include_untracked: true` in config/public-readiness.yaml when auditing a work tree.
        if cfg.get("include_untracked"):
            extra = _git(root, ["ls-files", "-z", "--others", "--exclude-standard"]) or ""
            names += [n for n in extra.split("\0") if n]
    skip = tuple(cfg["skip_suffixes"])
    names = [n for n in dict.fromkeys(names) if not n.lower().endswith(skip)]
    return names[: cfg["max_files"]], source


def _scan_files(root: Path, names: list[str], cfg: dict) -> dict[str, list[dict]]:
    path_rules = [(r["name"], re.compile(r["pattern"])) for r in cfg["personal_path_patterns"]]
    secret_rules = _secret_rules()
    companies = [re.compile(r"(?i)\b" + re.escape(str(c)) + r"\b") for c in cfg.get("company_names") or []]
    allow = {d.lower() for d in cfg["email_allowlist_domains"]}
    cap = cfg["max_findings_per_rule"]
    found: dict[str, list[dict]] = {"personal_paths": [], "company_names": [], "emails": [], "secrets": []}
    per_rule: dict[tuple[str, str], int] = {}

    def add(cat, rule, f, ln):
        k = (cat, rule)
        if per_rule.get(k, 0) < cap:
            per_rule[k] = per_rule.get(k, 0) + 1
            found[cat].append({"file": f, "line": ln, "rule": rule})

    for name in names:
        if name == "config/public-readiness.yaml":
            continue
        p = root / name
        try:
            if not p.is_file() or p.is_symlink() or p.stat().st_size > cfg["max_file_bytes"]:
                continue
            text = p.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        if "\0" in text:
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            if len(line) > MAX_LINE_CHARS:  # bounded regex cost; minified/binary-like lines are skipped, not scanned
                continue
            for rn, rx in path_rules:
                if rx.search(line):
                    add("personal_paths", rn, name, ln)
            for rx in companies:
                if rx.search(line):
                    add("company_names", "configured-company-name", name, ln)
            for m in _EMAIL.finditer(line):
                domain = m.group(0).rsplit("@", 1)[1].lower()
                if domain.rsplit(".", 1)[-1].isdigit():
                    continue  # "name@1.2.3": a package-url / version pin, never a mailbox (TLDs are never numeric)
                if domain not in allow:
                    add("emails", "email-address", name, ln)
            for rn, rx in secret_rules:
                if rx.search(line):
                    add("secrets", rn, name, ln)
    return found


def _doc_check(root: Path, cfg: dict) -> dict:
    missing, present = [], []
    for rel in cfg["public_docs_required"]:
        p = root / rel
        ok = (p.is_dir() and any(p.iterdir())) if rel.endswith("ISSUE_TEMPLATE") else p.is_file()
        if not ok and rel.endswith("PULL_REQUEST_TEMPLATE.md"):
            ok = (root / ".github" / "pull_request_template.md").is_file()
        (present if ok else missing).append(rel)
    return {"present": present, "missing": missing}


def _license_check(root: Path) -> dict:
    cands = sorted(p.name for p in root.iterdir()
                   if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING"))) if root.is_dir() else []
    if not cands:
        return {"state": "MISSING", "files": [], "detail": "No license file found."}
    low = (root / cands[0]).read_text(encoding="utf-8", errors="replace").lower()
    known = any(k in low for k in ("permission is hereby granted", "apache license", "gnu general public",
                                   "mozilla public license", "redistribution and use in source"))
    if known:
        return {"state": "PRESENT_RECOGNIZED", "files": cands,
                "detail": "License text looks like a recognised OSS license; the owner must confirm."}
    return {"state": "AMBIGUOUS", "files": cands,
            "detail": "License file is a placeholder or all-rights-reserved notice; it is not a public license."}


def _license_inventory(root: Path) -> dict:
    counts: dict[str, int] = {}
    unknown = []
    tools = root / "tools"
    for f in sorted(tools.glob("*.yaml")) if tools.is_dir() else []:
        if f.name == "registry.yaml":
            continue
        try:
            gov = load_yaml(f).get("governance") or {}
        except (ValueError, OSError):
            continue
        lic = gov.get("license") or {}
        spdx = str(lic.get("spdx", "MISSING"))
        counts[spdx] = counts.get(spdx, 0) + 1
        if spdx in ("NOASSERTION", "MISSING") or str(lic.get("restriction", "")) == "unknown":
            unknown.append(f.stem)
    sbom_path = root / "docs" / "release" / "v0.4.0" / "sbom" / "shabi-agent-platform.cdx.json"
    sbom_note = ("A CycloneDX SBOM exists at docs/release/v0.4.0/sbom/ (`shabi sbom`; inventory only, structurally validated)."
                 if sbom_path.is_file() else "No SBOM generated (`shabi sbom`).")
    return {"stub": True, "by_spdx": counts, "unverified_tools": unknown,
            "note": "Stub from tools/*.yaml governance.license; actual licenses/provenance must be verified at intake. " + sbom_note}


HISTORY_SCAN_MAX_BYTES = 256 * 1024 * 1024
HISTORY_SCAN_MAX_LINE = 4000
HISTORY_SCAN_SECONDS = 180


def history_secret_scan(root: Path, max_commits: int) -> dict:
    """Value-free secret scan over the ADDED lines of every reachable commit (``git log --all`` covers branches and tags).

    Reports, per rule, how many distinct (commit, file) pairs contain a match and a bounded list of ``commit-prefix:path`` locations. The matched
    text is never stored, printed or returned. Bounded by commit count, bytes and seconds; a bound that is hit is reported, not hidden.
    """
    import time
    rules = _secret_rules()
    try:
        proc = subprocess.Popen(["git", "-C", str(root), "log", "--all", f"--max-count={max_commits}", "-p", "-U0", "--no-color", "--no-ext-diff",
                                 "--format=%x01%H"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False)
    except OSError:
        return {"available": False, "tags_examined": 0, "commits_scanned": 0, "pairs_with_findings": 0, "by_rule": {}, "locations": [], "bounded": False,
                "note": "git is not available; history was not scanned"}
    tags = _git(root, ["tag", "--list"]) or ""
    seen: set[tuple[str, str, str]] = set()
    by_rule: dict[str, int] = {}
    locations: list[str] = []
    commits, size, bounded, commit, path = 0, 0, False, "", ""
    started = time.monotonic()
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            size += len(raw)
            if size > HISTORY_SCAN_MAX_BYTES or time.monotonic() - started > HISTORY_SCAN_SECONDS:
                bounded = True
                break
            line = raw.decode("utf-8", "replace").rstrip(chr(13) + chr(10))
            if line.startswith(chr(1)):
                commit, path, commits = line[1:41], "", commits + 1
                continue
            if line.startswith("+++ "):
                path = line[4:].removeprefix("b/")
                continue
            if not line.startswith("+") or len(line) > HISTORY_SCAN_MAX_LINE:
                continue
            for name, rx in rules:
                if rx.search(line) and (name, commit, path) not in seen:
                    seen.add((name, commit, path))
                    by_rule[name] = by_rule.get(name, 0) + 1
                    if len(locations) < 25:
                        locations.append(f"{commit[:10]}:{path} [{name}]")
    finally:
        proc.kill() if bounded else None
        proc.stdout.close()
        proc.wait()
    return {"available": True, "tags_examined": len([x for x in tags.splitlines() if x.strip()]), "commits_scanned": commits,
            "pairs_with_findings": len(seen), "by_rule": dict(sorted(by_rule.items())), "locations": locations, "bounded": bounded,
            "note": "Matched text is never recorded; locations are commit-prefix:path only. History is never rewritten by this audit."}


def _history(root: Path, cfg: dict) -> dict:
    n = cfg["max_history_commits"]
    out = _git(root, ["log", f"--max-count={n}", "--format=%ae%x00%ce"], timeout=60)
    if out is None:
        return {"available": False, "commits_examined": 0, "distinct_author_emails": 0,
                "non_allowlisted_email_count": 0, "bounded_at": n}
    emails, commits = set(), 0
    allow = {d.lower() for d in cfg["email_allowlist_domains"]}
    for line in out.splitlines():
        commits += 1
        for e in line.split("\0"):
            if "@" in e:
                emails.add(e.lower())
    non = [e for e in emails if e.rsplit("@", 1)[1] not in allow]
    return {"available": True, "commits_examined": commits, "distinct_author_emails": len(emails),
            "non_allowlisted_email_count": len(non), "bounded_at": n,
            "secret_scan": history_secret_scan(root, n),
            "note": "Counts only; history is never rewritten by this audit."}


LICENSE_GUIDANCE = (
    "License selection guidance (no license is chosen by this tool): decide whether you want a permissive "
    "license (MIT, Apache-2.0; Apache adds an explicit patent grant), a weak copyleft license (MPL-2.0), or a "
    "strong copyleft license (GPL/AGPL). Check dependency and upstream license compatibility first, confirm "
    "you hold all rights to contributed and bundled content, and consider legal advice. Only the owner may "
    "replace the current LICENSE."
)

OUTSTANDING = [
    "Independent privacy review (not performed by this audit)",
    "Independent security review (not performed by this audit)",
    "Independent license/provenance review (not performed by this audit)",
    "Real native verification of at least 3 harnesses (see harness_matrix)",
    "Reproducible clean install/quickstart on Windows and Linux (not verified here)",
]


def public_readiness_report(root: Path | str | None = None) -> dict:
    """Read-only, offline audit. Never includes matched values."""
    root = Path(root) if root else platform_root()
    cfg_path = root / "config" / "public-readiness.yaml"
    if not cfg_path.is_file():
        cfg_path = platform_root() / "config" / "public-readiness.yaml"
    cfg = load_yaml(cfg_path)
    names, source = _list_files(root, cfg)
    findings = _scan_files(root, names, cfg)
    docs = _doc_check(root, cfg)
    lic = _license_check(root)
    hist = _history(root, cfg)
    matrix = harness_matrix(root) if (root / "adapters" / "registry.yaml").is_file() else None
    counts = {k: len(v) for k, v in findings.items()}
    counts["missing_public_docs"] = len(docs["missing"])
    counts["history_non_allowlisted_emails"] = hist["non_allowlisted_email_count"]
    if not names:
        status = "NOT_VERIFIED"
    elif counts["secrets"] or counts["missing_public_docs"] or lic["state"] != "PRESENT_RECOGNIZED":
        status = "NOT_READY"
    elif not hist["available"]:
        status = "NOT_VERIFIED"
    else:
        status = "READY_WITH_FINDINGS"  # never plain READY: independent reviews are always outstanding
    return {
        "status": status,
        "status_note": "READY is never reported: independent reviews and 3-harness verification are always outstanding.",
        "file_source": source, "files_scanned": len(names), "counts": counts, "findings": findings,
        "public_docs": docs, "license": lic, "license_guidance": LICENSE_GUIDANCE,
        "third_party_license_inventory": _license_inventory(root), "git_history": hist,
        "harness": ({"native_verified_count": matrix["native_verified_count"],
                     "required": matrix["native_required_for_public_launch"],
                     "statement": matrix["statement"]} if matrix else None),
        "outstanding": list(OUTSTANDING),
        "repository_visibility": "unchanged (private); this audit never publishes or changes visibility",
    }


def render_markdown(report: dict) -> str:
    L = ["# Public readiness report (private)", "",
         f"Overall status: **{report['status']}**", "", report["status_note"], "",
         f"Files scanned: {report['files_scanned']} (source: {report['file_source']})", "",
         "## Finding counts", ""]
    for k, v in report["counts"].items():
        L.append(f"- {k}: {v}")
    L += ["", "## Findings (file:line and rule only; matched values are never shown)", ""]
    for cat, items in report["findings"].items():
        L.append(f"### {cat} ({len(items)})")
        by_file: dict[str, list[str]] = {}
        for i in items:
            by_file.setdefault(i["file"], []).append(f"{i['line']} [{i['rule']}]")
        for f, locs in list(by_file.items())[:40]:
            L.append(f"- {f}: " + ", ".join(locs[:8]) + (" ..." if len(locs) > 8 else ""))
        if len(by_file) > 40:
            L.append(f"- ... and {len(by_file) - 40} more files")
        L.append("")
    d = report["public_docs"]
    L += ["## Public docs", f"- present: {', '.join(d['present']) or 'none'}",
          f"- missing: {', '.join(d['missing']) or 'none'}", "",
          "## License", f"- state: {report['license']['state']}", f"- {report['license']['detail']}", "",
          report["license_guidance"], "", "## Third-party license inventory (stub)"]
    inv = report["third_party_license_inventory"]
    L += [f"- by SPDX: {inv['by_spdx']}", f"- unverified tools: {len(inv['unverified_tools'])}", f"- {inv['note']}", "",
          "## Git history (counts only)"]
    h = report["git_history"]
    L += [f"- commits examined: {h['commits_examined']} (bound {h['bounded_at']})",
          f"- distinct author/committer emails: {h['distinct_author_emails']}",
          f"- non-allowlisted: {h['non_allowlisted_email_count']}", "- History is not rewritten by this audit."]
    ss = h.get("secret_scan")
    if ss:
        L += [f"- history secret scan (all reachable commits incl. {ss['tags_examined']} tag(s); values never printed): "
              f"{ss['pairs_with_findings']} (commit, file) pair(s) matched, by rule {ss['by_rule']}" + (" [BOUNDED]" if ss["bounded"] else "")]
        L += [f"  - {loc}" for loc in ss["locations"][:10]]
    L += [""]
    if report.get("harness"):
        L += ["## Harness verification", f"- {report['harness']['statement']}", ""]
    L += ["## Outstanding before any public launch"] + [f"- {o}" for o in report["outstanding"]]
    L += ["", f"Repository visibility: {report['repository_visibility']}", ""]
    return "\n".join(L)


# --------------------------------------------------------------------- public readiness summary (generated block)

SUMMARY_PATH = Path("docs") / "release" / "v0.4.0" / "PUBLIC_READINESS_SUMMARY.md"
SUMMARY_BEGIN = "<!-- readiness-summary:begin (generated by `python -m shabi_platform.readiness --sync-summary`; do not edit by hand) -->"
SUMMARY_END = "<!-- readiness-summary:end -->"

_ROW_NOTES = {
    "personal_paths": ("Personal/developer-local paths",
                       "Intentional where under `tests/` (fixtures and scanner tests that plant such strings on purpose); anything outside `tests/` needs a fix"),
    "emails": ("Email-shaped strings",
               "Intentional where under `tests/` (placeholder and scanner-test data). Reserved placeholder domains are allowlisted in `config/public-readiness.yaml`"),
    "secrets": ("Secret-shaped strings",
                "Intentional fixtures where under `tests/` (redaction and scanner fixtures); no real credential is known to be present, but the audit cannot prove that (pattern-based)"),
    "company_names": ("Configured company names",
                      "The public core ships an **empty** `company_names` list on purpose, so this category cannot detect company names until a private override supplies them. A 0 here is not a clean result"),
}


def _where(items: list[dict]) -> str:
    if not items:
        return "n/a"
    outside = sorted({i["file"] for i in items if not i["file"].replace("\\", "/").startswith("tests/")})
    if not outside:
        return "**Only in `tests/`**"
    return f"`tests/` and **{len(outside)} file(s) outside `tests/`**: " + ", ".join(f"`{f}`" for f in outside[:5])


def render_summary_block(report: dict) -> str:
    """The generated part of PUBLIC_READINESS_SUMMARY.md: every number comes from ``report`` (``shabi readiness --json``)."""
    c, f, h, lic = report["counts"], report["findings"], report["git_history"], report["license"]
    rows = ["| Category | Count | Where | Disposition |", "|---|---|---|---|"]
    for key, (label, note) in _ROW_NOTES.items():
        rows.append(f"| {label} | {c[key]} | {_where(f.get(key, []))} | {note} |")
    rows.append(f"| Missing public docs | {c['missing_public_docs']} | n/a | Required: `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, issue templates and the PR template |")
    rows.append(f"| Git history: non-allowlisted author/committer emails | {h['non_allowlisted_email_count']} of {h['distinct_author_emails']} distinct "
                f"(bounded history scan; commit count is in the live report) | Commit metadata | **Not fixable without rewriting history**; owner decision below |")
    rows.append("| Git history: secret-shaped strings in added lines of all commits and tags | see live `shabi readiness` (value-free counts and `commit:path` locations) | Commit history "
                "| Count not committed here because it changes with every commit; **any non-fixture hit needs rotation before publication** |")
    rows.append(f"| License | `{lic['state']}` | `LICENSE` | Owner decision below |")
    return "\n".join([
        SUMMARY_BEGIN,
        f"Audit status: **{report['status']}** over {report['files_scanned']} files (file source: {report['file_source']}).",
        "", *rows, SUMMARY_END])


def sync_summary(root: Path | str | None = None, *, write: bool = False, report: dict | None = None) -> dict:
    """Regenerate (or just check) the marked block of the public readiness summary from the live audit."""
    root = Path(root) if root else platform_root()
    path = root / SUMMARY_PATH
    report = report or public_readiness_report(root)
    text = path.read_text(encoding="utf-8")
    if SUMMARY_BEGIN not in text or SUMMARY_END not in text:
        return {"ok": False, "changed": False, "error": "summary markers missing"}
    head, rest = text.split(SUMMARY_BEGIN, 1)
    _old, tail = rest.split(SUMMARY_END, 1)
    new = head + render_summary_block(report) + tail
    changed = new != text
    if changed and write:
        path.write_text(new, encoding="utf-8", newline="\n")
    return {"ok": not changed or write, "changed": changed, "written": bool(changed and write)}


if __name__ == "__main__":  # pragma: no cover - maintenance entry point
    import sys

    res = sync_summary(write="--sync-summary" in sys.argv)
    print(res)
    sys.exit(0 if res["ok"] else 1)
