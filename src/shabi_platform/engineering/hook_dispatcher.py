"""Real runtime hook dispatcher (spec D5).

Turns a local hook event (validated JSON on stdin or in a file) into ONE decision taken from the
existing ``hooks.py`` rules over ``hooks/registry.yaml``. Properties:

* AUTHENTICATION: an event is SIGNED (valid HMAC-SHA256 under a key from the environment),
  PROJECT_TRUSTED (no signature, but the project is in the local trust store) or UNAUTHENTICATED.
  An invalid signature is REJECTED. UNAUTHENTICATED events can never grant anything: evidence
  claims they carry are ignored and a mandatory gate cannot pass on them (REQUIRE_EVIDENCE).
* ADAPTER-BOUND: an event is accepted only if the harness adapter in ``adapters/registry.yaml``
  maps it (otherwise UNSUPPORTED; the generic adapter supports none).
* BOUNDED/DETERMINISTIC/IDEMPOTENT: size and stdin-time caps, no randomness, an event-id dedup store
  (a duplicate returns the first decision), project-scoped (an event for another project is REJECTED).
* SAFE: no shell interpolation (event data never reaches a command line), secrets redacted before
  anything is stored or printed, a recursion guard variable stops hook-in-hook loops.
* MANDATORY GATES FAIL CLOSED: a gate in ``config/hook-dispatch.yaml`` that lacks its required
  evidence yields REQUIRE_EVIDENCE, never ALLOW. Evidence the dispatcher can compute locally
  (git branch, push ``--force``, a bounded secret scan) is computed here, not trusted from the event.
* HONEST ENFORCEMENT: ``enforcement_for`` reports ENFORCED / INSTRUCTION_BACKED / PARTIAL /
  UNSUPPORTED / NOT_CONNECTED per event. ENFORCED requires a recorded live native-session
  verification; this module never creates one by itself.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from ..hooks import BLOCKING_ACTIONS, evaluate
from ..registry import load_lifecycle_hooks, load_yaml, platform_root
from ..execution import keys as _keys
from .common import EngineeringError, Redactor, atomic_write_json, canonical, canonical_hash, git, out, read_json
from . import gitcmd

ENFORCED = "ENFORCED"
INSTRUCTION_BACKED = "INSTRUCTION_BACKED"
PARTIAL = "PARTIAL"
UNSUPPORTED = "UNSUPPORTED"
NOT_CONNECTED = "NOT_CONNECTED"
SIGNED, PROJECT_TRUSTED, UNAUTHENTICATED, REJECTED = "SIGNED", "PROJECT_TRUSTED", "UNAUTHENTICATED", "REJECTED"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_TOP_KEYS = {"schema_version", "event_id", "harness", "event", "project_dir", "session_id", "timestamp", "payload",
             "context", "signature"}


class HookError(EngineeringError):
    pass


class HookConfigError(HookError):
    pass


# ------------------------------------------------------------------ policy / adapters

def load_policy(root=None) -> dict:
    base = Path(root) if root is not None else platform_root()
    pol = load_yaml(base / "config" / "hook-dispatch.yaml")
    for k in ("max_event_bytes", "stdin_timeout_seconds", "canonical_events", "runtime_event_names", "native_events",
              "default_harness",
              "blocking_capable", "mandatory_gates", "owner_marker", "recursion_env", "hmac_key_env"):
        if k not in pol:
            raise HookConfigError(f"hook-dispatch config missing key: {k}")
    adapters = load_adapters(base)
    for hname, natives in pol["native_events"].items():
        hmap = (adapters.get(hname) or {}).get("event_mappings") or {}
        for ev, native in natives.items():
            if ev not in pol["canonical_events"]:
                raise HookConfigError(f"native_events[{hname}] maps unknown canonical event {ev!r}")
            if hmap.get(native) not in pol["runtime_event_names"].get(ev, []):
                raise HookConfigError(f"native_events[{hname}][{ev}]={native!r} is not mapped to "
                                      f"{pol['runtime_event_names'].get(ev)} in adapters/registry.yaml")
    if pol["default_harness"] not in adapters:
        raise HookConfigError(f"default_harness {pol['default_harness']!r} is not an adapter in adapters/registry.yaml")
    for ev in pol["blocking_capable"]:
        if ev not in pol["canonical_events"]:
            raise HookConfigError(f"blocking_capable names unknown event {ev!r}")
    pol["hook_contracts"] = {h: dict(c) for h, a in adapters.items()
                             if isinstance(c := (a or {}).get("hook_contract"), dict)}
    return pol


def load_adapters(root=None) -> dict:
    base = Path(root) if root is not None else platform_root()
    data = load_yaml(base / "adapters" / "registry.yaml")
    ad = data.get("adapters")
    if not isinstance(ad, dict):
        raise HookConfigError("adapters/registry.yaml has no adapters mapping")
    return ad


def hook_contract(harness: str, root=None) -> dict | None:
    """The adapter's ``hook_contract`` section (settings path, payload field names, blocking exit code,
    tool events), or None when the harness has no native hook contract."""
    hc = (load_adapters(root).get(harness) or {}).get("hook_contract")
    return hc if isinstance(hc, dict) else None


def adapter_events(harness: str, policy: Mapping[str, Any], root=None) -> dict[str, str]:
    """canonical event -> native hook name, ONLY for events the adapter maps (else absent)."""
    spec = load_adapters(root).get(harness)
    if spec is None:
        return {}
    mapping = spec.get("event_mappings") or {}
    res: dict[str, str] = {}
    for native, runtime_name in mapping.items():
        for ev, names in policy["runtime_event_names"].items():
            if runtime_name in names and ev not in res:
                res[ev] = native
    return res


def project_key(project_dir: str | os.PathLike) -> str:
    return hashlib.sha256(os.path.normcase(os.path.realpath(str(project_dir))).encode("utf-8")).hexdigest()[:16]


def redactor(policy: Mapping[str, Any]) -> Redactor:
    return Redactor(policy.get("redact_key_patterns"), policy.get("redact_value_patterns"))


# ------------------------------------------------------------------ authentication

def sign_event(event: Mapping[str, Any], key: bytes) -> str:
    body = {k: v for k, v in event.items() if k != "signature"}
    return hmac.new(key, canonical(body), hashlib.sha256).hexdigest()


def resolve_key(policy: Mapping[str, Any], key: bytes | str | None = None, env: Mapping[str, str] | None = None) -> bytes | None:
    raw = key if key is not None else (env if env is not None else os.environ).get(policy["hmac_key_env"])
    if raw is None or raw == "":
        return None
    kb = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
    if len(kb) < int(policy.get("min_key_bytes", 16)):
        raise HookConfigError(f"HMAC key is shorter than {policy.get('min_key_bytes', 16)} bytes; refusing a weak key")
    return kb


class TrustStore:
    """Explicit project trust, an OPERATOR decision.

    * The store lives in the USER-LEVEL state directory (next to the per-user keys), NOT under ``state_dir``: the
      state dir can come from repo-controlled hook settings, so a repo must not be able to pre-seed trust there.
      ``state_dir`` is accepted for API compatibility and ignored for trust decisions.
    * Every entry is HMAC-signed (purpose key ``hooks``); an unsigned, edited or copied-from-another-project
      entry is ignored (the project is simply not trusted).
    """

    def __init__(self, state_dir: str | os.PathLike | None = None):
        self.state_dir = Path(state_dir) if state_dir is not None else None
        self.path = _keys.key_dir() / "hooks-trusted-projects.json"

    def _load(self) -> dict:
        try:
            data = read_json(self.path)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def is_trusted(self, project_dir) -> bool:
        key = project_key(project_dir)
        entry = self._load().get(key)
        return (isinstance(entry, dict) and entry.get("project_key") == key
                and entry.get("path_sha256") == hashlib.sha256(os.path.realpath(str(project_dir)).encode()).hexdigest()
                and _keys.verify_record("hooks", entry))

    def trust(self, project_dir, note: str = "") -> None:
        data = self._load()
        key = project_key(project_dir)
        data[key] = _keys.sign_record("hooks", {
            "project_key": key, "path_sha256": hashlib.sha256(os.path.realpath(str(project_dir)).encode()).hexdigest(),
            "trusted_at": time.time(), "note": note[:200]})
        atomic_write_json(self.path, data)

    def revoke(self, project_dir) -> bool:
        data = self._load()
        gone = data.pop(project_key(project_dir), None) is not None
        atomic_write_json(self.path, data)
        return gone


def authenticate(event: Mapping[str, Any], *, key: bytes | None, trusted: bool) -> tuple[str, str]:
    sig = event.get("signature")
    if sig is not None:
        if key is None:
            return UNAUTHENTICATED, "event is signed but no HMAC key is configured: cannot verify"
        if not isinstance(sig, str) or not hmac.compare_digest(sig, sign_event(event, key)):
            return REJECTED, "signature does not verify"
        return SIGNED, "valid HMAC signature"
    if trusted:
        return PROJECT_TRUSTED, "unsigned event for a project in the local trust store"
    return UNAUTHENTICATED, "no signature and project is not trusted"


# ------------------------------------------------------------------ event intake

def _invalid(msg: str) -> dict:
    return {"valid": False, "error": msg}


def parse_event(raw: bytes | str, policy: Mapping[str, Any], *, harness: str | None = None,
                expected_event: str | None = None) -> dict:
    """Validate/normalize an event. Returns {'valid': True, 'event': {...}} or {'valid': False, 'error': ...}.
    Accepts the Shabi shape or a harness-native hook payload (field names from the adapter ``hook_contract``)."""
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(data) > int(policy["max_event_bytes"]):
        return _invalid(f"event exceeds max_event_bytes={policy['max_event_bytes']}")
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _invalid("event is not valid UTF-8 JSON")
    if not isinstance(obj, dict):
        return _invalid("event must be a JSON object")
    hname = harness or policy["default_harness"]
    contract = (policy.get("hook_contracts") or {}).get(hname) or hook_contract(hname) or {}
    if contract.get("event_name_field") and contract["event_name_field"] in obj:
        return _normalize_native(obj, policy, hname, expected_event, contract)
    unknown = set(obj) - _TOP_KEYS
    if unknown:
        return _invalid(f"unknown top-level fields: {sorted(unknown)}")
    if obj.get("schema_version") != 1:
        return _invalid("schema_version must be 1")
    for f in ("event_id", "session_id"):
        if not isinstance(obj.get(f), str) or not _ID.match(obj[f]):
            return _invalid(f"{f} must match {_ID.pattern}")
    if obj.get("event") not in policy["canonical_events"]:
        return _invalid(f"unknown event {obj.get('event')!r}")
    if expected_event and obj["event"] != expected_event:
        return _invalid(f"event {obj['event']!r} does not match the invoked hook {expected_event!r}")
    if not isinstance(obj.get("harness"), str) or not obj["harness"]:
        return _invalid("harness required")
    if not isinstance(obj.get("project_dir"), str) or not obj["project_dir"].strip() or "\x00" in obj["project_dir"]:
        return _invalid("project_dir required")
    if not isinstance(obj.get("payload", {}), dict) or not isinstance(obj.get("context", {}), dict):
        return _invalid("payload and context must be objects")
    if "signature" in obj and not isinstance(obj["signature"], str):
        return _invalid("signature must be a string")
    ev = dict(obj)
    ev.setdefault("payload", {})
    ev.setdefault("context", {})
    return {"valid": True, "event": ev}


def _normalize_native(obj: dict, policy, harness: str, expected_event: str | None, contract: Mapping[str, Any]) -> dict:
    rev = {v: k for k, v in (policy["native_events"].get(harness) or {}).items()}
    native_name = obj.get(contract["event_name_field"])
    ev = rev.get(native_name)
    if ev is None:
        return _invalid(f"unsupported native hook {native_name!r}")
    if expected_event and ev != expected_event:
        return _invalid(f"event {ev!r} does not match the invoked hook {expected_event!r}")
    sid = obj.get("session_id")
    if not isinstance(sid, str) or not _ID.match(sid):
        return _invalid("native event session_id invalid")
    cwd = obj.get(contract["cwd_field"])
    if not isinstance(cwd, str) or not cwd:
        return _invalid("native event cwd missing")
    payload = {k: obj[k] for k in contract["payload_fields"] if k in obj}
    payload["cwd"] = cwd  # the Bash tool's working directory (adapter hook_contract cwd_field); used by the push gate
    if "tool_input" in payload and not isinstance(payload["tool_input"], dict):
        return _invalid("tool_input must be an object")
    ident = obj.get("tool_use_id") or canonical_hash({k: payload.get(k) for k in ("tool_name", "tool_input", "prompt", "trigger")})
    eid = "n-" + hashlib.sha256(canonical([sid, ev, ident])).hexdigest()[:40]
    return {"valid": True, "event": {"schema_version": 1, "event_id": eid, "harness": harness, "event": ev, "project_dir": cwd,
                                     "session_id": sid, "payload": payload, "context": {}, "native": True}}


# ------------------------------------------------------------------ evidence computation

def _bash_command(payload: Mapping[str, Any]) -> str:
    ti = payload.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    return cmd if isinstance(cmd, str) else ""


def match_tool_rule(policy: Mapping[str, Any], payload: Mapping[str, Any], *, alias_resolver=None,
                    env: Mapping[str, str] | None = None) -> str | None:
    """First rule (in policy order = priority) matching the tool call. ``git_subcommand`` rules match on the PARSED
    git argv (global options skipped, wrappers/``sh -c``/aliases resolved), never on a regex over the command string;
    a git command that cannot be resolved statically is gated as a push (fail closed)."""
    name = payload.get("tool_name")
    cmd = _bash_command(payload)
    subs: set[str] | None = None
    for rule in policy.get("tool_rules") or []:
        if name not in rule.get("tool_names", []):
            continue
        if rule.get("git_destructive"):
            if not gitcmd.destructive_reason(cmd, env=env, alias_resolver=alias_resolver):
                continue
        want = rule.get("git_subcommand")
        if want:
            if want.casefold() == "push":  # push gate: allowlist, any git+push-capable text is a push-class command
                if not gitcmd.is_push_class(cmd, env=env, alias_resolver=alias_resolver):
                    continue
            else:
                if subs is None:
                    subs = gitcmd.git_subcommands(cmd, env=env, alias_resolver=alias_resolver)
                if want.casefold() not in subs:
                    continue
        rx = rule.get("command_regex")
        if rx and not re.search(rx, cmd):
            continue
        return rule["lifecycle_event"]
    return None


# Context keys the dispatcher computes itself; an event may never supply them (a caller-signed boolean is not evidence).
LOCAL_ONLY_KEYS = frozenset({"destructive", "evidence_present", "force", "branch", "secrets_found", "file_path_present", "push_unverifiable",
                             "push_to_protected", "push_destination"})


def make_alias_resolver(project_dir: str):
    """Resolver for repo/user git config aliases (``git config --get alias.NAME``), bounded, read-only."""
    def resolve(name: str) -> str | None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name or ""):
            return None
        val = out(git(["config", "--get", f"alias.{name}"], project_dir, timeout=10, check=False))
        return val or None
    return resolve


def _sha_same(a: Any, b: Any) -> bool:
    if not (isinstance(a, str) and isinstance(b, str)):
        return False
    a, b = a.strip().lower(), b.strip().lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def resolve_evidence_refs(refs: Any, resolver, *, plan_id: Any = None, task_id: Any = None, current_head: Any = None,
                          task_version: Any = None, require_head_binding: bool = False) -> bool:
    """True only when ``refs`` is a non-empty list and EVERY ref resolves, through the injected resolver, to a record BOUND to
    this plan and task (``plan_id``/``task_id`` equal the claimed ones, a non-empty ``evidence_name``). A resolver returning a
    bare ``True`` (existence only) is NOT enough: a valid hash for some other plan/task is not evidence for this one.

    STALENESS (P1-D5-07): a record that carries a ``head_sha`` is evidence only for THAT commit; when ``current_head`` is
    supplied it must match (an older run is stale). With ``require_head_binding`` a record WITHOUT a ``head_sha`` (or an unknown
    ``current_head``) is also refused: unbound evidence cannot be shown fresh. A record's ``task_version`` (task content hash)
    must equal the claimed ``task_version`` when either side carries one: evidence for an edited task is stale."""
    if resolver is None or not isinstance(refs, (list, tuple)) or not refs:
        return False
    if not (isinstance(plan_id, str) and plan_id and isinstance(task_id, str) and task_id):
        return False
    for ref in refs:
        if not isinstance(ref, str) or not ref:
            return False
        try:
            rec = resolver(ref)
        except Exception:  # noqa: BLE001 - a failing resolver is unresolved evidence
            return False
        if not isinstance(rec, Mapping):
            return False
        if rec.get("plan_id") != plan_id or rec.get("task_id") != task_id:
            return False
        name = rec.get("evidence_name")
        if not isinstance(name, str) or not name:
            return False
        rec_head = rec.get("head_sha")
        if rec_head is not None or require_head_binding:
            if not _sha_same(rec_head, current_head):
                return False  # bound to another commit (stale), unbound, or the current head is unknown
        rec_ver = rec.get("task_version")
        if (rec_ver is not None or task_version is not None) and rec_ver != task_version:
            return False
    return True


def store_evidence_resolver(store, allowed_producers=("execution-runner", "operator")):
    """Resolver over an ``EvidenceRefStore``: the blob (hash-verified) must be a JSON object carrying ``plan_id``, ``task_id`` and
    ``evidence_name`` AND the store must hold a PRODUCER ATTESTATION (HMAC, per-user key) for exactly that plan/task/name from an
    allowed producer. ``EvidenceRefStore.put`` is unauthenticated, so an unattested blob claiming a plan/task is not evidence.
    Returns the record, or None. (A same-user process can read the key and sign: best effort, not a boundary.)"""
    allowed = set(allowed_producers)

    def resolve(ref: str):
        try:
            if not store.exists(ref):
                return None
            blob, _meta = store.get(ref)
            rec = json.loads(blob.decode("utf-8-sig"))
            if not isinstance(rec, dict):
                return None
            for att in store.verified_attestations(ref):
                if (att.get("producer") in allowed and att.get("plan_id") == rec.get("plan_id") and att.get("task_id") == rec.get("task_id")
                        and att.get("evidence_name") == rec.get("evidence_name")):
                    return rec
        except Exception:  # noqa: BLE001
            return None
        return None
    return resolve


def _payload_cwd(payload: Mapping[str, Any]) -> str | None:
    ti = payload.get("tool_input")
    for v in (payload.get("cwd"), ti.get("cwd") if isinstance(ti, dict) else None):
        if isinstance(v, str) and v.strip() and "\x00" not in v:
            return v
    return None


def _within(base: str, child: str) -> bool:
    b, c = os.path.normcase(os.path.realpath(base)), os.path.normcase(os.path.realpath(child))
    return c == b or c.startswith(b.rstrip("/" + os.sep) + os.sep)


def make_branch_resolver(project_dir: str, cwd: str | None = None):
    """Current branch of the repo or None (detached/unknown/outside the project). Relative ``-C`` paths resolve from the
    Bash ``cwd`` when the payload carries one; a cwd or target outside the project root is unresolvable (fail closed)."""
    def resolve(path: str | None) -> str | None:
        root = os.path.realpath(project_dir)
        base = os.path.realpath(cwd) if cwd else root
        if not _within(root, base):
            return None
        target = base
        if path:
            target = os.path.realpath(path if os.path.isabs(path) else os.path.join(base, path))
            if not _within(root, target):
                return None
        try:
            br = out(git(["rev-parse", "--abbrev-ref", "HEAD"], target, timeout=10, check=False))
        except EngineeringError:
            return None
        return br if br and br != "HEAD" else None
    return resolve


def compute_local_evidence(lifecycle_event: str, payload: Mapping[str, Any], project_dir: str, policy: Mapping[str, Any], *,
                           alias_resolver=None, env: Mapping[str, str] | None = None, evidence_resolver=None,
                           claimed: Mapping[str, Any] | None = None) -> dict:
    """Facts the dispatcher can establish itself from the local project (not from the event)."""
    ctx: dict[str, Any] = {}
    if lifecycle_event == "task_complete":
        refs = (claimed or {}).get("evidence_refs")
        if refs is None and (claimed or {}).get("evidence_ref"):
            refs = [claimed["evidence_ref"]]
        head = None
        try:  # the CURRENT head is computed here, never taken from the event
            head = out(git(["rev-parse", "HEAD"], project_dir, timeout=10, check=False)) or None
        except EngineeringError:
            head = None
        ctx["evidence_present"] = resolve_evidence_refs(
            refs, evidence_resolver, plan_id=(claimed or {}).get("plan_id"), task_id=(claimed or {}).get("task_id"),
            current_head=head, task_version=(claimed or {}).get("task_version"),
            require_head_binding=not bool(policy.get("allow_unbound_evidence")))
    if lifecycle_event in ("before_commit", "before_push"):
        try:
            br = out(git(["rev-parse", "--abbrev-ref", "HEAD"], project_dir, timeout=10, check=False))
            if br and br != "HEAD":
                ctx["branch"] = br
        except EngineeringError:
            pass
    if lifecycle_event == "before_push":
        verdict = gitcmd.assess_push(_bash_command(payload), protected=policy.get("protected_branches") or gitcmd.DEFAULT_PROTECTED,
                                     branch_resolver=make_branch_resolver(project_dir, _payload_cwd(payload)), env=env, alias_resolver=alias_resolver)
        # ``force`` = "this push is not the verified plain form" (kept under its historical key for hooks/git.yaml)
        ctx["force"] = bool(verdict["push_class"] and not verdict["allowed"])
        ctx["push_unverifiable"] = bool(ctx["force"] and verdict["destination"] is None)
        ctx["push_to_protected"] = bool(ctx["force"] and verdict["destination"] is not None)
        if verdict["destination"]:
            ctx["push_destination"] = verdict["destination"]
    if lifecycle_event == "before_destructive_git":
        why = gitcmd.destructive_reason(_bash_command(payload), env=env, alias_resolver=alias_resolver)
        ctx["destructive"] = bool(why)
    if lifecycle_event == "before_commit":
        found = _bounded_secret_scan(project_dir, float(policy.get("scan_timeout_seconds", 8)))
        if found is not None:
            ctx["secrets_found"] = found
    if lifecycle_event == "before_file_write":
        ti = payload.get("tool_input")
        if isinstance(ti, dict):
            ctx["file_path_present"] = bool(ti.get("file_path"))
    return ctx


def _bounded_secret_scan(project_dir: str, timeout: float) -> bool | None:
    """True/False, or None (evidence absent) if the scan could not finish in time."""
    box: dict[str, Any] = {}

    def run():
        try:
            from ..security_scan import scan_path
            box["r"] = scan_path(Path(project_dir))
        except Exception as exc:  # noqa: BLE001 - absent evidence fails closed
            box["e"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if "r" not in box:
        return None
    return int(box["r"].get("findingCount", 0)) > 0


# ------------------------------------------------------------------ the dispatcher

_RESTRICT = {"DENY": 0, "REQUIRE_APPROVAL": 1, "REQUIRE_EVIDENCE": 2, "RUN_CHECK": 3, "WARN": 4, "ALLOW": 5}


class HookDispatcher:
    def __init__(self, project_dir: str | os.PathLike, state_dir: str | os.PathLike, *, policy: Mapping[str, Any] | None = None,
                 lifecycle_hooks: Mapping[str, Any] | None = None, key: bytes | str | None = None,
                 env: Mapping[str, str] | None = None, root=None, runtime_state_root=None, evidence_resolver=None):
        self.root = root
        self.evidence_resolver = evidence_resolver  # callable(ref) -> True when the ref resolves in the evidence store
        self.policy = dict(policy) if policy is not None else load_policy(root)
        self.project_dir = os.path.realpath(str(project_dir))
        self.state_dir = Path(state_dir)
        self.env = env if env is not None else os.environ
        self.key = resolve_key(self.policy, key, self.env)
        self.trust = TrustStore(self.state_dir)
        self.red = redactor(self.policy)
        self.runtime_state_root = runtime_state_root
        if lifecycle_hooks is None:
            errors: list[str] = []
            base = Path(root) if root is not None else platform_root()
            lifecycle_hooks = load_lifecycle_hooks(base, errors)
            if errors or not lifecycle_hooks:
                raise HookConfigError(f"lifecycle hooks unavailable: {errors or 'no rules loaded'}")
        self.lifecycle_hooks = dict(lifecycle_hooks)
        self.dir = self.state_dir / "hooks" / project_key(self.project_dir)
        self.seen_dir = self.dir / "seen"

    @classmethod
    def from_config(cls, project_dir: str | os.PathLike, state_dir: str | os.PathLike, *, policy: Mapping[str, Any] | None = None,
                    evidence_store_home: str | os.PathLike | None = None, **kw) -> "HookDispatcher":
        """Production constructor: the completion-gate resolver comes from the configured evidence store
        (``evidence_store_home`` or policy ``evidence_store_home``; default ledger home) when that store exists, else NONE
        (the completion gate then fails closed). Never invents evidence."""
        pol = dict(policy) if policy is not None else load_policy(kw.get("root"))
        resolver = kw.pop("evidence_resolver", None)
        if resolver is None:
            home = evidence_store_home if evidence_store_home is not None else pol.get("evidence_store_home")
            try:
                from ..evidence_refs import EvidenceRefStore
                store = EvidenceRefStore(home or None)
                if store.root.is_dir() and not store.root.is_symlink():
                    resolver = store_evidence_resolver(store)
            except Exception:  # noqa: BLE001 - no usable store -> no resolver -> fail closed
                resolver = None
        return cls(project_dir, state_dir, policy=pol, evidence_resolver=resolver, **kw)

    # ---------------------------------------------------------------- entry
    def handle(self, raw: bytes | str, *, harness: str | None = None, expected_event: str | None = None) -> dict:
        if self.env.get(self.policy["recursion_env"]):
            return self._result("SKIPPED_RECURSION", None, "ALLOW", grants=False, reason="recursion guard: hook invoked from a hook")
        harness = harness or self.policy["default_harness"]
        parsed = parse_event(raw, self.policy, harness=harness, expected_event=expected_event)
        if not parsed["valid"]:
            return self._fail_closed(expected_event, parsed["error"], status="INVALID")
        ev = parsed["event"]
        name = ev["event"]
        hv = ev["harness"]
        supported = adapter_events(hv, self.policy, self.root)
        if name not in supported:
            return self._result("UNSUPPORTED_EVENT", ev, "ALLOW", grants=False, auth=None,
                                reason=f"adapter {hv!r} does not map event {name!r}; nothing was dispatched")
        if os.path.normcase(os.path.realpath(ev["project_dir"])) != os.path.normcase(self.project_dir):
            return self._fail_closed(name, "event project_dir does not match this dispatcher's project", ev=ev, status=REJECTED)
        level, why = authenticate(ev, key=self.key, trusted=self.trust.is_trusted(self.project_dir))
        if level == REJECTED:
            return self._fail_closed(name, why, ev=ev, status=REJECTED)
        fresh_err, expires = self._freshness(ev)
        if fresh_err:
            return self._fail_closed(name, fresh_err, ev=ev, status=REJECTED)
        claim = self._claim(ev["event_id"], expires)
        if claim is not None and claim.get("status") == "DEDUP_FULL":
            return self._fail_closed(name, "dedup store is full of entries still inside the freshness window; refusing "
                                           "(replay protection cannot be guaranteed)", ev=ev, status=REJECTED)
        if claim is not None:
            prior = {k: v for k, v in claim.items() if k != "_exp"}
            prior["duplicate"] = True
            return prior
        try:
            res = self._decide(ev, level, why, hv)
        except BaseException:
            self._release_claim(ev["event_id"])
            raise
        self._store(ev["event_id"], res, expires)
        return res

    # ---------------------------------------------------------------- decision
    def _decide(self, ev: dict, level: str, why: str, harness: str) -> dict:
        name, payload = ev["event"], ev.get("payload") or {}
        grants = level in (SIGNED, PROJECT_TRUSTED)
        life = None
        if name == "pre_tool":
            life = match_tool_rule(self.policy, payload, alias_resolver=make_alias_resolver(self.project_dir)) \
                or self.policy["lifecycle_event"].get("pre_tool")
        else:
            life = self.policy["lifecycle_event"].get(name)
        if name == "stop" and payload.get("stop_hook_active"):
            return self._result("DECIDED", ev, "ALLOW", grants=grants, auth=(level, why), life="task_complete",
                                reason="stop_hook_active: not blocking again (loop guard)")
        context: dict[str, Any] = {"tool_name": payload.get("tool_name")}
        if life:
            claimed = ev.get("context") or {}
            context.update(compute_local_evidence(life, payload, self.project_dir, self.policy,
                                                  alias_resolver=make_alias_resolver(self.project_dir),
                                                  evidence_resolver=self.evidence_resolver, claimed=claimed))
            if grants:  # only authenticated events may add claims; local facts above win, local-only keys are never claimable
                for k, v in claimed.items():
                    if k not in LOCAL_ONLY_KEYS:
                        context.setdefault(k, v)
        decision = {"event": life or name, "action": "ALLOW", "matched_rules": [], "messages": []}
        if life:
            decision = evaluate(life, context, self.lifecycle_hooks)
        gate = next((g for g in self.policy["mandatory_gates"] if g["lifecycle_event"] == life), None)
        reasons: list[str] = []
        if gate is not None:
            missing = [k for k in gate["required_context"] if k not in context]
            if missing:
                reasons.append(f"mandatory gate {gate['id']}: required evidence absent: {missing}")
            if not grants and not missing:
                reasons.append(f"mandatory gate {gate['id']}: event is {level}; an unauthenticated event cannot satisfy a gate")
            if reasons and _RESTRICT[decision["action"]] > _RESTRICT["REQUIRE_EVIDENCE"]:
                decision = {**decision, "action": "REQUIRE_EVIDENCE", "messages": decision["messages"] + reasons}
            elif reasons:
                decision = {**decision, "messages": decision["messages"] + reasons}
        return self._result("DECIDED", ev, decision["action"], grants=grants and not reasons and decision["action"] not in BLOCKING_ACTIONS,
                            auth=(level, why), life=life,
                            decision=decision, reason="; ".join(reasons), context=context)

    def _fail_closed(self, event: str | None, why: str, *, ev=None, status="INVALID") -> dict:
        blocking = event is None or event in self.policy["blocking_capable"]
        return self._result(status, ev, "DENY" if blocking else "WARN", grants=False, reason=why)

    def _result(self, status, ev, action, *, grants, auth=None, life=None, decision=None, reason="", context=None) -> dict:
        event_name = ev["event"] if ev else None
        harness = ev["harness"] if ev else None
        res = {"status": status, "event_id": ev["event_id"] if ev else None, "event": event_name, "harness": harness,
               "auth": {"level": auth[0], "reason": auth[1]} if auth else None, "grants": bool(grants),
               "decision": {"action": action, "blocking": action in BLOCKING_ACTIONS,
                            "matched_rules": (decision or {}).get("matched_rules", []),
                            "messages": (decision or {}).get("messages", [])},
               "lifecycle_event": life, "reason": reason, "duplicate": False,
               "decided_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if ev:
            pl_ = ev.get("payload") or {}
            res["summary"] = {"tool": pl_.get("tool_name"), "command": _bash_command(pl_)[:200]}
        steps = (self.policy.get("recovery_steps") or {}).get(life)
        if steps and action in BLOCKING_ACTIONS:  # a blocked action is recorded WITH the way forward
            res["recovery"] = list(steps)
        if context is not None:
            res["context_keys"] = sorted(k for k in context if k != "tool_name")
        if event_name and harness:
            res["enforcement"] = enforcement_for(harness, event_name, self.project_dir, self.state_dir, self.policy, self.root)
        return json.loads(json.dumps(self.red.value(res), default=str))

    # ---------------------------------------------------------------- dedup store
    def _entry(self, eid: str) -> Path:
        return self.seen_dir / (hashlib.sha256(eid.encode()).hexdigest()[:40] + ".json")

    def _freshness(self, ev: Mapping[str, Any]) -> tuple[str | None, float | None]:
        """(error, dedup_expiry). A timestamped event outside [now-max_age, now+max_future] is rejected (replay
        window); its dedup entry may be pruned only once it can no longer be replayed. An event without a
        timestamp is accepted unless ``require_event_timestamp`` is set, and its dedup entry is never pruned."""
        raw = ev.get("timestamp")
        max_age = float(self.policy.get("event_max_age_seconds", 300))
        max_future = float(self.policy.get("event_max_future_seconds", 60))
        if raw is None:
            if self.policy.get("require_event_timestamp"):
                return "event timestamp is required by policy (replay protection)", None
            return None, None
        try:
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                ts = float(raw)
            else:
                from datetime import datetime, timezone
                dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                ts = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, OverflowError):
            return "event timestamp is not a valid epoch number or ISO-8601 time", None
        now = time.time()
        if ts < now - max_age:
            return f"stale event (older than {max_age:g}s): possible replay", None
        if ts > now + max_future:
            return f"event is dated in the future (> {max_future:g}s)", None
        return None, ts + max_age + max_future + 5.0

    def _entry(self, eid: str) -> Path:
        return self.seen_dir / (hashlib.sha256(eid.encode()).hexdigest()[:40] + ".json")

    def _claim(self, eid: str, expires: float | None = None) -> dict | None:
        """Atomically claim ``eid``; return the earlier result if it already exists. Only entries whose event can no
        longer be replayed (expired) are ever pruned; when the store is full of live entries NEW events are refused
        rather than evicting an old one (an attacker must not be able to flood the store to make a replay pass)."""
        self.seen_dir.mkdir(parents=True, exist_ok=True)
        path = self._entry(eid)
        if not path.exists():
            self._prune()
            if self._count() >= int(self.policy.get("max_dedup_entries", 5000)):
                return {"status": "DEDUP_FULL"}
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            deadline = time.monotonic() + 3.0
            while True:
                try:
                    data = read_json(path)
                    if data.get("status") != "PROCESSING":
                        return data
                except (OSError, ValueError):
                    pass
                if time.monotonic() > deadline:
                    return {"status": "DUPLICATE_IN_PROGRESS", "event_id": eid, "decision": {"action": "WARN", "blocking": False,
                            "matched_rules": [], "messages": ["duplicate of an event still being processed"]},
                            "grants": False, "reason": "duplicate in progress", "duplicate": True}
                time.sleep(0.02)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"status": "PROCESSING", "_exp": expires}))
        return None

    def _store(self, eid: str, res: dict, expires: float | None = None) -> None:
        atomic_write_json(self._entry(eid), {**res, "_exp": expires})

    def _release_claim(self, eid: str) -> None:
        try:
            self._entry(eid).unlink()
        except OSError:
            pass

    def _count(self) -> int:
        try:
            return sum(1 for _ in self.seen_dir.iterdir())
        except OSError:
            return 0

    def _prune(self) -> None:
        """Delete ONLY entries past their replay horizon (``_exp``); never evict a live entry by count/age of file."""
        now = time.time()
        try:
            files = list(self.seen_dir.iterdir())
        except OSError:
            return
        for p in files:
            try:
                exp = read_json(p).get("_exp")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(exp, (int, float)) and exp < now:
                try:
                    p.unlink()
                except OSError:
                    pass

    # ---------------------------------------------------------------- runtime event bridge
    def forward_runtime_event(self, res: dict, namespace: str) -> dict | None:
        """Optional: persist the decided event through runtime.events.record_event."""
        if self.runtime_state_root is None or res.get("status") != "DECIDED" or not res.get("event"):
            return None
        from ..runtime.events import record_event
        names = self.policy["runtime_event_names"][res["event"]]
        return record_event({"event_id": "h-" + str(res["event_id"])[:100], "event_type": names[0],
                             "session_id": "hook-" + res["event_id"][:24], "project_namespace": namespace,
                             "timestamp": res.get("decided_at"), "payload": {"decision": res["decision"]["action"], "auth": (res.get("auth") or {}).get("level")},
                             "harness": res.get("harness") or "generic", "source": "hook-dispatcher"},
                            state_root=self.runtime_state_root, repo_path=self.project_dir, namespace=namespace)


# ------------------------------------------------------------------ honest enforcement report

def verification_path(state_dir, project_dir) -> Path:
    return Path(state_dir) / "hooks" / project_key(project_dir) / "native-verification.json"


def record_native_verification(state_dir, project_dir, harness: str, event: str, *, harness_version: str, evidence: str) -> dict:
    """An OPERATOR records that a live native session verified blocking for ``event``. The dispatcher
    never calls this by itself."""
    if not harness_version.strip() or len(evidence.strip()) < 10:
        raise HookError("a verification needs the harness version and a real evidence description")
    p = verification_path(state_dir, project_dir)
    try:
        data = read_json(p)
    except (OSError, ValueError):
        data = {}
    data[f"{harness}:{event}"] = {"harness_version": harness_version, "evidence": evidence[:500], "recorded_at": time.time()}
    atomic_write_json(p, data)
    return data[f"{harness}:{event}"]


def installed_native_events(harness: str, project_dir) -> set[str]:
    """Native hook names for which OUR owned entries exist in the project's settings (harnesses with a hook contract only)."""
    if hook_contract(harness) is None:
        return set()
    from .hook_install import owned_native_events
    return owned_native_events(project_dir, harness=harness)


def enforcement_for(harness: str, event: str, project_dir, state_dir, policy: Mapping[str, Any] | None = None, root=None) -> dict:
    pol = policy or load_policy(root)
    supported = adapter_events(harness, pol, root)
    base = {"harness": harness, "event": event}
    if event not in supported:
        return {**base, "state": UNSUPPORTED, "can_block": False,
                "reason": f"adapter {harness!r} does not map this event" if harness in load_adapters(root)
                else f"unknown adapter {harness!r}"}
    contract = hook_contract(harness, root)
    if contract is None:
        return {**base, "state": NOT_CONNECTED, "can_block": False,
                "reason": f"no native hook artifacts are generated for {harness}; signed local intake works but nothing "
                          "invokes it from the harness"}
    native = supported[event]
    if native not in installed_native_events(harness, project_dir):
        return {**base, "state": NOT_CONNECTED, "can_block": False, "native_hook": native,
                "reason": f"owned hook entries are not installed in this project's {contract['settings_path']}"}
    can_block = event in pol["blocking_capable"]
    if not can_block:
        return {**base, "state": PARTIAL, "can_block": False, "native_hook": native,
                "reason": "installed; this event is observe-only in the native contract and cannot block"}
    try:
        verified = f"{harness}:{event}" in read_json(verification_path(state_dir, project_dir))
    except (OSError, ValueError):
        verified = False
    if verified:
        return {**base, "state": ENFORCED, "can_block": True, "native_hook": native,
                "reason": "installed and a live native-session verification is on record"}
    return {**base, "state": PARTIAL, "can_block": True, "native_hook": native,
            "reason": "installed and documented as blocking (exit code 2), but no live native-session verification is on "
                      "record: not claimed as ENFORCED"}


def enforcement_report(harness: str, project_dir, state_dir, policy=None, root=None) -> list[dict]:
    pol = policy or load_policy(root)
    return [enforcement_for(harness, ev, project_dir, state_dir, pol, root) for ev in pol["canonical_events"]]


# ------------------------------------------------------------------ CLI entry (invoked by generated hooks)

def read_stdin_bounded(stream, max_bytes: int, timeout: float) -> tuple[bytes | None, str | None]:
    """Read at most max_bytes+1 bytes within ``timeout`` seconds. (data, error)."""
    box: dict[str, Any] = {}

    def run():
        try:
            box["d"] = stream.read(max_bytes + 1)
        except Exception as exc:  # noqa: BLE001
            box["e"] = str(exc)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None, f"no complete event on stdin within {timeout}s"
    if "e" in box:
        return None, box["e"]
    return box["d"], None


def blocking_exit_code(harness: str | None = None, policy: Mapping[str, Any] | None = None) -> int:
    pol = policy or load_policy()
    return int((hook_contract(harness or pol["default_harness"]) or {}).get("blocking_exit_code", 2))


def exit_code_for(result: Mapping[str, Any], harness: str | None = None) -> int:
    """Harness hook contract (adapter ``hook_contract.blocking_exit_code``): that exit code blocks
    (stderr is shown to the model); anything else continues."""
    return blocking_exit_code(harness) if result["decision"]["blocking"] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hook_dispatcher")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--event", required=True)
    r.add_argument("--harness", default=None)
    r.add_argument("--project-dir", required=True)
    r.add_argument("--state-dir", required=True)
    r.add_argument("--owner", default="")
    r.add_argument("--stdin-timeout", type=float, default=None)
    r.add_argument("--file", default=None, help="read the event from a file instead of stdin")
    args = ap.parse_args(argv)
    pol = load_policy()
    try:
        d = HookDispatcher.from_config(args.project_dir, args.state_dir, policy=pol)
    except EngineeringError as exc:
        sys.stderr.write(f"shabi hook: configuration error: {exc}\n")
        return blocking_exit_code(args.harness, pol) if args.event in pol["blocking_capable"] else 1
    if args.file:
        try:
            data = Path(args.file).read_bytes()[: int(pol["max_event_bytes"]) + 1]
            err = None
        except OSError as exc:
            data, err = None, str(exc)
    else:
        data, err = read_stdin_bounded(sys.stdin.buffer, int(pol["max_event_bytes"]),
                                       args.stdin_timeout if args.stdin_timeout is not None else float(pol["stdin_timeout_seconds"]))
    if data is None:
        res = d._fail_closed(args.event, err or "no input", status="INVALID")
    else:
        res = d.handle(data, harness=args.harness, expected_event=args.event)
    code = exit_code_for(res, args.harness)
    blocked = code == blocking_exit_code(args.harness, pol) and res["decision"]["blocking"]
    msg = "; ".join(m for m in res["decision"]["messages"] if m) or res.get("reason") or res["status"]
    if blocked:
        sys.stderr.write(f"shabi hook blocked ({res['decision']['action']}): {msg}\n")
    else:
        sys.stdout.write(json.dumps({"shabi": {"status": res["status"], "action": res["decision"]["action"],
                                               "auth": (res.get("auth") or {}).get("level"), "message": msg}}) + "\n")
    return code


if __name__ == "__main__":
    _code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # A daemon thread may still be blocked reading stdin (stdin timeout): exit without interpreter
    # finalization, which can crash on Windows while a thread is inside a console read.
    os._exit(_code)
