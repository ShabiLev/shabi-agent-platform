"""Registry-driven execution profile classification (spec D1).

All vocabulary (profiles, gates, risk signals, floors) lives in
``config/execution-profiles.yaml``. This module only evaluates that data.

Override rule: ``requested`` may raise the profile but can never lower it
below what risk signals or project policy imply; a rejected lowering attempt is
recorded under ``override_rejected``. Unknown risk (empty/ambiguous text)
fails safe to ``unknown_risk_profile`` (never FAST).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from .registry import load_yaml, platform_root

_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"))
# Bidi embedding/override/isolate controls (U+202A-202E, U+2066-2069) can display text differently from its stored order
# ("yolped" shown as "deploy"); a task containing them is never trivial. U+200E/U+200F (plain marks) stay legitimate for Hebrew.
_BIDI_CONTROLS = re.compile("[\u202a-\u202e\u2066-\u2069]")


def load_profile_registry(path=None) -> dict[str, Any]:
    reg = load_yaml(path or (platform_root() / "config" / "execution-profiles.yaml"))
    validate_profile_registry(reg)
    return reg


def validate_profile_registry(reg: Mapping[str, Any]) -> None:
    order = reg.get("profile_order")
    profiles = reg.get("profiles")
    if not order or not isinstance(order, list) or len(set(order)) != len(order):
        raise ValueError("execution-profiles: profile_order must be a non-empty unique list")
    if not isinstance(profiles, dict) or set(profiles) != set(order):
        raise ValueError("execution-profiles: profiles must match profile_order exactly")
    gates = set(reg.get("gates") or [])
    prev: set[str] = set()
    for name in order:
        req = set(profiles[name].get("required_gates") or [])
        if not req <= gates:
            raise ValueError(f"execution-profiles: {name} references unknown gates {sorted(req - gates)}")
        if not prev <= req:
            raise ValueError(f"execution-profiles: {name} must include all gates of lower profiles")
        prev = req
    unknown = reg.get("unknown_risk_profile")
    if unknown not in order or unknown == order[0]:
        raise ValueError("execution-profiles: unknown_risk_profile must exist and must not be the lowest profile")
    for sig, spec in (reg.get("risk_signals") or {}).items():
        if spec.get("profile") not in order:
            raise ValueError(f"execution-profiles: risk signal {sig} has unknown profile")
    for cls, prof in (reg.get("data_classification_floor") or {}).items():
        if prof not in order:
            raise ValueError(f"execution-profiles: floor for {cls} has unknown profile")
    phases = reg.get("phases")
    if phases is not None:
        if not isinstance(phases, dict) or phases.get("investigate", {}).get("mode") != "read_only"                 or phases.get("edit", {}).get("mode") != "write" or phases["edit"].get("requires") != ["investigate"]:
            raise ValueError("execution-profiles: phases must define read_only 'investigate' and write 'edit' requiring it")
        pp = reg.get("profile_phases") or {}
        if set(pp) != set(order):
            raise ValueError("execution-profiles: profile_phases must cover exactly the profiles in profile_order")
        for name, spec in pp.items():
            for ph, body in spec.items():
                if ph not in phases:
                    raise ValueError(f"execution-profiles: {name} references unknown phase {ph!r}")
                unknown_g = set(body.get("gates") or []) - gates
                if unknown_g:
                    raise ValueError(f"execution-profiles: {name}.{ph} references unknown gates {sorted(unknown_g)}")


def build_phases(profile: str, mode: str, reg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Phase list derived from registry data: ``investigate`` (read_only) then ``edit`` (write, requires investigate).
    A read-only task carries only the investigation phase. Empty when the registry declares no phases."""
    phases = reg.get("phases") or {}
    per = (reg.get("profile_phases") or {}).get(profile) or {}
    out: list[dict[str, Any]] = []
    for name in ("investigate", "edit"):
        if name not in phases or name not in per:
            continue
        if name == "edit" and mode == "read_only":
            continue
        entry: dict[str, Any] = {"name": name, "mode": phases[name]["mode"], "gates": list(per[name].get("gates") or [])}
        if per[name].get("depth"):
            entry["depth"] = per[name]["depth"]
        if phases[name].get("requires"):
            entry["requires"] = list(phases[name]["requires"])
        out.append(entry)
    return out


def _normalize(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    t = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH).casefold()
    t = t.replace("_", " ")
    return re.sub(r"\s+", " ", t).strip()


def _kw_pattern(kw: str) -> re.Pattern[str]:
    body = r"\s+".join(re.escape(p) for p in _normalize(kw).split(" "))
    return re.compile(r"(?<![^\W_])" + body)


def _matches(text: str, keywords: Iterable[str]) -> list[str]:
    return [k for k in keywords if text and _kw_pattern(k).search(text)]


def _project_floor(project: Any, reg: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    """Return (floor profile or None, reasons). Invalid project policy raises."""
    if not project:
        return None, []
    if not isinstance(project, Mapping):
        raise ValueError("project must be a mapping")
    order = reg["profile_order"]
    floors: list[str] = []
    reasons: list[str] = []
    ep = project.get("execution_profile")
    declared = project.get("min_profile") or (ep.get("minimum") if isinstance(ep, Mapping) else None)
    if declared is not None:
        if declared not in order:
            raise ValueError(f"project min_profile {declared!r} is not a known profile")
        floors.append(declared)
        reasons.append(f"project policy minimum profile {declared}")
    data = project.get("data")
    cls = project.get("data_classification") or (data.get("classification") if isinstance(data, Mapping) else None)
    if cls is not None:
        table = reg.get("data_classification_floor") or {}
        mapped = table.get(str(cls).upper())
        if mapped:
            floors.append(mapped)
            reasons.append(f"project data classification {cls} implies at least {mapped}")
    if not floors:
        return None, reasons
    return max(floors, key=order.index), reasons


def _alnum(text: str) -> str:
    return re.sub(r"[\W_]+", "", text)


def _mixed_script(text: str) -> bool:
    """True when any word mixes Latin letters with another script (confusables)."""
    for word in re.findall(r"\w+", text):
        scripts = {unicodedata.name(ch, "?").split(" ")[0] for ch in word if ch.isalpha()}
        if len(scripts) > 1:
            return True
    return False


def _is_exclusively_trivial(text: str, reg: Mapping[str, Any], trivial: Mapping[str, Any]) -> bool:
    """FAST only if every clause is trivial and no blocker or risk keyword is
    present even in punctuated/hyphenated form, and no word mixes scripts."""
    if _mixed_script(text):
        return False
    # FAST is an ALLOWLIST of exact ASCII tokens: any non-ASCII letter (same-script Latin lookalikes such as U+0257 / U+1D05
    # standing in for "d" survive NFKC and would hide a risk word) sends the task to the safe fallback profile.
    if any(ord(ch) > 127 and (ch.isalpha() or unicodedata.category(ch).startswith(("L", "M", "N"))) for ch in text):
        return False
    squashed = _alnum(text)
    forbidden = list(trivial.get("blockers") or [])
    for spec in (reg.get("risk_signals") or {}).values():
        forbidden += spec.get("keywords") or []
    for word in forbidden:
        needle = _alnum(_normalize(word))
        if needle and needle in squashed:
            return False
    clauses = [c.strip() for c in re.split(r"[;,.:&\n]|\band\b|\bthen\b", text) if c.strip()]
    keywords = trivial.get("keywords") or []
    for clause in clauses:
        if not _matches(clause, keywords) and _matches(clause, reg.get("edit_signals") or []):
            return False
    return bool(clauses)


def classify_profile(
    task_text: Any,
    task_tags: Iterable[str] = (),
    project: Any = None,
    requested: str | None = None,
    *,
    registry: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    reg = registry if registry is not None else load_profile_registry()
    if registry is not None:
        validate_profile_registry(reg)
    order: list[str] = reg["profile_order"]
    rank = order.index
    text = _normalize(task_text)
    tags = {_normalize(t) for t in (task_tags or ()) if isinstance(t, str)}

    reasons: list[str] = []
    signals: dict[str, list[str]] = {}
    implied: list[str] = []
    for name, spec in (reg.get("risk_signals") or {}).items():
        hits = _matches(text, spec.get("keywords") or [])
        hits += [f"tag:{t}" for t in sorted(tags & {_normalize(x) for x in spec.get("tags") or []})]
        if hits:
            signals[name] = hits
            implied.append(spec["profile"])
            reasons.append(f"risk signal '{name}' ({', '.join(hits)}) implies {spec['profile']}")

    risk_profile: str
    if implied:
        risk_profile = max(implied, key=rank)
    else:
        trivial = reg.get("trivial") or {}
        words = len(text.split())
        trivial_hits = _matches(text, trivial.get("keywords") or [])
        if (text and trivial_hits and words <= int(trivial.get("max_words", 0)) and _is_exclusively_trivial(text, reg, trivial)
                and not (isinstance(task_text, str) and _BIDI_CONTROLS.search(task_text))):
            risk_profile = order[0]
            reasons.append(f"trivial reversible work ({', '.join(trivial_hits)}); no risk signals")
        else:
            risk_profile = reg["unknown_risk_profile"]
            reasons.append(
                "empty task text: risk unknown, failing safe" if not text
                else "risk could not be established as trivial: failing safe"
            )

    floor, floor_reasons = _project_floor(project, reg)
    reasons.extend(floor_reasons)

    required_floor = max([risk_profile] + ([floor] if floor else []), key=rank)
    effective = required_floor
    override_rejected = None
    if requested is not None:
        if requested not in order:
            override_rejected = {"requested": requested, "reason": "unknown profile", "effective": required_floor}
            reasons.append(f"requested profile {requested!r} is unknown and was ignored")
        elif rank(requested) < rank(required_floor):
            override_rejected = {
                "requested": requested,
                "reason": f"cannot weaken profile below {required_floor} implied by risk/project policy",
                "effective": required_floor,
            }
            reasons.append(f"override to {requested} rejected; {required_floor} is required")
        elif rank(requested) > rank(required_floor):
            effective = requested
            reasons.append(f"requested higher profile {requested} accepted")

    edit = bool(_matches(text, reg.get("edit_signals") or []))
    read_only = bool(_matches(text, reg.get("read_only_signals") or [])) and not edit
    gates_order = reg["gates"]
    gates = set(reg["profiles"][effective]["required_gates"])
    return {
        "profile": effective,
        "risk_profile": risk_profile,
        "project_floor": floor,
        "requested": requested,
        "override_rejected": override_rejected,
        "reasons": reasons,
        "signals": signals,
        "mode": "read_only" if read_only else "edit",
        "required_gates": [g for g in gates_order if g in gates],
        "phases": build_phases(effective, "read_only" if read_only else "edit", reg),
    }
