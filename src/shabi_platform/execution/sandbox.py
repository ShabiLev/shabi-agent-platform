"""Isolated working copy of a target repository.

A tool-owned ``git clone --local --no-hardlinks`` of the user's repo is created
under a tool-owned directory. The user's working tree is only ever READ (to
learn HEAD and cleanliness). Cleanup deletes only a directory that carries this
tool's ownership marker with the matching token, whose parent is the sandbox
base directory and whose name is a generated run id; it never follows links.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
from pathlib import Path

from . import keys
from .gitsafe import HostileRepoError, git_env, hardened_argv, refuse_hostile, scan_git_config

MARKER_NAME = ".shabi-sandbox-owner.json"
MARKER_MAGIC = "shabi-sandbox-v1"
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{3,80}\Z")
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?\Z")
SANDBOX_IDENT = ["-c", "user.name=shabi-sandbox", "-c", "user.email=sandbox@shabi.invalid",
                 "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false"]


class SandboxError(RuntimeError):
    pass


def git(args: list[str], cwd: str | os.PathLike, *, timeout: float = 120, check: bool = True,
        ident: bool = False) -> subprocess.CompletedProcess:
    """Run git with the hardened configuration (see gitsafe) and a scrubbed environment."""
    try:
        # the git executable is pinned (absolute path, never from the repo / cwd) and the env PATH is minimal
        argv = hardened_argv(args, SANDBOX_IDENT if ident else None, forbid=[cwd])
        cp = subprocess.run(argv, cwd=str(cwd), env=git_env([argv[0]]), capture_output=True, timeout=timeout, shell=False,
                            stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired, HostileRepoError) as exc:
        raise SandboxError(f"git {args[:1]} failed: {exc}") from exc
    if check and cp.returncode != 0:
        raise SandboxError(f"git {' '.join(args[:2])} failed ({cp.returncode}): {cp.stderr.decode('utf-8', 'replace').strip()[:400]}")
    return cp


def _out(cp) -> str:
    return cp.stdout.decode("utf-8", "replace").strip()


def _is_link(p: str) -> bool:
    if os.path.islink(p):
        return True
    junction = getattr(os.path, "isjunction", None)  # Python 3.12+
    return bool(junction(p)) if junction else False


def _rmtree_onerror(func, path, exc_info):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def inspect_repo(repo: str | os.PathLike) -> dict:
    """Read-only facts about the user's repo: top-level, HEAD sha, dirtiness."""
    repo = os.path.realpath(str(repo))
    if not os.path.isdir(repo):
        raise SandboxError(f"repo is not a directory: {repo}")
    try:  # parse .git/config WITHOUT git; refuse repos whose config makes git run code (filter.*, fsmonitor...)
        refuse_hostile(repo)
    except HostileRepoError as exc:
        raise SandboxError(str(exc)) from exc
    top = os.path.realpath(_out(git(["rev-parse", "--show-toplevel"], repo)))
    head = _out(git(["rev-parse", "HEAD"], repo))
    dirty = bool(_out(git(["status", "--porcelain", "--no-renames", "--untracked-files=normal"], repo)))
    return {"top": top, "head": head, "dirty": dirty}


class Sandbox:
    def __init__(self, run_dir: str, work_dir: str, base_sha: str, token: str, source: str, ignored: list[str]):
        self.run_dir = run_dir
        self.work_dir = work_dir
        self.base_sha = base_sha
        self.token = token
        self.source = source
        self._ignored = ignored

    # ------------------------------------------------------------- create
    @classmethod
    def create(cls, repo: str | os.PathLike, base_dir: str | os.PathLike, run_id: str, *,
               expected_base_sha: str | None = None, require_clean_source: bool = True,
               ignored_artifacts: list[str] | None = None) -> "Sandbox":
        if not _RUN_ID.match(run_id):
            raise SandboxError(f"invalid run id {run_id!r}")
        info = inspect_repo(repo)
        base_dir = os.path.realpath(str(base_dir))
        if base_dir == info["top"] or _inside(base_dir, info["top"]):
            raise SandboxError("sandbox directory must live outside the target repository")
        if require_clean_source and info["dirty"]:
            raise SandboxError("source repository has uncommitted changes; commit/stash them or allow a dirty source")
        if expected_base_sha and not info["head"].startswith(expected_base_sha.lower()):
            raise SandboxError(f"base SHA mismatch: repo HEAD is {info['head']}, expected {expected_base_sha}")
        run_dir = os.path.join(base_dir, run_id)
        if os.path.lexists(run_dir):
            raise SandboxError(f"sandbox run directory already exists: {run_dir}")
        os.makedirs(base_dir, exist_ok=True)
        os.mkdir(run_dir)
        token = secrets.token_hex(16)
        # The marker is written FIRST: anything we create below is provably ours.
        marker = keys.sign_record("sandbox", {"magic": MARKER_MAGIC, "run_id": run_id, "token": token,
                                              "created": time.time(), "pid": os.getpid(), "source": info["top"],
                                              "base_sha": info["head"]})
        with open(os.path.join(run_dir, MARKER_NAME), "w", encoding="utf-8") as fh:
            json.dump(marker, fh)
        work = os.path.join(run_dir, "work")
        sb = cls(run_dir, work, info["head"], token, info["top"], list(ignored_artifacts or []))
        try:
            git(["-c", "core.autocrlf=false", "clone", "--local", "--no-hardlinks", "--quiet", info["top"], work],
                run_dir, timeout=300)
            git(["checkout", "--detach", "--quiet", info["head"]], work)
            exclude = os.path.join(work, ".git", "info", "exclude")
            os.makedirs(os.path.dirname(exclude), exist_ok=True)
            with open(exclude, "a", encoding="utf-8") as fh:
                fh.write("\n" + "\n".join(sb._ignored) + "\n")
            sb.verify_clean_base()
        except BaseException:
            sb.cleanup()
            raise
        return sb

    @classmethod
    def reopen(cls, run_dir: str | os.PathLike, base_dir: str | os.PathLike, *,
               ignored_artifacts: list[str] | None = None) -> "Sandbox":
        """Re-attach to a sandbox created by an earlier (possibly crashed) run."""
        run_dir = os.path.realpath(str(run_dir))
        marker = _read_marker(run_dir, base_dir)
        work = os.path.join(run_dir, "work")
        if not os.path.isdir(os.path.join(work, ".git")):
            raise SandboxError("sandbox work directory is missing")
        sb = cls(run_dir, work, marker["base_sha"], marker["token"], marker["source"], list(ignored_artifacts or []))
        sb.verify_integrity()
        return sb

    # -------------------------------------------------------------- state
    def head_sha(self) -> str:
        return _out(git(["rev-parse", "HEAD"], self.work_dir))

    def is_dirty(self) -> bool:
        return bool(_out(git(["status", "--porcelain", "--untracked-files=all"], self.work_dir)))

    def verify_integrity(self) -> None:
        """Run on re-attach: the base SHA must still be an ancestor of HEAD, and the clone's own
        config/hooks must not have been tampered with (no fsmonitor/hooksPath/filter/alias/include,
        no non-sample hook files)."""
        cp = git(["merge-base", "--is-ancestor", self.base_sha, "HEAD"], self.work_dir, check=False)
        if cp.returncode != 0:
            raise SandboxError("sandbox HEAD no longer descends from the recorded base SHA")
        bad = scan_git_config(self.work_dir)  # git itself parses the config; deny-by-default allowlist
        if bad:
            raise SandboxError(f"sandbox git config contains a disallowed setting: {bad[:3]}")
        hooks = os.path.join(self.work_dir, ".git", "hooks")
        if os.path.isdir(hooks) and any(not n.endswith(".sample") for n in os.listdir(hooks)):
            raise SandboxError("sandbox contains a git hook; refusing to re-attach")

    def tree_hash(self) -> str:
        """Tree hash of the BASE commit this sandbox was created from (what the operator trusted)."""
        return _out(git(["rev-parse", f"{self.base_sha}^{{tree}}"], self.work_dir))

    def verify_clean_base(self) -> None:
        if self.head_sha() != self.base_sha:
            raise SandboxError("sandbox HEAD does not match the recorded base SHA")
        if self.is_dirty():
            raise SandboxError("sandbox is not clean at the base SHA")

    def snapshot(self, message: str = "shabi sandbox snapshot") -> str:
        """Commit the sandbox's current state (SANDBOX clone only) and return the
        resulting SHA; a clean tree returns the current HEAD unchanged."""
        if self.is_dirty():
            git(["add", "-A"], self.work_dir)
            git(["commit", "--no-verify", "--quiet", "-m", message], self.work_dir, ident=True)
        return self.head_sha()

    _GIT_WATCHED = ("config", "HEAD", "packed-refs")
    _GIT_WATCHED_DIRS = ("hooks", "info", "refs")

    def fs_manifest(self) -> dict[str, tuple[int, int]]:
        """(size, mtime_ns) of every file in the work tree INCLUDING ignored and hidden files, plus the
        security-relevant part of .git (config, hooks, info, refs, HEAD); excludes .git/index and objects
        (git itself updates those when the sandbox is snapshotted)."""
        out: dict[str, tuple[int, int]] = {}
        root = self.work_dir
        for base, dirs, files in os.walk(root, followlinks=False):
            rel_base = os.path.relpath(base, root)
            if rel_base == ".":
                dirs[:] = [d for d in dirs]
            if rel_base == ".git":
                dirs[:] = [d for d in dirs if d in self._GIT_WATCHED_DIRS]
                files = [f for f in files if f in self._GIT_WATCHED]
            for name in files:
                p = os.path.join(base, name)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                rel = os.path.relpath(p, root).replace("\\", "/")
                if rel.startswith(".git/"):  # watched .git files are compared by CONTENT HASH, not mtime
                    try:
                        with open(p, "rb") as fh:
                            out[rel] = (st.st_size, hashlib.sha256(fh.read()).hexdigest())
                    except OSError:
                        out[rel] = (st.st_size, "unreadable")
                else:
                    out[rel] = (st.st_size, st.st_mtime_ns)
            for name in list(dirs):  # empty directories / links are changes too
                p = os.path.join(base, name)
                if os.path.islink(p):
                    out[os.path.relpath(p, root).replace("\\", "/") + "/"] = (0, 0)
        return out

    @staticmethod
    def tree_manifest(root: str, *, skip_top: tuple[str, ...] = ()) -> dict[str, tuple[int, int]]:
        """Best-effort (size, mtime_ns) manifest of a directory tree outside the work tree (run directory,
        state directory) so writes there during a command can be noticed."""
        out: dict[str, tuple[int, int]] = {}
        for base, dirs, files in os.walk(root, followlinks=False):
            if os.path.abspath(base) == os.path.abspath(root):
                dirs[:] = [d for d in dirs if d not in skip_top]
                files = [f for f in files if f not in skip_top]
            for name in files:
                p = os.path.join(base, name)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                out[os.path.relpath(p, root).replace("\\", "/")] = (st.st_size, st.st_mtime_ns)
        return out

    @staticmethod
    def manifest_diff(before: dict, after: dict) -> list[str]:
        return sorted({k for k in set(before) | set(after) if before.get(k) != after.get(k)})

    def reset_to(self, sha: str) -> None:
        """Discard edits/commits made in this tool-owned clone back to ``sha``."""
        if not _SHA.match(sha):
            raise SandboxError("invalid sha")
        git(["reset", "--hard", "--quiet", sha], self.work_dir)
        git(["clean", "-fdxq"], self.work_dir)  # -x: IGNORED files (pyc, caches, planted files) must not survive an attempt

    def changed_files(self) -> list[str]:
        """Paths that differ from the base SHA (committed, staged, unstaged, untracked)."""
        names: set[str] = set()
        cp = git(["diff", "--name-only", "-z", self.base_sha], self.work_dir)
        names.update(p for p in cp.stdout.decode("utf-8", "replace").split("\0") if p)
        cp = git(["ls-files", "--others", "--exclude-standard", "-z"], self.work_dir)
        names.update(p for p in cp.stdout.decode("utf-8", "replace").split("\0") if p)
        return sorted(names)

    def diff_patch(self) -> bytes:
        self.snapshot()
        return git(["diff", "--binary", self.base_sha, "HEAD"], self.work_dir).stdout

    # ------------------------------------------------------------ cleanup
    def cleanup(self) -> bool:
        """Delete this sandbox if (and only if) it is provably tool-owned."""
        base_dir = os.path.dirname(self.run_dir)
        try:
            marker = _read_marker(self.run_dir, base_dir)
        except SandboxError:
            return False
        if marker["token"] != self.token:
            return False
        for attempt in range(4):  # a just-killed process may hold files for a moment (Windows)
            shutil.rmtree(self.run_dir, onerror=_rmtree_onerror)
            if not os.path.exists(self.run_dir):
                return True
            time.sleep(0.3 * (attempt + 1))
        return False


def _inside(child: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(child), os.path.normcase(parent)]) == os.path.normcase(parent)
    except ValueError:
        return False


def _read_marker(run_dir: str, base_dir: str | os.PathLike) -> dict:
    run_dir_abs = os.path.abspath(str(run_dir))
    if not os.path.isdir(run_dir_abs) or _is_link(run_dir_abs):
        raise SandboxError("sandbox directory missing or is a link")
    base_real = os.path.realpath(str(base_dir))
    if os.path.normcase(os.path.realpath(os.path.dirname(run_dir_abs))) != os.path.normcase(base_real):
        raise SandboxError("sandbox is not a direct child of the sandbox base directory")
    name = os.path.basename(run_dir_abs)
    if not _RUN_ID.match(name):
        raise SandboxError("directory name is not a generated run id")
    mpath = os.path.join(run_dir_abs, MARKER_NAME)
    try:
        with open(mpath, "r", encoding="utf-8") as fh:
            marker = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SandboxError(f"ownership marker missing or unreadable: {exc}") from exc
    if not keys.verify_record("sandbox", marker):
        raise SandboxError("ownership marker signature invalid (forged or edited)")
    if (not isinstance(marker, dict) or marker.get("magic") != MARKER_MAGIC or marker.get("run_id") != name
            or not isinstance(marker.get("token"), str) or not _SHA.match(str(marker.get("base_sha", "")))):
        raise SandboxError("ownership marker invalid")
    return marker
