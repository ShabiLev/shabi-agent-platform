"""Atomic checkpoint and context recovery (spec: checkpoint content / resume).

``write_checkpoint`` records, atomically and OUTSIDE the repository tree (or in a git-ignored directory):
repo identity (root commit + hashed remote + hashed path), branch, base/current SHA, dirty paths with
ownership and content hashes (names and hashes only -- file contents are never stored and secret-looking
files are never read), plan id/revision/requirement IDs, completed/blocked/pending tasks, the next action,
worktree locations, evidence refs with hashes and the gate states. Every string passes through secret
redaction; raw logs are not part of the schema. The body carries its own SHA-256.

``resume_check`` refuses to continue on the wrong repo, branch, rewritten history, a stale plan
revision, new unrecorded dirty changes or files modified since the checkpoint; revalidates every evidence
reference (hash verification; evidence for an older SHA is stale once HEAD moved); and claims the
checkpoint so a second concurrent resume is rejected (DUPLICATE_RESUME).
"""
from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from .. import plan_lifecycle as pl
from ..redaction import looks_secret, secret_key
from .common import (EngineeringError, Redactor, atomic_write_json, atomic_write_text, canonical_hash, git, inside, load_config, out, read_json,
                     same_path, sha256_bytes)
from .worktrees import normalize_path, paths_overlap

SCHEMA = "shabi-checkpoint/1"
OK, REVALIDATE, BLOCKED, INVALID = "OK", "REVALIDATE", "BLOCKED", "INVALID"
MAX_HASH_BYTES = 1_000_000
SECRET_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*", "credentials*",
                   "*.keystore", ".netrc", ".npmrc", ".pypirc")


class CheckpointError(EngineeringError):
    pass


def _schema() -> dict:
    from ..schemas import load_json_schema
    return load_json_schema("engineering-checkpoint.schema.json")


def schema_problems(body: Mapping[str, Any]) -> list[str]:
    """Violations of schemas/engineering-checkpoint.schema.json (spec P required content)."""
    from jsonschema import Draft202012Validator
    return sorted(f"{'/'.join(str(x) for x in e.absolute_path) or '<root>'}: {e.message}"
                  for e in Draft202012Validator(_schema()).iter_errors(body))


_CONTENT_ADDRESS = re.compile(r"^sha256:[0-9a-f]{64}\Z")


def _secret_findings(value: Any, where: str = "input", _depth: int = 0) -> list[str]:
    """Locations of credential-looking content. A checkpoint carrying any is REJECTED, not merely redacted."""
    if _depth > 10:
        return []
    found: list[str] = []
    if isinstance(value, str):
        if _CONTENT_ADDRESS.match(value):
            return found  # a sha256:<hex> evidence reference is an identifier, not a credential
        if looks_secret(value):
            found.append(where)
    elif isinstance(value, Mapping):
        for k, v in value.items():
            if isinstance(v, str) and v.strip() and secret_key(k):
                found.append(f"{where}.{k} (secret-looking key with a string value)")
            elif looks_secret(k):
                found.append(f"{where}.<key>")
            found.extend(_secret_findings(v, f"{where}.{k}", _depth + 1))
    elif isinstance(value, (list, tuple, set)):
        for i, v in enumerate(value):
            found.extend(_secret_findings(v, f"{where}[{i}]", _depth + 1))
    return found


def _cfg(config) -> dict:
    return dict(config) if config is not None else load_config("engineering.yaml", "checkpoint")


# ------------------------------------------------------------------ git facts

def repo_facts(repo: str | os.PathLike) -> dict:
    top = os.path.realpath(out(git(["rev-parse", "--show-toplevel"], repo)))
    head = out(git(["rev-parse", "HEAD"], top, check=False)) or None
    br = out(git(["symbolic-ref", "--short", "-q", "HEAD"], top, check=False)) or "(detached)"
    roots = sorted(out(git(["rev-list", "--max-parents=0", "HEAD"], top, check=False)).split()) if head else []
    remote = out(git(["config", "--get", "remote.origin.url"], top, check=False))
    return {"top": top, "head": head, "branch": br, "root_commit": roots[0] if roots else None,
            "remote_sha256": sha256_bytes(remote.encode()) if remote else None,
            "path_sha256": sha256_bytes(os.path.normcase(top).encode())}


def dirty_paths(top: str, limit: int) -> list[dict]:
    raw = git(["status", "--porcelain=v1", "-z", "--untracked-files=all"], top).stdout.decode("utf-8", "replace")
    toks = raw.split("\0")
    entries, i = [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if len(t) < 4:
            continue
        status, path = t[:2], t[3:]
        if status[0] in "RC":
            i += 1  # skip the original path of a rename/copy
        entries.append({"path": path.replace("\\", "/"), "status": status.strip() or "?"})
    entries.sort(key=lambda e: e["path"])
    return entries[:limit]


def _hash_file(top: str, rel: str) -> str | None:
    name = os.path.basename(rel).casefold()
    if any(fnmatch.fnmatch(name, p.casefold()) for p in SECRET_PATTERNS):
        return None  # never read secret-looking files
    p = os.path.join(top, rel)
    try:
        if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > MAX_HASH_BYTES:
            return None
        with open(p, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


# ------------------------------------------------------------------ storage

def repo_key(top: str) -> str:
    return sha256_bytes(os.path.normcase(top).encode())[:12]


def checkpoint_dir(state_root: str | os.PathLike, top: str) -> Path:
    return Path(os.path.realpath(str(state_root))) / "checkpoints" / repo_key(top)


def _ensure_location(d: Path, top: str) -> None:
    if inside(str(d), top):
        rel = os.path.relpath(os.path.realpath(str(d)), top)
        cp = git(["check-ignore", "-q", "--no-index", rel.replace("\\", "/") + "/x"], top, check=False)
        if cp.returncode != 0:
            raise CheckpointError("checkpoints must be written outside the repository tree or inside a git-ignored directory")


@contextlib.contextmanager
def _dir_lock(d: Path, wait: float = 30.0, stale: float = 120.0):
    lock = d / ".write.lock"
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - lock.stat().st_mtime > stale:
                    lock.unlink()
                    continue
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise CheckpointError("checkpoint directory is locked by another writer")
            time.sleep(0.02)
    try:
        yield
    finally:
        os.close(fd)
        try:
            lock.unlink()
        except OSError:
            pass


def _owner(path: str, tasks: Iterable[Mapping[str, Any]]) -> list[str]:
    np = normalize_path(path)
    owners = [t["id"] for t in tasks if any(paths_overlap(np, normalize_path(p)) for p in t.get("allowed_paths") or [])]
    return owners or ["unowned"]


def write_checkpoint(repo: str | os.PathLike, state_root: str | os.PathLike, *, plan: Mapping[str, Any] | None = None,
                     requirement_ids: Iterable[str] = (), next_action: str = "", worktrees: Iterable[Mapping[str, Any]] = (),
                     evidence_store: Any = None, gates: Mapping[str, str] | None = None, base_sha: str | None = None,
                     label: str = "", config: Mapping[str, Any] | None = None,
                     decisions: Iterable[str] = (), commands: Iterable[Mapping[str, Any]] = (),
                     tool_versions: Mapping[str, str] | None = None,
                     reviewer_obligations: Iterable[Mapping[str, Any]] = (),
                     budget: Mapping[str, Any] | None = None) -> dict:
    cfg = _cfg(config)
    commands = [dict(c) for c in commands]
    decisions = [str(d) for d in decisions]
    leaks = _secret_findings({"label": label, "next_action": next_action, "decisions": decisions, "commands": commands,
                              "tool_versions": dict(tool_versions or {}), "gates": dict(gates or {}),
                              "reviewer_obligations": [dict(o) for o in reviewer_obligations],
                              "budget": dict(budget) if budget else None,
                              "requirement_ids": [str(r) for r in requirement_ids]}, "checkpoint")
    if leaks:
        raise CheckpointError("checkpoint REJECTED: credential/secret-looking content in " + ", ".join(leaks[:8])
                              + " (remove it; checkpoints never store secrets)")
    red = Redactor(max_string=500)
    facts = repo_facts(repo)
    top = facts["top"]
    d = checkpoint_dir(state_root, top)
    _ensure_location(d, top)
    tasks = list(plan["tasks"]) if plan else []
    dirty = []
    for e in dirty_paths(top, int(cfg["max_dirty_paths"])):
        dirty.append({**e, "owner": _owner(e["path"], tasks), "sha256": _hash_file(top, e["path"]) if "D" not in e["status"] else None})
    groups: dict[str, list[str]] = {"completed": [], "blocked": [], "pending": [], "failed": [], "review_needed": [], "running": []}
    evidence = []
    for t in tasks:
        st = t["state"]
        key = {"verified": "completed", "completed": "completed", "blocked": "blocked", "failed": "failed",
               "review-needed": "review_needed", "running": "running"}.get(st, "pending")
        groups[key].append(t["id"])
        for name, item in sorted((t.get("evidence") or {}).items()):
            ref = item.get("ref") if isinstance(item, Mapping) else None
            rec: dict[str, Any] = {"task": t["id"], "name": name, "ref": ref, "verified": None, "executed_sha": None, "trust": None}
            if evidence_store is not None and ref:
                try:
                    obj = evidence_store.get(ref)
                    rec["verified"] = True
                    rec["executed_sha"] = obj.get("executed_sha") if isinstance(obj, dict) else None
                    rec["trust"] = obj.get("trust") if isinstance(obj, dict) else None
                except (OSError, ValueError):
                    rec["verified"] = False
            evidence.append(rec)
    obligations = [{"task": str(o.get("task")), "reviewer": o.get("reviewer"), "kind": str(o.get("kind") or "independent-review")}
                   for o in reviewer_obligations]
    known = {o["task"] for o in obligations}
    for t in tasks:  # derive: every review-needed task is an outstanding reviewer obligation
        if t["state"] == "review-needed" and t["id"] not in known:
            obligations.append({"task": t["id"], "reviewer": t.get("reviewer"), "kind": "independent-review"})
    body: dict[str, Any] = {
        "schema": SCHEMA, "id": secrets.token_hex(8), "created": time.time(), "label": red.text(label)[:200],
        "repo": {k: facts[k] for k in ("root_commit", "remote_sha256", "path_sha256")} | {"name": os.path.basename(top)},
        "branch": facts["branch"], "base_sha": base_sha or facts["head"], "current_sha": facts["head"],
        "dirty": dirty,
        "plan": ({"id": plan["id"], "revision": plan["revision"], "requirement_ids": sorted({str(r) for r in requirement_ids}),
                  "tasks": groups} if plan else {"id": None, "revision": None, "requirement_ids": sorted({str(r) for r in requirement_ids}),
                                                 "tasks": groups}),
        "next_action": red.text(next_action), "evidence": evidence,
        "worktrees": [{k: w.get(k) for k in ("id", "path", "branch", "task_id", "status")} for w in worktrees],
        "gates": {str(k): str(v) for k, v in (gates or {}).items()},
        "decisions": decisions,
        "commands": [{"command": " ".join(map(str, c["argv"])) if isinstance(c.get("argv"), (list, tuple)) else str(c.get("command", "")),
                      "exit_code": c.get("exit_code"), "result": str(c.get("result", ""))[:500],
                      "evidence_ref": c.get("evidence_ref")} for c in commands],
        "tool_versions": {str(k): str(v) for k, v in (tool_versions or {}).items()},
        "reviewer_obligations": obligations,
        "budget": dict(budget) if budget else None,
    }
    budget_val = body.pop("budget")
    body = red.value(body)
    # budget/usage numbers are kept as numbers (their keys, e.g. tokens_used, would otherwise trip key redaction);
    # string values were already proven secret-free above and still pass through text redaction.
    body["budget"] = ({str(k): (v if isinstance(v, (bool, int, float)) or v is None else red.text(str(v)))
                       for k, v in budget_val.items()} if budget_val else None)
    body["content_sha256"] = canonical_hash({k: v for k, v in body.items() if k != "content_sha256"})
    problems = schema_problems(body)
    if problems:
        raise CheckpointError("checkpoint violates the checkpoint schema: " + "; ".join(problems[:6]))
    d.mkdir(parents=True, exist_ok=True)
    with _dir_lock(d):
        seq = 1 + max([int(p.name.split("-", 1)[0]) for p in d.glob("*-*.json") if p.name.split("-", 1)[0].isdigit()] or [0])
        path = d / f"{seq:06d}-{body['id']}.json"
        atomic_write_json(path, body)
        atomic_write_json(d / "latest.json", {"file": path.name, "id": body["id"], "content_sha256": body["content_sha256"]})
        keep = int(cfg.get("keep_checkpoints", 20))
        files = sorted(d.glob("0*-*.json"))
        for old in files[: max(0, len(files) - keep)]:
            try:
                old.unlink()
            except OSError:
                pass
    return {"path": str(path), "id": body["id"], "checkpoint": body}


# ------------------------------------------------------------------ handoff + triggers (P1-P-04)
# A checkpoint is machine state; the handoff is the redacted, human-readable note that lets a different operator (or a different provider)
# continue. Both are written at defined trigger points, never ad hoc.
TRIGGERS = ("after_verified_task", "before_compaction", "before_risky_step", "budget_exhausted", "provider_handoff")


def render_handoff(checkpoint: Mapping[str, Any], *, trigger: str = "") -> str:
    """Markdown handoff derived ONLY from a validated checkpoint body (so it carries no raw logs, no file contents, no secrets)."""
    red = Redactor(max_string=500)
    plan = checkpoint.get("plan") or {}
    groups = plan.get("tasks") or {}
    lines = [f"# Handoff ({red.text(str(trigger or checkpoint.get('label') or 'checkpoint'))})", "",
             f"- Checkpoint: {checkpoint.get('id')} (sha256 {str(checkpoint.get('content_sha256'))[:16]})",
             f"- Branch: {red.text(str(checkpoint.get('branch')))}; current SHA: {checkpoint.get('current_sha')}",
             f"- Plan: {plan.get('id')} revision {plan.get('revision')}", "", "## Next action", "", red.text(str(checkpoint.get("next_action") or "(none recorded)")), "",
             "## Tasks", ""]
    for key in ("completed", "pending", "blocked", "failed", "review_needed", "running"):
        lines.append(f"- {key}: {', '.join(groups.get(key) or []) or '-'}")
    lines += ["", "## Gates", ""] + [f"- {red.text(k)}: {red.text(str(v))}" for k, v in sorted((checkpoint.get("gates") or {}).items())]
    if checkpoint.get("reviewer_obligations"):
        lines += ["", "## Reviewer obligations", ""] + [f"- {o.get('task')}: {o.get('kind')}" for o in checkpoint["reviewer_obligations"]]
    if checkpoint.get("decisions"):
        lines += ["", "## Decisions", ""] + [f"- {red.text(str(d))}" for d in checkpoint["decisions"]]
    if checkpoint.get("budget"):
        lines += ["", "## Budget", ""] + [f"- {red.text(str(k))}: {v}" for k, v in sorted(checkpoint["budget"].items())]
    lines += ["", "Resume only via `resume_check` (it re-verifies repo, branch, SHA, dirty state, plan revision and evidence).", ""]
    return "\n".join(lines)


def write_handoff(checkpoint_path: str | os.PathLike, *, trigger: str = "") -> str:
    """Write ``<checkpoint>.handoff.md`` next to a VERIFIED checkpoint, atomically (temp file + replace; a kill leaves the old file or none)."""
    if not str(checkpoint_path).endswith(".json"):
        raise CheckpointError("a checkpoint file must have the .json suffix")
    body = load_checkpoint(checkpoint_path)  # refuses tampered / invalid checkpoints
    target = Path(str(checkpoint_path)[: -len(".json")] + ".handoff.md")
    atomic_write_text(target, render_handoff(body, trigger=trigger))
    return str(target)


def checkpoint_on(trigger: str, repo: str | os.PathLike, state_root: str | os.PathLike, **kw) -> dict:
    """Write a checkpoint AND its handoff for a named trigger. Unknown triggers are refused."""
    if trigger not in TRIGGERS:
        raise CheckpointError(f"unknown checkpoint trigger {trigger!r}; expected one of {TRIGGERS}")
    kw.setdefault("label", trigger)
    res = write_checkpoint(repo, state_root, **kw)
    res["handoff"] = write_handoff(res["path"], trigger=trigger)
    res["trigger"] = trigger
    return res


def load_checkpoint(path: str | os.PathLike) -> dict:
    try:
        body = read_json(path)
    except (OSError, ValueError) as exc:
        raise CheckpointError(f"cannot read checkpoint: {exc}") from exc
    if not isinstance(body, dict) or body.get("schema") != SCHEMA:
        raise CheckpointError("not a checkpoint of the supported schema")
    want = canonical_hash({k: v for k, v in body.items() if k != "content_sha256"})
    if body.get("content_sha256") != want:
        raise CheckpointError("checkpoint content hash mismatch (tampered or corrupt)")
    problems = schema_problems(body)
    if problems:
        raise CheckpointError("checkpoint violates the checkpoint schema: " + "; ".join(problems[:6]))
    return body


def latest_checkpoint(state_root, repo) -> dict | None:
    d = checkpoint_dir(state_root, repo_facts(repo)["top"])
    try:
        ptr = read_json(d / "latest.json")
        return load_checkpoint(d / ptr["file"])
    except (OSError, ValueError, CheckpointError, KeyError):
        return None


# ------------------------------------------------------------------ resume

def _p(code: str, message: str) -> dict:
    return {"code": code, "message": message}


def _claim_path(state_root, top: str, cp_id: str) -> Path:
    return checkpoint_dir(state_root, top) / f"{cp_id}.resume-claim"


def release_resume(state_root, repo, checkpoint: Mapping[str, Any]) -> bool:
    p = _claim_path(state_root, repo_facts(repo)["top"], checkpoint["id"])
    try:
        p.unlink()
        return True
    except OSError:
        return False


def resume_check(repo: str | os.PathLike, checkpoint: Mapping[str, Any] | str | os.PathLike, *, state_root=None,
                 plan: Mapping[str, Any] | None = None, evidence_store: Any = None, claim: bool = True,
                 allow_unrecorded_dirty: bool = False, config: Mapping[str, Any] | None = None) -> dict:
    cfg = _cfg(config)
    problems: list[dict] = []
    warnings: list[str] = []
    if not isinstance(checkpoint, Mapping):
        try:
            checkpoint = load_checkpoint(checkpoint)
        except CheckpointError as exc:
            return {"status": INVALID, "can_resume": False, "problems": [_p("BAD_CHECKPOINT", str(exc))], "warnings": [],
                    "stale_evidence": []}
    elif checkpoint.get("content_sha256") != canonical_hash({k: v for k, v in checkpoint.items() if k != "content_sha256"}):
        return {"status": INVALID, "can_resume": False, "problems": [_p("BAD_CHECKPOINT", "content hash mismatch")],
                "warnings": [], "stale_evidence": []}
    else:
        bad = schema_problems(checkpoint)
        if bad:
            return {"status": INVALID, "can_resume": False,
                    "problems": [_p("BAD_CHECKPOINT", "checkpoint violates the checkpoint schema: " + "; ".join(bad[:6]))],
                    "warnings": [], "stale_evidence": []}
    now = repo_facts(repo)
    rec = checkpoint["repo"]
    if rec.get("root_commit") != now["root_commit"]:
        problems.append(_p("REPO_MISMATCH", "this repository's root commit differs from the checkpoint's"))
    elif rec.get("remote_sha256") != now["remote_sha256"]:
        problems.append(_p("REPO_MISMATCH", "origin remote differs from the checkpoint's"))
    elif rec.get("path_sha256") != now["path_sha256"]:
        warnings.append("repository path changed since the checkpoint (same root commit and remote)")
    if checkpoint["branch"] != now["branch"]:
        problems.append(_p("BRANCH_MISMATCH", f"checkpoint branch {checkpoint['branch']!r}, current {now['branch']!r}"))
    revalidate = False
    if checkpoint["current_sha"] != now["head"]:
        anc = git(["merge-base", "--is-ancestor", str(checkpoint["current_sha"]), str(now["head"])], now["top"], check=False)
        if anc.returncode == 0:
            revalidate = True
            warnings.append(f"HEAD advanced from {str(checkpoint['current_sha'])[:12]} to {str(now['head'])[:12]}: "
                            "evidence and reviews must be revalidated")
        else:
            problems.append(_p("SHA_MISMATCH", "checkpoint SHA is not an ancestor of HEAD (history rewritten or different repo state)"))
    recorded = {e["path"]: e for e in checkpoint.get("dirty", [])}
    cur = {e["path"]: e for e in dirty_paths(now["top"], int(cfg["max_dirty_paths"]))}
    extra = sorted(set(cur) - set(recorded))
    if extra and not allow_unrecorded_dirty:
        problems.append(_p("DIRTY_TREE", f"{len(extra)} uncommitted path(s) were not in the checkpoint: {extra[:10]}"))
    elif extra:
        warnings.append(f"{len(extra)} unrecorded dirty path(s) acknowledged by the caller")
    for path, e in recorded.items():
        if path in cur:
            h = _hash_file(now["top"], path) if "D" not in cur[path]["status"] else None
            if e.get("sha256") and h and h != e["sha256"]:
                problems.append(_p("DIRTY_CHANGED", f"{path} was modified after the checkpoint"))
        else:
            warnings.append(f"{path} was dirty at checkpoint time but is clean now")
    pl_rec = checkpoint.get("plan") or {}
    if plan is not None:
        if plan.get("id") != pl_rec.get("id"):
            problems.append(_p("PLAN_MISMATCH", "supplied plan id differs from the checkpoint's"))
        elif plan.get("revision") != pl_rec.get("revision"):
            problems.append(_p("STALE_REVISION", f"plan revision is {plan.get('revision')}, checkpoint recorded {pl_rec.get('revision')}"))
    stale: list[dict] = []
    for ev in checkpoint.get("evidence", []):
        why = None
        if evidence_store is None:
            why = "no evidence store supplied: cannot revalidate"
        elif not ev.get("ref"):
            why = "no evidence reference"
        else:
            try:
                obj = evidence_store.get(ev["ref"])
                if now["head"] != checkpoint["current_sha"] and isinstance(obj, dict) and obj.get("executed_sha") not in (None, now["head"]):
                    why = "evidence was produced for an earlier SHA than HEAD"
            except (OSError, ValueError):
                why = "evidence missing or fails hash verification"
        if why:
            stale.append({"task": ev["task"], "name": ev["name"], "reason": why})
    if stale:
        revalidate = True
    blocked = bool(problems)
    claimed = False
    if not blocked and claim:
        if state_root is None:
            raise CheckpointError("state_root is required to claim a resume")
        p = _claim_path(state_root, now["top"], checkpoint["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        stale_after = float(cfg.get("resume_claim_stale_seconds", 3600))
        for attempt in (0, 1):
            try:
                fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {time.time()}".encode())
                os.close(fd)
                claimed = True
                break
            except FileExistsError:
                try:
                    old = time.time() - p.stat().st_mtime > stale_after
                except OSError:
                    old = False
                if attempt == 0 and old:
                    try:
                        p.unlink()
                    except OSError:
                        pass
                    continue
                problems.append(_p("DUPLICATE_RESUME", "this checkpoint is already being resumed"))
                blocked = True
                break
    status = BLOCKED if blocked else (REVALIDATE if revalidate else OK)
    return {"status": status, "can_resume": status in (OK, REVALIDATE), "problems": problems, "warnings": warnings,
            "stale_evidence": stale, "claimed": claimed, "next_action": checkpoint.get("next_action"),
            "pending_tasks": (pl_rec.get("tasks") or {}).get("pending", []) + (pl_rec.get("tasks") or {}).get("blocked", []),
            "gates": checkpoint.get("gates", {}), "worktrees": checkpoint.get("worktrees", []),
            "reviewer_obligations": checkpoint.get("reviewer_obligations", []),
            "decisions": checkpoint.get("decisions", [])}
