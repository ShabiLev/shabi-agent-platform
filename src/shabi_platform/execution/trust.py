"""Operator trust and classification records for target repositories.

What a trust record is: the operator's ATTESTATION that the tests in one specific tree (identified by the HEAD tree
hash and the repository identity) may be run and their results believed. It is an HMAC-signed record in the per-user
key directory, created by ``trust.add`` / ``shabi trust add <repo>`` (an operator action), valid only for a clean work
tree, for a tree without symlink/submodule entries, and for a limited time.

What it is NOT: proof against tampering. The records and keys live in the operator's own profile; any code that runs as
that user (another repository, an agent's edits, a newly installed dependency) can read the key and forge a record,
evidence, or this tool. Trust is void if code you did not trust has run as you since it was created. Signatures
detect accidental or offline edits; they do not resist code running as your user.

The module also holds an operator classification FLOOR per repo (``set_classification``): the operator may set the
floor below the platform default; the repo and the plan may only raise above it.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from . import keys
from .gitsafe import HostileRepoError, refuse_hostile
from .sandbox import SandboxError, git, _out

DEFAULT_TTL_DAYS = 30
FILE_NAME = "trust.json"


class TrustError(ValueError):
    pass


def _path() -> Path:
    return keys.key_dir() / FILE_NAME


def _load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    from ..plan_lifecycle import atomic_write_json
    atomic_write_json(_path(), data)


def repo_identity(repo) -> dict:
    """{repo_id, tree, top}. Refuses a repo whose git config/attributes make git execute code.

    ``repo_id`` is sha256(remote URL + realpath of the git COMMON dir): the remote URL alone is attacker-settable
    (``git remote set-url``), so a different clone, or a clone with a spoofed ``remote.origin.url``, has a
    different identity and needs fresh operator trust; linked worktrees share the common dir and stay covered."""
    try:
        refuse_hostile(repo)
        top = os.path.realpath(_out(git(["rev-parse", "--show-toplevel"], repo)))
        tree = _out(git(["rev-parse", "HEAD^{tree}"], repo))
        special = [ln.split("\t", 1)[-1] for ln in _out(git(["ls-tree", "-r", "HEAD"], repo)).splitlines()
                   if ln.split(" ", 1)[0] in ("120000", "160000")]
        if special:
            raise SandboxError("tree contains symlink (120000) or submodule (160000) entries, which are not covered by "
                               f"a tree-hash attestation: {special[:3]}")
        remote = _out(git(["config", "--local", "--get", "remote.origin.url"], repo, check=False))
        common = _out(git(["rev-parse", "--git-common-dir"], repo))
        common = os.path.realpath(common if os.path.isabs(common) else os.path.join(str(repo), common))
    except (HostileRepoError, SandboxError) as exc:
        raise TrustError(str(exc)) from exc
    basis = remote + "|" + os.path.normcase(common)
    return {"repo_id": hashlib.sha256(basis.encode("utf-8")).hexdigest()[:32], "tree": tree, "top": top}


def _dirty(repo) -> list[str]:
    """Anything git sees as modified, untracked OR IGNORED (hardened git; ignored files can be code: a
    ``pytest.ini``, ``sitecustomize.py``, ``conftest.py`` listed in .gitignore)."""
    out = _out(git(["status", "--porcelain", "--ignored", "--untracked-files=all", "--no-renames"], repo))
    return [ln for ln in out.splitlines() if ln.strip()]


def max_ttl_days() -> float:
    try:
        from .provider import load_execution_config
        v = (load_execution_config().get("trust") or {}).get("max_ttl_days", 90)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < float("inf") else 90.0
    except Exception:
        return 90.0


def check_ttl(ttl_days) -> float:
    """A finite number with 0 < ttl <= max (config ``trust.max_ttl_days``, default 90); nan/inf/negative/bool refused."""
    import math
    cap = max_ttl_days()
    if isinstance(ttl_days, bool) or not isinstance(ttl_days, (int, float)) or not math.isfinite(ttl_days) \
            or not 0 < ttl_days <= cap:
        raise TrustError(f"ttl_days must be a finite number with 0 < ttl <= {cap:g}; got {ttl_days!r}")
    return float(ttl_days)


def _hidden_from_status(repo) -> list[str]:
    """Tracked files carrying the assume-unchanged (lowercase tag) or skip-worktree (S) bit: `git status` hides any
    modification of them, so a clean status would not prove the tree is what the operator reviewed."""
    out = _out(git(["ls-files", "-v"], repo))
    return [ln[2:] for ln in out.splitlines() if ln and (ln[0].islower() or ln[0] == "S")]


def add(repo, *, ttl_days: float = DEFAULT_TTL_DAYS) -> dict:
    """Operator action: attest this repository at its current HEAD tree. The working tree must be CLEAN including
    untracked and ignored files, and no tracked file may be hidden from git status by assume-unchanged/skip-worktree."""
    ttl_days = check_ttl(ttl_days)
    ident = repo_identity(repo)
    hidden = _hidden_from_status(repo)
    if hidden:
        raise TrustError("refusing to trust a repository with tracked files marked assume-unchanged/skip-worktree "
                         f"(git status would hide changes to them), e.g. {hidden[:3]}; "
                         "run `git update-index --no-assume-unchanged --no-skip-worktree <file>` first")
    dirty = _dirty(repo)
    if dirty:
        raise TrustError("refusing to trust a repository whose work tree is not clean (modified/untracked/IGNORED "
                         f"files present, e.g. {dirty[:3]}); commit or `git clean -fdx` first")
    rec = keys.sign_record("trust", {"repo_id": ident["repo_id"], "tree": ident["tree"], "top": ident["top"],
                                     "created": time.time(), "expires": time.time() + ttl_days * 86400})
    data = _load()
    data.setdefault("trust", {})[ident["repo_id"]] = rec
    _save(data)
    return rec


def remove(repo) -> bool:
    ident = repo_identity(repo)
    data = _load()
    gone = data.get("trust", {}).pop(ident["repo_id"], None) is not None
    if gone:
        _save(data)
    return gone


def is_trusted(repo) -> tuple[bool, str]:
    try:
        ident = repo_identity(repo)
    except TrustError as exc:
        return False, str(exc)
    rec = _load().get("trust", {}).get(ident["repo_id"])
    if not rec:
        return False, "no operator trust record for this repository"
    if not keys.verify_record("trust", rec) or rec.get("repo_id") != ident["repo_id"]:
        return False, "trust record signature invalid (tampered or forged)"
    if rec.get("tree") != ident["tree"]:
        return False, "repository tree changed since it was trusted; re-add with `shabi trust add`"
    if not isinstance(rec.get("expires"), (int, float)) or rec["expires"] < time.time():
        return False, "trust record expired"
    return True, "operator-trusted at the recorded tree hash"


def check(repo) -> dict:
    """{trusted, reason, tree}: ``tree`` is the tree hash the operator trusted (None when not trusted)."""
    ok, why = is_trusted(repo)
    return {"trusted": ok, "reason": why, "tree": repo_identity(repo)["tree"] if ok else None}


def list_records() -> list[dict]:
    out = []
    for rid, rec in sorted(_load().get("trust", {}).items()):
        out.append({"repo_id": rid, "tree": rec.get("tree"), "top": rec.get("top"),
                    "expires": rec.get("expires"), "signature_valid": keys.verify_record("trust", rec)})
    return out


# ------------------------------------------------------- classification floor
def set_classification(repo, level: str) -> dict:
    """OPERATOR action: set the classification floor for this repo (may be below the platform default)."""
    from ..governance import load_governance_config
    if str(level).upper() not in load_governance_config()["data_classification"]["order"]:
        raise TrustError(f"unknown classification {level!r}")
    ident = repo_identity(repo)
    rec = keys.sign_record("classification", {"repo_id": ident["repo_id"], "level": str(level).upper()})
    data = _load()
    data.setdefault("classification", {})[ident["repo_id"]] = rec
    _save(data)
    return rec


def operator_classification(repo) -> str | None:
    try:
        ident = repo_identity(repo)
    except TrustError:
        return None
    rec = _load().get("classification", {}).get(ident["repo_id"])
    if rec and keys.verify_record("classification", rec) and rec.get("repo_id") == ident["repo_id"]:
        return rec.get("level")
    return None
