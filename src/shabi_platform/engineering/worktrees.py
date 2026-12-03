"""Safe Git worktree lifecycle (spec D4).

* Worktrees live under a tool-owned state directory OUTSIDE the repository tree, one
  ``manifests/<id>.json`` per worktree (the ownership marker: magic + secret token + path +
  task + owner + base SHA).
* Creation verifies the base SHA (and an optional origin ref), a clean source repo and a clean
  new worktree, enforces bounded concurrency and refuses (-> the caller SERIALIZES) a task whose
  allowed paths / declared artifacts, ports or databases overlap an active worktree.
* Removal only ever runs ``git worktree remove`` (never ``--force``) on a worktree that is
  provably tool-owned, listed by git, clean and whose commits are merged -- or explicitly
  retained/discarded by the caller. There is NO recursive delete in this module.
* Results leave a worktree only as a patch or a branch for normal reviewed Git operations;
  nothing here merges, pushes or touches a branch it did not create.
* Worktrees that git lists but the manifests do not know (the user's own) are classified
  FOREIGN and are never touched.
"""
from __future__ import annotations

import contextlib
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from .common import (EngineeringError, atomic_write_json, git, inside, is_link, load_config, out, read_json,
                     same_path, sha256_bytes)

MAGIC = "shabi-worktree-v1"
ACTIVE_STATES = ("creating", "active")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{3,80}\Z")
_SHA40 = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?\Z")


class WorktreeError(EngineeringError):
    pass


class WorktreeLimitError(WorktreeError):
    pass


class WorktreeConflictError(WorktreeError):
    def __init__(self, conflicts: list[dict]):
        super().__init__("task conflicts with active worktrees and must be serialized: "
                         + "; ".join(c["reason"] for c in conflicts))
        self.conflicts = conflicts


class WorktreeOwnershipError(WorktreeError):
    pass


class WorktreeDirtyError(WorktreeError):
    pass


class WorktreeUnmergedError(WorktreeError):
    pass


class WorktreeSourceError(WorktreeError):
    pass


# ----------------------------------------------------------------- overlap detection

def normalize_path(p: str) -> str:
    """Repo-relative, forward-slash, case-folded footprint; '' means the whole repo. Glob
    suffixes are cut back to the last literal directory (conservative)."""
    s = str(p).replace("\\", "/").strip()
    while s.startswith("./"):
        s = s[2:]
    s = s.strip("/")
    for i, ch in enumerate(s):
        if ch in "*?[":
            s = s[:i].rsplit("/", 1)[0] if "/" in s[:i] else ""
            break
    return "" if s in (".", "") else s.casefold()


def paths_overlap(a: str, b: str) -> bool:
    # Normalise defensively (idempotent on already-normalised footprints): raw "src/" vs "src/app/" or "SRC" vs
    # "src/app" must overlap, and the result must be symmetric.
    a, b = normalize_path(a), normalize_path(b)
    return a == "" or b == "" or a == b or a.startswith(b + "/") or b.startswith(a + "/")


def normalize_declarations(decl: Mapping[str, Any] | None, kinds: Iterable[str]) -> dict[str, list[str]]:
    kinds = list(kinds)
    result: dict[str, list[str]] = {}
    decl = decl or {}
    unknown = set(decl) - set(kinds)
    if unknown:
        raise WorktreeError(f"unknown conflict declaration kinds: {sorted(unknown)}")
    for k in kinds:
        vals = decl.get(k) or []
        if not isinstance(vals, (list, tuple)) or not all(
                isinstance(v, (str, int)) and not isinstance(v, bool) for v in vals):
            raise WorktreeError(f"declarations.{k} must be a list of strings/ints")
        result[k] = sorted({str(v).strip().casefold() for v in vals if str(v).strip()})
    return result


def detect_conflicts(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[dict]:
    """Conflicts between two footprints ``{id, paths:[normalized], declarations:{kind:[...]}}``."""
    found: list[dict] = []
    done = False
    for pa in a.get("paths") or []:
        if done:
            break
        for pb in b.get("paths") or []:
            if paths_overlap(pa, pb):
                found.append({"kind": "path", "a": a.get("id"), "b": b.get("id"),
                              "value": f"{pa or '<repo>'} ~ {pb or '<repo>'}",
                              "reason": f"{a.get('id')} and {b.get('id')} have overlapping allowed paths "
                                        f"({pa or '<repo>'} ~ {pb or '<repo>'})"})
                done = True
                break
    da, db = a.get("declarations") or {}, b.get("declarations") or {}
    for kind in sorted(set(da) & set(db)):
        for v in sorted(set(da[kind]) & set(db[kind])):
            found.append({"kind": kind, "a": a.get("id"), "b": b.get("id"), "value": v,
                          "reason": f"{a.get('id')} and {b.get('id')} both declare {kind[:-1]} {v!r}"})
    return found


DEFAULT_KINDS = ("artifacts", "ports", "databases")


def footprint(task: Mapping[str, Any], kinds: Iterable[str] = DEFAULT_KINDS) -> dict:
    """Conflict footprint of a task: allowed paths, plus declared and ``allowed_resources`` (db/port/artifact) names.
    A task with NO allowed paths has the WHOLE-REPO footprint (it is serialized against every other task that has
    any path) unless it is explicitly ``read_only: true``: only-resources or nothing declared is not a license to run
    in parallel with writers. Resource names are merged into the matching declaration kind."""
    from ..plan_lifecycle import RESOURCE_KINDS, normalize_resources
    kinds = list(kinds)
    paths = {normalize_path(p) for p in task.get("allowed_paths") or []}
    decl = normalize_declarations(task.get("conflict_declarations"), kinds)
    for kind, name in normalize_resources(task.get("allowed_resources")):
        bucket = RESOURCE_KINDS[kind]
        if bucket in decl:
            decl[bucket] = sorted(set(decl[bucket]) | {name})
    if not paths and task.get("read_only") is not True:
        paths = {""}  # whole repo
    return {"id": task.get("id"), "paths": sorted(paths), "declarations": decl, "read_only": task.get("read_only") is True}


def serialize_batches(tasks: list[Mapping[str, Any]], max_parallel: int,
                      kinds: Iterable[str] = DEFAULT_KINDS) -> list[list[str]]:
    """Greedy, deterministic grouping: tasks in a batch never conflict; batches run in sequence."""
    if max_parallel < 1:
        raise WorktreeError("max_parallel must be >= 1")
    fps = [footprint(t, kinds) for t in tasks]
    remaining = list(range(len(fps)))
    batches: list[list[str]] = []
    while remaining:
        chosen: list[int] = []
        for i in remaining:
            if len(chosen) >= max_parallel:
                break
            if all(not detect_conflicts(fps[i], fps[j]) for j in chosen):
                chosen.append(i)
        batches.append([str(fps[i]["id"]) for i in chosen])
        remaining = [i for i in remaining if i not in chosen]
    return batches


# ----------------------------------------------------------------- manager

def parse_worktree_list(text: str) -> list[dict]:
    entries: list[dict] = []
    cur: dict = {}
    for line in text.splitlines():
        if not line.strip():
            if cur:
                entries.append(cur)
                cur = {}
            continue
        key, _, val = line.partition(" ")
        cur[key] = val if val else True
    if cur:
        entries.append(cur)
    return entries


class WorktreeManager:
    def __init__(self, repo: str | os.PathLike, state_root: str | os.PathLike, *,
                 config: Mapping[str, Any] | None = None, adapter: str | None = None, adapter_root: str | os.PathLike | None = None):
        self.cfg = dict(config) if config is not None else load_config("worktrees.yaml")
        # Spec D4: the harness-native worktree mechanism is preferred ONLY when the adapter registry says VERIFIED with evidence
        # (native_worktrees.select_strategy). The selection is CONSUMED here: it is recorded in every manifest and a ``native``
        # selection fails closed in create() (Shabi has no adopt path for a harness-owned worktree) instead of being ignored.
        from .native_worktrees import select_strategy
        self.strategy = select_strategy(adapter, adapter_root) if adapter else {"strategy": "shabi", "adapter": None,
                                                                                 "reason": "no adapter named; Shabi worktree manager"}
        repo = os.path.realpath(str(repo))
        if not os.path.isdir(repo):
            raise WorktreeSourceError(f"repo is not a directory: {repo}")
        self.top = os.path.realpath(out(git(["rev-parse", "--show-toplevel"], repo)))
        state_root = os.path.realpath(str(state_root))
        if inside(state_root, self.top) or inside(self.top, state_root):
            raise WorktreeSourceError("worktree state must live OUTSIDE the repository tree (and not contain it)")
        self.repo_key = sha256_bytes(os.path.normcase(self.top).encode("utf-8"))[:12]
        self.base = os.path.join(state_root, self.repo_key)
        self.manifests_dir = os.path.join(self.base, "manifests")
        self.worktrees_dir = os.path.join(self.base, "worktrees")
        self.lock_path = os.path.join(self.base, "manifests.lock")
        self.kinds = list(self.cfg.get("conflict_kinds") or [])
        self.timeout = float(self.cfg.get("git_timeout_seconds", 120))
        os.makedirs(self.manifests_dir, exist_ok=True)
        os.makedirs(self.worktrees_dir, exist_ok=True)
        if is_link(self.worktrees_dir) or is_link(self.manifests_dir):
            raise WorktreeSourceError("worktree state directories must not be links")

    # ---------------------------------------------------------------- locking
    @contextlib.contextmanager
    def _lock(self):
        wait = float(self.cfg.get("lock_wait_seconds", 30))
        stale = float(self.cfg.get("lock_stale_seconds", 120))
        deadline = time.monotonic() + wait
        nonce = secrets.token_hex(8)
        fd = None
        while True:
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {nonce}".encode("ascii"))
                break
            except (FileExistsError, PermissionError):
                # Waiters only stat() the lock while it is fresh: opening it for reading on every poll
                # can block the holder's delete on Windows (sharing violation) and leak the lock.
                try:
                    age = time.time() - os.stat(self.lock_path).st_mtime
                except OSError:
                    age = 0.0
                if age > stale:
                    try:
                        seen = Path(self.lock_path).read_bytes()
                        if Path(self.lock_path).read_bytes() == seen:
                            os.unlink(self.lock_path)
                    except OSError:
                        pass
                    continue
                if time.monotonic() > deadline:
                    raise WorktreeError(f"manifest lock busy: {self.lock_path}")
                time.sleep(0.02)
        try:
            yield
        finally:
            os.close(fd)
            self._release_lock(nonce)

    def _release_lock(self, nonce: str) -> None:
        """Delete our own lock, retrying briefly: on Windows a concurrent reader can make the
        delete fail transiently, and silently swallowing that would leak the lock until it is
        declared stale. A lock that is not ours (different nonce) is never deleted."""
        deadline = time.monotonic() + 10.0
        while True:
            try:
                if not Path(self.lock_path).read_text(encoding="ascii").endswith(nonce):
                    return
                os.unlink(self.lock_path)
                return
            except FileNotFoundError:
                return
            except OSError:
                if time.monotonic() > deadline:
                    raise WorktreeError(f"could not release manifest lock: {self.lock_path}")
                time.sleep(0.02)

    # ---------------------------------------------------------------- manifests
    def _mpath(self, wid: str) -> str:
        if not _ID.match(wid):
            raise WorktreeError(f"invalid worktree id {wid!r}")
        return os.path.join(self.manifests_dir, wid + ".json")

    def _save(self, m: dict) -> None:
        m["updated"] = time.time()
        atomic_write_json(self._mpath(m["id"]), m)

    def _load_all(self) -> list[dict]:
        res = []
        for name in sorted(os.listdir(self.manifests_dir)):
            if not name.endswith(".json"):
                continue
            try:
                m = read_json(os.path.join(self.manifests_dir, name))
            except (OSError, ValueError):
                continue
            if isinstance(m, dict) and m.get("magic") == MAGIC and m.get("id") == name[:-5]:
                res.append(m)
        return res

    def get(self, wid: str) -> dict:
        try:
            m = read_json(self._mpath(wid))
        except (OSError, ValueError) as exc:
            raise WorktreeOwnershipError(f"no tool-owned manifest for {wid!r}") from exc
        self._check_owned(m, wid)
        return m

    def _check_owned(self, m: Any, wid: str) -> None:
        if not isinstance(m, dict) or m.get("magic") != MAGIC or m.get("id") != wid \
                or not isinstance(m.get("token"), str) or len(m["token"]) < 16:
            raise WorktreeOwnershipError("ownership manifest invalid")
        if not same_path(m.get("repo", ""), self.top):
            raise WorktreeOwnershipError("manifest belongs to a different repository")
        p = os.path.abspath(str(m.get("path")))
        if os.path.normcase(os.path.realpath(os.path.dirname(p))) != os.path.normcase(os.path.realpath(self.worktrees_dir)) \
                or os.path.basename(p) != wid:
            raise WorktreeOwnershipError("worktree path is not a direct child of the tool-owned worktree directory")
        if os.path.lexists(p) and is_link(p):
            raise WorktreeOwnershipError("worktree path is a link; refusing")

    # ---------------------------------------------------------------- git facts
    def _git(self, args, cwd=None, **kw):
        return git(args, cwd or self.top, timeout=self.timeout, **kw)

    def listed(self) -> list[dict]:
        return parse_worktree_list(out(self._git(["worktree", "list", "--porcelain"])))

    def _listed_entry(self, path: str) -> dict | None:
        for e in self.listed():
            if same_path(str(e.get("worktree")), path):
                return e
        return None

    def _resolve_commit(self, rev: str) -> str:
        cp = self._git(["rev-parse", "--verify", "--quiet", rev + "^{commit}"], check=False)
        sha = out(cp)
        if cp.returncode != 0 or not _SHA40.match(sha):
            raise WorktreeError(f"cannot resolve {rev!r} to a commit")
        return sha

    def _branch_tip(self, branch: str) -> str | None:
        cp = self._git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], check=False)
        return out(cp) if cp.returncode == 0 else None

    def _is_ancestor(self, a: str, b: str) -> bool:
        return self._git(["merge-base", "--is-ancestor", a, b], check=False).returncode == 0

    def _dirty(self, path: str) -> list[str]:
        txt = self._git(["status", "--porcelain", "--untracked-files=all"], cwd=path).stdout.decode("utf-8", "replace")
        return [ln for ln in txt.splitlines() if ln.strip()]

    def _unmerged(self, m: Mapping[str, Any]) -> bool:
        tip = self._branch_tip(m["branch"])
        if tip is None or tip == m["base_sha"]:
            return False
        return not self._is_ancestor(tip, "HEAD")

    # ---------------------------------------------------------------- create
    def active_manifests(self) -> list[dict]:
        return [m for m in self._load_all() if m.get("status") in ACTIVE_STATES]

    def check_conflicts(self, task_id: str, allowed_paths: Iterable[str] = (), declarations=None) -> list[dict]:
        fp = {"id": task_id, "paths": sorted({normalize_path(p) for p in allowed_paths}),
              "declarations": normalize_declarations(declarations, self.kinds)}
        res: list[dict] = []
        for m in self.active_manifests():
            res.extend(detect_conflicts(fp, {"id": m["task_id"], "paths": m.get("footprint_paths", []),
                                             "declarations": m.get("declarations", {})}))
        return res

    def create(self, task_id: str, owner: str, *, base_sha: str | None = None, allowed_paths: Iterable[str] = (),
               declarations: Mapping[str, Any] | None = None, origin_ref: str | None = None,
               allow_dirty_source: bool = False) -> dict:
        if not isinstance(task_id, str) or not task_id.strip():
            raise WorktreeError("task_id required")
        if not isinstance(owner, str) or not owner.strip():
            raise WorktreeError("owner required")
        if self.strategy["strategy"] != "shabi":
            raise WorktreeError(f"adapter {self.strategy.get('adapter')!r} selects the harness-native worktree strategy "
                                f"({self.strategy['reason']}); Shabi cannot adopt a harness-owned worktree, refusing to create "
                                "a second one behind its back")
        decl = normalize_declarations(declarations, self.kinds)
        paths = sorted({normalize_path(p) for p in allowed_paths})
        head = self._resolve_commit("HEAD")
        if self.cfg.get("require_clean_source", True) and not allow_dirty_source:
            dirty = out(self._git(["status", "--porcelain", "--untracked-files=normal"]))
            if dirty:
                raise WorktreeSourceError("source repository has uncommitted changes; commit/stash them first")
        base = self._resolve_commit(base_sha) if base_sha else head
        origin_sha = None
        if origin_ref:
            origin_sha = self._resolve_commit(origin_ref)
            if not self._is_ancestor(base, origin_sha):
                raise WorktreeError(f"base {base[:12]} is not reachable from {origin_ref} ({origin_sha[:12]})")
        with self._lock():
            active = self.active_manifests()
            limit = int(self.cfg.get("max_concurrent_worktrees", 4))
            if len(active) >= limit:
                raise WorktreeLimitError(f"max_concurrent_worktrees={limit} reached")
            conflicts = self.check_conflicts(task_id, paths, decl)
            if conflicts:
                raise WorktreeConflictError(conflicts)
            wid = self._new_id()
            path = os.path.join(os.path.realpath(self.worktrees_dir), wid)
            branch = f"{self.cfg.get('branch_prefix', 'shabi/wt')}/{wid}"
            m = {"magic": MAGIC, "id": wid, "token": secrets.token_hex(16), "task_id": task_id, "owner": owner,
                 "repo": self.top, "path": path, "branch": branch, "base_sha": base, "origin_ref": origin_ref,
                 "origin_sha": origin_sha, "source_head": head, "footprint_paths": paths, "declarations": decl,
                 "status": "creating", "created": time.time(), "pid": os.getpid(), "history": [],
                 "strategy": {"strategy": self.strategy["strategy"], "adapter": self.strategy.get("adapter"),
                              "reason": self.strategy["reason"]}}
            self._save(m)
            try:
                self._git(["worktree", "add", "-b", branch, path, base])
                if self._listed_entry(path) is None:
                    raise WorktreeError("git did not register the new worktree")
                if out(self._git(["rev-parse", "HEAD"], cwd=path)) != base:
                    raise WorktreeError("new worktree HEAD does not match the base SHA")
                if self._dirty(path):
                    raise WorktreeError("new worktree is not clean")
            except BaseException as exc:
                m["status"] = "failed-create"
                m["error"] = str(exc)[:300]
                self._save(m)
                self._cleanup_failed_create(m)
                raise
            m["status"] = "active"
            self._save(m)
        return m

    def _new_id(self) -> str:
        for _ in range(20):
            wid = f"{self.cfg.get('id_prefix', 'wt')}-{time.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}"
            if not os.path.lexists(self._mpath(wid)):
                return wid
        raise WorktreeError("could not allocate a unique worktree id")

    def _cleanup_failed_create(self, m: dict) -> None:
        """Undo only what THIS create made: a clean worktree at base and its untouched branch."""
        with contextlib.suppress(Exception):
            if os.path.isdir(m["path"]) and self._listed_entry(m["path"]) is not None and not self._dirty(m["path"]):
                self._git(["worktree", "remove", m["path"]], check=False)
            tip = self._branch_tip(m["branch"])
            if tip == m["base_sha"] and not os.path.exists(m["path"]):
                self._git(["branch", "-D", m["branch"]], check=False)

    # ---------------------------------------------------------------- work products
    def _require_live(self, m: Mapping[str, Any]) -> None:
        if m.get("status") in ("removed", "failed-create", "stale-closed") or not os.path.isdir(m["path"]):
            raise WorktreeError(f"worktree {m['id']} is not available (status {m.get('status')})")

    def commit_work(self, wid: str, message: str = "shabi worktree snapshot") -> str:
        m = self.get(wid)
        self._require_live(m)
        if self._dirty(m["path"]):
            self._git(["add", "-A"], cwd=m["path"])
            self._git(["commit", "--no-verify", "--quiet", "-m", message], cwd=m["path"], ident=True)
        return out(self._git(["rev-parse", "HEAD"], cwd=m["path"]))

    def export_patch(self, wid: str, out_path: str | os.PathLike | None = None) -> dict:
        """The worktree's committed result as a patch against its base. Never merges anything."""
        m = self.get(wid)
        head = self.commit_work(wid)
        patch = self._git(["diff", "--binary", m["base_sha"], head], cwd=m["path"]).stdout
        if out_path is not None:
            if inside(os.path.dirname(os.path.abspath(str(out_path))), self.top):
                raise WorktreeError("refusing to write a patch inside the repository tree")
            Path(out_path).write_bytes(patch)
        return {"id": wid, "branch": m["branch"], "base_sha": m["base_sha"], "head_sha": head,
                "patch_sha256": sha256_bytes(patch), "bytes": len(patch), "patch": patch}

    def changed_files(self, wid: str) -> list[str]:
        m = self.get(wid)
        self._require_live(m)
        head = out(self._git(["rev-parse", "HEAD"], cwd=m["path"]))
        names = set(p for p in self._git(["diff", "--name-only", "-z", m["base_sha"], head], cwd=m["path"])
                    .stdout.decode("utf-8", "replace").split("\0") if p)
        names.update(ln[3:] for ln in self._dirty(m["path"]))
        return sorted(names)

    # ---------------------------------------------------------------- state changes
    def set_status(self, wid: str, status: str, note: str = "") -> dict:
        with self._lock():
            m = self.get(wid)
            m["history"].append({"from": m["status"], "to": status, "ts": time.time(), "note": note[:200]})
            m["status"] = status
            self._save(m)
        return m

    def mark_done(self, wid: str) -> dict:
        return self.set_status(wid, "done", "work finished; worktree retained for review")

    def cancel(self, wid: str) -> dict:
        """Cooperative cancel: frees the concurrency slot, keeps the worktree and all work."""
        return self.set_status(wid, "cancelled", "cancelled; work retained")

    # ---------------------------------------------------------------- remove
    def remove(self, wid: str, *, retain_branch: bool = False, discard_unmerged: bool = False) -> dict:
        """Remove ONE tool-owned worktree. Refuses a dirty one; refuses unmerged commits unless the
        caller explicitly retains the branch (``retain_branch``) or discards (``discard_unmerged``)."""
        with self._lock():
            m = self.get(wid)
            if m.get("status") == "removed":
                return {"id": wid, "removed": False, "reason": "already removed"}
            report: dict[str, Any] = {"id": wid, "removed": False, "branch": m["branch"], "branch_retained": False}
            unmerged = self._unmerged(m)
            report["unmerged"] = unmerged
            if unmerged and not (retain_branch or discard_unmerged):
                raise WorktreeUnmergedError(
                    f"{wid} has commits that are not merged; retain the branch or discard explicitly")
            if os.path.lexists(m["path"]):
                if self._listed_entry(m["path"]) is None:
                    raise WorktreeOwnershipError("worktree path exists but git does not list it; refusing to touch it")
                dirty = self._dirty(m["path"])
                if dirty:
                    raise WorktreeDirtyError(f"{wid} has uncommitted/untracked changes ({len(dirty)}); retained")
                self._git(["worktree", "remove", m["path"]])
                report["leftover"] = os.path.lexists(m["path"])
            else:
                prunable = [e for e in self.listed() if e.get("prunable")]
                if prunable and all(same_path(str(e.get("worktree")), m["path"]) for e in prunable):
                    self._git(["worktree", "prune"])
                report["leftover"] = False
            tip = self._branch_tip(m["branch"])
            if tip is not None:
                if unmerged and retain_branch and not discard_unmerged:
                    report["branch_retained"] = True
                elif unmerged:
                    self._git(["branch", "-D", m["branch"]])
                elif self._git(["branch", "-d", m["branch"]], check=False).returncode != 0:
                    report["branch_retained"] = True
            m["history"].append({"from": m["status"], "to": "removed", "ts": time.time(), "note": "removed by tool"})
            m["status"] = "removed"
            m["branch_retained"] = report["branch_retained"]
            self._save(m)
            report["removed"] = not report["leftover"]
            return report

    # ---------------------------------------------------------------- status / stale / recovery
    def inspect(self) -> dict:
        """Compare ``git worktree list --porcelain`` with the manifests."""
        entries = self.listed()
        manifests = self._load_all()
        by_path = {os.path.normcase(os.path.realpath(m["path"])): m for m in manifests}
        owned, foreign = [], []
        for e in entries[1:]:  # first entry is the main worktree
            key = os.path.normcase(os.path.realpath(str(e.get("worktree"))))
            (owned if key in by_path else foreign).append(
                {"path": str(e.get("worktree")), "branch": e.get("branch"), "prunable": bool(e.get("prunable")),
                 "manifest": by_path.get(key, {}).get("id")})
        listed_keys = {os.path.normcase(os.path.realpath(str(e.get("worktree")))) for e in entries}
        stale = []
        for m in manifests:
            if m.get("status") in ACTIVE_STATES + ("cancelled", "done"):
                key = os.path.normcase(os.path.realpath(m["path"]))
                if key not in listed_keys or not os.path.isdir(m["path"]):
                    stale.append({"id": m["id"], "task_id": m["task_id"], "status": m["status"], "branch": m["branch"],
                                  "reason": "manifest is live but git no longer lists the worktree or the path is gone"})
        return {"owned": owned, "foreign": foreign, "stale": stale,
                "manifests": [{k: m[k] for k in ("id", "task_id", "owner", "status", "branch", "base_sha", "path")}
                              for m in manifests]}

    def recover(self) -> dict:
        """Crash/cancel recovery. Never deletes a dirty worktree or an unmerged branch."""
        actions: list[dict] = []
        creating_stale = float(self.cfg.get("creating_stale_seconds", 300))
        with self._lock():
            for m in self._load_all():
                st = m.get("status")
                if st not in ACTIVE_STATES + ("cancelled", "done"):
                    continue
                try:
                    self._check_owned(m, m["id"])
                except WorktreeOwnershipError as exc:
                    actions.append({"id": m["id"], "action": "skipped", "reason": str(exc)})
                    continue
                present = os.path.isdir(m["path"]) and self._listed_entry(m["path"]) is not None
                if st == "creating" and (time.time() - float(m.get("updated", 0))) < creating_stale:
                    actions.append({"id": m["id"], "action": "left", "reason": "create still within its grace period"})
                    continue
                if present:
                    dirty = self._dirty(m["path"])
                    if st == "creating":
                        m["status"] = "active"
                        self._save(m)
                    actions.append({"id": m["id"], "action": "retained", "dirty": bool(dirty),
                                    "unmerged": self._unmerged(m), "status": m["status"]})
                    continue
                tip = self._branch_tip(m["branch"])
                if tip is not None and tip != m["base_sha"]:
                    m["status"] = "orphaned-retained"
                    m["history"].append({"from": st, "to": "orphaned-retained", "ts": time.time(),
                                         "note": "worktree gone; branch with work retained"})
                    self._save(m)
                    actions.append({"id": m["id"], "action": "retained-branch", "branch": m["branch"], "tip": tip})
                    continue
                if tip == m["base_sha"]:
                    self._git(["branch", "-D", m["branch"]], check=False)
                m["status"] = "stale-closed" if st != "creating" else "failed-create"
                self._save(m)
                actions.append({"id": m["id"], "action": "closed-stale", "had_work": False})
        return {"actions": actions}
