"""External tool intake report: a standard evidence artifact generated from a
tool definition. Facts that were not verified are reported as NOT_VERIFIED --
the report never asserts what the registry does not record.

It answers the 21 questions of spec section 37 (``SPEC_QUESTION_KEYS``). Every answer is taken from the tool
definition (tools/*.yaml), the recorded intake disposition (docs/release/v0.4.0/intake/dispositions.yaml), the
registries (overlap is computed, never typed) or the Tool Broker decision; anything else is ``NOT_VERIFIED``."""
from __future__ import annotations

import hashlib
import hmac
import re
from pathlib import Path
from typing import Any

import yaml

from .governance import verification_status, tool_fingerprint, evaluate_tool

DISPOSITIONS_PATH = Path("docs") / "release" / "v0.4.0" / "intake" / "dispositions.yaml"


def _known(value):
    return None if value in (None, "", "unknown", "NOASSERTION") else value


def _root(root: Path | None) -> Path:
    if root is not None:
        return Path(root)
    from .registry import platform_root
    return platform_root()


def load_intake_config(root: Path | None = None) -> dict:
    path = _root(root) / "config" / "intake.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("rollback_by_provider"), dict):
        raise ValueError(f"{path}: invalid intake config")
    return data


def load_dispositions(root: Path | None = None) -> dict[str, dict]:
    """Recorded intake dispositions by tool id; {} when the file is absent or unreadable (answers then say NOT_VERIFIED)."""
    try:
        data = yaml.safe_load((_root(root) / DISPOSITIONS_PATH).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {t["id"]: t for t in data.get("tools") or [] if isinstance(t, dict) and t.get("id")}


def compute_overlap(tool_def: dict, bundle: Any) -> list[str]:
    """Existing capabilities that overlap this tool, computed from the registries: other tools with the same governance
    capability or a shared purpose, and skills/agents whose id equals one of the tool's purposes/tags/capability."""
    gov = tool_def.get("governance") if isinstance(tool_def.get("governance"), dict) else {}
    me = tool_def.get("id")
    cap = gov.get("capability")
    purposes = {str(p) for p in (tool_def.get("purpose") or [])}
    labels = purposes | {str(t) for t in (gov.get("task_tags") or [])} | ({str(cap)} if cap else set())
    out: set[str] = set()
    for tid, other in (getattr(bundle, "tools", None) or {}).items():
        if tid == me or not isinstance(other, dict):
            continue
        og = other.get("governance") if isinstance(other.get("governance"), dict) else {}
        if (cap and og.get("capability") == cap) or (purposes & {str(p) for p in (other.get("purpose") or [])}):
            out.add(f"tool:{tid}")
    for sid in getattr(bundle, "skills", None) or {}:
        if sid in labels:
            out.add(f"skill:{sid}")
    for aid in getattr(bundle, "agents", None) or {}:
        if aid in labels:
            out.add(f"agent:{aid}")
    return sorted(out)


# (key, spec wording, getter(ctx) -> answer or None). ctx carries tool def, governance block, config, bundle, disposition, decision.
def _why(c):
    gov, d = c["gov"], c["tool"]
    purposes = [str(p) for p in d.get("purpose") or []]
    if not purposes and not gov.get("capability"):
        return None
    return f"capability {gov.get('capability') or 'unspecified'}; purposes: {', '.join(purposes) or 'unspecified'} (from the registry entry; intent, not a measured benefit)"


def _overlap(c):
    if c["bundle"] is None:
        return None
    found = compute_overlap(c["tool"], c["bundle"])
    return ", ".join(found) if found else "none found in the tool/skill/agent registries"


def _filesystem(c):
    return _known((c["tool"].get("permissions") or {}).get("filesystem")) and \
        f"{(c['tool'].get('permissions') or {}).get('filesystem')} (registry-declared permission; not independently verified)"


def _credentials(c):
    d = c["tool"]
    env: list[str] = []
    for block in ("authentication", "configuration"):
        sect = d.get(block)
        if isinstance(sect, dict):
            env += [str(e) for e in sect.get("required_env") or []]
    return ("environment variables required: " + ", ".join(sorted(set(env))) + " (names only; values are never stored)") if env else None


def _security(c):
    disp = c["disposition"] or {}
    advisories = disp.get("advisories_checked") or []
    if advisories:
        return "; ".join(str(a) for a in advisories)
    return None


def _windows(c):
    disp = c["disposition"] or {}
    items = [str(x) for key in ("not_verified", "pilot_conditions", "blockers") for x in disp.get(key) or []]
    items += [str(x) for x in c["gov"].get("known_limitations") or []]
    hits = [x for x in items if "windows" in x.lower()]
    return ("mentioned in recorded intake notes/limitations (not a verified issue list): " + "; ".join(hits)) if hits else None


def _rollback(c):
    prov = (c["tool"].get("installation") or {}).get("provider")
    guide = c["config"]["rollback_by_provider"].get(str(prov)) if prov else None
    if not guide:
        return None
    return f"{guide} {c['config']['disable_everywhere']} (derived from installation.provider={prov}; not verified against the tool's own docs)"


def _eligibility(c):
    dec = c["decision"]
    return f"Tool Broker, private profile, explicitly opted in: {dec['decision']} ({'; '.join(dec['reasons'][:3]) or 'no reasons recorded'})"


def _final(c):
    return f"{c['gov'].get('trust_tier') or 'UNKNOWN'} (verification status: {verification_status(c['tool'])})"


QUESTIONS = [
    ("what", "What is it?", lambda c: ", ".join(c["tool"].get("purpose") or []) or None),
    ("why", "Why would we use it?", _why),
    ("overlap", "What does it replace/overlap?", _overlap),
    ("source", "Source repository", lambda c: c["gov"].get("source_repository")),
    ("license", "License (SPDX)", lambda c: _known((c["gov"].get("license") or {}).get("spdx"))),
    ("license_restriction", "License restriction", lambda c: _known((c["gov"].get("license") or {}).get("restriction"))),
    ("version", "Exact tested version", lambda c: c["gov"].get("tested_version")),
    ("integrity", "Integrity evidence (digest)", lambda c: c["gov"].get("integrity_digest")),
    ("locality", "Local/remote", lambda c: _known(c["gov"].get("locality"))),
    ("network", "Network access", lambda c: _known(c["gov"].get("network_access"))),
    ("network_destinations", "Network destinations", lambda c: c["gov"].get("network_destinations") or None),
    ("egress", "Data egress", lambda c: _known(c["gov"].get("data_egress"))),
    ("filesystem", "Filesystem scope", _filesystem),
    ("credentials", "Credentials", _credentials),
    ("telemetry", "Telemetry", lambda c: _known(c["gov"].get("telemetry"))),
    ("persistence", "Persistent storage", lambda c: _known(c["gov"].get("persistent_storage"))),
    ("read_write", "Read/write powers",
     lambda c: f"read={c['gov'].get('read_capabilities') or []} write={c['gov'].get('write_capabilities') or []}"),
    ("mcp_conformance", "MCP protocol conformance evidence", lambda c: c["gov"].get("mcp_conformance")),
    ("security_issues", "Known security issues", _security),
    ("windows_issues", "Known Windows issues", _windows),
    ("known_limitations", "Known limitations / issues", lambda c: "; ".join(c["gov"].get("known_limitations") or []) or None),
    ("benchmark", "Benchmark result", lambda c: c["gov"].get("benchmark_result")),
    ("project_eligibility", "Project eligibility", _eligibility),
    ("rollback", "Rollback/uninstall", _rollback),
    ("final_trust", "Final trust status", _final),
]

# The 21 questions of spec section 37, in order, as keys into QUESTIONS (license_restriction/egress/network/
# known_limitations are additional detail answers).
SPEC_QUESTION_KEYS = (
    "what", "why", "overlap", "source", "license", "version", "integrity", "locality", "network_destinations",
    "filesystem", "credentials", "telemetry", "persistence", "read_write", "mcp_conformance", "security_issues",
    "windows_issues", "benchmark", "project_eligibility", "rollback", "final_trust",
)


# --------------------------------------------------------------------------------------- artifact digest verification
VERIFIED_DIGEST, MISMATCH, NOT_VERIFIED = "VERIFIED_DIGEST", "MISMATCH", "NOT_VERIFIED"
_DIGEST_LENGTHS = {"sha256": 64, "sha512": 128}
_RECORDED = re.compile(r"^(?:(sha256|sha512):)?([0-9a-fA-F]+)$")


def parse_recorded_digest(recorded: Any) -> tuple[str, str] | None:
    """('sha256'|'sha512', lowercase hex) from 'sha256:<hex>' / 'sha512:<hex>' or a bare hex digest (algorithm inferred by length)."""
    m = _RECORDED.match(recorded.strip()) if isinstance(recorded, str) else None
    if not m:
        return None
    algo, hexval = m.group(1), m.group(2).lower()
    algo = algo or next((a for a, n in _DIGEST_LENGTHS.items() if len(hexval) == n), None)
    return (algo, hexval) if algo and len(hexval) == _DIGEST_LENGTHS[algo] else None


def file_digest(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_artifact_digest(recorded: Any, *, artifact_path: str | Path | None = None, supplied_digest: str | None = None) -> dict[str, Any]:
    """Compare the RECORDED digest of a pinned artifact with a local file or a separately supplied digest. No network.

    VERIFIED_DIGEST: equal. MISMATCH: both present and different. NOT_VERIFIED: nothing recorded, the recorded value is malformed,
    or neither a local artifact nor a digest was supplied (never inferred, never fetched)."""
    parsed = parse_recorded_digest(recorded)
    if recorded in (None, "", "unknown", "NOASSERTION"):
        return {"status": NOT_VERIFIED, "reason": "no digest is recorded for this tool"}
    if parsed is None:
        return {"status": NOT_VERIFIED, "reason": "recorded digest is not a sha256/sha512 hex value"}
    algo, want = parsed
    if artifact_path is not None:
        try:
            got = file_digest(Path(artifact_path), algo)
        except OSError as exc:
            return {"status": NOT_VERIFIED, "algorithm": algo, "reason": f"local artifact unreadable: {type(exc).__name__}"}
        source = "local artifact"
    elif supplied_digest:
        other = parse_recorded_digest(supplied_digest) if ":" in supplied_digest else (algo, supplied_digest.strip().lower())
        if other is None or other[0] != algo:
            return {"status": NOT_VERIFIED, "algorithm": algo, "reason": "supplied digest is malformed or uses another algorithm"}
        got, source = other[1], "supplied digest"
    else:
        return {"status": NOT_VERIFIED, "algorithm": algo, "reason": "no local artifact or digest supplied; nothing is fetched"}
    ok = hmac.compare_digest(want, got)
    return {"status": VERIFIED_DIGEST if ok else MISMATCH, "algorithm": algo, "source": source, "recorded": want, "observed": got}


# --------------------------------------------------------------------------------------- signature evidence (P2-17-01)
SIGNATURE_VERIFIED, SIGNATURE_INVALID = "VERIFIED_SIGNATURE", "INVALID_SIGNATURE"


def verify_signature_evidence(recorded_digest: Any, *, signature_b64: str | None = None, public_key_pem: str | bytes | None = None) -> dict[str, Any]:
    """Check an Ed25519 signature over the RECORDED digest text ('<algo>:<hex>') against a SUPPLIED public key. No network, nothing
    fetched. NOT_VERIFIED when no digest is recorded or the signature/key is absent or unusable; INVALID_SIGNATURE when both are
    present and the signature does not verify; VERIFIED_SIGNATURE only on a valid signature. The key's provenance is not established
    by this check: it proves the digest was signed by the holder of that key, nothing more."""
    parsed = parse_recorded_digest(recorded_digest)
    if parsed is None:
        return {"status": NOT_VERIFIED, "reason": "no valid sha256/sha512 digest is recorded; there is nothing to verify a signature over"}
    if not signature_b64 or not public_key_pem:
        return {"status": NOT_VERIFIED, "reason": "no signature and/or public key supplied; nothing is fetched"}
    import base64
    import binascii
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
        pem = public_key_pem.encode("utf-8") if isinstance(public_key_pem, str) else public_key_pem
        key = load_pem_public_key(pem)
        if not isinstance(key, Ed25519PublicKey):
            return {"status": NOT_VERIFIED, "reason": "public key is not an Ed25519 key"}
        sig = base64.b64decode(signature_b64, validate=True)
    except (ValueError, TypeError, binascii.Error, ImportError):
        return {"status": NOT_VERIFIED, "reason": "signature or public key is malformed"}
    message = f"{parsed[0]}:{parsed[1]}".encode("ascii")
    try:
        key.verify(sig, message)
    except InvalidSignature:
        return {"status": SIGNATURE_INVALID, "reason": "signature does not verify over the recorded digest"}
    return {"status": SIGNATURE_VERIFIED, "signed": f"{parsed[0]}:{parsed[1]}", "key_provenance": "NOT_VERIFIED (supplied key; trust root not established here)"}


def verify_pin_evidence(recorded_digest: Any, *, artifact_path: str | Path | None = None, supplied_digest: str | None = None,
                        signature_b64: str | None = None, public_key_pem: str | bytes | None = None) -> dict[str, Any]:
    """Pin-by-digest + signature evidence check. ``PIN_EVIDENCE_VERIFIED`` only when the artifact/supplied digest equals the recorded
    digest AND the signature over it verifies; anything absent stays NOT_VERIFIED; any mismatch/invalid is FAILED. This is an
    evidence check on supplied inputs: it never fetches, installs or enables a tool, and does not lift a BLOCKED tier."""
    d = verify_artifact_digest(recorded_digest, artifact_path=artifact_path, supplied_digest=supplied_digest)
    sg = verify_signature_evidence(recorded_digest, signature_b64=signature_b64, public_key_pem=public_key_pem)
    if d["status"] == MISMATCH or sg["status"] == SIGNATURE_INVALID:
        status = "FAILED"
    elif d["status"] == VERIFIED_DIGEST and sg["status"] == SIGNATURE_VERIFIED:
        status = "PIN_EVIDENCE_VERIFIED"
    else:
        status = NOT_VERIFIED
    return {"status": status, "digest": d, "signature": sg, "tier_effect": "NONE (evidence only; trust tier and broker decision are unchanged)"}


def scan_tool_configs_for_secrets(root: Path | None = None) -> dict[str, Any]:
    """Secret scan of the committed tool configs (tools/, config/) with the shared scanner; values are never returned."""
    from .security_scan import scan_path
    base = _root(root)
    findings: list[dict[str, Any]] = []
    for sub in ("tools", "config"):
        if (base / sub).is_dir():
            findings += scan_path(base / sub)["findings"]
    return {"status": "PASS" if not findings else "FAIL", "findings": [{k: f.get(k) for k in ("ruleId", "path", "line")} for f in findings]}


def build_intake_report(tool_def: dict, project: dict | None = None, *, bundle: Any = None,
                        disposition: dict | None = None, root: Path | None = None,
                        artifact_path: str | Path | None = None, supplied_digest: str | None = None) -> dict:
    gov = tool_def.get("governance") if isinstance(tool_def.get("governance"), dict) else {}
    tool_id = tool_def.get("id")
    probe_project = project or {"tool_policy": {"profile": "private"}, "tools": {tool_id: True}}
    decision = evaluate_tool(tool_def, probe_project, {"task_tags": set(gov.get("task_tags") or [])})
    if disposition is None:
        disposition = load_dispositions(root).get(tool_id)
    ctx = {"tool": tool_def, "gov": gov, "config": load_intake_config(root), "bundle": bundle,
           "disposition": disposition, "decision": decision}
    answers = {}
    for key, label, getter in QUESTIONS:
        value = getter(ctx)
        answers[key] = {"question": label, "answer": value if value not in (None, "", False) else "NOT_VERIFIED"}
    unverified = sorted(k for k, v in answers.items() if v["answer"] == "NOT_VERIFIED")
    return {
        "tool": tool_id,
        "capability": gov.get("capability"),
        "final_trust_tier": gov.get("trust_tier"),
        "verification_status": verification_status(tool_def),
        "fingerprint_current": tool_fingerprint(tool_def),
        "digest_verification": verify_artifact_digest(gov.get("integrity_digest"), artifact_path=artifact_path, supplied_digest=supplied_digest),
        "spec_questions": list(SPEC_QUESTION_KEYS),
        "answers": answers,
        "not_verified": unverified,
        "recorded_disposition": (disposition or {}).get("disposition", "NOT_VERIFIED"),
        "benchmark_result": "NOT_VERIFIED (no live pinned run recorded)",
        "broker_decision_private_opt_in": decision["decision"],
        "broker_reasons": decision["reasons"],
        "promotion_eligible": not unverified and gov.get("trust_tier") in ("VERIFIED", "PILOT"),
    }


def render_markdown(report: dict) -> str:
    lines = [f"# Intake report: {report['tool']}", "",
             f"- Capability: {report['capability']}",
             f"- Final trust tier: **{report['final_trust_tier']}** (verification: {report['verification_status']})",
             f"- Recorded disposition: {report.get('recorded_disposition', 'NOT_VERIFIED')}",
             f"- Broker decision (private profile, opted in): {report['broker_decision_private_opt_in']}",
             f"- Promotion eligible: {report['promotion_eligible']}", "", "## Answers"]
    spec = set(report.get("spec_questions") or [])
    for key, v in report["answers"].items():
        lines.append(f"- {v['question']}: {v['answer']}" + ("" if key in spec or not spec else " (detail)"))
    lines += ["", f"- Benchmark: {report['benchmark_result']}", "",
              f"NOT_VERIFIED fields: {len(report['not_verified'])}"]
    return "\n".join(lines) + "\n"
