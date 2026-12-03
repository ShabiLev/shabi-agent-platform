"""Generic tool governance: trust tiers, data boundary, drift fingerprints and
the Tool Broker.

Every decision is derived from the ``governance`` block of a tool definition,
the project's ``tool_policy`` / ``data`` blocks and ``config/governance.yaml``.
No tool id is referenced by name here: adding or removing a third-party tool is
a YAML change.

Fail-closed contract: every security-relevant value is checked against an
explicit allowlist (never a denylist); anything absent, mistyped or outside the
allowlist yields DENY. Malformed definitions yield a clean DENY, not a crash.
The plan path does not run schema validation, so these checks must stand alone.
"""
from __future__ import annotations
import hashlib
import json
import re
from functools import lru_cache

from .registry import platform_root, load_yaml

DENY = "DENY"
ALLOW = "ALLOW"
ALLOW_READ_ONLY = "ALLOW_READ_ONLY"
DEFER = "DEFER"
NOT_ELIGIBLE = "NOT_ELIGIBLE"

DEFAULT_MAX_IMMEDIATE = 5

EGRESS_VALUES = {"none", "metadata_only", "user_directed", "project_content"}
NETWORK_VALUES = {"none", "loopback", "external"}
TELEMETRY_VALUES = {"none", "opt_in", "opt_out"}
STORAGE_VALUES = {"none", "local", "external"}
STATUS_VALUES = {"VERIFIED", "NOT_VERIFIED", "STALE"}
FILESYSTEM_SCOPES = {"none", "scoped", "project-read", "project-write", "user-config"}
LOCALITY_VALUES = {"local", "remote", "hybrid", "none"}
LOW_RISK_VALUES = {"low", "medium"}  # anything else (high, critical, unknown, mistyped) counts as high
# Classifications that no override flag may ever send to an external egress tool.
NEVER_EGRESS = ("PRODUCTION_SENSITIVE", "SECRET")


_EXACT_VERSION = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z][0-9A-Za-z.-]*)?", re.ASCII)
_SHA256_DIGEST = re.compile(r"(?:sha256:)?[0-9a-fA-F]{64}", re.ASCII)
_FLOATING_PRERELEASE = {"latest", "next", "dev", "nightly", "canary", "snapshot", "stable"}


_CORE_FACT_FIELDS = ("network_access", "data_egress", "telemetry", "persistent_storage", "locality")


def core_accepted_risk_errors(tool_id: str, gov, today=None) -> list[str]:
    """CORE (grandfathered) tools may carry ``unknown`` facts or no pinned version ONLY under a dated, expiring
    ``governance.accepted_risk`` record that names every field it covers. Without a current record they fail validation
    (the `unknown` is not silently accepted forever)."""
    import datetime as _dt
    if not isinstance(gov, dict) or gov.get("trust_tier") != "CORE":
        return []
    needed = [f for f in _CORE_FACT_FIELDS if gov.get(f) == "unknown"]
    if gov.get("version_policy") != "pinned" or not is_exact_version(gov.get("tested_version")):
        needed.append("version_policy")
    if not needed:
        return []
    rec = gov.get("accepted_risk")
    if not isinstance(rec, dict):
        return [f"tools.{tool_id}: CORE tool has unverified/unpinned facts {sorted(needed)} and no governance.accepted_risk record"]
    errs: list[str] = []
    missing = sorted(set(needed) - set(rec.get("covers") or []))
    if missing:
        errs.append(f"tools.{tool_id}: accepted_risk does not cover {missing}")
    try:
        expires = _dt.date.fromisoformat(str(rec.get("expires")))
        recorded = _dt.date.fromisoformat(str(rec.get("recorded")))
    except ValueError:
        return errs + [f"tools.{tool_id}: accepted_risk recorded/expires must be ISO dates"]
    now = today or _dt.date.today()
    if expires <= recorded:
        errs.append(f"tools.{tool_id}: accepted_risk expires on or before it was recorded")
    if expires < now:
        errs.append(f"tools.{tool_id}: accepted_risk expired on {expires.isoformat()}: re-verify the tool or renew the record")
    if expires.year >= 9999 or (expires - recorded).days > MAX_ACCEPTED_RISK_DAYS or (expires - now).days > MAX_ACCEPTED_RISK_DAYS:
        errs.append(f"tools.{tool_id}: accepted_risk expiry horizon exceeds {MAX_ACCEPTED_RISK_DAYS} days (a never-expiring "
                    "acceptance is not an acceptance)")
    approval = rec.get("approval")
    if approval == "APPROVED":
        if not accepted_risk_review_verified(tool_id, rec):
            errs.append(f"tools.{tool_id}: accepted_risk approval APPROVED needs a review_ref and a review_attestation signed by "
                        "the platform key (a bare approval string is not proof)")
    elif approval != "PENDING_INDEPENDENT_REVIEW":
        errs.append(f"tools.{tool_id}: accepted_risk approval must be PENDING_INDEPENDENT_REVIEW or a signed APPROVED record")
    return errs


MAX_ACCEPTED_RISK_DAYS = 400


def _risk_review_body(tool_id: str, rec: dict) -> dict:
    return {"tool": tool_id, "covers": sorted(str(c) for c in rec.get("covers") or []), "recorded": str(rec.get("recorded")),
            "expires": str(rec.get("expires")), "review_ref": rec.get("review_ref")}


def sign_accepted_risk_review(tool_id: str, rec: dict) -> dict:
    """Independent-reviewer tooling: returns ``rec`` with approval APPROVED and a platform-key attestation (purpose
    ``risk-review``) bound to tool id, covered fields, dates and the review reference."""
    from .execution import keys as _keys
    out = dict(rec, approval="APPROVED")
    out["review_attestation"] = _keys.sign("risk-review", _risk_review_body(tool_id, out))
    return out


def accepted_risk_review_verified(tool_id: str, rec: dict) -> bool:
    from .execution import keys as _keys
    if not isinstance(rec.get("review_ref"), str) or not rec["review_ref"].strip():
        return False
    try:
        return _keys.verify("risk-review", _risk_review_body(tool_id, rec), rec.get("review_attestation"))
    except Exception:  # noqa: BLE001
        return False


def is_exact_version(value) -> bool:
    """True only for a concrete exact version ``major.minor.patch`` (ASCII digits; optional ``-prerelease`` from
    ``[0-9A-Za-z.-]`` that is not a floating label such as latest/next/dev/nightly/canary/snapshot/stable/beta-latest;
    optional ``+build``) or a sha256 digest. NOTHING is stripped: surrounding whitespace/newlines are rejected, as are
    non-ASCII digits, ranges (^1.2, ~1, >=1), wildcards, tags, two-component versions and empty values."""
    if not isinstance(value, str):
        return False
    if _SHA256_DIGEST.fullmatch(value):
        return True
    m = _EXACT_VERSION.fullmatch(value)
    if not m:
        return False
    pre = (m.group(4) or "").casefold()
    if pre:
        if "beta-latest" in pre or any(tok in _FLOATING_PRERELEASE for tok in re.split(r"[.-]", pre)):
            return False
        if any(tok == "" for tok in pre.split(".")):
            return False
    return True


@lru_cache(maxsize=1)
def load_governance_config() -> dict:
    return load_yaml(platform_root() / "config" / "governance.yaml")


def _norm(value) -> str | None:
    """Canonical lowercase-with-underscores form of a string enum value;
    non-strings (None, bool from YAML 1.1 quirks, lists) normalise to None."""
    if not isinstance(value, str):
        return None
    return value.strip().lower().replace("-", "_").replace(" ", "_")


def classification_rank(level, config: dict | None = None, unknown: str = "default") -> int:
    """Rank of a data classification. ``unknown`` selects how unparseable
    values rank: "default" (configured default, CONFIDENTIAL), "max" (SECRET:
    use for the data being sent) or "min" (PUBLIC: use for a ceiling)."""
    config = config or load_governance_config()
    order = config["data_classification"]["order"]
    key = (_norm(level) or "").upper()
    if key in order:
        return order.index(key)
    if unknown == "max":
        return len(order) - 1
    if unknown == "min":
        return 0
    return order.index(config["data_classification"]["default"])


def tier_rank(tier, config: dict | None = None) -> int:
    config = config or load_governance_config()
    order = config["trust_tiers"]["order"]
    return order.index(tier) if isinstance(tier, str) and tier in order else 0  # unknown tier == BLOCKED


def _version_matches(candidate, prohibited: list) -> bool:
    """Prohibited-version match tolerant of a leading 'v' and suffixes such as
    '.post1' / '-rc1' / '+local' (so 'v1.82.7.post1' matches '1.82.7')."""
    if not isinstance(candidate, str) or not candidate:
        return False
    cand = candidate.strip().lower().lstrip("v")
    for bad in prohibited:
        bad = str(bad).strip().lower().lstrip("v")
        if cand == bad or (cand.startswith(bad) and cand[len(bad)] in ".-+_"):
            return True
    return False


# ---------------------------------------------------------------- drift ----

FINGERPRINT_FIELDS = (
    "tested_version", "source_repository", "integrity_digest", "advertised_tools",
    "read_capabilities", "write_capabilities", "network_access", "data_egress",
    "persistent_storage", "telemetry", "license", "version_policy", "trust_tier",
    "prohibited_versions", "locality", "capability", "task_tags", "selection_priority",
    "prefer_when_tags", "mcp_conformance", "known_limitations", "canonical_memory",
)
FINGERPRINT_TOOL_FIELDS = (
    "permissions", "installation", "detect", "health", "smoke", "version", "probe", "risk",
    "configuration", "authentication", "evidence", "project_controls_enablement",
    "required_by_default",
)


def _canon(value):
    if isinstance(value, list):
        return sorted((_canon(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True, default=str))
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in value.items()}
    return value


def tool_fingerprint(tool_def: dict) -> str:
    """Deterministic sha256 over the security-relevant surface of a tool,
    including every command the runtime may execute (detect/health/smoke)."""
    gov = tool_def.get("governance") if isinstance(tool_def.get("governance"), dict) else {}
    material = {"id": tool_def.get("id")}
    for key in FINGERPRINT_TOOL_FIELDS:
        material[key] = _canon(tool_def.get(key))
    for key in FINGERPRINT_FIELDS:
        material["gov." + key] = _canon(gov.get(key))
    blob = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def verification_status(tool_def: dict) -> str:
    """VERIFIED only while the recorded fingerprint still matches; any drift
    is STALE. Missing or unrecognised status is NOT_VERIFIED, never trusted."""
    gov = tool_def.get("governance") if isinstance(tool_def.get("governance"), dict) else {}
    declared = gov.get("verification_status", "NOT_VERIFIED")
    if declared not in STATUS_VALUES:
        return "NOT_VERIFIED"
    if declared != "VERIFIED":
        return declared
    recorded = gov.get("fingerprint")
    if not recorded or recorded != tool_fingerprint(tool_def):
        return "STALE"
    return "VERIFIED"


# --------------------------------------------------------------- broker ----

def _record(tool_id: str, decision: str, reasons: list[str], **extra) -> dict:
    return {"tool": tool_id, "decision": decision, "reasons": reasons, **extra}


def evaluate_tool(tool_def: dict, project: dict, context: dict, config: dict | None = None) -> dict:
    """Decide whether one tool may be used for a task. Never raises: a
    malformed definition or policy is a DENY with the reason recorded."""
    tool_id = tool_def.get("id", "<unknown>") if isinstance(tool_def, dict) else "<unknown>"
    try:
        return _evaluate(tool_def, project, context, config or load_governance_config())
    except (AttributeError, TypeError, ValueError, KeyError) as exc:
        return _record(str(tool_id), DENY, [f"malformed tool or policy definition fails closed ({type(exc).__name__})"])


def _str_list(value, name: str) -> list:
    """None -> []; a list of strings -> itself; anything else (notably a bare
    string, which would iterate per character) is a malformed policy."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TypeError(f"{name} must be a list of strings")
    return value


def _as_list(value):
    return sorted(value) if isinstance(value, (set, frozenset, tuple)) else value


def _evaluate(tool_def: dict, project: dict, context: dict, config: dict) -> dict:
    tool_id = tool_def.get("id", "<unknown>")
    gov = tool_def.get("governance")
    if not isinstance(gov, dict):
        return _record(tool_id, DENY, ["no governance block: unclassified tool fails closed"])

    policy = project.get("tool_policy") or {}
    if not isinstance(policy, dict):
        raise TypeError("tool_policy must be a mapping")
    profile = policy.get("profile") if policy.get("profile") in ("corporate", "private") else "corporate"
    tools_map = project.get("tools") or {}
    enabled = {k for k, v in tools_map.items() if v is True}
    tier = gov.get("trust_tier")
    reasons: list[str] = [f"trust={tier}", f"profile={profile}"]

    def deny(reason: str) -> dict:
        return _record(tool_id, DENY, reasons + [reason], trust=tier)

    task_tags = set(_str_list(_as_list(context.get("task_tags")), "context.task_tags"))
    trigger_tags = set(_str_list(gov.get("task_tags"), "governance.task_tags"))
    if trigger_tags and not (trigger_tags & task_tags):
        return _record(tool_id, NOT_ELIGIBLE, reasons + ["task does not match tool task_tags"], trust=tier)

    if tool_id in set(_str_list(policy.get("denied_tools"), "tool_policy.denied_tools")):
        return deny("project tool_policy.denied_tools")
    if tier == "BLOCKED" or tier_rank(tier, config) == 0:
        return deny("trust tier BLOCKED or unknown")
    restriction = _norm((gov.get("license") or {}).get("restriction")) if isinstance(gov.get("license"), dict) else None
    if restriction != "none":
        return deny(f"license restriction={restriction or 'unknown'} (commercial use not approved)")

    tiers_cfg = config["trust_tiers"]["default_allowed"]
    explicit_tiers = policy.get("allowed_trust_tiers")
    allowed_tiers = set(_str_list(explicit_tiers, "tool_policy.allowed_trust_tiers")) if explicit_tiers is not None else set(tiers_cfg[profile])
    if tier not in allowed_tiers:
        return deny(f"tier {tier} not allowed by project policy {sorted(allowed_tiers)}")
    if tier in config["trust_tiers"]["require_project_opt_in"] and tool_id not in enabled:
        return deny("tier requires explicit project opt-in under tools.<id>")

    status = verification_status(tool_def)
    if status == "STALE":
        return deny("verification_status=STALE: definition drifted after verification; re-verify")
    if tier in ("VERIFIED", "PILOT") and status != "VERIFIED":
        return deny(f"tier {tier} requires verification_status VERIFIED (found {status})")

    prohibited = _str_list(gov.get("prohibited_versions"), "governance.prohibited_versions")
    installed_map = context.get("installed_versions")
    installed = context.get("installed_version")
    if isinstance(installed_map, dict) and tool_id in installed_map:
        installed = installed_map[tool_id]
    for candidate in (gov.get("tested_version"), installed):
        if _version_matches(candidate, prohibited):
            return deny(f"version {candidate} is prohibited")
    # Installed-version policy (fail closed): when the caller requires the real
    # installed version (the plan/broker path does), a governed (non-CORE) tool
    # or any tool with prohibited versions whose version could not be determined
    # is DENIED -- an unknown binary cannot be shown to avoid a prohibited release.
    if context.get("require_installed_version") is True and (tier != "CORE" or prohibited):
        if not isinstance(installed, str) or not installed.strip():
            return deny("installed version could not be determined (fail closed): " + str(
                (context.get("installed_version_reasons") or {}).get(tool_id, "no installed version supplied")))

    # Egress is validated for every tier: the value must be a known enum member.
    egress = gov.get("data_egress")
    if egress not in EGRESS_VALUES:
        return deny(f"data_egress {egress!r} is not a recognised value: fail closed")

    if tier != "CORE":
        if gov.get("version_policy") != "pinned" or not gov.get("tested_version"):
            return deny("no pinned, tested version: unpinned execution is not allowed")
        if not is_exact_version(gov.get("tested_version")):
            return deny(f"tested_version {gov.get('tested_version')!r} is not a concrete exact version "
                        "(ranges, 'latest', wildcards and empty values are unpinned execution)")
        # H1/H2 (PR #3 reconciliation): non-CORE tools must declare a known filesystem
        # scope and execution locality; unknown/unbounded/missing fails closed.
        fs_scope = (tool_def.get("permissions") or {}).get("filesystem") if isinstance(tool_def.get("permissions"), dict) else None
        if fs_scope not in FILESYSTEM_SCOPES:
            return deny(f"unsafe-filesystem-scope: permissions.filesystem {fs_scope!r} is unknown, unbounded or missing")
        if gov.get("locality") not in LOCALITY_VALUES:
            return deny(f"locality {gov.get('locality')!r} unknown or missing: fail closed")
        # H3: at high/critical (or unknown) task risk a non-CORE tool needs CURRENT verification.
        if "risk" in context and (_norm(context.get("risk")) not in LOW_RISK_VALUES) and status != "VERIFIED":
            return deny(f"task risk {context.get('risk')!r} requires verification_status VERIFIED for non-CORE tools (found {status})")
    for field, allowed in (("network_access", NETWORK_VALUES), ("telemetry", TELEMETRY_VALUES),
                           ("persistent_storage", STORAGE_VALUES)):
        value = gov.get(field)
        # Non-CORE tiers must declare every field; CORE (grandfathered) may omit
        # one but may never carry an unrecognised value.
        if tier == "CORE" and value == "unknown":
            continue  # grandfathered CORE primitives may carry unverified facts; never VERIFIED/PILOT
        if value not in allowed and (tier != "CORE" or field in gov):
            return deny(f"{field} {value!r} unknown or unrecognised: fail closed")
    if gov.get("network_access") == "external" and egress == "none":
        return deny("network_access=external contradicts data_egress=none: inconsistent declaration fails closed")

    data_block = project.get("data") if isinstance(project.get("data"), dict) else {}
    classification = data_block.get("classification")
    sensitive_from = config["data_classification"]["egress_sensitive_from"]
    reasons.append(f"data={classification or config['data_classification']['default'] + ' (default)'}")
    if egress != "none":
        # Absent classification means the configured default; a present but
        # unparseable value is treated as the most sensitive level.
        rank = classification_rank(classification, config, unknown="default" if classification is None else "max")
        if data_block.get("external_egress") is False:
            return deny(f"data.external_egress=false vetoes tools with data_egress={egress}")
        if rank >= classification_rank(sensitive_from, config):
            override = policy.get("allow_external_egress") is True
            never = rank >= min(classification_rank(c, config) for c in NEVER_EGRESS)
            if never:
                return deny(f"data_egress={egress} is never allowed for PRODUCTION_SENSITIVE/SECRET (or unparseable) data")
            if egress == "project_content" and not override:
                return deny(f"data_egress={egress} on sensitive data without allow_external_egress")

    writes = list(_str_list(gov.get("write_capabilities"), "governance.write_capabilities"))
    perms = tool_def.get("permissions")
    legacy_core_write = False
    if isinstance(perms, dict) and perms.get("external_write") is True and not writes:
        writes = ["external_write"]  # permissions block may not be weaker than capability declarations
        legacy_core_write = tier == "CORE"
    reads = sorted(_str_list(gov.get("read_capabilities"), "read_capabilities"))
    if writes:
        if context.get("write_required"):
            # allow_write is the project-wide UPPER BOUND; when tool_policy.write_tools
            # is present the tool must additionally be granted individually.
            if policy.get("allow_write") is not True:
                return deny("write required but tool_policy.allow_write is not true")
            # Fail closed (W0 re-review): allow_write alone must NOT grant write to every
            # write-capable tool; each tool needs an individual write_tools grant.
            if "write_tools" not in policy:
                return deny("write required but tool_policy.write_tools is absent: per-tool grant required (fail closed)")
            if tool_id not in set(_str_list(policy.get("write_tools"), "tool_policy.write_tools")):
                return deny("write required but tool is not listed in tool_policy.write_tools")
            return _record(tool_id, ALLOW, reasons + ["write explicitly authorized"], trust=tier,
                           capability=gov.get("capability"), permission_mode="read_write",
                           exposed_capabilities=sorted(set(reads) | set(writes)))
        if legacy_core_write:
            # Grandfathered CORE tool with permissions.external_write: the decision (and so
            # existing plan output) is unchanged; the withheld write power is metadata.
            return _record(tool_id, ALLOW, reasons + ["write_required=false: external_write withheld"], trust=tier,
                           capability=gov.get("capability"), exposed_capabilities=reads,
                           permission_mode="read_only", withheld_capabilities=sorted(writes),
                           read_only_withheld=sorted(writes))
        return _record(tool_id, ALLOW_READ_ONLY, reasons + ["write_required=false: write capabilities withheld"], trust=tier,
                       capability=gov.get("capability"), exposed_capabilities=reads,
                       permission_mode="read_only", withheld_capabilities=sorted(writes))
    return _record(tool_id, ALLOW, reasons, trust=tier, capability=gov.get("capability"),
                   exposed_capabilities=reads, permission_mode="read")


def _max_immediate(policy) -> tuple[int, bool]:
    """(cap, explicitly_set). Invalid values fall back to the default."""
    raw = policy.get("max_immediate_tools") if isinstance(policy, dict) else None
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= 12:
        return raw, True
    return DEFAULT_MAX_IMMEDIATE, False


def broker_select(tools: dict[str, dict], candidate_ids: set[str], project: dict, context: dict,
                  version_resolver=None) -> dict:
    """Evaluate candidates, then keep the smallest useful immediate set.

    One provider per ``capability`` group is selected: trust tier first, then
    a tool's ``prefer_when_tags`` (a self-declared preference can never
    outrank trust), then ``selection_priority``, then id. Alternatives are
    DEFERRED, never silently dropped. The immediate-set cap always applies to
    governed (non-CORE) tools; it applies to CORE tools only when the project
    sets ``tool_policy.max_immediate_tools`` explicitly, so existing plans are
    not truncated."""
    config = load_governance_config()
    policy = project.get("tool_policy") if isinstance(project.get("tool_policy"), dict) else {}
    max_immediate, explicit = _max_immediate(policy)
    task_tags = set(context.get("task_tags") or [])
    records = {tid: evaluate_tool(tools[tid], project, context, config) for tid in sorted(candidate_ids) if tid in tools}
    if version_resolver is not None:
        # Second pass, ONLY for tools that already passed static governance eligibility
        # (never BLOCKED/STALE/NOT_VERIFIED-denied ones): resolve the real installed
        # version through the injected resolver (tool_runtime's gated runner) and
        # re-evaluate with it, requiring a determined version (fail closed).
        versions: dict[str, str] = {}
        reasons_by_tool: dict[str, str] = {}
        for tid in sorted(records):
            rec = records[tid]
            if rec["decision"] not in (ALLOW, ALLOW_READ_ONLY):
                continue
            gov = tools[tid].get("governance") if isinstance(tools[tid].get("governance"), dict) else {}
            if gov.get("trust_tier") == "CORE" and not gov.get("prohibited_versions"):
                continue
            found = version_resolver(tools[tid])
            if isinstance(found, dict) and found.get("status") == "DETERMINED" and isinstance(found.get("version"), str):
                versions[tid] = found["version"]
            else:
                reasons_by_tool[tid] = (found or {}).get("reason", "unknown") if isinstance(found, dict) else "unknown"
            records[tid] = evaluate_tool(tools[tid], project, dict(
                context, installed_versions=versions, require_installed_version=True,
                installed_version_reasons=reasons_by_tool), config)
            records[tid]["installed_version"] = versions.get(tid)
    for tid in sorted(candidate_ids):
        if tid not in tools:
            records[tid] = _record(tid, DENY, ["not registered"])

    def tier_of(tid: str):
        return (tools[tid].get("governance") or {}).get("trust_tier")

    def sort_key(tid: str) -> tuple:
        gov = tools[tid].get("governance") or {}
        preferred = 1 if set(gov.get("prefer_when_tags") or []) & task_tags else 0
        prio = gov.get("selection_priority")
        prio = prio if isinstance(prio, int) and not isinstance(prio, bool) else 0
        return (-tier_rank(gov.get("trust_tier"), config), -preferred, -prio, tid)

    allowed = [t for t, r in records.items() if r["decision"] in (ALLOW, ALLOW_READ_ONLY)]
    groups: dict[str, list[str]] = {}
    for tid in allowed:
        cap = (tools[tid].get("governance") or {}).get("capability") or f"tool:{tid}"
        groups.setdefault(cap, []).append(tid)
    selected: list[str] = []
    for cap, members in sorted(groups.items()):
        members.sort(key=sort_key)
        selected.append(members[0])
        for loser in members[1:]:
            records[loser]["decision"] = DEFER
            records[loser]["reasons"].append(f"alternative provider for capability '{cap}'; '{members[0]}' selected")
    selected.sort(key=sort_key)
    capped = [t for t in selected if explicit or tier_of(t) != "CORE"]
    for overflow in capped[max_immediate:]:
        records[overflow]["decision"] = DEFER
        records[overflow]["reasons"].append(f"exceeds max_immediate_tools={max_immediate}")
    selected = [t for t in selected if records[t]["decision"] != DEFER]
    return {
        "selected": sorted(selected),
        "deferred": sorted(t for t, r in records.items() if r["decision"] == DEFER),
        "denied": sorted(t for t, r in records.items() if r["decision"] == DENY),
        "not_eligible": sorted(t for t, r in records.items() if r["decision"] == NOT_ELIGIBLE),
        "decisions": [records[t] for t in sorted(records)],
    }


def governed_candidates(tools: dict[str, dict], task_tags: set[str]) -> set[str]:
    """Tools whose governance ``task_tags`` match the task (discovery only;
    the broker still decides)."""
    out = set()
    for tid, tdef in tools.items():
        gov = tdef.get("governance") or {}
        if set(gov.get("task_tags") or []) & task_tags:
            out.add(tid)
    return out
