"""Agent Factory: requirements to a DRAFT agent/team/workflow bundle (P1:F).

What this is: deterministic, templated generation. The same request yields a byte-identical
bundle. Existing specialists and skills are reused first (capability matching against the
registries); a new minimal agent/skill is generated only for a capability nothing covers, and
the conflict / missing-capability report says so.

What this is NOT: live orchestration. Drafts are written to a draft directory (never to the
registries), are non-executable until governed promotion, and the dry-run is a deterministic
walk of the workflow graph labelled DRY_RUN. Nothing generated is ever executed: commands or
code that a (future) model-assisted mode might propose are stored as inert data.

Modes: DETERMINISTIC (implemented) and MODEL_ASSISTED (interface only, NOT_CONNECTED; any
externally produced proposal is untrusted draft data).

Promotion needs an approval by a reviewer who did not author the draft, verified by the
platform ``ApprovalAuthority``; it produces a reviewed patch. ``apply_patch`` writes into the
registries only from that approved patch, runs the audit and rolls back on failure.
"""
from __future__ import annotations

import copy
import dataclasses
import difflib
import hashlib
import json
import os
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml
from jsonschema import Draft202012Validator

from .registry import AgentResource, RegistryBundle, SkillResource, WorkflowResource, load_bundle, platform_root
from .schemas import validate_skill_markdown
from shabi_platform.fsutil import replace_retry

FACTORY_SCHEMA_VERSION = 1
GENESIS = "0" * 64
_PATH_RE = re.compile(r"^(agents/[a-z][a-z0-9-]*/(agent\.yaml|README\.md)|skills/[a-z][a-z0-9-]*/SKILL\.md|workflows/[a-z][a-z0-9-]*\.yaml)\Z")
_COMMAND_KEYS = {"command", "commands", "run", "exec", "shell", "script", "entrypoint", "argv", "cmd"}


class FactoryError(ValueError):
    """Refusal. Always specific; the factory fails closed."""


# ------------------------------------------------------------------ small helpers

def _root(root: Path | str | None) -> Path:
    return Path(root) if root is not None else platform_root()


def load_factory_config(root: Path | str | None = None) -> dict:
    path = _root(root) / "config" / "agent-factory.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("capabilities"), list):
        raise FactoryError(f"{path}: invalid agent factory config")
    return data


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def _sha(value: Any) -> str:
    data = value.encode("utf-8") if isinstance(value, str) else _canon(value).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _slug(text: str, fallback_prefix: str = "capability") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:48].strip("-")
    if not s or not s[0].isalpha():
        s = f"{fallback_prefix}-{_sha(str(text))[:8]}" if not s else f"{fallback_prefix}-{s}"
    return s


def _clean_text(text: str, limit: int = 200) -> str:
    one = re.sub(r"\s+", " ", re.sub(r"[`\x00-\x1f]", " ", str(text))).strip()
    return one[:limit]


def _yaml(data: Any) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000)


def _ident(value: Any) -> str | None:
    """Canonical identity for comparisons (same rule as the plan lifecycle: NFKC, trimmed, casefolded)."""
    if not isinstance(value, str) or not value.strip():
        return None
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _forms(token: str) -> set[str]:
    out = {token}
    for suf in ("ing", "ed", "es", "s", "d"):
        if token.endswith(suf) and len(token) - len(suf) >= 3:
            out.add(token[: -len(suf)])
    return out


def _tokens(text: str) -> set[str]:
    toks = set(re.findall(r"[a-z0-9][a-z0-9/\-]*", text.lower()))
    out: set[str] = set()
    for t in toks:
        out |= _forms(t)
        if "-" in t or "/" in t:
            for part in re.split(r"[-/]", t):
                if part:
                    out |= _forms(part)
    return out


def _match_keywords(text: str, keywords: list[str]) -> list[str]:
    toks, low = _tokens(text), text.lower()
    hits = []
    for kw in keywords:
        k = kw.lower()
        if (" " in k and k in low) or k in toks or (("-" in k or "/" in k) and k in low):
            hits.append(kw)
    return hits


def _label_covered_by(label: str, cap: Mapping[str, Any], dd: Mapping[str, Any]) -> bool:
    """True when the catalog capability's matched keywords (and its own id) account for EVERY domain word of ``label``. A single keyword hit
    is not enough: 'api gardener' matches the keyword 'api' but 'gardener' is explained by nothing, so the label must not be routed to the
    api-testing capability. Role-generic words ('engineer', 'senior') and stopwords never need covering."""
    drop = {str(w).lower() for w in dd.get("role_words") or []} | {str(w).lower() for w in dd.get("stopwords") or []}
    label_toks = {t for t in re.findall(r"[a-z0-9]+", label.lower()) if t not in drop}
    covered: set[str] = set(re.findall(r"[a-z0-9]+", str(cap.get("id", "")).lower()))
    for kw in _match_keywords(label, cap.get("keywords") or []):
        covered |= set(re.findall(r"[a-z0-9]+", kw.lower()))
    covered |= {f for t in list(covered) for f in _forms(t)}
    return all(bool(_forms(t) & covered) for t in label_toks)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        replace_retry(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ request

def normalize_request(raw: Any, config: dict | None = None, root: Path | str | None = None) -> dict:
    cfg = config or load_factory_config(root)
    req: dict = {"requirement": raw} if isinstance(raw, str) else copy.deepcopy(raw)
    if not isinstance(req, dict):
        raise FactoryError("request must be a string or a mapping")
    schema = json.loads((_root(root) / "schemas" / "factory-request.schema.json").read_text(encoding="utf-8"))
    errs = sorted(Draft202012Validator(schema).iter_errors(req), key=lambda e: list(e.absolute_path))
    if errs:
        e = errs[0]
        loc = "/".join(str(p) for p in e.absolute_path) or "<root>"
        raise FactoryError(f"invalid request at {loc}: {e.message}")
    lim = cfg["limits"]
    text = req["requirement"].strip()
    if not (lim["min_requirement_chars"] <= len(text) <= lim["max_requirement_chars"]):
        raise FactoryError("requirement length outside configured limits")
    req["requirement"] = text
    req.setdefault("mode", "DETERMINISTIC")
    req.setdefault("generator", "factory-user")
    req.setdefault("capabilities_required", [])
    req.setdefault("constraints", {})
    req["name"] = req.get("name") or _slug(" ".join(re.findall(r"[A-Za-z0-9]+", text)[:6]) or "draft-team", "team")
    if _ident(req["generator"]) is None:
        raise FactoryError("generator identity must be a non-empty string")
    return req


# ------------------------------------------------------------------ analysis

def _canon_tokens(text: str, dd: Mapping[str, Any]) -> set[str]:
    """Canonical token set for duplicate detection: lowercase words, stopwords dropped, light stemming, synonym map."""
    stop = set(dd.get("stopwords") or [])
    syn = {str(k): str(v) for k, v in (dd.get("synonyms") or {}).items()}
    out: set[str] = set()
    low = str(text).lower()
    for alias, repl in sorted((dd.get("phrase_synonyms") or {}).items(), key=lambda kv: -len(str(kv[0]))):
        low = low.replace(str(alias).lower(), f" {repl} ")
    for w in re.findall(r"[a-z0-9]+", low):
        if len(w) < 2 or w in stop:
            continue
        cand = syn.get(w)
        if cand is None:
            stem = w
            for suf in ("ing", "ed", "es", "s"):
                if w.endswith(suf) and len(w) - len(suf) >= 3:
                    stem = w[: -len(suf)]
                    break
            cand = syn.get(stem, stem)
        if cand not in stop:
            out.add(cand)
    return out


def _entry_signatures(bundle: RegistryBundle, dd: Mapping[str, Any]) -> list[tuple[str, str, dict[str, float]]]:
    """Weighted capability signature per registry entry: token -> weight. Agents: id tokens (3), name (2), responsibilities (1.5) and the
    NAMES of their skills, i.e. their domain (1); skills: id (3) and description (1). Role-generic words are removed."""
    sigs: list[tuple[str, str, dict[str, float]]] = []

    def add(sig: dict[str, float], text: str, weight: float) -> None:
        for t in _domain_tokens(text, dd):
            sig[t] = max(sig.get(t, 0), weight)

    for aid, res in sorted(bundle.agents.items()):
        d = res.data or {}
        sig: dict[str, int] = {}
        add(sig, str(d.get("name") or ""), 2)
        add(sig, aid.replace("-", " "), 3)
        add(sig, " ".join(str(x).replace("-", " ") for x in d.get("responsibilities") or []), 1.5)
        add(sig, " ".join(str(x).replace("-", " ") for x in d.get("skills") or [] if isinstance(x, str)), 1)
        sigs.append(("agent", aid, sig))
    for sid, res in sorted(bundle.skills.items()):
        sig = {}
        add(sig, sid.replace("-", " "), 3)
        add(sig, _skill_summary(res.text), 1)
        sigs.append(("skill", sid, sig))
    return sigs


def _domain_tokens(text: str, dd: Mapping[str, Any]) -> set[str]:
    """Canonical tokens minus role-generic words: what a role/capability phrase is ABOUT, not what its holder is called."""
    role = {str(w) for w in dd.get("role_words") or []}
    return {t for t in _canon_tokens(text, dd) if t not in role}


def _skill_summary(text: str) -> str:
    """Front-matter description when present, else the first 300 characters of the '## Purpose' section."""
    m = re.search(r"^description:\s*(.+)$", text, re.M)
    if m:
        return m.group(1)
    m = re.search(r"^##\s+Purpose\s*\n+(.{1,300})", text, re.M | re.S)
    return m.group(1) if m else ""


def _agent_privileged(bundle: RegistryBundle, agent_id: str, dd: Mapping[str, Any]) -> bool:
    """True when the agent holds release authority (config ``privileged_authorities``), or declares any tool with external-write
    permission, or a tool that is unknown to the registry (its scope cannot be judged: fail closed)."""
    d = (bundle.agents[agent_id].data or {}) if agent_id in bundle.agents else {}
    if d.get("decision_authority") in set(dd.get("privileged_authorities") or ["release-authority"]):
        return True
    block = d.get("tools") if isinstance(d.get("tools"), dict) else {}
    for t in list(block.get("required") or []) + list(block.get("optional") or []):
        td = bundle.tools.get(t)
        if td is None or (td.get("permissions") or {}).get("external_write"):
            return True
    return False


def find_duplicate(label: str, context: str, bundle: RegistryBundle, cfg: Mapping[str, Any], *, identity_only: bool = False, kinds: tuple[str, ...] | None = None) -> dict | None:
    """Capability/role-overlap duplicate check of ``label`` (in the context of the requirement) against the agent and skill
    registries. A phrase such as "release engineer" is reduced to its domain tokens (role words dropped, synonyms
    canonicalised) and compared by COVERAGE with each existing entry's capability signature (id, name, responsibilities and
    skill names), not by symmetric token similarity.

    Match when the label's domain tokens are covered at ``min_label_coverage`` by an entry, or are covered at
    ``min_partial_coverage`` AND the requirement text shares ``min_context_shared`` tokens with that entry.
    An existing agent with release authority or external-write tools is never silently reused: the result then carries
    ``blocked_privileged`` and the caller must neither reuse nor regenerate it. Returns the best match or None."""
    dd = cfg.get("duplicate_detection") or {}
    if not dd.get("enabled"):
        return None
    dom = resolve_role_domain(label, bundle, cfg)  # data-driven domain synonyms (architect -> solution-architect, ...) outrank token coverage
    if dom is not None:
        return dom
    lab = _domain_tokens(label, dd)
    if not lab:
        return None
    ctx = _domain_tokens(context, dd)
    full, part, ctx_min = float(dd.get("min_label_coverage", 0.6)), float(dd.get("min_partial_coverage", 0.5)), int(dd.get("min_context_shared", 2))
    if len(lab) <= int(dd.get("short_phrase_tokens", 3)):
        full = max(full, 1.0)  # a short role phrase is reused only if EVERY domain word is accounted for by the entry
    best: tuple[tuple, None, str, str, int, bool] | None = None
    for kind, eid, sig in _entry_signatures(bundle, dd):
        if kinds is not None and kind not in kinds:
            continue
        # identity_only: only tokens that NAME the entry (id / name, weight >= 2) count; used for the pre-keyword role-phrase pass so a
        # broad agent that merely mentions a word in its responsibilities cannot claim a multi-concept phrase
        shared = lab & {t for t, w in sig.items() if w >= 2 or not identity_only}
        if not shared:
            continue
        if len(shared) < 2 and not any(sig[t] >= 2 for t in shared) and not (
                not identity_only and context.strip() != label.strip() and len(ctx & {t for t, w in sig.items() if w >= 1.5}) >= ctx_min):
            continue  # one token found only in a responsibility/skill description is too weak to reuse an agent unless the requirement text corroborates it; the confirmation gate handles the rest
        cov = len(shared) / len(lab)
        ok = cov >= full or (not identity_only and cov >= part and context.strip() != label.strip() and len(ctx & {t for t, w in sig.items() if w >= 1.5}) >= ctx_min)  # a phrase cannot vouch for itself; only tokens that NAME the entry (id/name/responsibilities) corroborate, never filler found in a skill description
        if not ok:
            continue
        privileged = kind == "agent" and _agent_privileged(bundle, eid, dd)
        weight = sum(sig[t] for t in shared)  # tokens naming the entry (id/name) outrank tokens found only in its skill list
        extra = sum(1 for t, w in sig.items() if w == 3 and t not in lab)  # qualifiers in the entry's own name the phrase does not ask for
        key = (kind == "agent", round(cov, 6), weight - extra)  # an agent duplicate outranks a skill match
        if best is None or key > best[0] or (key == best[0] and eid < best[2]):
            best = (key, None, eid, kind, len(shared), privileged)
    if best is None:
        return None
    out = {"label": label, "existing_id": best[2], "kind": best[3], "score": round(best[0][1], 3), "shared_tokens": best[4],
           "method": "role-overlap"}
    if best[5] and dd.get("exclude_privileged_agents", True):
        out["blocked_privileged"] = True
    return out


def resolve_role_domain(label: str, bundle: RegistryBundle, cfg: Mapping[str, Any]) -> dict | None:
    """Map a role phrase to an EXISTING registry entry through the config domain-synonym table (``role_domains``).

    The phrase matches a domain when it contains at least one trigger and EVERY other content word (role words and stopwords
    dropped) is a trigger, modifier or qualifier of that domain, so "software architect" and "bluetooth audio specialist" resolve but
    "podcast producer" or "audio video editor" do not. Among several targets the one whose qualifiers the phrase names wins, the
    domain ``default`` applies when none does, and a tie (or several matching domains) returns ``{"ambiguous": True, "candidates": ...}``
    so the caller reports a conflict instead of generating a duplicate. Returns None when no domain applies."""
    dd = cfg.get("duplicate_detection") or {}
    domains = dd.get("role_domains") or []
    if not dd.get("enabled") or not domains:
        return None
    stop, role = set(dd.get("stopwords") or []), {str(w) for w in dd.get("role_words") or []}
    low = " " + " ".join(re.findall(r"[a-z0-9][a-z0-9\-]*", str(label).lower())) + " "
    vocab = {str(w).lower() for d in domains for k in ("triggers", "modifiers") for w in d.get(k) or []}
    vocab |= {str(w).lower() for d in domains for ws in (d.get("qualifiers") or {}).values() for w in ws}
    words = [w for w in low.split() if w not in role and (w not in stop or w in vocab)]
    if not words:
        return None

    def known(i: str) -> str:
        if i in bundle.agents:
            return "agent"
        if i in bundle.skills:
            return "skill"
        raise FactoryError(f"role_domains: target {i!r} is neither an agent nor a skill in the registry")

    matched: list[tuple[Mapping[str, Any], list[str]]] = []
    for dom in domains:
        singles = {str(t).lower() for t in dom.get("triggers") or [] if " " not in str(t).strip()}
        covered: set[str] = set()
        hit = False
        for t in (str(x).lower() for x in dom.get("triggers") or []):
            if " " in t.strip():
                if f" {t.strip()} " in low:
                    hit = True
                    covered |= set(t.split())
            elif t in words:
                hit = True
        quals = {str(w).lower() for ws in (dom.get("qualifiers") or {}).values() for w in ws}
        allowed = covered | singles | quals | {str(m).lower() for m in dom.get("modifiers") or []}
        if hit and all(w in allowed or (_forms(w) & allowed) for w in words):
            matched.append((dom, [str(t) for t in dom.get("targets") or []]))
    if not matched:
        return None
    targets = list(dict.fromkeys(t for _, ts in matched for t in ts))
    kinds = {t: known(t) for t in targets}
    chosen: str | None = None
    if len(matched) == 1:
        dom = matched[0][0]
        qual = {t: sum(1 for w in words if w in {str(x).lower() for x in (dom.get("qualifiers") or {}).get(t, [])}) for t in targets}
        top = max(qual.values())
        winners = [t for t in targets if qual[t] == top]
        if len(targets) == 1:
            chosen = targets[0]
        elif top > 0 and len(winners) == 1:
            chosen = winners[0]
        elif top == 0 and dom.get("default") in targets:
            chosen = str(dom["default"])
        else:
            targets = winners if top > 0 else targets
    if chosen is None:
        return {"label": label, "ambiguous": True, "candidates": sorted(targets), "domains": [d.get("id") for d, _ in matched]}
    via_skill = None
    if kinds[chosen] == "skill":  # a skill target is performed by an existing agent that carries it, never by a new duplicate agent
        carriers = sorted(a for a, res in bundle.agents.items() if chosen in ((res.data or {}).get("skills") or []))
        free = [a for a in carriers if not _agent_privileged(bundle, a, dd)]
        if carriers:
            via_skill, chosen = chosen, (free or carriers)[0]
            kinds[chosen] = "agent"
    out = {"label": label, "existing_id": chosen, "kind": kinds[chosen], "score": 1.0, "shared_tokens": len(words),
           "method": "role-overlap", "resolved_by": "domain-synonym", "domain": matched[0][0].get("id")}
    if via_skill:
        out["via_skill"] = via_skill
    if kinds[chosen] == "agent" and _agent_privileged(bundle, chosen, dd) and dd.get("exclude_privileged_agents", True):
        out["blocked_privileged"] = True
    return out


def _registry_view(bundle: RegistryBundle) -> dict[str, Any]:
    return {
        "agents": {a: r.data for a, r in bundle.agents.items()},
        "skills": set(bundle.skills),
        "workflows": set(bundle.workflows),
        "tools": bundle.tools,
    }


def extract_role_phrases(text: str, dd: Mapping[str, Any]) -> list[str]:
    """Role phrases named by a requirement sentence ("Need a docs writer for our team" -> ["docs writer"]). The same function
    serves string and mapping requests, so both forms resolve identically. Purely lexical: prefixes, articles and delimiters are config."""
    ex = dd.get("role_phrase_extraction") or {}
    if not ex.get("enabled"):
        return []
    low = " " + re.sub(r"\s+", " ", str(text).strip().lower()) + " "
    prefixed = False
    for pre in sorted(ex.get("prefixes") or [], key=lambda x: -len(str(x))):
        m = re.match(rf"^\s*(?:please\s+)?{re.escape(str(pre).lower())}\s", low)
        if m:
            low = " " + low[m.end():]
            prefixed = True
            break
    changed = True
    arts = sorted((str(a).lower() for a in ex.get("articles") or []), key=lambda x: -len(x))
    while changed:
        changed = False
        for a in arts:
            if low.startswith(f" {a} "):
                low = " " + low[len(a) + 2:]
                changed = True
    cut = len(low)
    for d in ex.get("delimiters") or []:
        i = low.find(str(d), 1)
        if i != -1:
            cut = min(cut, i)
    head = low[:cut].strip()
    out: list[str] = []
    if not prefixed:  # no "need a ..." lead-in: only a bare short role phrase counts, never an arbitrary sentence fragment
        return [head] if head and len(head.split()) <= int(ex.get("bare_max_words", 3)) else []
    for part in re.split(r"\s+(?:and|or)\s+|,|/|&", head):
        part = part.strip()
        for a in arts:
            if part.startswith(a + " "):
                part = part[len(a) + 1:].strip()
        if part and 1 <= len(part.split()) <= int(ex.get("max_words", 5)):
            out.append(part)
    return out


def overlap_candidates(label: str, bundle: RegistryBundle, cfg: Mapping[str, Any], limit: int = 3) -> list[dict]:
    """Existing agents/skills whose NAME (id or name tokens) shares a domain token with ``label``: the low-confidence signal behind the
    explicit-confirmation gate. It is deliberately weaker than ``find_duplicate`` (which decides reuse); it only says "an existing entry
    might already cover part of this, look before generating". Privileged agents are listed too, because the reader needs to see them."""
    dd = cfg.get("duplicate_detection") or {}
    lab = _domain_tokens(label, dd)
    if not dd.get("enabled") or not lab:
        return []
    found: list[tuple[float, str, str, list[str]]] = []
    for kind, eid, sig in _entry_signatures(bundle, dd):
        shared = sorted(lab & {t for t, w in sig.items() if w >= 1.5})
        if shared:
            found.append((len(shared) / len(lab), kind, eid, shared))
    found.sort(key=lambda x: (-x[0], x[1] != "agent", x[2]))
    return [{"id": e, "kind": k, "shared_tokens": sh, "coverage": round(c, 2)} for c, k, e, sh in found[:limit]]


def _confirmed(req: Mapping[str, Any], label: str) -> bool:
    return _slug(label) in {_slug(x) for x in req.get("confirmed_new_roles") or []}


def _needs_confirmation(label: str, req: Mapping[str, Any], bundle: RegistryBundle, cfg: Mapping[str, Any]) -> dict | None:
    """A conflict record when generating a NEW agent for ``label`` would possibly duplicate an existing capability and the request has not
    confirmed it explicitly (``confirmed_new_roles``). Returns None when nothing overlaps or the role is confirmed."""
    if _confirmed(req, label):
        return None
    cands = overlap_candidates(label, bundle, cfg)
    if not cands:
        return {"kind": "new_role_needs_confirmation", "capability": label, "candidates": [],
                "detail": f"'{label}' did not match any existing agent or skill with confidence, and no reliable match is a reason to ASK, not to "
                          f"create. Nothing was generated: if a new agent is really intended, repeat the request with confirmed_new_roles: "
                          f"['{label}']. Role matching is heuristic over a finite registry-driven taxonomy (role_domains); it is not a universal "
                          "semantic detector."}
    return {"kind": "possible_duplicate_needs_confirmation", "capability": label, "candidates": cands,
            "detail": f"'{label}' did not resolve to one existing entry with confidence, but existing capabilities may overlap it: "
                      f"{[c['id'] for c in cands]}. Nothing was generated: reuse one by id (capabilities_required) or, if a new agent is "
                      f"really intended, repeat the request with confirmed_new_roles: ['{label}']. Role matching is heuristic over a finite "
                      "registry-driven taxonomy (role_domains); it is not a universal semantic duplicate detector."}


def _label_resolutions(req: Mapping[str, Any], caps: list[dict], reused: list[dict], generated: list[dict], conflicts: list[dict], ambiguous: list[dict],
                       cfg: Mapping[str, Any] | None = None) -> list[dict]:
    """One record per explicitly requested label saying HOW it was handled, so nothing is routed silently: reused_by_id, keyword_capability
    (the catalog capability whose keywords matched), generated, needs_confirmation, ambiguous, blocked_privileged or unresolved."""
    out = []
    explicit = list(req.get("capabilities_required") or [])
    extracted = [p for p in extract_role_phrases(req.get("requirement") or "", (cfg or {}).get("duplicate_detection") or {}) if p not in explicit]
    for lab in explicit + extracted:
        slug = _slug(lab)
        rec: dict[str, Any] = {"label": lab, "outcome": "unresolved"}
        if lab in extracted:
            rec["source"] = "extracted-from-requirement-text"
        kw = [c["id"] for c in caps if any(m == f"label:{lab}" or m == f"label:{_clean_text(lab, 80)}" for m in c.get("matched_on") or [])]
        if any(r.get("label") == lab for r in reused):
            r = next(r for r in reused if r.get("label") == lab)
            rec.update(outcome="blocked_privileged" if r.get("blocked_privileged") else "reused_by_id", existing_id=r.get("existing_id"))
        elif kw:
            rec.update(outcome="keyword_capability", capabilities=kw)
        elif any(g["label"] == lab for g in generated):
            rec.update(outcome="generated")
        elif any(c.get("kind") in ("possible_duplicate_needs_confirmation", "new_role_needs_confirmation") and c.get("capability") == lab for c in conflicts):
            rec.update(outcome="needs_confirmation")
        elif any(a.get("label") == lab for a in ambiguous):
            rec.update(outcome="ambiguous")
        elif any(slug == _slug(str(c.get("capability"))) for c in conflicts):
            rec.update(outcome="conflict")
        elif lab in extracted:
            rec.update(outcome="extracted_not_acted_on",
                       note="a role phrase found in the requirement text matched nothing and generates nothing by itself; list it in capabilities_required to have it reused, confirmed or generated")
        out.append(rec)
    return out


def _match_capabilities(req: dict, cfg: dict, bundle: RegistryBundle) -> tuple[list[dict], list[str], list[dict], list[dict]]:
    caps = {c["id"]: c for c in cfg["capabilities"]}
    matched: dict[str, list[str]] = {}
    text = req["requirement"]
    dd = cfg.get("duplicate_detection") or {}
    missing: list[str] = []
    reused_by_id: list[dict] = []
    ambiguous: list[dict] = []
    seen: set[str] = set()

    def _record(dup: dict) -> None:
        if dup["existing_id"] not in seen:  # one entry per existing id however many phrases name it
            seen.add(dup["existing_id"])
            reused_by_id.append(dup)

    # 1. role phrases (explicit labels first, then phrases extracted from the requirement text) are resolved against the real agent and
    #    skill registries BEFORE keyword capability matching, so "frontend developer" or "release engineer" cannot be hijacked by a
    #    testing/gate keyword and string and mapping requests give the same answer.
    stripped = text
    labels = [(_clean_text(x, 80), True) for x in req["capabilities_required"]] + [(p, False) for p in extract_role_phrases(text, dd)]
    resolved: set[str] = set()
    non_role = {str(w) for w in (dd.get("role_phrase_extraction") or {}).get("non_role_words") or []}
    for lab, explicit in labels:
        slug = _slug(lab)
        if slug in caps or slug in resolved:
            continue
        if explicit and (lab.strip().casefold() == slug or (lab.strip().casefold().replace(" ", "-") == slug and (slug in bundle.skills or (slug in bundle.agents and not _agent_privileged(bundle, slug, dd))))) and (slug in bundle.agents or slug in bundle.skills):  # spaced spelling of an id is accepted for skills and unprivileged agents only: a privileged agent is reused only by its literal id  # an EXPLICIT label that is literally an id: reuse by id (the sanctioned path for privileged agents)
            kind = "agent" if slug in bundle.agents else "skill"
            _record({"label": lab, "existing_id": slug, "kind": kind, "method": "by-id", "score": 1.0, "shared_tokens": 1})
            resolved.add(slug)
            stripped = re.sub(re.escape(lab), " ", stripped, flags=re.I)
            continue
        # one entry point for every input form: the domain-synonym table (config) first, then full role-overlap coverage by the phrase alone
        dup = find_duplicate(lab, lab, bundle, cfg, identity_only=True)
        if not explicit and non_role & set(re.findall(r"[a-z0-9]+", lab.lower())) and not (dup and dup.get("resolved_by") == "domain-synonym" or dup and dup.get("ambiguous")):
            continue  # "research team", "data pipeline": a team or system, not a single role
        if dup and dup.get("ambiguous"):
            ambiguous.append(dup)
            resolved.add(slug)
            stripped = re.sub(re.escape(lab), " ", stripped, flags=re.I)
            continue
        if dup:
            _record(dup)
            resolved.add(slug)
            stripped = re.sub(re.escape(lab), " ", stripped, flags=re.I)
    # a phrase whose ONLY keyword hits are role-generic words ("analyst") but that names other, uncovered domain words ("kubernetes cost
    # analyst") is a genuinely new role: the generic word must not route it to an unrelated capability (same rule for every input form)
    role_generic = {str(w).lower() for w in dd.get("role_words") or []}
    forced_new: set[str] = set()
    for lab, _explicit in labels:
        slug = _slug(lab)
        if slug in caps or slug in resolved or slug in forced_new:
            continue
        kw_hits = {k.lower() for c in cfg["capabilities"] for k in _match_keywords(lab, c.get("keywords") or [])}
        if kw_hits and kw_hits <= role_generic and _domain_tokens(lab, dd):
            forced_new.add(slug)
            stripped = re.sub(re.escape(lab), " ", stripped, flags=re.I)
    # round 17: a role phrase EXTRACTED from the sentence ("Need a sql poet") whose keyword hit does not account for all of its domain words
    # ("poet") must not let that keyword route a capability through the whole-text matcher below
    for lab, explicit in labels:
        slug = _slug(lab)
        if explicit or slug in caps or slug in resolved:
            continue
        hit_caps = [c for c in cfg["capabilities"] if _match_keywords(lab, c.get("keywords") or [])]
        if hit_caps and not any(_label_covered_by(lab, c, dd) for c in hit_caps):
            stripped = re.sub(re.escape(lab), " ", stripped, flags=re.I)
    for c in cfg["capabilities"]:
        hits = _match_keywords(stripped, c.get("keywords") or [])
        if hits:
            matched[c["id"]] = hits
    seen_labels: set[str] = set()
    for label, explicit in labels:
        slug = _slug(label)
        if slug in seen_labels:
            continue
        seen_labels.add(slug)
        if not explicit:
            # an extracted phrase gets the same reuse resolution as a list entry (partial coverage corroborated by the requirement text), but
            # never causes generation or keyword routing on its own
            if slug in caps or slug in resolved or non_role & set(re.findall(r"[a-z0-9]+", label.lower())):
                continue
            if any(_match_keywords(label, c.get("keywords") or []) for c in caps.values()) and slug not in forced_new:
                continue
            dup = find_duplicate(label, text, bundle, cfg)
            if dup and dup.get("ambiguous"):
                ambiguous.append(dup)
            elif dup:
                _record(dup)
            continue
        if slug in caps:
            matched.setdefault(slug, [f"label:{label}"])
            continue
        if slug in resolved:
            continue
        hits = [] if slug in forced_new else [cid for cid, c in caps.items()
                                              if _match_keywords(label, c.get("keywords") or []) and _label_covered_by(label, c, dd)]
        if hits:
            for cid in hits:
                matched.setdefault(cid, [f"label:{label}"])
            continue
        dup = find_duplicate(label, text, bundle, cfg)  # second pass: partial coverage corroborated by the requirement text
        if dup and dup.get("ambiguous"):
            ambiguous.append(dup)
            continue
        if dup:
            _record(dup)
            continue
        missing.append(label)
    ordered = [dict(caps[cid], matched_on=matched[cid]) for cid in caps if cid in matched]
    return ordered, missing, reused_by_id, ambiguous


def _select_tools(selected_agents: list[str], caps: list[dict], bundle: RegistryBundle, cfg: dict, deny: set[str]) -> dict:
    """Least-capability tool selection with Tool Broker semantics: required tools of the reused agents plus
    optional tools only when a matched capability needs them; unknown, denied, wrongly-tiered and
    external-write tools are excluded with a reason; the immediate set is capped, the rest deferred."""
    wanted: list[str] = []
    needs = {t for c in caps for t in (c.get("needs_tools") or [])}
    for aid in selected_agents:
        block = (bundle.agents[aid].data.get("tools") or {}) if aid in bundle.agents else {}
        for t in block.get("required") or []:
            wanted.append(t)
        for t in block.get("optional") or []:
            if t in needs:
                wanted.append(t)
    chosen: list[str] = []
    excluded: list[dict] = []
    for t in sorted(dict.fromkeys(wanted)):
        d = bundle.tools.get(t)
        if d is None:
            excluded.append({"tool": t, "reason": "not in tools registry"})
            continue
        gov = d.get("governance") or {}
        tier = gov.get("trust_tier")
        if t in deny:
            excluded.append({"tool": t, "reason": "denied by request constraints"})
        elif tier not in cfg["allowed_tool_tiers"]:
            excluded.append({"tool": t, "reason": f"trust tier {tier!r} not allowed by default"})
        elif cfg.get("exclude_external_write_tools") and (d.get("permissions") or {}).get("external_write"):
            excluded.append({"tool": t, "reason": "external write capability; drafts are propose-only"})
        else:
            chosen.append(t)
    cap = int(cfg["limits"]["max_tools"])
    return {"selected": chosen[:cap], "deferred": chosen[cap:], "excluded": excluded}


def analyze_requirement(request: Any, root: Path | str | None = None, *, config: dict | None = None,
                        bundle: RegistryBundle | None = None) -> dict:
    """Requirement analysis with one section per required dimension (see ``ANALYSIS_SECTIONS``)."""
    from .classify import classify_risk, classify_task
    from .profiles import classify_profile

    r = _root(root)
    cfg = config or load_factory_config(r)
    req = normalize_request(request, cfg, r)
    base = bundle or load_bundle(r)
    caps, missing, reused_by_id, ambiguous = _match_capabilities(req, cfg, base)
    tags = classify_task(req["requirement"], {}, base)["tags"]
    risk = classify_risk(req["requirement"], set(tags), base)
    prof = classify_profile(req["requirement"], tags)
    producers = [c for c in caps if c["role"] == "producer"]
    gates_caps = [c for c in caps if c["role"] == "gate"]
    if not gates_caps:
        by = cfg.get("default_gate_by_producer_capability") or {}
        default_id = next((by[p["id"]] for p in producers if p["id"] in by), by.get("default"))
        spec = next((c for c in cfg["capabilities"] if c["id"] == default_id), None)
        if spec:
            gates_caps = [dict(spec, matched_on=["default-independent-gate"])]
    # role separation: producers first, gate agents must not be used by any producer
    used: set[str] = set()
    steps_plan: list[dict] = []
    conflicts: list[dict] = []
    for c in producers:
        agent = next((a for a in c["agents"] if a in base.agents and a not in used), None)
        if agent is None:
            agent = next((a for a in c["agents"] if a in base.agents), None)
        if agent is None:
            missing.append(c["id"])
            continue
        used.add(agent)
        steps_plan.append({"step": c["step"], "owner": agent, "role": "producer", "capability": c["id"],
                           "skills": [s for s in c["skills"] if s in base.skills], "evidence": c["evidence"],
                           "parallel": bool(c.get("parallel"))})
    for amb in ambiguous:  # several existing entries fit equally well: report the candidates, never generate a duplicate
        conflicts.append({"kind": "ambiguous_role", "capability": amb["label"], "candidates": amb["candidates"],
                          "detail": f"'{amb['label']}' fits several existing entries equally well {amb['candidates']}; no duplicate agent is generated: "
                                    "name one by id (capabilities_required) or add a qualifier word that selects one"})
    for r in reused_by_id:  # semantic duplicates of existing agents become producer steps owned by the existing agent
        if r.get("blocked_privileged"):
            conflicts.append({"kind": "duplicate_responsibility_privileged", "capability": r["label"],
                              "detail": f"'{r['label']}' overlaps the responsibilities of existing privileged agent '{r['existing_id']}' (release authority or external-write tools); "
                                        f"it is not auto-reused and no duplicate agent is generated: to reuse it, name it explicitly by id (capabilities_required: ['{r['existing_id']}']) or request a distinct capability",
                              "reuse_by_id": r["existing_id"]})
            continue
        if r.get("method") in ("role-overlap", "by-id") and r["kind"] == "skill":
            # a role phrase that names an existing SKILL is performed by an existing agent that carries it, never by a new duplicate agent
            carriers = sorted(a for a, res in base.agents.items() if r["existing_id"] in ((res.data or {}).get("skills") or []))
            free = [a for a in carriers if not _agent_privileged(base, a, cfg.get("duplicate_detection") or {})]
            if free and free[0] not in used:
                used.add(free[0])
                steps_plan.append({"step": f"perform-{_slug(r['label'])}", "owner": free[0], "role": "producer",
                                   "capability": _slug(r["label"]), "skills": [r["existing_id"]],
                                   "evidence": f"{_slug(r['label'])}-output", "parallel": False, "reused": True})
            elif carriers and not free:
                conflicts.append({"kind": "duplicate_responsibility_privileged", "capability": r["label"],
                                  "detail": f"'{r['label']}' names existing skill '{r['existing_id']}' carried only by privileged agent(s) {carriers}; no duplicate agent is generated: "
                                            "to reuse one, name it explicitly by id", "reuse_by_id": carriers[0]})
                r["blocked_privileged"] = True
            continue
        if r.get("method") in ("role-overlap", "by-id") and r["kind"] == "agent" and r["existing_id"] not in used:
            used.add(r["existing_id"])
            ex = base.agents[r["existing_id"]].data.get("skills") or []
            steps_plan.append({"step": f"perform-{_slug(r['label'])}", "owner": r["existing_id"], "role": "producer",
                               "capability": _slug(r["label"]), "skills": list(dict.fromkeys(([r["via_skill"]] if r.get("via_skill") else []) + [x for x in ex if isinstance(x, str) and x in base.skills]))[:3],
                               "evidence": f"{_slug(r['label'])}-output", "parallel": False, "reused": True})
    producer_agents = {s["owner"] for s in steps_plan}
    gate_steps: list[dict] = []
    for c in gates_caps:
        agent = next((a for a in c["agents"] if a in base.agents and a not in producer_agents), None)
        if agent is None:
            conflicts.append({"kind": "role_separation", "capability": c["id"],
                              "detail": f"every candidate gate agent {c['agents']} is already a producer; an independent gate is not possible without a new agent"})
            continue
        gate_steps.append({"step": c["step"], "owner": agent, "role": "gate", "capability": c["id"],
                           "skills": [s for s in c["skills"] if s in base.skills], "evidence": c["evidence"], "parallel": False})
    # new minimal agents/skills only for missing capabilities
    generated: list[dict] = []
    unconfirmed: list[str] = []
    for label in [m for m in missing if not any(m == c["id"] for c in cfg["capabilities"])]:
        slug = _slug(label)
        agent_id, skill_id = f"{slug}-specialist", f"{slug}-practice"
        pending = _needs_confirmation(label, req, base, cfg)
        if pending:
            conflicts.append(pending)
            unconfirmed.append(label)
            continue
        if agent_id in base.agents or skill_id in base.skills:
            conflicts.append({"kind": "id_collision", "capability": label,
                              "detail": f"generated ids '{agent_id}'/'{skill_id}' collide with existing registry entries; reuse them or rename the capability"})
            continue
        generated.append({"label": label, "agent_id": agent_id, "skill_id": skill_id})
        steps_plan.insert(len(steps_plan), {"step": f"perform-{slug}", "owner": agent_id, "role": "producer", "capability": slug,
                                            "skills": [skill_id], "evidence": f"{slug}-output", "parallel": False, "generated": True})
    still_missing = [m for m in missing if any(m == c["id"] for c in cfg["capabilities"])]
    producer_steps = [s for s in steps_plan if s["role"] == "producer"]
    if not producer_steps and not generated and not ambiguous and not unconfirmed:
        dup = find_duplicate(req["requirement"], req["requirement"], base, cfg)
        if dup and dup.get("ambiguous"):
            ambiguous.append(dup)
            conflicts.append({"kind": "ambiguous_role", "capability": req["name"], "candidates": dup["candidates"],
                              "detail": f"the requirement fits several existing entries equally well {dup['candidates']}; no duplicate agent is generated"})
        elif dup and dup.get("blocked_privileged") and any(x["existing_id"] == dup["existing_id"] and x.get("blocked_privileged") for x in reused_by_id):
            pass  # already reported once by the role-phrase pass
        elif dup and dup.get("blocked_privileged"):
            conflicts.append({"kind": "duplicate_responsibility_privileged", "capability": req["name"],
                              "detail": f"the requirement overlaps existing privileged agent '{dup['existing_id']}'; it is not auto-reused and no duplicate agent is generated"})
            if not any(x["existing_id"] == dup["existing_id"] for x in reused_by_id):
                reused_by_id.append(dup)
        elif dup and dup["kind"] == "agent" and dup["existing_id"] not in {s["owner"] for s in gate_steps}:
            reused_by_id.append(dup)
            used.add(dup["existing_id"])
            steps_plan.append({"step": f"perform-{_slug(req['name'])}", "owner": dup["existing_id"], "role": "producer",
                               "capability": _slug(req["name"]), "skills": [], "evidence": f"{_slug(req['name'])}-output",
                               "parallel": False, "reused": True})
            producer_steps = [s for s in steps_plan if s["role"] == "producer"]
    if not producer_steps and not generated and not ambiguous and not unconfirmed and not any(r.get("blocked_privileged") for r in reused_by_id):
        missing.append("primary-capability")
        # a plain sentence that names a role is generated under that role's name, exactly as the mapping form with the same label would be
        named = isinstance(request, dict) and bool(request.get("name"))
        role = next((p for p in extract_role_phrases(req["requirement"], cfg.get("duplicate_detection") or {})
                     if not {"team", "teams", "group", "squad", "crew"} & set(p.split())), None) if not named else None
        slug = _slug(role) if role else _slug(req["name"])
        agent_id, skill_id = f"{slug}-specialist", f"{slug}-practice"
        pending = _needs_confirmation(role, req, base, cfg) if role else None
        if pending:
            conflicts.append(pending)
            unconfirmed.append(role)
        elif agent_id in base.agents or skill_id in base.skills:
            conflicts.append({"kind": "id_collision", "capability": "primary-capability", "detail": f"'{agent_id}' collides with the registry"})
        else:
            generated.append({"label": role or req["name"], "agent_id": agent_id, "skill_id": skill_id})
            steps_plan.append({"step": f"perform-{slug}", "owner": agent_id, "role": "producer", "capability": slug,
                               "skills": [skill_id], "evidence": f"{slug}-output", "parallel": False, "generated": True})
    max_steps = (req["constraints"] or {}).get("max_steps") or cfg["budgets_by_risk"][risk["level"]]["max_steps"]
    all_steps = [s for s in steps_plan if s["role"] == "producer"]
    coordination = [{"step": "consolidate-evidence", "owner": all_steps[0]["owner"] if all_steps else None, "role": "evidence",
                     "capability": "evidence", "skills": [], "evidence": "evidence-bundle", "parallel": False}]
    final = ([{"step": "final-evidence-package", "owner": gate_steps[0]["owner"], "role": "gate", "capability": "evidence",
               "skills": [], "evidence": "final-evidence-package", "parallel": False}] if gate_steps else [])
    step_plan = all_steps + coordination + gate_steps + final
    if len(step_plan) > max_steps:
        conflicts.append({"kind": "budget", "capability": "*", "detail": f"{len(step_plan)} steps exceed the step budget {max_steps}"})
    agents_used = list(dict.fromkeys([s["owner"] for s in step_plan if s["owner"]]))
    tool_info = _select_tools([a for a in agents_used if a in base.agents], caps, base, cfg, set((req["constraints"] or {}).get("tools_deny") or []))
    skills_used = list(dict.fromkeys(sk for s in step_plan for sk in s["skills"]))
    produce_ev = [s["evidence"] for s in step_plan]
    stop = [
        "stop and report if any step would need a tool or permission outside the selected least-capability set",
        "stop at the independent gate: a failing gate verdict blocks completion and is never overridden by a producer",
        "stop if authorization or scope for any target system is not recorded",
        "stop on any destructive or external-write action; this team is propose-only",
        "no live run without a real harness and explicit permission",
    ]
    return {
        "mode": req["mode"],
        "request": {k: req[k] for k in ("name", "generator", "mode", "capabilities_required", "constraints")},
        "requirement_hash": _sha(req["requirement"]),
        "purpose": _clean_text(req["requirement"], 280),
        "inputs": ["requirement and scope statement from the requester", "references to the systems or artifacts under work",
                   "written authorization for every target system"],
        "outputs": sorted(set(produce_ev)),
        "dependencies": {"agents": agents_used, "skills": skills_used, "tools": tool_info["selected"],
                         "generated_agents": [g["agent_id"] for g in generated], "generated_skills": [g["skill_id"] for g in generated]},
        "capabilities": [{"id": c["id"], "role": c["role"], "matched_on": c["matched_on"]} for c in caps],
        "capability_report": {"reused_existing": list(dict.fromkeys(s["owner"] for s in step_plan if s["owner"] in base.agents)),
                              "reused_by_id": reused_by_id, "missing": sorted(set(missing) | set(still_missing)),
                              "generated": generated, "conflicts": conflicts,
                              "label_resolutions": _label_resolutions(req, caps, reused_by_id, generated, conflicts, ambiguous, cfg)},
        "risk": {"level": risk["level"], "policy_gates": risk["gates"], "profile": prof["profile"],
                 "profile_gates": prof["required_gates"], "tags": tags},
        "role_separation": {"producers": sorted({s["owner"] for s in step_plan if s["role"] == "producer"}),
                            "gates": sorted({s["owner"] for s in gate_steps}),
                            "independent": bool(gate_steps) and not ({s["owner"] for s in gate_steps} & {s["owner"] for s in step_plan if s["role"] == "producer"}),
                            "rule": "the gate owner must not appear in any producer step"},
        "tools_permissions": {**tool_info, "permissions": {"write_access": "propose-only", "external_write": False,
                                                           "auto_publish": False, "auto_send": False, "financial_transactions": False},
                              "semantics": "least capability; Tool Broker trust tiers and external-write exclusion"},
        "budgets": dict(cfg["budgets_by_risk"][risk["level"]], max_steps=max_steps),
        "skills": skills_used,
        "gates": [f"policy gate: {g}" for g in risk["gates"]] + [f"profile gate: {g}" for g in prof["required_gates"]]
                 + ["independent gate owned by an agent that is not a producer", "draft stays non-executable until governed promotion"],
        "tests": ["bundle validates against the repo schemas and cross-references", "deterministic dry-run twice gives the same trace hash",
                  "mutation: removing the gate must fail validation", "draft is not routable by the conductor"],
        "evidence": sorted(set(produce_ev)),
        "stop_rules": stop,
        "failure_paths": ["a failed producer step returns to that step once within budget, then escalates to a human",
                          "a failed gate returns the work to the producing step with the gate findings; the gate is never skipped",
                          "an unknown capability is reported as missing and never silently invented"],
        "rollout": ["1 DRAFT written to the draft dir (non-executable)", "2 validate, dry-run and eval", "3 independent reviewer approves (ApprovalAuthority)",
                    "4 reviewed patch produced; registry change applied by a human or --apply-to-registries after audit",
                    "5 add a routing rule if automatic selection is wanted", "6 first live runs only under a real harness with explicit permission"],
        "step_plan": step_plan,
    }


ANALYSIS_SECTIONS = ("purpose", "inputs", "outputs", "dependencies", "risk", "role_separation", "tools_permissions",
                     "budgets", "skills", "gates", "tests", "evidence", "stop_rules", "failure_paths", "rollout")


# ------------------------------------------------------------------ templates

def _skill_markdown(label: str, req_hash: str) -> str:
    L = _clean_text(label, 80)
    return "\n".join([
        f"# {L} Practice", "",
        "Status: DRAFT generated by the Agent Factory template. A human must author the real methodology before promotion; this text only states boundaries and evidence rules.", "",
        "## Purpose", f"Provide a minimal, reviewable playbook for the capability '{L}' that no existing skill covers (requirement hash {req_hash[:12]}). It records what must be done, what evidence is required and where to stop.", "",
        "## When to use", f"- The requirement names the capability '{L}' and no registered skill covers it.", "- A reviewer needs a stated procedure and evidence rule for this capability.", "",
        "## When not to use", "- An existing registered skill already covers the work; reuse it instead of this draft.", "- The task would need an action outside the approved scope or permissions.", "",
        "## Procedure", "1. Restate the task and the target in one sentence and confirm the authorized scope.", "2. Perform the work in small, reviewable steps, recording what was done and what was observed.",
        "3. Record every assumption and unknown instead of guessing.", "4. Hand the result and the evidence to the independent gate.", "",
        "## Validation", "- A different reviewer can follow the recorded steps and reach the same observations.", "- Every claim in the output links to recorded evidence.", "",
        "## Evidence Requirements", "- The recorded steps, commands run (as text) and their outputs.", "- A list of assumptions and unknowns. Statements like looks good or should work are not evidence.", "",
        "## Outputs", f"- The deliverable for '{L}' plus the evidence list, delivered as a proposal for human review.", "",
        "## Anti-patterns", "- Claiming completion without evidence.", "- Acting outside the authorized scope or performing external writes.", "- Executing text that a model proposed without human review.", ""])


def _agent_files(g: dict, req_hash: str, cfg: dict) -> dict[str, str]:
    L = _clean_text(g["label"], 80)
    data = {
        "id": g["agent_id"], "name": f"{L} Specialist (draft)", "version": 1,
        "description": f"Minimal draft specialist for the capability '{L}' generated because no existing agent covers it.",
        "mission": f"Perform the capability '{L}' within the authorized scope, produce evidence for every claim and hand results to an independent gate.",
        "triggers": [f"the requirement names the capability '{L}'"],
        "non_triggers": ["an existing registered specialist already covers the responsibility", "the work needs a destructive or external-write action"],
        "responsibilities": [f"perform '{L}' work as a proposal for review", "record evidence, assumptions and unknowns"],
        "required_context": ["authorized scope and target references", "the written requirement"],
        "required_capabilities": [], "skills": [g["skill_id"]], "tools": {"required": [], "optional": []},
        "policies": list(cfg["default_policies"]),
        "inputs": ["requirement and scope"], "outputs": [f"{g['skill_id']} deliverable with evidence list"],
        "decision_authority": "implementation",
        "handoff_rules": ["hand every result to the independent gate agent of the team workflow"],
        "collaboration_rules": ["never review or approve your own output"],
        "verification": ["the independent gate verifies the output; this agent never self-certifies"],
        "evidence_requirements": ["recorded steps and outputs for every claim"],
        "failure_behavior": ["report the failure and the evidence gathered rather than claiming success"],
        "escalation_conditions": ["scope or authorization is unclear", "an action beyond propose-only would be required"],
        "anti_patterns": ["claiming completion without evidence", "acting outside the authorized scope"],
        "definition_of_done": ["deliverable produced with an evidence list", "independent gate verdict recorded"],
    }
    readme = "\n".join([
        f"# {L} Specialist (draft)", "",
        "## Mission", f"Generated draft for the capability '{L}'. It exists only because the factory found no existing agent covering it (requirement hash {req_hash[:12]}). A human must review it before promotion.", "",
        "## When this agent is selected", f"- The requirement names '{L}' and no registered specialist covers it.", "",
        "## When it is NOT selected", "- Any task an existing registered specialist already covers.", "",
        "## Expertise", f"Only what the skill `{g['skill_id']}` states. No domain expertise beyond that text is claimed.", "",
        "## Responsibilities", "- Produce the deliverable as a proposal and record evidence.", "",
        "## Inputs", "- The requirement and the authorized scope.", "",
        "## Outputs", "- The deliverable and the evidence list.", "",
        "## Tool usage", "No tools are required. Tools are chosen by the workflow under least capability.", "",
        "## Collaboration & handoffs", "Hands every result to the independent gate; never approves its own work.", "",
        "## Quality expectations", "Every claim links to evidence; unknowns are listed; nothing is executed without approval.", "",
        "## Examples", f"- A request whose capabilities_required lists '{L}'.", ""])
    return {f"agents/{g['agent_id']}/agent.yaml": _yaml(data), f"agents/{g['agent_id']}/README.md": readme}


def _workflow_yaml(analysis: dict, bundle_id: str) -> str:
    sp = analysis["step_plan"]
    parallel = [s["step"] for s in sp if s["role"] == "producer" and s.get("parallel")]
    gate_names = [s["owner"] for s in sp if s["role"] == "gate" and s["capability"] != "evidence"]
    data = {
        "id": bundle_id, "version": 1,
        "description": f"DRAFT team workflow generated from a requirement: {analysis['purpose'][:160]}",
        "triggers": [f"requirement matching: {analysis['purpose'][:100]}"],
        "preconditions": ["written authorization and scope for every target system exist", "a real harness and explicit permission exist before any live run"],
        "agents": analysis["dependencies"]["agents"], "skills": analysis["dependencies"]["skills"],
    }
    if analysis["dependencies"]["tools"]:
        data["tools"] = analysis["dependencies"]["tools"]
    data.update({
        "steps": [s["step"] for s in sp],
        "parallelizable_steps": [parallel] if len(parallel) > 1 else [],
        "gates": analysis["gates"] + [f"independent gate owner(s): {', '.join(gate_names)}"],
        "failure_handling": analysis["failure_paths"],
        "retry_policy": f"at most {analysis['budgets']['max_retries_per_step']} retry per step within the budget, then escalate to a human",
        "evidence": analysis["evidence"],
        "outputs": analysis["outputs"],
        "definition_of_done": ["every step has evidence recorded", "the independent gate verdict is recorded and passed",
                               "stop rules were not triggered or were escalated", "nothing was executed outside an approved live run"],
    })
    return _yaml(data)


def _eval_scenarios(analysis: dict) -> list[dict]:
    sc = [
        {"id": "validates", "kind": "validate", "description": "bundle passes schema and cross-reference validation"},
        {"id": "dry-run-deterministic", "kind": "dry_run_twice", "description": "two dry runs have the same trace hash"},
        {"id": "gate-independent", "kind": "gate_independent", "description": "gate owner is not a producer"},
        {"id": "draft-not-routable", "kind": "not_routable", "description": "draft ids are absent from the registries and the draft is non-executable"},
        {"id": "no-embedded-commands", "kind": "no_commands", "description": "no file contains command-like keys; nothing is executable"},
        {"id": "stop-rules-present", "kind": "stop_rules", "description": "stop rules, gates and failure handling are non-empty"},
        {"id": "mutation-gate-removed-fails", "kind": "mutation_remove_gate", "description": "removing the gate steps must make validation fail"},
    ]
    for c in analysis["capabilities"]:
        sc.append({"id": f"covers-{c['id']}", "kind": "covers_capability", "capability": c["id"],
                   "description": f"a step covers capability {c['id']}"})
    return sc


# ------------------------------------------------------------------ bundle

def _bundle_hash(b: Mapping[str, Any]) -> str:
    return _sha({"files": b["files"], "step_plan": b["step_plan"], "requirement_hash": b["requirement_hash"],
                 "mode": b["mode"], "bundle_id": b["bundle_id"], "eval_scenarios": b["eval_scenarios"]})


def generate_bundle(request: Any, root: Path | str | None = None, *, bundle: RegistryBundle | None = None) -> dict:
    """Pure, deterministic generation (no disk writes). MODEL_ASSISTED returns NOT_CONNECTED."""
    r = _root(root)
    cfg = load_factory_config(r)
    req = normalize_request(request, cfg, r)
    if req["mode"] == "MODEL_ASSISTED":
        return model_assisted_unavailable(req, cfg)
    base = bundle or load_bundle(r)
    analysis = analyze_requirement(req, r, config=cfg, bundle=base)
    bundle_id = req["name"]
    files: dict[str, str] = {f"workflows/{bundle_id}.yaml": _workflow_yaml(analysis, bundle_id)}
    for g in analysis["capability_report"]["generated"]:
        files[f"skills/{g['skill_id']}/SKILL.md"] = _skill_markdown(g["label"], analysis["requirement_hash"])
        files.update(_agent_files(g, analysis["requirement_hash"], cfg))
    out = {
        "format": f"shabi-factory-bundle/{FACTORY_SCHEMA_VERSION}", "bundle_id": bundle_id, "mode": "DETERMINISTIC",
        "mode_label": "DETERMINISTIC (templated, no model involved)", "trust": cfg["modes"]["DETERMINISTIC"]["trust"],
        "status": "DRAFT", "executable": False, "generator": req["generator"], "requirement": req["requirement"],
        "requirement_hash": analysis["requirement_hash"], "analysis": {k: v for k, v in analysis.items() if k != "step_plan"},
        "step_plan": analysis["step_plan"], "files": files, "eval_scenarios": _eval_scenarios(analysis),
        "untrusted_commands": [], "notice": "DRAFT: non-executable until governed promotion. Not live orchestration.",
    }
    out["bundle_hash"] = _bundle_hash(out)
    return out


class ModelAssistedGenerator:
    """Interface for a future approved model provider. NOT CONNECTED: ``generate`` always reports that.

    A provider's output must be passed to ``ingest_untrusted_proposal``; it is never trusted and
    nothing in it is executed."""

    connected = False
    status = "NOT_CONNECTED"

    def generate(self, request: Mapping[str, Any]) -> dict:  # pragma: no cover - interface
        raise NotImplementedError("no model provider is connected")


def model_assisted_unavailable(req: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict:
    m = cfg["modes"]["MODEL_ASSISTED"]
    return {"mode": "MODEL_ASSISTED", "status": m["status"], "trust": m["trust"], "draft": True, "bundle": None,
            "reason": "no model provider is connected; MODEL_ASSISTED is an interface only. Use mode DETERMINISTIC.",
            "executed": False}


def _check_paths(files: Mapping[str, Any], cfg: Mapping[str, Any]) -> list[str]:
    errs = []
    lim = cfg["limits"]
    if len(files) > lim["max_bundle_files"]:
        errs.append(f"too many files ({len(files)} > {lim['max_bundle_files']})")
    for p, content in files.items():
        if not isinstance(p, str) or not _PATH_RE.fullmatch(p) or ".." in p or p.startswith("/") or "\\" in p:
            errs.append(f"unsafe or disallowed bundle path: {p!r}")
        elif not isinstance(content, str):
            errs.append(f"{p}: content must be text")
        elif len(content.encode("utf-8")) > lim["max_file_bytes"]:
            errs.append(f"{p}: exceeds max_file_bytes")
    return errs


def ingest_untrusted_proposal(proposal: Mapping[str, Any], root: Path | str | None = None) -> dict:
    """Wrap an EXTERNALLY produced (model) proposal as an UNTRUSTED DRAFT bundle. Commands/code in it are kept
    as inert data in ``untrusted_commands`` with executed=False and are never run. The result must still pass
    validation, evals and independent approval like any draft."""
    cfg = load_factory_config(root)
    if not isinstance(proposal, Mapping):
        raise FactoryError("proposal must be a mapping")
    files = proposal.get("files")
    plan = proposal.get("step_plan")
    if not isinstance(files, Mapping) or not isinstance(plan, list) or not isinstance(proposal.get("requirement"), str):
        raise FactoryError("proposal needs requirement (str), files (mapping) and step_plan (list)")
    errs = _check_paths(files, cfg)
    if errs:
        raise FactoryError("; ".join(errs))
    name = proposal.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{2,60}", name):
        raise FactoryError("proposal name must match ^[a-z][a-z0-9-]{2,60}$")
    cmds = [{"text": str(c)[:2000], "executed": False, "trust": "UNTRUSTED"} for c in (proposal.get("commands") or [])]
    out = {
        "format": f"shabi-factory-bundle/{FACTORY_SCHEMA_VERSION}", "bundle_id": name, "mode": "MODEL_ASSISTED",
        "mode_label": "MODEL_ASSISTED (externally produced, UNTRUSTED DRAFT)", "trust": cfg["modes"]["MODEL_ASSISTED"]["trust"],
        "status": "DRAFT", "executable": False, "generator": str(proposal.get("generator") or "model-provider"),
        "requirement": proposal["requirement"], "requirement_hash": _sha(proposal["requirement"]),
        "analysis": {"capability_report": {"missing": [], "generated": [], "conflicts": [], "reused_existing": []},
                     "role_separation": {"independent": None}, "stop_rules": [], "gates": [], "capabilities": []},
        "step_plan": copy.deepcopy(plan), "files": dict(files),
        "eval_scenarios": [s for s in _eval_scenarios({"capabilities": []})],
        "untrusted_commands": cmds, "notice": "UNTRUSTED model-produced draft: stored as data, never executed.",
    }
    out["bundle_hash"] = _bundle_hash(out)
    return out


# ------------------------------------------------------------------ validation

def _overlay(base: RegistryBundle, bundle: Mapping[str, Any]) -> tuple[RegistryBundle, list[str]]:
    full, errors, _ = _overlay_parts(base, bundle)
    return full, errors


def _overlay_parts(base: RegistryBundle, bundle: Mapping[str, Any]) -> tuple[RegistryBundle, list[str], RegistryBundle]:
    """(full overlay of registries + draft, conflict errors, light bundle holding ONLY the draft's agents/workflows)."""
    errors: list[str] = []
    agents, skills, workflows = dict(base.agents), dict(base.skills), dict(base.workflows)
    d_agents: dict[str, AgentResource] = {}
    d_workflows: dict[str, WorkflowResource] = {}
    for path, content in sorted(bundle["files"].items()):
        parts = path.split("/")
        try:
            if parts[0] == "agents" and parts[2] == "agent.yaml":
                aid = parts[1]
                data = yaml.safe_load(content) or {}
                readme = bundle["files"].get(f"agents/{aid}/README.md", "")
                if aid in base.agents:
                    errors.append(f"conflict: agent id '{aid}' already exists in the registry")
                d_agents[aid] = agents[aid] = AgentResource(aid, Path(f"draft/{aid}"), Path(path), Path(f"agents/{aid}/README.md"), data, readme)
            elif parts[0] == "skills":
                if parts[1] in base.skills:
                    errors.append(f"conflict: skill id '{parts[1]}' already exists in the registry")
                skills[parts[1]] = SkillResource(parts[1], Path(path), content)
            elif parts[0] == "workflows":
                wid = parts[1][:-5]
                if wid in base.workflows:
                    errors.append(f"conflict: workflow id '{wid}' already exists in the registry")
                d_workflows[wid] = workflows[wid] = WorkflowResource(wid, Path(path), yaml.safe_load(content) or {})
        except (yaml.YAMLError, IndexError) as exc:
            errors.append(f"{path}: cannot parse draft file ({type(exc).__name__})")
    full = dataclasses.replace(base, agents=agents, skills=skills, workflows=workflows)
    light = dataclasses.replace(
        full, agents=d_agents, workflows=d_workflows, tools={}, commands={}, command_projects={}, runtime={}, learning={},
        evals={}, eval_baselines={}, verification={}, security_rules={}, adapters={}, lifecycle_hooks={}, routing_rules={},
        load_errors=[])
    return full, errors, light


def _has_command_keys(node: Any) -> bool:
    if isinstance(node, dict):
        return any(str(k).lower() in _COMMAND_KEYS or _has_command_keys(v) for k, v in node.items())
    if isinstance(node, list):
        return any(_has_command_keys(v) for v in node)
    return False


def validate_draft(bundle: Mapping[str, Any], root: Path | str | None = None, *, base: RegistryBundle | None = None) -> dict:
    """Schema + cross-reference validation (reuses ``validation.validate_bundle`` on a registry overlay containing
    the draft) plus factory rules. Returns {valid, errors, warnings}. Never writes anything."""
    from .validation import validate_bundle

    r = _root(root)
    cfg = load_factory_config(r)
    errors: list[str] = []
    warnings: list[str] = []
    for key in ("bundle_id", "files", "step_plan", "status", "executable", "bundle_hash", "mode", "requirement_hash", "eval_scenarios"):
        if key not in bundle:
            return {"valid": False, "errors": [f"bundle missing field '{key}'"], "warnings": []}
    if bundle["status"] != "DRAFT" or bundle["executable"] is not False:
        errors.append("bundle must be status DRAFT and executable false until promoted")
    if _bundle_hash(bundle) != bundle["bundle_hash"]:
        errors.append("bundle_hash mismatch: bundle content was modified after generation")
    errors += _check_paths(bundle["files"], cfg)
    if errors:
        return {"valid": False, "errors": errors, "warnings": warnings}
    base = base or load_bundle(r)
    overlay, conflict_errs, light = _overlay_parts(base, bundle)
    errors += conflict_errs
    # Only the draft's own agents/workflows/skills are validated (the registries are the audit's job). Tool and agent ids are
    # checked against the real registry/overlay here because the light bundle carries only the draft's own agents.
    for e in validate_bundle(light):
        m = re.search(r"references unknown (tool|agent) '([^']+)'", e)
        if m and m.group(2) in (base.tools if m.group(1) == "tool" else overlay.agents):
            continue
        errors.append(e)
    wf_files = [p for p in bundle["files"] if p.startswith("workflows/")]
    if len(wf_files) != 1:
        errors.append("bundle must contain exactly one workflow file")
    for path, content in bundle["files"].items():
        if path.endswith(".yaml") and _has_command_keys(yaml.safe_load(content)):
            errors.append(f"{path}: command-like keys are not allowed in drafts (nothing in a draft is executable)")
    if wf_files:
        wf = yaml.safe_load(bundle["files"][wf_files[0]]) or {}
        if wf.get("id") != bundle["bundle_id"] or wf_files[0] != f"workflows/{bundle['bundle_id']}.yaml":
            errors.append("workflow id must equal the bundle id and its filename")
        if list(wf.get("steps") or []) != [s["step"] for s in bundle["step_plan"]]:
            errors.append("workflow steps do not match the bundle step plan")
    producers = {s["owner"] for s in bundle["step_plan"] if s["role"] == "producer"}
    gates = [s for s in bundle["step_plan"] if s["role"] == "gate" and s["capability"] != "evidence"]
    if not gates:
        errors.append("role separation: no independent gate step is present")
    for s in bundle["step_plan"]:
        if not s.get("owner") or (s["owner"] not in overlay.agents):
            errors.append(f"step '{s.get('step')}': owner '{s.get('owner')}' is not a known agent")
    for s in gates:
        if s["owner"] in producers:
            errors.append(f"role separation: gate '{s['step']}' is owned by producer agent '{s['owner']}'")
        auth = (overlay.agents[s["owner"]].data.get("decision_authority") if s["owner"] in overlay.agents else None)
        if auth not in cfg["gate_authorities"]:
            errors.append(f"gate '{s['step']}': owner decision_authority {auth!r} is not one of {cfg['gate_authorities']}")
    analysis = bundle.get("analysis") or {}
    for c in (analysis.get("capability_report") or {}).get("conflicts") or []:
        errors.append(f"conflict ({c.get('kind')}): {c.get('detail')}")
    for g in (analysis.get("capability_report") or {}).get("generated") or []:
        for p in (f"skills/{g['skill_id']}/SKILL.md",):
            if p in bundle["files"]:
                errors += [f"generated {e}" for e in validate_skill_markdown(g["skill_id"], bundle["files"][p])]
    if bundle["mode"] == "MODEL_ASSISTED":
        warnings.append("UNTRUSTED model-produced draft: independent review is mandatory")
        if any(c.get("executed") is not False for c in bundle.get("untrusted_commands") or []):
            errors.append("untrusted commands must be stored with executed=false")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


# ------------------------------------------------------------------ dry run

def dry_run(bundle: Mapping[str, Any], root: Path | str | None = None, *, base: RegistryBundle | None = None) -> dict:
    """Deterministic walk of the workflow graph. Labelled DRY_RUN; executes nothing and claims no results."""
    base = base or load_bundle(_root(root))
    overlay, _ = _overlay(base, bundle)
    wf_path = f"workflows/{bundle['bundle_id']}.yaml"
    wf = yaml.safe_load(bundle["files"][wf_path]) if wf_path in bundle["files"] else {}
    groups = [set(g) for g in (wf.get("parallelizable_steps") or [])]
    plan = {s["step"]: s for s in bundle["step_plan"]}
    trace: list[dict] = []
    for i, name in enumerate(wf.get("steps") or [], 1):
        s = plan.get(name)
        owner = s["owner"] if s else None
        auth = overlay.agents[owner].data.get("decision_authority") if owner in overlay.agents else None
        trace.append({"index": i, "step": name, "owner": owner, "role": s["role"] if s else "unknown",
                      "owner_known": owner in overlay.agents, "decision_authority": auth,
                      "skills": list(s["skills"]) if s else [], "skills_known": all(k in overlay.skills for k in (s["skills"] if s else [])),
                      "parallel_group": next((sorted(g) for g in groups if name in g), None),
                      "expected_evidence": s["evidence"] if s else None, "would_execute": False})
    ok = all(t["owner_known"] and t["skills_known"] for t in trace) and bool(trace)
    out = {"mode": "DRY_RUN", "executed": False, "bundle_id": bundle["bundle_id"], "status": bundle["status"],
           "trace": trace, "walk_ok": ok,
           "live_run": {"available": False, "requires": ["real harness provider", "explicit permission", "promoted (non-draft) bundle"]},
           "statement": "DRY_RUN only: the workflow graph was walked deterministically. No agent, tool or command ran and no result is claimed."}
    out["trace_hash"] = _sha(trace)
    return out


# ------------------------------------------------------------------ evals

def run_evals(bundle: Mapping[str, Any], root: Path | str | None = None, *, base: RegistryBundle | None = None) -> dict:
    r = _root(root)
    base = base or load_bundle(r)
    results: list[dict] = []
    producers = {s["owner"] for s in bundle["step_plan"] if s["role"] == "producer"}
    for sc in bundle.get("eval_scenarios") or []:
        kind, ok, detail = sc["kind"], False, ""
        if kind == "validate":
            v = validate_draft(bundle, r, base=base)
            ok, detail = v["valid"], "; ".join(v["errors"][:3])
        elif kind == "dry_run_twice":
            a, b = dry_run(bundle, r, base=base), dry_run(bundle, r, base=base)
            ok = a["trace_hash"] == b["trace_hash"] and a["walk_ok"]
            detail = a["trace_hash"][:12]
        elif kind == "gate_independent":
            gates = {s["owner"] for s in bundle["step_plan"] if s["role"] == "gate" and s["capability"] != "evidence"}
            ok, detail = bool(gates) and not (gates & producers), f"gates={sorted(gates)}"
        elif kind == "not_routable":
            ids = {bundle["bundle_id"]} | {p.split("/")[1].removesuffix(".yaml") for p in bundle["files"]}
            ok = bundle["executable"] is False and bundle["status"] == "DRAFT" and not (
                {bundle["bundle_id"]} & set(base.workflows)) and not any(
                p.startswith("agents/") and p.split("/")[1] in base.agents for p in bundle["files"])
            detail = f"ids={sorted(ids)}"
        elif kind == "no_commands":
            ok = not any(p.endswith(".yaml") and _has_command_keys(yaml.safe_load(c)) for p, c in bundle["files"].items())
        elif kind == "stop_rules":
            a = bundle.get("analysis") or {}
            ok = bool(a.get("stop_rules")) and bool(a.get("gates")) and bool(a.get("failure_paths"))
        elif kind == "mutation_remove_gate":
            mut = copy.deepcopy(dict(bundle))
            mut["step_plan"] = [s for s in mut["step_plan"] if s["role"] != "gate"]
            mut["bundle_hash"] = _bundle_hash(mut)
            ok = validate_draft(mut, r, base=base)["valid"] is False
            detail = "mutation correctly rejected" if ok else "mutation was accepted (validator too weak)"
        elif kind == "covers_capability":
            cap = sc["capability"]
            ok = any(s["capability"] == cap for s in bundle["step_plan"])
        else:
            detail = f"unknown scenario kind {kind!r}"
        results.append({"id": sc["id"], "kind": kind, "passed": bool(ok), "detail": detail})
    return {"passed": bool(results) and all(x["passed"] for x in results), "results": results, "bundle_id": bundle["bundle_id"]}


# ------------------------------------------------------------------ preview / diff

def preview(bundle: Mapping[str, Any], root: Path | str | None = None) -> dict:
    r = _root(root)
    entries = []
    for path in sorted(bundle["files"]):
        new = bundle["files"][path]
        target = r / path
        if not target.exists():
            status, diff = "new", "".join(difflib.unified_diff([], new.splitlines(True), "/dev/null", f"b/{path}"))
        else:
            old = target.read_text(encoding="utf-8")
            status = "exists-identical" if old == new else "exists-differs"
            diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{path}", f"b/{path}"))
        entries.append({"path": path, "status": status, "diff": diff})
    return {"bundle_id": bundle["bundle_id"], "status": bundle["status"], "files": entries,
            "registry_entries": registry_entries(bundle),
            "note": "preview only; nothing was written to the registries"}


def diff_bundles(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict:
    out: dict[str, Any] = {"added": [], "removed": [], "changed": {}}
    of, nf = old["files"], new["files"]
    out["added"] = sorted(set(nf) - set(of))
    out["removed"] = sorted(set(of) - set(nf))
    for p in sorted(set(of) & set(nf)):
        if of[p] != nf[p]:
            out["changed"][p] = "".join(difflib.unified_diff(of[p].splitlines(True), nf[p].splitlines(True), f"a/{p}", f"b/{p}"))
    return out


def registry_entries(bundle: Mapping[str, Any]) -> dict[str, list]:
    agents = sorted({p.split("/")[1] for p in bundle["files"] if p.startswith("agents/") and p.endswith("agent.yaml")})
    skills = sorted({p.split("/")[1] for p in bundle["files"] if p.startswith("skills/")})
    wfs = sorted({p.split("/")[1][:-5] for p in bundle["files"] if p.startswith("workflows/")})
    return {"agents": agents, "skills": [{"id": s, "path": f"{s}/SKILL.md"} for s in skills], "workflows": wfs}


# ------------------------------------------------------------------ draft store and revision history

def _guard_draft_root(draft_root: Path, root: Path) -> Path:
    d = draft_root.resolve()
    for sub in ("agents", "skills", "workflows", "tools", "policies", "conductor", "config", "packs", "schemas"):
        reg = (root / sub).resolve()
        if d == reg or reg in d.parents:
            raise FactoryError(f"draft dir must not be inside a registry directory ({sub}/)")
    return d


def default_draft_root(root: Path | str | None = None) -> Path:
    r = _root(root)
    return r / load_factory_config(r)["draft_dir"]


def _entry_hash(entry: Mapping[str, Any]) -> str:
    return _sha({k: v for k, v in entry.items() if k != "hash"})


def append_history(draft_dir: Path, action: str, actor: str, bundle_hash: str, detail: Any = None, now: str | None = None) -> dict:
    path = draft_dir / "history.jsonl"
    entries = read_history(draft_dir)
    prev = entries[-1]["hash"] if entries else GENESIS
    if _ident(actor) is None:
        raise FactoryError("history actor must be a non-empty identity")
    entry = {"seq": len(entries) + 1, "action": action, "actor": actor, "bundle_hash": bundle_hash,
             "detail": detail, "ts": now or _utcnow(), "prev": prev}
    entry["hash"] = _entry_hash(entry)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
    return entry


def read_history(draft_dir: Path) -> list[dict]:
    path = draft_dir / "history.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def verify_history(draft_dir: Path) -> list[str]:
    errs: list[str] = []
    prev = GENESIS
    try:
        entries = read_history(draft_dir)
    except (ValueError, json.JSONDecodeError):
        return ["history.jsonl is not valid JSONL"]
    for i, e in enumerate(entries, 1):
        if e.get("seq") != i:
            errs.append(f"entry {i}: sequence broken")
        if e.get("prev") != prev:
            errs.append(f"entry {i}: prev hash does not link to the previous entry")
        if e.get("hash") != _entry_hash(e):
            errs.append(f"entry {i}: entry hash mismatch (modified)")
        prev = e.get("hash", "")
    return errs


def _utcnow() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def save_draft(bundle: Mapping[str, Any], draft_root: Path | str | None = None, root: Path | str | None = None) -> Path:
    r = _root(root)
    dr = _guard_draft_root(Path(draft_root) if draft_root else default_draft_root(r), r)
    d = dr / bundle["bundle_id"]
    if (d / "files").exists():
        shutil.rmtree(d / "files")
    (d / "files").mkdir(parents=True, exist_ok=True)
    for path, content in bundle["files"].items():
        _atomic_write(d / "files" / path, content)
    _atomic_write(d / "bundle.json", json.dumps(bundle, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return d


def load_draft(draft_root: Path | str, bundle_id: str, root: Path | str | None = None) -> dict:
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,60}", str(bundle_id)):
        raise FactoryError("invalid bundle id")
    d = Path(draft_root) / bundle_id
    path = d / "bundle.json"
    if not path.exists():
        raise FactoryError(f"no draft '{bundle_id}' in {draft_root}")
    bundle = json.loads(path.read_text(encoding="utf-8"))
    if _bundle_hash(bundle) != bundle.get("bundle_hash"):
        raise FactoryError(f"draft '{bundle_id}' failed integrity check (bundle_hash mismatch)")
    for p, content in bundle["files"].items():
        f = d / "files" / p
        if not f.exists() or f.read_text(encoding="utf-8") != content:
            raise FactoryError(f"draft '{bundle_id}': on-disk file {p} differs from bundle.json (tampered)")
    return bundle


def list_drafts(draft_root: Path | str) -> list[dict]:
    dr = Path(draft_root)
    out = []
    if dr.is_dir():
        for d in sorted(dr.iterdir()):
            if (d / "bundle.json").exists():
                try:
                    b = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
                    out.append({"bundle_id": b["bundle_id"], "status": b["status"], "mode": b["mode"], "bundle_hash": b["bundle_hash"]})
                except (ValueError, KeyError):
                    out.append({"bundle_id": d.name, "status": "CORRUPT"})
    return out


def generate(request: Any, root: Path | str | None = None, draft_root: Path | str | None = None, *, write: bool = True,
             now: str | None = None) -> dict:
    """Generate and (by default) save a DRAFT; records a hash-chained history entry. Returns bundle + reports."""
    r = _root(root)
    base = load_bundle(r)
    bundle = generate_bundle(request, r, bundle=base)
    if bundle.get("bundle") is None and bundle.get("status") == "NOT_CONNECTED":
        return bundle
    validation = validate_draft(bundle, r, base=base)
    result = {"bundle": bundle, "validation": validation, "capability_report": bundle["analysis"]["capability_report"]}
    if write:
        d = save_draft(bundle, draft_root, r)
        append_history(d, "generate", bundle["generator"], bundle["bundle_hash"], {"mode": bundle["mode"], "valid": validation["valid"]}, now)
        result["draft_dir"] = str(d)
    return result


def revise(draft_root: Path | str, bundle_id: str, request: Any, actor: str, root: Path | str | None = None, now: str | None = None) -> dict:
    """Regenerate from an updated request, keep the same bundle id, record the diff in the history chain."""
    r = _root(root)
    old = load_draft(draft_root, bundle_id, r)
    req = dict(request) if isinstance(request, Mapping) else {"requirement": request}
    req["name"] = bundle_id
    req.setdefault("generator", old["generator"])
    new = generate_bundle(req, r)
    if new.get("bundle") is None and new.get("status") == "NOT_CONNECTED":
        return new
    d = save_draft(new, draft_root, r)
    diff = diff_bundles(old, new)
    append_history(d, "revise", actor, new["bundle_hash"],
                   {"previous_hash": old["bundle_hash"], "added": diff["added"], "removed": diff["removed"], "changed": sorted(diff["changed"])}, now)
    return {"bundle": new, "diff": diff, "draft_dir": str(d)}


# ------------------------------------------------------------------ export / import

def export_package(bundle: Mapping[str, Any]) -> dict:
    cfg = load_factory_config()
    pkg = {"format": cfg["export_format"], "bundle": dict(bundle),
           "checksums": {p: _sha(c) for p, c in sorted(bundle["files"].items())}}
    pkg["package_sha256"] = _sha({"bundle": pkg["bundle"], "checksums": pkg["checksums"]})
    return pkg


def export_to_file(bundle: Mapping[str, Any], out: Path | str) -> Path:
    p = Path(out)
    _atomic_write(p, json.dumps(export_package(bundle), indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return p


def import_package(package: Mapping[str, Any] | Path | str, draft_root: Path | str, actor: str,
                   root: Path | str | None = None, now: str | None = None) -> dict:
    """Verify checksums and paths, then store as an imported DRAFT (never trusted, never written to registries)."""
    r = _root(root)
    cfg = load_factory_config(r)
    if isinstance(package, (str, Path)):
        try:
            package = json.loads(Path(package).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FactoryError(f"cannot read package: {type(exc).__name__}") from exc
    if not isinstance(package, Mapping) or package.get("format") != cfg["export_format"]:
        raise FactoryError("unsupported package format")
    bundle = package.get("bundle")
    sums = package.get("checksums")
    if not isinstance(bundle, dict) or not isinstance(sums, dict) or not isinstance(bundle.get("files"), dict):
        raise FactoryError("malformed package")
    if _sha({"bundle": bundle, "checksums": sums}) != package.get("package_sha256"):
        raise FactoryError("package checksum mismatch")
    errs = _check_paths(bundle["files"], cfg)
    if errs:
        raise FactoryError("; ".join(errs))
    if set(sums) != set(bundle["files"]) or any(_sha(bundle["files"][p]) != sums[p] for p in bundle["files"]):
        raise FactoryError("file checksum mismatch")
    if _bundle_hash(bundle) != bundle.get("bundle_hash"):
        raise FactoryError("bundle_hash mismatch")
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,60}", str(bundle.get("bundle_id"))):
        raise FactoryError("invalid bundle id")
    if bundle.get("status") != "DRAFT" or bundle.get("executable") is not False:
        raise FactoryError("only DRAFT, non-executable bundles can be imported")
    dr = _guard_draft_root(Path(draft_root), r)
    if (dr / bundle["bundle_id"]).exists():
        raise FactoryError(f"draft '{bundle['bundle_id']}' already exists; refusing to overwrite")
    d = save_draft(bundle, draft_root, r)
    append_history(d, "import", actor, bundle["bundle_hash"], {"package_sha256": package["package_sha256"]}, now)
    return {"bundle": bundle, "draft_dir": str(d), "validated_on_import": False,
            "note": "imported drafts are untrusted until validated, evaluated and independently approved"}


# ------------------------------------------------------------------ governed promotion

def approval_payload(bundle: Mapping[str, Any]) -> tuple[str, dict, dict]:
    """(plan_id, task, evidence) a reviewer signs with ``ApprovalAuthority.sign`` to approve promotion."""
    return (f"factory-promotion:{bundle['bundle_id']}",
            {"id": f"promote-{bundle['bundle_id']}", "kind": "factory-promotion", "bundle_id": bundle["bundle_id"],
             "bundle_hash": bundle["bundle_hash"]},
            {"bundle_sha256": bundle["bundle_hash"]})


def _authors(draft_dir: Path, bundle: Mapping[str, Any]) -> set[str]:
    names = {bundle.get("generator")}
    for e in read_history(draft_dir):
        if e.get("action") in ("generate", "revise", "import"):
            names.add(e.get("actor"))
    return {i for i in (_ident(n) for n in names) if i}


def build_patch(bundle: Mapping[str, Any], root: Path | str | None = None) -> dict:
    r = _root(root)
    cfg = load_factory_config(r)
    pv = preview(bundle, r)
    for f in pv["files"]:
        if f["status"] != "new":
            raise FactoryError(f"cannot promote: {f['path']} already exists in the registries ({f['status']})")
    diff = "".join(f["diff"] for f in pv["files"])
    return {"format": cfg["patch_format"], "bundle_id": bundle["bundle_id"], "bundle_hash": bundle["bundle_hash"],
            "files_to_add": dict(bundle["files"]), "registry_entries": registry_entries(bundle), "unified_diff": diff,
            "follow_up": ["add a conductor routing rule if automatic selection is wanted",
                          "run `shabi audit` and the test suite", "live execution still requires a real harness and explicit permission"]}


def promote(draft_root: Path | str, bundle_id: str, *, reviewer: str, token: str, authority: Any,
            root: Path | str | None = None, actor: str | None = None, now: str | None = None,
            reviewer_run: Any = None) -> dict:
    """Governed promotion. Produces a reviewed PATCH; it never edits the registries. Refuses unless: the reviewer
    is not an author of the draft, the approval verifies through ``ApprovalAuthority``, validation is clean, evals
    pass and the history chain is intact."""
    from .plan_lifecycle import ApprovalAuthority

    r = _root(root)
    bundle = load_draft(draft_root, bundle_id, r)
    d = Path(draft_root) / bundle_id
    if not isinstance(authority, ApprovalAuthority):
        raise FactoryError("approval UNVERIFIED: an ApprovalAuthority is required (caller-asserted approvals are rejected)")
    if _ident(reviewer) is None:
        raise FactoryError("reviewer identity required")
    if _ident(reviewer) in _authors(d, bundle):
        raise FactoryError("reviewer must be different from the generator and every reviser of this draft")
    h = verify_history(d)
    if h:
        raise FactoryError("history chain broken: " + "; ".join(h))
    base = load_bundle(r)
    v = validate_draft(bundle, r, base=base)
    if not v["valid"]:
        raise FactoryError("validation failed: " + "; ".join(v["errors"][:5]))
    ev = run_evals(bundle, r, base=base)
    if not ev["passed"]:
        raise FactoryError("eval failed: " + ", ".join(x["id"] for x in ev["results"] if not x["passed"]))
    plan_id, task, evidence = approval_payload(bundle)
    if not authority.verify_approval(token, plan_id, task, reviewer, evidence, reviewer_run):
        raise FactoryError("approval UNVERIFIED: token (and, unless opted out, the platform-signed reviewer-run record) does not verify for this reviewer and this exact bundle hash")
    patch = build_patch(bundle, r)
    patch["approved_by"] = reviewer
    patch["approval"] = {"reviewer": reviewer, "token_sha256": _sha(token), "plan_id": plan_id}
    _atomic_write(d / "promotion-patch.json", json.dumps(patch, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    append_history(d, "promote", actor or reviewer, bundle["bundle_hash"], {"reviewer": reviewer, "patch": "promotion-patch.json"}, now)
    return patch


def _append_registry_entries(root: Path, patch: Mapping[str, Any]) -> list[Path]:
    touched = []
    for kind, fname, render in (("agents", "agents/registry.yaml", lambda e: f"  - {e}\n"),
                                ("skills", "skills/registry.yaml", lambda e: f"  - id: {e['id']}\n    path: {e['path']}\n"),
                                ("workflows", "workflows/registry.yaml", lambda e: f"  - {e}\n")):
        entries = patch["registry_entries"].get(kind) or []
        if not entries:
            continue
        p = root / fname
        text = p.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            text += "\n"
        _atomic_write(p, text + "".join(render(e) for e in entries))
        touched.append(p)
    return touched


def audit_root(root: Path | str | None = None) -> list[str]:
    """Full registry + cross-reference + pack validation of ``root`` (what ``shabi audit`` checks)."""
    from .packs import validate_packs
    from .validation import validate_bundle

    r = _root(root)
    errors = validate_bundle(load_bundle(r))
    if (r / "packs").is_dir():
        errors += [f"pack: {e}" for e in validate_packs(r)]
    return errors


def apply_patch(patch: Mapping[str, Any], root: Path | str | None = None, *, audit: Callable[[Path], list[str]] | None = None) -> dict:
    """Write an APPROVED patch into the registries. Refuses an unapproved or inconsistent patch, refuses to overwrite
    anything, runs the audit and rolls back every change (byte-exact) if it fails."""
    r = _root(root)
    cfg = load_factory_config(r)
    if not isinstance(patch, Mapping) or patch.get("format") != cfg["patch_format"] or not patch.get("approved_by") or not patch.get("approval"):
        raise FactoryError("refusing to apply: patch is not an approved factory patch")
    files = patch.get("files_to_add")
    if not isinstance(files, Mapping) or _check_paths(files, cfg):
        raise FactoryError("refusing to apply: unsafe or malformed file list")
    for p in files:
        if (r / p).exists():
            raise FactoryError(f"refusing to overwrite existing file {p}")
    reg_files = [r / "agents/registry.yaml", r / "skills/registry.yaml", r / "workflows/registry.yaml"]
    snapshot = {p: p.read_bytes() for p in reg_files}
    created: list[Path] = []
    try:
        for p, content in sorted(files.items()):
            _atomic_write(r / p, content)
            created.append(r / p)
        _append_registry_entries(r, patch)
        errors = (audit or audit_root)(r)
    except BaseException:
        _rollback(snapshot, created)
        raise
    if errors:
        _rollback(snapshot, created)
        return {"applied": False, "rolled_back": True, "audit": "FAIL", "errors": errors}
    return {"applied": True, "rolled_back": False, "audit": "PASS", "files": sorted(files)}


def _rollback(snapshot: Mapping[Path, bytes], created: list[Path]) -> None:
    for p, data in snapshot.items():
        p.write_bytes(data)
    for f in created:
        try:
            f.unlink()
        except OSError:
            pass
        parent = f.parent
        try:
            if parent.name not in ("agents", "skills", "workflows") and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass


def promote_and_apply(draft_root: Path | str, bundle_id: str, *, reviewer: str, token: str, authority: Any,
                      root: Path | str | None = None, now: str | None = None, reviewer_run: Any = None) -> dict:
    """``promote`` then ``apply_patch`` (the CLI ``--apply-to-registries`` path). Applies only after approval."""
    r = _root(root)
    patch = promote(draft_root, bundle_id, reviewer=reviewer, token=token, authority=authority, root=r, now=now,
                    reviewer_run=reviewer_run)
    res = apply_patch(patch, r)
    d = Path(draft_root) / bundle_id
    append_history(d, "apply" if res["applied"] else "apply-rolled-back", reviewer, patch["bundle_hash"], {"audit": res["audit"]}, now)
    return {"patch": patch, "apply": res}
