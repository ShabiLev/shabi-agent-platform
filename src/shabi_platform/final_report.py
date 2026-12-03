"""Final report generator (spec section 49 and Part I section S), strictly from repository data.

Every value comes from a file or git object in the repository, or from the (pluggable) CI provider. Anything that is
not recorded prints ``NOT_RECORDED``; anything that cannot be checked prints ``NOT_VERIFIED``. Nothing is invented,
estimated or defaulted to a success value, and the report never contains a GO that the independent gate record did
not carry (see ``release_gate``).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from . import backlog as bk
from . import evidence_summary as es
from . import release_gate as rg

NOT_RECORDED = "NOT_RECORDED"
NOT_VERIFIED = "NOT_VERIFIED"
RELEASE_RECORD_RELPATH = "docs/release/v0.4.0/release-record.yaml"
EVIDENCE_DIR = "docs/release/v0.4.0/evidence"
INTAKE_DISPOSITIONS = "docs/release/v0.4.0/intake/dispositions.yaml"

# Required section 49 headings, in order.
HEADINGS = (
    "Repository", "Branch", "Base SHA", "Final implementation SHA", "PR", "Merge SHA", "Tag", "Release",
    "What changed", "Tool decisions", "Benchmark", "Validation", "Release Quality Gate",
    "Requirement matrix", "Support matrix", "Domain pack statuses", "BLOCKED_EXTERNAL", "Review rounds and dispositions",
    "Artifact links", "Version", "Assumptions", "Risks", "Operator checklist", "NOT VERIFIED",
)
TOOL_NAMES = ("Codebase Memory", "Serena", "Graft", "Headroom", "TokView", "LiteLLM", "OmniRoute", "Agency Agents", "Repomix",
              "GitNexus", "claude-mem", "OpenMontage")
BENCHMARK_FIELDS = ("baseline", "variants", "task count", "correctness", "tool calls", "tokens", "latency", "failures", "conclusions")
AREAS = (
    ("architecture", ("docs/ARCHITECTURE.md", "docs/adr/", "docs/CAPABILITY_MODEL.md")),
    ("schemas", ("schemas/",)), ("registries", ()), ("policies", ("policies/",)), ("tools", ("tools/",)), ("skills", ("skills/",)),
    ("workflows", ("workflows/",)), ("commands", ("commands/",)), ("adapters", ("adapters/", "src/shabi_platform/adapters/")),
    ("tests", ("tests/",)), ("docs", ("docs/",)),
)
# Checkpoints are operator-local state by design (never committed: they hold dirty paths and worktree locations). The final report
# maps "checkpoints" to a committed, sanitized checkpoint record ONLY when one exists and validates; otherwise it reports MISSING.
CHECKPOINT_RECORD_RELPATH = "docs/release/v0.4.0/evidence/checkpoint-latest.json"
# (label, relative path) listed by section S; each is checked for existence.
ARTIFACTS = (
    ("traceability matrix", "docs/release/v0.4.0/TRACEABILITY.md"), ("ADR", "docs/adr"),
    ("capability inventory", "docs/CAPABILITY_MODEL.md"), ("quickstart", "docs/QUICKSTART.md"),
    ("support matrix", "docs/HARNESS_SUPPORT.md"), ("pack examples", "packs"),
    ("readiness report", "docs/release/v0.4.0/PUBLIC_READINESS_SUMMARY.md"),
    ("provenance/SBOM", "docs/release/v0.4.0/sbom/shabi-agent-platform.cdx.json"), ("license inventory", "docs/THIRD_PARTY_LICENSES.md"),
    ("threat model", "docs/THREAT_MODEL.md"),
    ("benchmark summary (offline baseline; no separate raw live-run data is recorded)", "docs/release/v0.4.0/evidence/benchmark-baseline.json"),
    ("review dispositions", "docs/release/v0.4.0/REVIEW_DISPOSITIONS.md"), ("QA report", "docs/release/v0.4.0/QA_REPORT.md"),
    ("cost ledger (format + CLI; the ledger file is operator-local and never committed)", "docs/TOKEN_EFFICIENCY.md"),
    ("test summary evidence", es.SUMMARY_RELPATH), ("release record schema + example", "docs/release/v0.4.0/RELEASE_RECORD.md"),
    ("gate verdict", rg.VERDICT_RELPATH), ("BLOCKED_EXTERNAL index", "docs/release/v0.4.0/BLOCKED_EXTERNAL_INDEX.md"),
    ("checkpoint format (schema)", "schemas/engineering-checkpoint.schema.json"),
    ("checkpoint writer/resume implementation", "src/shabi_platform/engineering/checkpoint.py"),
    ("checkpoints (committed checkpoint record)", CHECKPOINT_RECORD_RELPATH),
)


def _load(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    except (OSError, ValueError, UnicodeDecodeError, yaml.YAMLError):
        return None


def _val(value: Any) -> str:
    return NOT_RECORDED if value in (None, "", [], {}) else str(value)


def _exists(root: Path, rel: str) -> bool:
    try:
        return (root / rel).exists()
    except OSError:
        return False


RECORD_FIELDS = ("pr", "merge_sha", "tag", "release", "recorded_by", "recorded_at")
_HEX = re.compile(r"[0-9a-fA-F]{7,40}\Z")
_SAFE_TEXT = re.compile(r"[^\s\x00-\x1f]{1,300}\Z")


def validate_release_record(data: Any) -> dict[str, str]:
    """Problems per field of the operator-written release record (see docs/release/v0.4.0/RELEASE_RECORD.md). Unknown keys are reported too."""
    if not isinstance(data, Mapping):
        return {"(file)": "must be a YAML mapping"}
    problems: dict[str, str] = {}
    for key in data:
        if key not in RECORD_FIELDS:
            problems[str(key)] = "unknown field"
    for key in ("pr", "tag", "release"):
        v = data.get(key)
        if v not in (None, "") and not (isinstance(v, (str, int)) and _SAFE_TEXT.match(str(v))):
            problems[key] = "must be a single token without whitespace or control characters (URL, number or tag name), max 300 chars"
    v = data.get("merge_sha")
    if v not in (None, "") and not (isinstance(v, str) and _HEX.match(v)):
        problems["merge_sha"] = "must be a 7-40 character hex commit SHA"
    return problems


def release_record(root: Path) -> dict[str, Any]:
    """PR / merge / tag / release facts are operator-recorded in docs/release/v0.4.0/release-record.yaml, never guessed.
    A missing file stays NOT_RECORDED; an invalid field is reported NOT_VERIFIED (never trusted)."""
    data = _load(root / RELEASE_RECORD_RELPATH)
    present = isinstance(data, Mapping)
    problems = validate_release_record(data) if (present or (root / RELEASE_RECORD_RELPATH).exists()) else {}
    data = data if present else {}
    _, tags = rg._git(root, "tag", "--points-at", "HEAD")
    local_tags = [t.strip() for t in tags.splitlines() if t.strip()]

    def pick(key: str, fallback: Any = None) -> Any:
        if key in problems:
            return f"{NOT_VERIFIED} (invalid {key} in release-record.yaml: {problems[key]})"
        return data.get(key) or fallback

    return {"pr": pick("pr"), "merge_sha": pick("merge_sha"), "tag": pick("tag", local_tags[0] if local_tags else None), "release": pick("release"),
            "problems": problems, "recorded_by": data.get("recorded_by"), "recorded_at": data.get("recorded_at")}


def _remote_url(root: Path) -> str | None:
    rc, out = rg._git(root, "remote", "get-url", "origin")
    return out.strip() if rc == 0 and out.strip() else None


def _base_sha(root: Path, backlog: Mapping[str, Any] | None) -> str | None:
    base = str((backlog or {}).get("baseline_head") or "").strip()
    if not base:
        return None
    rc, full = rg._git(root, "rev-parse", "--verify", f"{base}^{{commit}}")
    return full.strip() if rc == 0 and full.strip() else None


def changed_areas(root: Path, base: str | None) -> dict[str, Any]:
    if base:
        rc, out = rg._git(root, "diff", "--name-only", base, "HEAD")
        basis = f"files changed since base {base[:12]} (git diff --name-only)"
    else:
        rc, out = rg._git(root, "ls-files")
        basis = "files present at head (base not resolvable; this is NOT a change count)"
    if rc != 0:
        return {"basis": NOT_VERIFIED, "counts": {}}
    files = [f.strip().replace("\\", "/") for f in out.splitlines() if f.strip()]
    counts: dict[str, int] = {}
    for area, prefixes in AREAS:
        if area == "registries":
            counts[area] = sum(1 for f in files if f.endswith("registry.yaml"))
        else:
            counts[area] = sum(1 for f in files if any(f == p or f.startswith(p) for p in prefixes))
    return {"basis": basis, "counts": counts}


def tool_decisions(root: Path) -> dict[str, dict[str, str]]:
    data = _load(root / INTAKE_DISPOSITIONS)
    tools = data.get("tools") if isinstance(data, Mapping) else None
    index: dict[str, Mapping[str, Any]] = {}
    for t in tools or []:
        if isinstance(t, Mapping):
            for key in (t.get("id"), t.get("name")):
                if key:
                    index["".join(ch for ch in str(key).casefold() if ch.isalnum())] = t
    out: dict[str, dict[str, str]] = {}
    for name in TOOL_NAMES:
        key = "".join(ch for ch in name.casefold() if ch.isalnum())
        hit = index.get(key) or next((v for k, v in index.items() if k.startswith(key) or key.startswith(k)), None)
        out[name] = ({"disposition": _val(hit.get("disposition")), "version": _val(hit.get("version")), "source": INTAKE_DISPOSITIONS}
                     if hit else {"disposition": NOT_RECORDED, "version": NOT_RECORDED, "source": NOT_RECORDED})
    return out


def benchmark_summary(root: Path) -> dict[str, str]:
    path = root / EVIDENCE_DIR / "benchmark-baseline.json"
    data = _load(path)
    out = {f: NOT_RECORDED for f in BENCHMARK_FIELDS}
    out["source"] = NOT_RECORDED
    if not isinstance(data, Mapping):
        return out
    out["source"] = f"{EVIDENCE_DIR}/benchmark-baseline.json"
    totals = data.get("totals") if isinstance(data.get("totals"), Mapping) else {}
    if data.get("baseline_sha"):
        out["baseline"] = f"{data['baseline_sha']} ({data.get('result_type', 'result type NOT_RECORDED')})"
    if data.get("variants"):
        out["variants"] = str(data["variants"])
    if isinstance(data.get("categories"), list):
        out["task count"] = f"{len(data['categories'])} categories (offline workload categories, not live tasks)"
    if totals.get("naive_estimated_tokens") is not None:
        out["tokens"] = (f"naive {totals.get('naive_estimated_tokens')} vs progressive {totals.get('progressive_estimated_tokens')} "
                         f"estimated tokens ({data.get('estimator', 'estimator NOT_RECORDED')}; estimate, not native counts)")
    if data.get("claim"):
        out["conclusions"] = str(data["claim"])
    if data.get("not_measured"):
        out["not measured"] = "; ".join(str(x) for x in data["not_measured"])
    return out


def evidence_files(root: Path, head: str | None) -> list[dict[str, Any]]:
    rows = []
    directory = root / EVIDENCE_DIR
    if not directory.is_dir():
        return rows
    for path in sorted(directory.iterdir()):
        if path.suffix not in (".json", ".yaml", ".yml") or not path.is_file():
            continue
        data = _load(path)
        if not isinstance(data, Mapping):
            rows.append({"file": f"{EVIDENCE_DIR}/{path.name}", "schema": NOT_VERIFIED, "passed": NOT_RECORDED, "failed": NOT_RECORDED,
                         "skipped": NOT_RECORDED, "sha": NOT_RECORDED, "matches_head": NOT_VERIFIED})
            continue
        summary = data.get("summary") if isinstance(data.get("summary"), Mapping) else {}
        sha = data.get("head_sha") or data.get("sha") or data.get("baseline_sha")
        rows.append({"file": f"{EVIDENCE_DIR}/{path.name}", "schema": _val(data.get("schema")), "os": _val(data.get("os") or data.get("platform")),
                     "passed": _val(summary.get("passed")), "failed": _val(summary.get("failed")), "skipped": _val(summary.get("skipped")),
                     "sha": _val(sha), "matches_head": ("yes" if rg.shas_match(sha, head) else "NO (evidence is for another SHA)") if sha else NOT_RECORDED})
    return rows


def packs_status(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    directory = root / "packs"
    if directory.is_dir():
        for path in sorted(directory.glob("*.yaml")):
            data = _load(path)
            out[path.stem] = _val(data.get("status")) if isinstance(data, Mapping) else NOT_VERIFIED
    return out


def cost_ledger_info() -> dict[str, Any]:
    """Presence/size of the operator-local cost ledger (path not printed: it lives in a per-user directory). Declared values only, never verified."""
    try:
        from .observability import ledger_cost as lc
        path = lc.ledger_path()
        if not path.is_file():
            return {"state": NOT_RECORDED, "records": NOT_RECORDED, "note": "no cost ledger exists on this machine (shabi cost-ledger add)"}
        rows = lc.read()
        return {"state": "PRESENT", "records": len(rows), "note": "operator-local, self-declared values (native-declared/estimate/UNKNOWN); not a verified invoice"}
    except Exception as exc:  # report, do not hide
        return {"state": NOT_VERIFIED, "records": NOT_VERIFIED, "note": f"{type(exc).__name__}"}


def checkpoint_record_state(root: Path) -> dict[str, str]:
    """State of the committed checkpoint record: MISSING | INVALID | VALID (validated against schemas/engineering-checkpoint.schema.json)."""
    path = root / CHECKPOINT_RECORD_RELPATH
    if not path.is_file():
        return {"state": "MISSING", "reason": f"{CHECKPOINT_RECORD_RELPATH} does not exist; live checkpoints are operator-local state "
                                              "(see schemas/engineering-checkpoint.schema.json and `shabi checkpoint`)"}
    data = _load(path)
    if not isinstance(data, Mapping):
        return {"state": "INVALID", "reason": "checkpoint record is unreadable or not a JSON object"}
    try:
        from .engineering import checkpoint as cp
        problems = cp.schema_problems(data)
    except Exception as exc:  # report, do not hide
        return {"state": NOT_VERIFIED, "reason": f"schema validation unavailable: {type(exc).__name__}"}
    return {"state": "INVALID", "reason": "; ".join(str(x) for x in problems[:3])} if problems else {"state": "VALID", "reason": "validates against the checkpoint schema"}


def qa_report_state(root: Path, head: str | None) -> dict[str, Any]:
    """Whether the committed QA_REPORT.md still describes the current tree: its recorded head must be HEAD or an ancestor, its dispositions
    hash must equal the current REVIEW_DISPOSITIONS.md, and every round heading currently parsed must be listed. Otherwise STALE."""
    path = root / QA_REPORT_RELPATH
    if not path.is_file():
        return {"state": "MISSING", "reason": f"{QA_REPORT_RELPATH} does not exist (shabi qa-report --write)", "rounds_listed": 0}
    text = path.read_text(encoding="utf-8", errors="replace")
    m_head = re.search(r"Generated for head: `([0-9a-f]{7,40})`", text)
    m_hash = re.search(r"Dispositions source sha256: `([0-9a-f]{64})`", text)
    reasons: list[str] = []
    if not m_head:
        reasons.append("no recorded head SHA")
    elif head and not rg.shas_match(m_head.group(1), head):
        rc, _ = rg._git(root, "merge-base", "--is-ancestor", m_head.group(1), head)
        if rc != 0:
            reasons.append(f"recorded head {m_head.group(1)[:12]} is not an ancestor of HEAD")
    try:
        disp = (root / DISPOSITIONS_RELPATH).read_text(encoding="utf-8")
        current_rounds = parse_dispositions(disp)
        if not m_hash or m_hash.group(1) != __import__("hashlib").sha256(disp.encode("utf-8")).hexdigest():
            reasons.append("dispositions changed since the report was generated")
        missing = [r["title"][:60] for r in current_rounds if r["title"][:90] not in text]
        if missing:
            reasons.append(f"{len(missing)} current round(s) not listed (e.g. {missing[0]!r})")
        listed = len(current_rounds) - len(missing)
    except OSError:
        listed = 0
        reasons.append(f"{DISPOSITIONS_RELPATH} unreadable")
    return {"state": "STALE" if reasons else "CURRENT", "reason": "; ".join(reasons) or "head is an ancestor/equal, dispositions hash and rounds match",
            "recorded_head": m_head.group(1) if m_head else NOT_RECORDED, "rounds_listed": listed}


def _version_info(root: Path, backlog: Mapping[str, Any] | None) -> dict[str, str]:
    try:
        current = (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        current = NOT_RECORDED
    target = str((backlog or {}).get("release") or "").lstrip("v") or NOT_RECORDED
    state = "target version reached" if current == target else f"bump to {target} is deferred until after the independent gate (P2-42-01)"         if NOT_RECORDED not in (current, target) else NOT_VERIFIED
    return {"current": current, "target": target, "state": state}


def _assumptions(root: Path, tsum: Mapping[str, Any], rec: Mapping[str, Any]) -> list[str]:
    out = ["The version string is the VERSION file; the v0.4.0 bump is deferred to release and is not claimed here.",
           "Test counts are copied from a recorded junit run and describe only the SHA recorded with them.",
           "All reviews recorded under review rounds are slice/round reviews; none is the independent candidate-SHA gate unless the gate record says so."]
    if rec.get("pr") not in (None, ""):
        out.append(f"PR reference {rec['pr']} comes from release-record.yaml (a known reference, not evidence of merge state).")
    if tsum.get("state") in ("STALE", "CURRENT_DIRTY"):
        out.append(f"Suite-wide counts are {tsum['state']}: they may not describe the final head.")
    try:
        data = json.loads((root / es.SUMMARY_RELPATH).read_text(encoding="utf-8"))
        out.append(f"Test environment recorded with the counts: {data.get('platform', NOT_RECORDED)}, python {data.get('python', NOT_RECORDED)}.")
    except (OSError, ValueError):
        out.append("No test environment is recorded (no test-summary.json).")
    return out


def build_report(repo: str | os.PathLike, *, ci_provider: rg.CIProvider | None = None) -> dict[str, Any]:
    root = Path(repo).resolve()
    assessment = rg.evaluate_release(root, ci_provider=ci_provider)
    try:
        backlog: Mapping[str, Any] | None = bk.load_backlog(root / rg.BACKLOG_RELPATH)
    except (bk.BacklogError, OSError, ValueError, yaml.YAMLError):
        backlog = None
    head = assessment["head"]["sha"]
    base = _base_sha(root, backlog)
    rec = release_record(root)
    reqs = list((backlog or {}).get("requirements") or [])
    unmet = [{"id": r.get("id"), "status": r.get("status"), "review_status": r.get("review_status"),
              "reason": rg.requirement_problem(r)} for r in reqs if rg.requirement_problem(r)]
    review_counts: dict[str, int] = {}
    for r in reqs:
        review_counts[str(r.get("review_status"))] = review_counts.get(str(r.get("review_status")), 0) + 1
    operator_actions: list[str] = []
    external_categories: dict[str, int] = {}
    from . import backlog_report as br
    for r in reqs:
        ext = r.get("external")
        if isinstance(ext, Mapping) and str(ext.get("operator_action") or "").strip() and ext["operator_action"] not in operator_actions:
            operator_actions.append(str(ext["operator_action"]))
        if r.get("status") in bk.BLOCKED_STATUSES:
            cat = br.category_of(r) or "UNCATEGORIZED"
            external_categories[cat] = external_categories.get(cat, 0) + 1
    try:
        from .readiness import harness_matrix, render_matrix_markdown
        matrix = harness_matrix(root)
        support = {"statement": matrix["statement"], "table": render_matrix_markdown(matrix)}
    except Exception as exc:  # report, do not hide
        support = {"statement": f"{NOT_VERIFIED}: {type(exc).__name__}", "table": ""}
    try:
        from .security_scan import scan_path
        scan = scan_path(root)
        security = f"{scan['status']} ({scan['findingCount']} findings, {len(scan['skipped'])} skipped, {len(scan['notVerifiedChecks'])} checks NOT_VERIFIED) computed now"
    except Exception as exc:
        security = f"{NOT_VERIFIED}: {type(exc).__name__}"
    evid = evidence_files(root, head)
    tsum = es.read_summary(root, head)
    cost = cost_ledger_info()
    cp_state = checkpoint_record_state(root)
    qa_state = qa_report_state(root, head)
    version = _version_info(root, backlog)
    assumptions = _assumptions(root, tsum, rec)
    windows = [e for e in evid if "windows" in (e["file"] + e.get("os", "")).casefold()]
    linux = [e for e in evid if "linux" in (e["file"] + e.get("os", "")).casefold()]
    ci = assessment["ci"]
    flow = assessment["flowproof"]
    risks = [f"{len(unmet)} mandatory requirement(s) not verified"] if unmet else []
    if tsum["state"] != "CURRENT":
        risks.append(f"suite-wide test counts are {tsum['state']}: {tsum['reason']}")
    if qa_state["state"] != "CURRENT":
        risks.append(f"QA report is {qa_state['state']}: {qa_state['reason']}")
    if cp_state["state"] != "VALID":
        risks.append(f"no committed checkpoint record ({cp_state['state']}): {cp_state['reason']}")
    risks += [f"release-record.yaml {k}: {v}" for k, v in rec["problems"].items()]
    risks += [f"{b['code']}: {b['detail']}" for b in assessment["blockers"] if b["code"] != "REQUIREMENTS_UNMET"]
    risks += [f"BLOCKED_EXTERNAL {cat}: {n} requirement(s)" for cat, n in sorted(external_categories.items())]
    checklist = []
    if not assessment["head"]["clean"]:
        checklist.append("Commit or discard uncommitted changes so the tree is clean.")
    checklist.append("Commission the independent Release Quality Gatekeeper (never the implementer) for the exact head SHA; they write "
                     f"{rg.VERDICT_RELPATH} themselves.")
    if flow.get("enabled"):
        checklist.append(f"Run FlowProof externally and have its independent result recorded in {rg.FLOWPROOF_RELPATH}.")
    if rec.get("pr") not in (None, "") and NOT_VERIFIED not in str(rec["pr"]):
        checklist.append(f"Review and (only with explicit owner authorization) merge the recorded PR: {rec['pr']}.")
    else:
        checklist.append("Open or record the pull request in release-record.yaml (PR is NOT_RECORDED).")
    checklist += operator_actions
    checklist.append("Publishing, tagging, and visibility changes need separate explicit owner permission; this report performs none.")
    return {
        "schema": "shabi-final-report/1",
        "head": head,
        "repository": _val(_remote_url(root)), "branch": _val(assessment["head"]["branch"]), "base_sha": _val(base),
        "final_implementation_sha": _val(head), "pr": _val(rec["pr"]), "merge_sha": _val(rec["merge_sha"]), "tag": _val(rec["tag"]),
        "release": _val(rec["release"]), "version": version, "assumptions": assumptions,
        "checkpoints": cp_state, "qa_report": qa_state,
        "what_changed": changed_areas(root, base), "tool_decisions": tool_decisions(root), "benchmark": benchmark_summary(root),
        "validation": {"evidence_files": evid, "test_summary": tsum, "ci_at_head": {"status": ci["status"], "reason": ci.get("reason"), "runs": ci.get("runs", [])},
                       "windows_result": (f"{len(windows)} evidence file(s): " + ", ".join(w["file"] for w in windows)) if windows else NOT_VERIFIED,
                       "linux_result": (f"{len(linux)} evidence file(s): " + ", ".join(w["file"] for w in linux)) if linux else NOT_VERIFIED,
                       "security_result": security,
                       "flowproof_result": f"{flow['state']}: {flow['reason']}"},
        "gate": {"assessment_status": assessment["status"], "reported_verdict": assessment["reported_verdict"], "gate_record": assessment["gate_record"]},
        "requirements": {"total": len(reqs), "by_status": assessment["requirements"]["by_status"], "unmet": unmet},
        "support_matrix": support, "domain_packs": packs_status(root),
        "blocked_external": {"index": "docs/release/v0.4.0/BLOCKED_EXTERNAL_INDEX.md", "by_category": external_categories},
        "reviews": {"by_review_status": dict(sorted(review_counts.items())), "dispositions": "docs/release/v0.4.0/REVIEW_DISPOSITIONS.md"},
        "artifacts": [{"label": label, "path": rel, "exists": _exists(root, rel),
                       "note": (f"checkpoint record {cp_state['state']}" if rel == CHECKPOINT_RECORD_RELPATH
                                else f"{qa_state['state']}: {qa_state['reason']}" if rel == QA_REPORT_RELPATH else "")}
                      for label, rel in ARTIFACTS], "cost_ledger": cost,
        "recovery_command": (f"git checkout --detach {head}" if head else NOT_RECORDED) + " && shabi backlog next",
        "risks": risks, "operator_checklist": checklist, "blockers": assessment["blockers"],
    }


def _table(rows: list[list[Any]], header: list[str]) -> list[str]:
    esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]


def render_markdown(rep: Mapping[str, Any]) -> str:
    L: list[str] = ["# v0.4.0 final report (generated from repository data)", "",
                    "Every value below comes from repository files, git, or the CI provider. `NOT_RECORDED` = no such record exists; "
                    "`NOT_VERIFIED` = it could not be checked. This report never issues a verdict; the only verdict shown is one recorded by an "
                    "independent reviewer for the exact head SHA.", ""]

    def h(name: str) -> None:
        L.extend([f"## {name}", ""])

    for title, key in (("Repository", "repository"), ("Branch", "branch"), ("Base SHA", "base_sha"), ("Final implementation SHA", "final_implementation_sha"),
                       ("PR", "pr"), ("Merge SHA", "merge_sha"), ("Tag", "tag"), ("Release", "release")):
        h(title)
        L += [str(rep[key]), ""]
    h("What changed")
    wc = rep["what_changed"]
    L += [f"Basis: {wc['basis']}", ""] + _table([[a, c] for a, c in wc["counts"].items()], ["area", "files"]) + [""]
    h("Tool decisions")
    L += _table([[n, d["disposition"], d["version"], d["source"]] for n, d in rep["tool_decisions"].items()], ["tool", "disposition", "version", "source"]) + [""]
    h("Benchmark")
    L += _table([[k, v] for k, v in rep["benchmark"].items()], ["field", "value"]) + [""]
    h("Validation")
    v = rep["validation"]
    ts = v["test_summary"]
    L += [f"- Suite-wide tests ({ts['file']}): {ts['state']} -- passed {ts['passed']}, failed {ts['failed']}, skipped {ts['skipped']}, total {ts['total']} "
          f"(recorded for {str(ts['recorded_sha'])[:12]}; {ts['reason']})"]
    L += [f"- CI at exact head: {v['ci_at_head']['status']} ({v['ci_at_head']['reason']})", f"- Windows result: {v['windows_result']}",
          f"- Linux result: {v['linux_result']}", f"- Security result: {v['security_result']}", f"- FlowProof result: {v['flowproof_result']}", ""]
    L += _table([[e["file"], e["schema"], e["passed"], e["failed"], e["skipped"], e["sha"], e["matches_head"]] for e in v["evidence_files"]],
                ["evidence file", "schema", "passed", "failed", "skipped", "recorded SHA", "matches head"]) + [""]
    h("Release Quality Gate")
    g = rep["gate"]
    rv = g["reported_verdict"]
    L += [f"- Preliminary assessment: {g['assessment_status']} (not a verdict)", f"- Recorded independent verdict: {rv['state']}" + (f" -> {rv['verdict']}" if rv.get("verdict") else ""),
          f"- Remaining blockers: {len(rep['blockers'])}"] + [f"  - [{b['code']}] {b['detail']}" for b in rep["blockers"]] + [""]
    h("Requirement matrix")
    rq = rep["requirements"]
    L += [f"Total requirements: {rq['total']}", ""] + _table(list(rq["by_status"].items()), ["status", "count"]) + ["",
          f"Unmet / not verified requirements ({len(rq['unmet'])}), none omitted:", ""]
    L += _table([[u["id"], u["status"], u["review_status"], u["reason"]] for u in rq["unmet"]], ["id", "status", "review", "why unmet"]) + [""]
    h("Support matrix")
    L += [rep["support_matrix"]["statement"], "", rep["support_matrix"]["table"], ""]
    h("Domain pack statuses")
    L += _table(list(rep["domain_packs"].items()), ["pack", "status"]) + [""]
    h("BLOCKED_EXTERNAL")
    be = rep["blocked_external"]
    L += [f"Index: [{be['index']}]({be['index']})", ""] + _table(list(be["by_category"].items()), ["category", "requirements"]) + [""]
    h("Review rounds and dispositions")
    L += _table(list(rep["reviews"]["by_review_status"].items()), ["review status", "requirements"]) + ["", f"Dispositions: [{rep['reviews']['dispositions']}]({rep['reviews']['dispositions']})", ""]
    h("Artifact links")
    L += _table([[a["label"], a["path"], ("EXISTS" if a["exists"] else "MISSING (NOT_RECORDED)") + (f" -- {a['note']}" if a.get("note") else "")]
                    for a in rep["artifacts"]], ["artifact", "path", "state"])
    cl = rep["cost_ledger"]
    L += ["", f"Cost ledger: {cl['state']} ({cl['records']} record(s)); {cl['note']}", f"Recovery command: `{rep['recovery_command']}`", ""]
    h("Version")
    ver = rep["version"]
    L += [f"- VERSION file: {ver['current']}", f"- Target release: {ver['target']}", f"- State: {ver['state']}", ""]
    h("Assumptions")
    L += [f"- {a}" for a in rep["assumptions"]] + [""]
    h("Risks")
    L += [f"- {r}" for r in rep["risks"]] or ["- none recorded"]
    L += [""]
    h("Operator checklist")
    L += [f"- [ ] {c}" for c in rep["operator_checklist"]] + [""]
    h("NOT VERIFIED")
    nv = [f"{k}: {val}" for k, val in (("windows result", v["windows_result"]), ("linux result", v["linux_result"]), ("security", v["security_result"]),
                                        ("FlowProof", v["flowproof_result"])) if NOT_VERIFIED in val or val.startswith(("NOT_RUN", "NOT_APPLICABLE"))]
    if ts["state"] != "CURRENT":
        nv.append(f"suite-wide test counts: {ts['state']} ({ts['reason']})")
    if rep["qa_report"]["state"] != "CURRENT":
        nv.append(f"QA report: {rep['qa_report']['state']} ({rep['qa_report']['reason']})")
    if rep["checkpoints"]["state"] != "VALID":
        nv.append(f"checkpoints: {rep['checkpoints']['state']} ({rep['checkpoints']['reason']})")
    if v["ci_at_head"]["status"] != "PASS":
        nv.append(f"CI at exact head: {v['ci_at_head']['status']}")
    if rq["unmet"]:
        nv.append(f"{len(rq['unmet'])} mandatory requirements (listed under Requirement matrix)")
    L += [f"- {x}" for x in nv] or ["- nothing flagged"]
    L += [""]
    return "\n".join(L)


# ------------------------------------------------------------------ QA report (generated, never hand-written claims)
QA_REPORT_RELPATH = "docs/release/v0.4.0/QA_REPORT.md"
DISPOSITIONS_RELPATH = "docs/release/v0.4.0/REVIEW_DISPOSITIONS.md"


def parse_dispositions(text: str) -> list[dict[str, Any]]:
    """Rounds from REVIEW_DISPOSITIONS.md: each heading starts a round; table rows are findings classified by the first word of the last cell."""
    rounds: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.*\S)\s*$", line)
        if m:
            cur = {"title": m.group(1), "findings": 0, "done": 0, "partial": 0, "blocked": 0, "other": 0,
                   "re_review": "NOT independently re-reviewed" if re.search(r"not yet independently re-reviewed", m.group(1), re.I) else "see text"}
            rounds.append(cur)
            continue
        if cur is None or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or set("".join(cells)) <= set("-: "):
            continue
        if cells[0].lower() in ("#", "id", "finding") or cells[-1].lower() in ("disposition", "disposition (tests in `tests/test_execution_trust_model.py` unless noted)"):
            continue
        word = re.sub(r"[^A-Za-z-]", " ", cells[-1]).split()
        first = word[0].upper() if word else ""
        cur["findings"] += 1
        key = "done" if first == "DONE" else "partial" if first == "PARTIAL" else "blocked" if first.startswith("BLOCKED") else "other"
        cur[key] += 1
    return [r for r in rounds if r["findings"]]


def build_qa_report(repo: str | os.PathLike) -> str:
    """Markdown QA report computed from the dispositions file, the backlog and the committed evidence files. Deterministic for a given tree."""
    root = Path(repo).resolve()
    rc, head = rg._git(root, "rev-parse", "HEAD")
    head = head.strip() if rc == 0 else None
    try:
        text = (root / DISPOSITIONS_RELPATH).read_text(encoding="utf-8")
        rounds = parse_dispositions(text)
        dsha = __import__("hashlib").sha256(text.encode("utf-8")).hexdigest()
    except OSError:
        rounds, dsha = [], NOT_RECORDED
    try:
        backlog: Mapping[str, Any] | None = bk.load_backlog(root / rg.BACKLOG_RELPATH)
    except (bk.BacklogError, OSError, ValueError, yaml.YAMLError):
        backlog = None
    reqs = list((backlog or {}).get("requirements") or [])
    verification = {"NOT MET": 0, "MET": 0}
    for r in reqs:
        for n in r.get("notes") or []:
            n = str(n)
            if n.startswith("Independent verification round"):
                verification["NOT MET" if "NOT MET" in n else "MET"] += 1
    by_status: dict[str, int] = {}
    for r in reqs:
        by_status[str(r.get("status"))] = by_status.get(str(r.get("status")), 0) + 1
    evid = evidence_files(root, head)
    tsum = es.read_summary(root, head)
    L = ["# v0.4.0 QA report (GENERATED -- do not edit; regenerate with `shabi qa-report --write`)", "",
         "Every number below is computed from `REVIEW_DISPOSITIONS.md`, `backlog.yaml` and the committed evidence files. It is not an independent QA verdict: "
         "the Release Quality Gatekeeper's recorded verdict (see the final report) is the only verdict, and review fixes listed here are only as verified as their "
         "re-review status says.", "",
         f"- Generated for head: `{head or NOT_RECORDED}`", f"- Dispositions source sha256: `{dsha}`", "", "## Verification-round dispositions", ""]
    if rounds:
        L += _table([[r["title"][:90], r["findings"], r["done"], r["partial"], r["blocked"], r["other"], r["re_review"]] for r in rounds],
                    ["round", "findings", "DONE", "PARTIAL", "BLOCKED", "other", "re-review"])
        L += ["", f"Total findings recorded: {sum(r['findings'] for r in rounds)}; DONE {sum(r['done'] for r in rounds)}, PARTIAL {sum(r['partial'] for r in rounds)}, "
              f"BLOCKED {sum(r['blocked'] for r in rounds)}, other {sum(r['other'] for r in rounds)}."]
    else:
        L += [f"{NOT_RECORDED}: no parseable rounds in {DISPOSITIONS_RELPATH}."]
    L += ["", "## Independent verification notes on backlog requirements", "",
          f"- Requirements carrying an 'Independent verification round' note: {verification['NOT MET'] + verification['MET']} "
          f"(NOT MET {verification['NOT MET']}, other {verification['MET']})", "", "### Requirement status counts", ""]
    L += _table(sorted(by_status.items()), ["status", "requirements"]) if by_status else [NOT_RECORDED]
    rs_counts: dict[str, int] = {}
    for r in reqs:
        rs = str(r.get("review_status"))
        if rs.startswith("INDEPENDENT_ROUND_"):
            rs_counts[rs] = rs_counts.get(rs, 0) + 1
    L += ["", "### Requirements by independent review round (review_status recorded in the backlog)", ""]
    L += _table(sorted(rs_counts.items()), ["review status", "requirements"]) if rs_counts else [NOT_RECORDED]
    r10 = {"MET": 0, "NOT_MET": 0}
    r10_dir = root / "docs/release/v0.4.0/verification-round-10"
    for f in sorted(r10_dir.glob("V-*.json")) if r10_dir.is_dir() else []:
        stack = [_load(f)]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack.extend(x)
            elif isinstance(x, dict):
                if "id" in x and x.get("verdict") in r10:
                    r10[x["verdict"]] += 1
                else:
                    stack.extend(x.values())
    L += ["", "### Independent round-10 verification verdicts (from `verification-round-10/V-*.json`)", "",
          (f"- MET {r10['MET']}, NOT_MET {r10['NOT_MET']} of {r10['MET'] + r10['NOT_MET']} requirements judged by independent reviewers; NOT_MET items are open "
           "in the backlog (`next_action`).") if r10["MET"] + r10["NOT_MET"] else f"- {NOT_RECORDED}: no round-10 verification records found.",
          "- The round-10 security review returned FAIL; its High finding was fixed (see the Round 10 disposition above) and the fix is not yet independently re-reviewed."]
    L += ["", "## Test and CI evidence files", ""]
    ts = tsum
    L += [f"- Suite-wide test summary: **{ts['state']}** -- passed {ts['passed']}, failed {ts['failed']}, skipped {ts['skipped']}, total {ts['total']} "
          f"({ts['reason']})", ""]
    L += _table([[e["file"], e["passed"], e["failed"], e["skipped"], e["sha"], e["matches_head"]] for e in evid],
                ["evidence file", "passed", "failed", "skipped", "recorded SHA", "matches head"]) if evid else [NOT_RECORDED]
    L += ["", "## Not verified here", "",
          "- CI results at head (queried by `shabi final-report`, not recorded in this file).",
          "- Firefox/WebKit browser results unless `mission-control-browser-firefox.json` / `-webkit.json` appear above with a matching SHA.",
          "- Visual rendering of DOCX/PPTX/XLSX/PDF artifacts (structural checks only).", ""]
    return "\n".join(L)


def write_qa_report(repo: str | os.PathLike) -> Path:
    root = Path(repo).resolve()
    path = root / QA_REPORT_RELPATH
    path.write_text(build_qa_report(root), encoding="utf-8", newline="\n")
    return path


__all__ = ["HEADINGS", "build_report", "render_markdown", "build_qa_report", "write_qa_report"]
