"""Context & model policy: memory precedence, compression policy, model
routing policy. Pure functions driven by ``config/governance.yaml`` and the
project adapter; no vendor or tool names appear here.

All checks are allowlists: unknown, mistyped or absent values fail closed.
No gateway or compression layer exists in this repo; the production call path is
plan_context_policy (embedded in every plan, PLAN_TIME_ONLY / gateway NOT_CONNECTED).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from .governance import load_governance_config, classification_rank, _norm

# ------------------------------------------------------- memory precedence --

def precedence_rank(source, config: dict | None = None) -> int:
    """Lower is more authoritative. Unknown or non-string sources rank last."""
    order = (config or load_governance_config())["memory_precedence"]
    return order.index(source) if isinstance(source, str) and source in order else len(order)


def resolve_claims(claims: list[dict]) -> dict:
    """Resolve conflicting claims about the same subject.

    Each claim: {"subject", "value", "source"}. The most authoritative source
    wins, but conflicts are always surfaced (never silently merged). Equal-
    precedence disagreement is ``unresolved``."""
    config = load_governance_config()
    by_subject: dict[str, list[dict]] = {}
    for claim in claims:
        if not isinstance(claim, dict) or not {"subject", "value", "source"} <= claim.keys() or not isinstance(claim["subject"], str):
            raise ValueError(f"malformed claim (needs string subject, value, source): {claim!r}")
        by_subject.setdefault(claim["subject"], []).append(claim)
    results = {}
    for subject, group in by_subject.items():
        group = sorted(group, key=lambda c: precedence_rank(c["source"], config))
        best = group[0]
        top_rank = precedence_rank(best["source"], config)
        peers = [c for c in group if precedence_rank(c["source"], config) == top_rank]
        values = {repr(c["value"]) for c in peers}
        conflicts = [c for c in group[1:] if c["value"] != best["value"]]
        if len(values) > 1:
            results[subject] = {"status": "unresolved", "winner": None, "conflicts": group}
        else:
            results[subject] = {"status": "conflict" if conflicts else "agreed",
                                "winner": best, "overridden": conflicts, "conflicts": conflicts}
    return results


# ------------------------------------------------------------ compression ---

MODE_RANK = {"off": 0, "lossless": 1, "lossy_low_risk": 2}


def _mode(value) -> str | None:
    if value is False or value is None:  # YAML 1.1 parses a bare `off` as boolean False
        return "off"
    n = _norm(value)
    return n if n in MODE_RANK else None


def _off(reason: str) -> dict:
    return {"compress": False, "mode": "off", "reason": reason}


def compression_decision(payload_class, project: dict, requested_mode: str | None = None,
                         workflow_force_disabled: bool = False) -> dict:
    """Decide whether a payload may be compressed.

    Allowlist semantics: compression happens only for a class explicitly
    listed in ``compression.allowed_classes``. Bypass classes, force-disabled
    workflows and malformed settings always win. A caller's ``requested_mode``
    can only make the effective mode stricter than the project's, never looser."""
    config = load_governance_config()["compression"]
    ctx = (project.get("context") or {}).get("compression") if isinstance(project.get("context"), dict) else None
    ctx = ctx if isinstance(ctx, dict) else {}
    if not isinstance(payload_class, str):
        return _off("payload class must be a string: fail closed")
    cls = _norm(payload_class)

    forced = ctx.get("force_disabled")
    if workflow_force_disabled is not False or forced not in (None, False):
        return _off("compression force-disabled")
    extra = ctx.get("extra_bypass_classes", [])
    if not isinstance(extra, list) or not all(isinstance(e, str) for e in extra):
        return _off("malformed extra_bypass_classes: fail closed")

    project_mode = _mode(ctx.get("mode", config["default_mode"]))
    caller_mode = _mode(requested_mode) if requested_mode is not None else project_mode
    if project_mode is None or caller_mode is None:
        return _off("unknown compression mode fails closed")
    mode = min((project_mode, caller_mode), key=MODE_RANK.get)

    bypass = {_norm(c) for c in config["bypass_classes"]} | {_norm(e) for e in extra}
    if cls in bypass:
        return _off(f"payload class '{cls}' must stay exact")
    if mode == "off":
        return _off("compression off by default")
    if cls not in {_norm(c) for c in config["allowed_classes"]}:
        return _off(f"class '{cls}' is not on the compression allowlist")
    return {"compress": True, "mode": mode,
            "reason": "approved class" + ("; exactness probes required" if mode == "lossless" else "")}


ORDER_CHECK_MAX_PROBES = 300   # above these caps the (secondary) ordering check is skipped, never the count check
ORDER_CHECK_MAX_CHARS = 200_000


def _probe_count(text: str, p: str) -> int:
    """Occurrences of probe ``p`` in ``text`` as a WHOLE token: not embedded in a longer identifier or number ("5 rows" is not found inside
    "15 rows", "ERR-12" not inside "ERR-123", "UTC" not inside "UTC+5", "$120" not inside "$1200")."""
    pat = re.escape(p)
    if p[:1].isalnum() or p[:1] == "_":
        pat = r"(?<![A-Za-z0-9_])(?<![A-Za-z0-9_][.,])" + pat
    if p[:1].isalpha():
        pat = r"(?<!not )(?<!no )" + pat  # negation in front flips the meaning (exploitable -> not exploitable)
    if p[:1].isdigit() or p[:1] in "$€£₪¥":
        pat = r"(?<![-+\u2212\u2013])" + pat  # a sign in front turns the value into a different one (45.00 -> -45.00, also U+2212)
        if re.fullmatch(r"\d[\d,]*\.\d+", p):
            pat = r"(?<!\()" + pat + r"(?!\))"  # accounting negative: 45.00 -> (45.00)
    if p[-1:].isalnum() or p[-1:] == "_":
        pat = pat + r"(?![A-Za-z0-9_])(?![.,][0-9])(?![+-][0-9])(?!:[0-9])(?![-._][A-Za-z0-9])"
    return len(re.findall(pat, text))


def exactness_probe(original: str, compressed_roundtrip: str, probes: list[str]) -> list[str]:
    """Return the probe strings (error codes, counts, SHAs, NULL vs 0, ...) present in the original but missing from the reconstructed
    text. A non-empty result means the compression pass must be rejected. Occurrence-aware AND token-boundary-aware: a probe that still
    appears elsewhere, or only as a substring of a longer value (a row count 5 -> 15, status 200 -> 2000), does not hide a
    plausible-but-different edit. Heuristic limit: it detects changes to the probed values, not every possible semantic edit."""
    if compressed_roundtrip == original:
        return []  # byte-identical: nothing can have changed (also keeps the common case linear)
    missing = [p for p in probes if p and p in original and _probe_count(compressed_roundtrip, p) < _probe_count(original, p)]
    if missing or len(probes) > ORDER_CHECK_MAX_PROBES or len(original) > ORDER_CHECK_MAX_CHARS:
        return missing
    # every probed value is still present the same number of times: the ORDER of the probed values must still be the original's
    # ("-5 and 5" -> "5 and -5" swaps two values without changing any count). Skipped (and documented) above the size caps.
    live = sorted({p for p in probes if p and p in original}, key=len, reverse=True)
    if live:
        rx = re.compile("|".join(re.escape(p) for p in live))
        if [m.group(0) for m in rx.finditer(original)] != [m.group(0) for m in rx.finditer(compressed_roundtrip)]:
            return ["<order of the probed values changed>"]
    return missing


# ----------------------------------------------------------- model routing --

RISK_VALUES = {"low", "medium", "high"}


def _as_str_set(value) -> set:
    return {str(v).strip().casefold() for v in value if isinstance(v, str)} if isinstance(value, list) else set()


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def model_policy_decision(request: dict, project: dict) -> dict:
    """Evaluate one model request against project policy (fail closed) and RECORD every input and each check.

    request: {provider, provider_kind, model_tier, risk, data_classification, task?, model?, region?, retention?,
              training_use?, required_capabilities?, reasoning_level?, estimated_cost?, cost_budget?, context_tokens?,
              fallback_from_tier?, fallback_provider_changed?, fallback_equivalent?}
    Provider facts (region/retention/training_use/models) may also come from the project's
    ``model_routing.provider_facts[<provider>]``; a request value wins. Under the corporate profile an unknown
    region, retention or training/data-use policy is a DENY (private profile: recorded NOT_VERIFIED).
    The record carries ``inputs`` (every input named by spec section 15) and ``checks`` (each check's result).
    ``actual_model_verified`` stays False until a gateway reports the model that really served the request."""
    config = load_governance_config()
    cfg = config["model_routing"]
    fpol = cfg.get("fact_policy") if isinstance(cfg.get("fact_policy"), dict) else {}
    routing = project.get("model_routing") if isinstance(project.get("model_routing"), dict) else {}
    tool_policy = project.get("tool_policy") if isinstance(project.get("tool_policy"), dict) else {}
    profile = tool_policy.get("profile") if tool_policy.get("profile") in ("corporate", "private") else "corporate"
    allowed_providers = routing.get("allowed_providers")
    allowed_providers = set(allowed_providers) if isinstance(allowed_providers, list) else set()
    provider = request.get("provider")
    facts_all = routing.get("provider_facts") if isinstance(routing.get("provider_facts"), dict) else {}
    facts = facts_all.get(provider) if isinstance(provider, str) and isinstance(facts_all.get(provider), dict) else {}
    model = request.get("model")
    model_facts = (facts.get("models") or {}).get(model) if isinstance(facts.get("models"), dict) and isinstance(model, str) else None
    model_facts = model_facts if isinstance(model_facts, dict) else {}

    def pick(*keys):
        for src in (request, facts):
            for k in keys:
                if src.get(k) is not None:
                    return src[k]
        return None

    kind = _norm(request.get("provider_kind"))
    data_class = request.get("data_classification") or (project.get("data") or {}).get("classification")
    risk = _norm(request.get("risk"))
    inputs = {
        "project": project.get("id") or project.get("name") or project.get("project"),
        "task": request.get("task"), "risk": request.get("risk"), "data_classification": data_class,
        "provider": provider, "provider_kind": request.get("provider_kind"), "model": model,
        "model_tier": request.get("model_tier"), "region": pick("region"),
        "retention": pick("retention", "retention_policy"),
        "training_use": pick("training_use", "training_policy", "data_use"),
        "required_capabilities": request.get("required_capabilities"),
        "reasoning_level": request.get("reasoning_level"),
        "estimated_cost": request.get("estimated_cost"),
        "cost_budget": request.get("cost_budget") if request.get("cost_budget") is not None else routing.get("cost_budget"),
        "context_tokens": request.get("context_tokens"),
        "fallback_from_tier": request.get("fallback_from_tier"),
        "fallback_provider_changed": request.get("fallback_provider_changed"),
        "fallback_equivalent": request.get("fallback_equivalent"), "profile": profile,
    }
    checks: list[dict] = []
    reasons: list[str] = []

    def check(name: str, result: str, reason: str, value=None) -> None:
        checks.append({"check": name, "input": value, "result": result, "reason": reason})
        if result == "FAIL":
            reasons.append(reason)

    # project / task: recorded, never decisive on their own
    check("project", "PASS" if inputs["project"] else "NOT_PROVIDED", "recorded", inputs["project"])
    check("task", "PASS" if inputs["task"] else "NOT_PROVIDED", "recorded", inputs["task"])

    # provider kind
    if kind in cfg["denied_provider_kinds"] or kind is None:
        private = tool_policy.get("profile") == "private"
        opt_in = private and routing.get(f"allow_{kind}_provider") is True if kind in cfg["denied_provider_kinds"] and kind != "unknown" else False
        if opt_in:
            check("provider_kind", "PASS", f"provider kind '{kind}' opted in under the private profile", kind)
        else:
            check("provider_kind", "FAIL", f"provider kind '{kind or 'unknown'}' denied", kind)
    elif kind not in cfg["allowed_provider_kinds"]:
        check("provider_kind", "FAIL", f"provider kind '{kind}' is not on the allowlist: denied", kind)
    else:
        check("provider_kind", "PASS", f"provider kind '{kind}' allowed", kind)

    if not isinstance(provider, str) or provider not in allowed_providers:
        check("provider", "FAIL", f"provider '{provider}' not in project model_routing.allowed_providers", provider)
    else:
        check("provider", "PASS", "provider is project-approved", provider)

    # model allowlist (when the project declares one)
    allowed_models = routing.get("allowed_models")
    if isinstance(allowed_models, list):
        ok = isinstance(model, str) and model in allowed_models
        check("model", "PASS" if ok else "FAIL",
              "model is project-approved" if ok else f"model '{model}' not in project model_routing.allowed_models", model)
    else:
        check("model", "NOT_PROVIDED" if model is None else "PASS", "no model allowlist declared; recorded", model)

    # data classification
    max_class = routing.get("max_data_classification", "PUBLIC")
    if classification_rank(data_class, config, unknown="max") > classification_rank(max_class, config, unknown="min"):
        check("data_classification", "FAIL",
              f"data classification {data_class or 'unknown'} exceeds provider ceiling {max_class}", data_class)
    else:
        check("data_classification", "PASS", f"{data_class} within ceiling {max_class}", data_class)

    # region / retention / training-use: relevant whenever data leaves the machine (every kind but local)
    no_egress = _as_str_set(fpol.get("not_applicable_kinds"))
    corp = fpol.get("corporate") if isinstance(fpol.get("corporate"), dict) else {}
    unknown_values = _as_str_set(fpol.get("unknown_values"))
    for name, allow_key in (("region", "allowed_regions"), ("retention", "allowed_retention"),
                            ("training_use", "allowed_training_use")):
        value = inputs[name]
        if kind in no_egress:
            check(name, "N/A", f"provider kind '{kind}' keeps data local: {name} not relevant", value)
            continue
        if not isinstance(value, str) or not value.strip() or value.strip().casefold() in unknown_values:
            if profile == "corporate":
                check(name, "FAIL", f"{name} unknown for a corporate project: fail closed", value)
            else:
                check(name, "NOT_VERIFIED", f"{name} unknown (private profile): recorded as NOT_VERIFIED", value)
            continue
        declared = routing.get(allow_key)
        allowed = _as_str_set(declared) if isinstance(declared, list) else _as_str_set(corp.get(allow_key))
        norm = value.strip().casefold()
        if profile == "corporate" or allowed:
            if norm in allowed:
                check(name, "PASS", f"{name} '{value}' is approved", value)
            else:
                check(name, "FAIL", f"{name} '{value}' is not approved by policy (allowed: {sorted(allowed) or 'none declared'})", value)
        else:
            check(name, "PASS", f"{name} '{value}' recorded (private profile, no restriction declared)", value)

    # tool capability
    required = request.get("required_capabilities")
    if required is None or required == []:
        check("tool_capability", "N/A", "no capability requirement declared", required)
    elif not isinstance(required, list) or not all(isinstance(c, str) for c in required):
        check("tool_capability", "FAIL", "required_capabilities must be a list of strings", required)
    else:
        have = _as_str_set(model_facts.get("capabilities") if model_facts else facts.get("capabilities"))
        missing = sorted(c for c in required if c.strip().casefold() not in have)
        check("tool_capability", "FAIL" if missing else "PASS",
              f"model lacks required capabilities {missing}" if missing else "all required capabilities declared", required)

    # tier / risk / reasoning requirement
    tiers = cfg["tier_rank"]
    tier = request.get("model_tier")
    effective_high = normalize_risk(risk) == "high"  # unknown/absent risk is treated as high; case/whitespace-insensitive
    if tier not in tiers:
        check("model_tier", "FAIL", f"unknown model tier '{tier}'", tier)
        check("risk", "FAIL", "risk cannot be evaluated against an unknown tier", request.get("risk"))
    else:
        check("model_tier", "PASS", f"tier '{tier}' is known", tier)
        if effective_high and tiers[tier] < tiers[cfg["high_risk_min_tier"]]:
            check("risk", "FAIL", "high-risk task requires high-reasoning tier (unknown risk counts as high)", request.get("risk"))
        else:
            check("risk", "PASS", "tier satisfies the risk requirement", request.get("risk"))
    level = request.get("reasoning_level")
    levels = cfg.get("reasoning_levels") if isinstance(cfg.get("reasoning_levels"), dict) else {}
    if level is None:
        check("reasoning_requirement", "N/A", "no explicit reasoning requirement (derived from risk)", level)
    elif level not in levels or tier not in tiers:
        check("reasoning_requirement", "FAIL", f"reasoning level {level!r} unknown or tier unknown", level)
    elif tiers[tier] < tiers.get(levels[level], 99):
        check("reasoning_requirement", "FAIL", f"reasoning level '{level}' needs tier '{levels[level]}' or stronger", level)
    else:
        check("reasoning_requirement", "PASS", f"tier satisfies reasoning level '{level}'", level)

    # cost budget
    cost, budget = inputs["estimated_cost"], inputs["cost_budget"]
    if cost is None and budget is None:
        check("cost_budget", "N/A", "no cost estimate or budget declared", None)
    elif _is_num(cost) and _is_num(budget):
        check("cost_budget", "PASS" if cost <= budget else "FAIL",
              "estimated cost within budget" if cost <= budget else f"estimated cost {cost} exceeds budget {budget}", cost)
    elif (cost is not None and not _is_num(cost)) or (budget is not None and not _is_num(budget)):
        check("cost_budget", "FAIL", "cost or budget is not a non-negative number", cost)
    else:
        check("cost_budget", "NOT_VERIFIED", "cost estimate or budget missing: cannot be compared", cost)

    # context requirement
    ctx = inputs["context_tokens"]
    window = model_facts.get("context_window") if model_facts else facts.get("context_window")
    if ctx is None:
        check("context_requirement", "N/A", "no context size declared", None)
    elif not _is_num(ctx):
        check("context_requirement", "FAIL", "context_tokens is not a non-negative number", ctx)
    elif not _is_num(window):
        check("context_requirement", "NOT_VERIFIED", "model context window unknown: cannot be compared", ctx)
    else:
        check("context_requirement", "PASS" if ctx <= window else "FAIL",
              "context fits the model window" if ctx <= window else f"context {ctx} tokens exceeds model window {window}", ctx)

    # fallback equivalence
    if request.get("fallback_from_tier"):
        problems = []
        if request.get("fallback_provider_changed") is True and routing.get("allow_cross_provider_fallback") is not True:
            problems.append("automatic cross-provider fallback not approved")
        elif request.get("fallback_provider_changed") is True:
            # P1-I-07: the project flag is a permission to ASK; the switch itself needs a signed approval record naming this
            # exact from -> to provider pair. No signed record, no switch (a provider is never changed silently).
            ok_rec, why = verify_provider_switch_approval(request.get("provider_switch_approval"),
                                                          request.get("fallback_from_provider"), provider)
            if not ok_rec:
                problems.append("provider switch has no valid signed approval record: " + why)
        origin = request["fallback_from_tier"]
        if tier in tiers and origin in tiers and tiers[tier] < tiers[origin] \
                and (effective_high or request.get("fallback_equivalent") is not True):
            problems.append("high-risk task must not fall back to a weaker tier" if effective_high
                            else "fallback tier is weaker and not declared equivalent")
        if effective_high and request.get("fallback_equivalent") is False:
            problems.append("fallback is not capability-equivalent for a high-risk task")
        check("fallback_equivalence", "FAIL" if problems else "PASS", "; ".join(problems) or "fallback acceptable", origin)
    else:
        check("fallback_equivalence", "N/A", "no fallback requested", None)

    decision = "DENY" if reasons else "ALLOW"
    if decision == "ALLOW":
        reasons.append("within project provider/data/tier policy")
    return {"decision": decision, "reasons": reasons, "provider": provider,
            "requested_tier": request.get("model_tier"), "inputs": inputs, "checks": checks,
            "unverified_inputs": sorted(c["check"] for c in checks if c["result"] in ("NOT_VERIFIED", "NOT_PROVIDED")),
            "actual_model_verified": False,
            "timestamp": datetime.now(timezone.utc).isoformat()}


# ------------------------------------------- provider switch approval (P1-I-07) ----
PROVIDER_SWITCH_KEY = "provider-switch"


def provider_switch_approval(from_provider: str, to_provider: str, approver: str, reason: str) -> dict:
    """Signed record approving ONE provider switch (from -> to), HMAC-signed with the per-user platform key (purpose
    ``provider-switch``). Same-OS-user key: tamper evidence, not separation of duty (see docs/TOOL_GOVERNANCE.md)."""
    from .execution import keys as _keys
    if not all(isinstance(v, str) and v.strip() for v in (from_provider, to_provider, approver, reason)):
        raise ValueError("from_provider, to_provider, approver and reason are all required")
    if from_provider == to_provider:
        raise ValueError("a provider switch needs two different providers")
    return _keys.sign_record(PROVIDER_SWITCH_KEY, {"kind": "provider-switch-approval", "from_provider": from_provider,
                                                    "to_provider": to_provider, "approver": approver, "reason": reason})


def verify_provider_switch_approval(record, from_provider, to_provider) -> tuple[bool, str]:
    """(ok, reason). The record must be signed by the platform key and name exactly this from -> to pair."""
    from .execution import keys as _keys
    if not isinstance(record, dict):
        return False, "no approval record supplied"
    if not isinstance(from_provider, str) or not from_provider.strip() or not isinstance(to_provider, str):
        return False, "request does not name fallback_from_provider and the target provider"
    if not _keys.verify_record(PROVIDER_SWITCH_KEY, record) or record.get("kind") != "provider-switch-approval":
        return False, "record signature does not verify"
    if record.get("from_provider") != from_provider or record.get("to_provider") != to_provider:
        return False, "record approves a different provider pair"
    return True, "signed approval verified"


# ------------------------------------------------------ plan enforcement ----

NOT_CONNECTED = "NOT_CONNECTED"


def normalize_risk(risk) -> str:
    """``low`` / ``medium`` / ``high`` (case- and whitespace-insensitive); anything else, including a missing or non-string risk, is ``high``."""
    r = risk.strip().lower() if isinstance(risk, str) else None
    return r if r in RISK_VALUES else "high"


def _risk_to_tier_key(risk) -> str:
    return normalize_risk(risk)  # unknown risk is treated as high


def plan_context_policy(task_tags, risk, project: dict, rule_selected_tools, bundle=None, *,
                        index_claims=None, source_files=None) -> dict:
    """Production call path for the three policy functions: ``shabi plan`` embeds
    this section in every plan.

    * ``compression``: ``compression_decision`` for every payload class a plan
      handles (``compression.plan_context_classes``) under the project's settings.
    * ``model_routing``: when the project sets ``model_routing``,
      ``model_policy_decision`` per allowed provider at the minimum tier the plan
      risk requires (provider kinds come from ``model_routing.provider_kinds``;
      a provider with no declared kind is denied: unknown fails closed).
    * ``source_verification`` (P2-4.5-01): MANDATORY for a high/critical-risk plan (unknown risk counts as high).
      Graph/index/memory claims the plan relies on (``index_claims``, edges checked against ``source_files``) must pass
      ``gate_graph_edges``; unverified claims -> ``status`` BLOCKED with the recorded reasons, and the routing plan adds
      the ``source-verification:blocked`` gate. No claims relied on -> NOT_APPLICABLE (nothing unverified is trusted).
    * ``precedence``: ``resolve_claims`` over the plan's real conflicting claims
      (registry rule-selected tools versus explicit project adapter
      denials/disablements), so the report shows which source won.

    NO model gateway or compression layer exists in this repository, so the
    result is a PLAN-TIME enforcement decision: ``enforcement`` is
    ``PLAN_TIME_ONLY`` and ``gateway`` is ``NOT_CONNECTED`` (explicit, never
    implied), and ``actual_model_verified`` stays False."""
    config = load_governance_config()
    project = project if isinstance(project, dict) else {}

    classes = config["compression"].get("plan_context_classes")
    if not isinstance(classes, list) or not classes:
        classes = sorted(set(config["compression"]["bypass_classes"]) | set(config["compression"]["allowed_classes"]))
    compression = {c: compression_decision(c, project) for c in classes}

    routing = project.get("model_routing")
    if isinstance(routing, dict):
        tiers = config["model_routing"].get("tier_for_risk") or {}
        tier = tiers.get(_risk_to_tier_key(risk), config["model_routing"]["high_risk_min_tier"])
        kinds = routing.get("provider_kinds") if isinstance(routing.get("provider_kinds"), dict) else {}
        providers = routing.get("allowed_providers") if isinstance(routing.get("allowed_providers"), list) else []
        decisions = []
        for name in sorted(p for p in providers if isinstance(p, str)):
            decisions.append(model_policy_decision(
                {"provider": name, "provider_kind": kinds.get(name), "model_tier": tier,
                 "risk": risk, "task": "plan", "data_classification": (project.get("data") or {}).get("classification")
                 if isinstance(project.get("data"), dict) else None}, project))
        model = {"configured": True, "requested_tier": tier, "decisions": decisions,
                 "any_allowed": any(d["decision"] == "ALLOW" for d in decisions)}
    else:
        model = {"configured": False, "requested_tier": None, "decisions": [], "any_allowed": False,
                 "note": "project sets no model_routing: no provider is approved by this plan"}
    model.update(gateway=NOT_CONNECTED, actual_model_verified=False)

    claims = []
    policy = project.get("tool_policy") if isinstance(project.get("tool_policy"), dict) else {}
    denied = set(policy.get("denied_tools") or []) if isinstance(policy.get("denied_tools"), list) else set()
    tools_map = project.get("tools") if isinstance(project.get("tools"), dict) else {}
    for tid in sorted(rule_selected_tools or []):
        claims.append({"subject": f"use-tool:{tid}", "value": True, "source": "canonical_registries"})
        if tid in denied or tools_map.get(tid) is False:
            claims.append({"subject": f"use-tool:{tid}", "value": False, "source": "project_adapter"})
    resolved = resolve_claims(claims)
    precedence = {
        "claims": len(claims),
        "resolved": {k: {"status": v["status"], "winner_source": (v["winner"] or {}).get("source"),
                         "winner_value": (v["winner"] or {}).get("value")} for k, v in sorted(resolved.items())},
        "conflicts": sorted(k for k, v in resolved.items() if v["status"] != "agreed"),
    }
    return {"enforcement": "PLAN_TIME_ONLY", "gateway": NOT_CONNECTED, "compression": compression,
            "model_routing": model, "precedence": precedence,
            "source_verification": source_verification_gate(risk, index_claims, source_files)}


def source_verification_gate(risk, index_claims, source_files) -> dict:
    """Mandatory source-verification gate for high-risk work (P2-4.5-01 / P1-I-04). ``index_claims`` are graph/index/memory
    claims as edges (``verify_graph_edge`` shape). For a high/critical (or unknown) risk every claim must be TRUSTED against
    ``source_files``; otherwise ``status`` is BLOCKED and ``reasons`` records why. Lower risk: claims are labelled but not blocking."""
    required = _risk_to_tier_key(risk) in ("high", "critical")
    claims = index_claims if isinstance(index_claims, list) else ([] if index_claims is None else None)
    if claims is None:
        return {"required": required, "status": "BLOCKED" if required else "NOT_VERIFIED", "trusted": 0, "not_trusted": 0,
                "reasons": ["index_claims must be a list of graph edges"], "edges": []}
    if not claims:
        return {"required": required, "status": "NOT_APPLICABLE", "trusted": 0, "not_trusted": 0, "reasons": [],
                "edges": [], "note": "no graph/index/memory claim is relied on by this plan"}
    gate = gate_graph_edges(claims, source_files if isinstance(source_files, dict) else {})
    if gate["allowed"]:
        status, reasons = "VERIFIED", []
    else:
        reasons = [f"{(e['edge'] or {}).get('target_symbol') if isinstance(e['edge'], dict) else e['edge']}: {e['status']}: {e['reason']}"
                   for e in gate["edges"] if e["trust"] != "TRUSTED"] or ["no verifiable claim supplied"]
        status = "BLOCKED" if required else "NOT_VERIFIED"
    return {"required": required, "status": status, "trusted": gate["trusted"], "not_trusted": gate["not_trusted"],
            "reasons": reasons, "edges": gate["edges"]}


# ------------------------------------------------ graph edge vs source-line verification (P2-8.1-04) --
EDGE_SUPPORTED, EDGE_UNSUPPORTED, EDGE_NOT_VERIFIED = "SUPPORTED", "UNSUPPORTED", "NOT_VERIFIED"
_COMMENT_PREFIXES = ("#", "//", "--", "/*", "*", ";")


def verify_graph_edge(edge: dict, source_files: dict, *, tolerance: int = 0) -> dict:
    """Check a code-graph edge against the real source text before it supports a release-impacting conclusion.

    ``edge`` = {"kind": "CALLS", "source_file": "a.py", "source_line": 12 (1-based), "target_symbol": "callee"};
    ``source_files`` maps a repo-relative path to its text. SUPPORTED only if a non-comment line within ``tolerance`` lines of
    ``source_line`` mentions ``target_symbol`` as a whole identifier. UNSUPPORTED when the text contradicts the edge (line out of
    range or symbol absent); NOT_VERIFIED when the edge is malformed or the file was not supplied. Only SUPPORTED may be relied on."""
    import re
    if not isinstance(edge, dict) or not isinstance(edge.get("source_file"), str) or not isinstance(edge.get("target_symbol"), str) \
            or not edge["target_symbol"] or not isinstance(edge.get("source_line"), int) or isinstance(edge.get("source_line"), bool):
        return {"status": EDGE_NOT_VERIFIED, "reason": "malformed edge (needs source_file, source_line, target_symbol)"}
    text = (source_files or {}).get(edge["source_file"])
    if not isinstance(text, str):
        return {"status": EDGE_NOT_VERIFIED, "reason": f"source file not supplied: {edge['source_file']}"}
    lines = text.splitlines()
    line = edge["source_line"]
    if not 1 <= line <= len(lines):
        return {"status": EDGE_UNSUPPORTED, "reason": f"line {line} is outside {edge['source_file']} ({len(lines)} lines)"}
    pattern = re.compile(r"(?<![\w$])" + re.escape(edge["target_symbol"]) + r"(?![\w$])")
    for n in range(max(1, line - tolerance), min(len(lines), line + tolerance) + 1):
        stripped = lines[n - 1].strip()
        if stripped.startswith(_COMMENT_PREFIXES):
            continue
        if pattern.search(lines[n - 1]):
            return {"status": EDGE_SUPPORTED, "reason": f"{edge['target_symbol']} appears at {edge['source_file']}:{n}", "line": n}
    return {"status": EDGE_UNSUPPORTED, "reason": f"{edge['target_symbol']} does not appear at {edge['source_file']}:{line}"}


def verify_graph_edges(edges: list, source_files: dict, *, tolerance: int = 0) -> dict:
    """Partition edges; ``usable`` is True only when every edge is SUPPORTED (an empty list proves nothing: not usable)."""
    results = [{"edge": e, **verify_graph_edge(e, source_files, tolerance=tolerance)} for e in edges or []]
    rejected = [r for r in results if r["status"] != EDGE_SUPPORTED]
    return {"results": results, "rejected": rejected, "usable": bool(results) and not rejected}


def gate_graph_edges(edges: list, source_files: dict, *, tolerance: int = 0) -> dict:
    """Trust gate over code-graph edges: every edge is labelled TRUSTED (verified against supplied source text) or
    NOT_TRUSTED (UNSUPPORTED, or NOT_VERIFIED because evidence is missing/malformed). ``allowed`` is True only when
    at least one edge is supplied and all are TRUSTED; a release-impacting conclusion must not rest on NOT_TRUSTED edges."""
    res = verify_graph_edges(edges, source_files, tolerance=tolerance)
    labelled = [{**r, "trust": "TRUSTED" if r["status"] == EDGE_SUPPORTED else "NOT_TRUSTED"} for r in res["results"]]
    return {"allowed": res["usable"], "edges": labelled,
            "trusted": sum(1 for e in labelled if e["trust"] == "TRUSTED"),
            "not_trusted": sum(1 for e in labelled if e["trust"] != "TRUSTED"),
            "note": "no edges supplied: nothing is verified" if not labelled else "only TRUSTED edges may support a conclusion"}
