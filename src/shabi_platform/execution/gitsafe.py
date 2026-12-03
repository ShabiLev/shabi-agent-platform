"""Hardened git invocation shared by the sandbox, the source-repo probe and the boundary.

A hostile repository can carry configuration that makes ordinary git commands execute code
(``core.fsmonitor``, ``core.hooksPath``, ``filter.*`` clean/smudge drivers selected by a tracked
``.gitattributes``, diff textconv/external, pagers, aliases, credential helpers ...). ``-c`` overrides cannot
enumerate the dynamic keys, and a hand-written config parser is evadable (one-line sections, dotted legacy
subsections ...), so:

1. ``scan_repo`` asks GIT ITSELF to parse each local config file WITHOUT executing anything
   (``git config --list --file <cfg> --show-origin -z``, run outside any repository with the hardened
   environment) and applies a DENY-BY-DEFAULT ALLOWLIST of benign keys; anything else refuses the repo;
2. attribute sources (``.git/info/attributes`` and every ``.gitattributes``: tracked at HEAD and in the work tree)
   that declare ``filter=`` / ``diff=`` / ``merge=`` drivers refuse the repo even though a driver also needs config;
3. every git call overrides known-dangerous keys on the command line, neutralises attribute sources
   (``core.attributesFile``, ``GIT_ATTR_NOSYSTEM``), passes ``--no-optional-locks`` and runs with a scrubbed
   environment that ignores system/global config;
4. the git executable itself is PINNED to an absolute path found only in absolute, non-relative PATH entries that
   are outside the current directory and outside the repository being inspected.
"""
from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NULL_DEVICE = os.devnull
HARDEN_ARGS = ["--no-optional-locks",
               "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={NULL_DEVICE}", "-c", "protocol.ext.allow=never",
               "-c", f"core.attributesFile={NULL_DEVICE}", "-c", "diff.external=", "-c", "core.pager=cat",
               "-c", "core.sshCommand=", "-c", "core.gitProxy=", "-c", "core.askPass=", "-c", "core.editor=true",
               "-c", "diff.renames=false", "-c", "status.renames=false", "-c", "gc.auto=0"]
_ENV_ALLOW = ("SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "PATHEXT")


class HostileRepoError(RuntimeError):
    """The repository's own git configuration can make git execute code; it is refused."""


# ------------------------------------------------------------ pinned executables
def _is_inside(child: str, parent: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(child), os.path.normcase(parent)]) == os.path.normcase(parent)
    except ValueError:
        return False


def pinned_exe(name: str, forbid: list | None = None, path: str | None = None) -> str | None:
    """Absolute path of ``name`` found ONLY in absolute PATH entries; relative/empty entries, the current directory
    and anything inside a ``forbid`` tree (the repo / sandbox) are skipped, so a planted ``git`` is never chosen."""
    return _pinned(name, tuple(os.path.realpath(str(f)) for f in (forbid or [])), os.path.realpath(os.getcwd()),
                   path if path is not None else os.environ.get("PATH", ""), os.environ.get("PATHEXT", ".EXE;.CMD;.BAT"))


@functools.lru_cache(maxsize=256)
def _pinned(name: str, forbid: tuple, cwd: str, path: str, pathext: str) -> str | None:
    forbidden = list(forbid) + [cwd]
    if os.name != "nt":
        exts = [""]
    else:
        # Windows: prefer PATHEXT-suffixed matches. An extensionless file beside `<name>.cmd` (npm's POSIX shim) cannot
        # be launched by CreateProcess (WinError 193); a bare name is accepted only if it already carries an extension.
        suffixes = [e.lower() for e in pathext.split(os.pathsep) if e]
        exts = suffixes + ([""] if name.lower().endswith(tuple(suffixes)) else [])
    for entry in path.split(os.pathsep):
        if not entry or not os.path.isabs(entry):
            continue
        real = os.path.realpath(entry)
        if any(_is_inside(real, f) for f in forbidden):
            continue
        for ext in exts:
            cand = os.path.join(real, name + ext)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return os.path.realpath(cand)
    return None


def system_dirs() -> list[str]:
    if os.name == "nt":
        root = os.environ.get("SYSTEMROOT") or r"C:\Windows"
        return [os.path.join(root, "System32"), root]
    return ["/usr/bin", "/bin"]


def child_path(exes: list[str]) -> str:
    """PATH for a child process: ONLY the directories of the pinned executables plus the system directories.
    The caller's PATH is never passed wholesale."""
    dirs: list[str] = []
    for e in exes:
        d = os.path.dirname(e)
        if d and d not in dirs:
            dirs.append(d)
    for d in system_dirs():
        if d not in dirs and os.path.isdir(d):
            dirs.append(d)
    return os.pathsep.join(dirs)


def git_exe(forbid: list | None = None) -> str:
    found = pinned_exe("git", forbid)
    if not found:
        raise HostileRepoError("no trustworthy git executable found on an absolute PATH entry")
    return found


def git_env(exes: list[str] | None = None) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_ALLOW if k in os.environ}
    env["PATH"] = child_path(exes if exes is not None else [git_exe()])
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": NULL_DEVICE, "GIT_TERMINAL_PROMPT": "0",
                "GIT_OPTIONAL_LOCKS": "0", "GIT_ATTR_NOSYSTEM": "1"})
    return env


def hardened_argv(args: list[str], extra_config: list[str] | None = None, forbid: list | None = None) -> list[str]:
    return [git_exe(forbid)] + HARDEN_ARGS + list(extra_config or []) + list(args)


# ----------------------------------------------------------- config allowlist
def find_git_dir(path) -> Path | None:
    """Locate the git dir of ``path`` (or an ancestor) WITHOUT running git. Follows a ``.git`` gitfile once."""
    p = Path(os.path.realpath(str(path)))
    for cand in [p, *p.parents]:
        g = cand / ".git"
        if g.is_dir():
            return g
        if g.is_file():
            try:
                first = g.read_text(encoding="utf-8", errors="replace").splitlines()[0]
            except (OSError, IndexError):
                return None
            if first.startswith("gitdir:"):
                target = Path(first.split(":", 1)[1].strip())
                return Path(os.path.realpath(str(target if target.is_absolute() else cand / target)))
            return None
    return None


def common_git_dir(git_dir: Path) -> Path:
    cd = git_dir / "commondir"
    if cd.is_file():
        try:
            return Path(os.path.realpath(str(git_dir / cd.read_text(encoding="utf-8").strip())))
        except OSError:
            pass
    return git_dir


def config_files(git_dir: Path) -> list[Path]:
    common = common_git_dir(git_dir)
    out = []
    for f in (common / "config", git_dir / "config", git_dir / "config.worktree", common / "config.worktree"):
        if f.is_file() and f not in out:
            out.append(f)
    return out


def _entries(cfg: Path) -> list[tuple[str, str | None]]:
    """Entries as parsed by git itself (no repo discovery, no includes followed, nothing executed)."""
    cp = subprocess.run([git_exe(), "config", "--list", "--file", str(cfg), "--show-origin", "-z"],
                        cwd=tempfile.gettempdir(), env=git_env(), capture_output=True, timeout=30, shell=False,
                        stdin=subprocess.DEVNULL)
    if cp.returncode != 0:
        raise HostileRepoError(f"git could not parse {cfg.name}: {cp.stderr.decode('utf-8', 'replace').strip()[:160]}")
    parts = cp.stdout.split(b"\0")
    out: list[tuple[str, str | None]] = []
    for i in range(1, len(parts), 2):  # parts alternate: origin, "key\nvalue"
        kv = parts[i].decode("utf-8", "replace")
        key, nl, value = kv.partition("\n")
        out.append((key, value if nl else None))
    return out


_SIMPLE = re.compile(r"[A-Za-z0-9_.,/+*:^@%=-]*\Z")
_REFSPEC = re.compile(r"\+?[A-Za-z0-9_./*:^-]+\Z")
_COLOR = re.compile(r"[A-Za-z0-9 _.,#-]*\Z")
_FALSY = {"false", "no", "off", "0"}
_BOOL = {"true", "false", "yes", "no", "on", "off", "0", "1"}
_CORE_BENIGN = {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "symlinks", "ignorecase",
                "precomposeunicode", "longpaths"}
_CORE_VALUES = _BOOL | {"", "2", "always"}


def _url_ok(v: str | None) -> bool:
    if not v or v.startswith("-") or "\n" in v or "\0" in v or "::" in v:
        return False
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*)://", v)
    if m:
        return m.group(1).lower() in ("https", "ssh", "git", "file")
    if re.match(r"[A-Za-z]:[\\/]", v):  # Windows drive path
        return True
    if re.fullmatch(r"(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9.-]+:(?!:)\S*", v):  # scp-like  user@host:path
        return True
    return not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", v)  # plain local path (no scheme)


def entry_problem(key: str, value: str | None) -> str | None:
    """None if the config entry is on the benign ALLOWLIST, else the reason. Deny by default."""
    first = key.split(".", 1)[0].lower()
    last = key.rsplit(".", 1)[-1].lower()
    mid = key.split(".", 1)[1].rsplit(".", 1)[0] if key.count(".") >= 2 else None
    v = value if value is not None else ""
    if first == "core" and mid is None:
        if last in _CORE_BENIGN and v.lower() in _CORE_VALUES:
            return None
        if last == "autocrlf" and v.lower() in ("false", "input", "true"):
            return None
    elif first == "remote" and mid:
        if last in ("url", "pushurl") and _url_ok(value):
            return None
        if last == "fetch" and _REFSPEC.match(v):
            return None
    elif first == "branch" and mid:
        if last in ("remote", "merge", "rebase", "vscode-merge-base") and _SIMPLE.match(v):
            return None
    elif first == "user" and mid is None and last in ("name", "email") and "\n" not in v and "\0" not in v:
        return None
    elif first == "init" and mid is None and last == "defaultbranch" and _SIMPLE.match(v):
        return None
    elif first in ("gc", "pack", "fetch", "pull", "push") and _SIMPLE.match(v):
        return None
    elif first == "advice" and v.lower() in _BOOL:
        return None
    elif first == "color" and _COLOR.match(v):
        return None
    elif first in ("commit", "tag") and mid is None and last == "gpgsign" and v.lower() in _FALSY:
        return None
    elif first == "extensions" and mid is None and last in ("worktreeconfig", "objectformat") and _SIMPLE.match(v):
        return None
    return f"{key.lower() if mid is None else key}: not on the benign-config allowlist"


def scan_git_config(repo) -> list[str]:
    """Config entries (parsed by git) that are NOT on the allowlist. Empty list == nothing dangerous found."""
    gd = find_git_dir(repo)
    if gd is None:
        return []
    found: list[str] = []
    for f in config_files(gd):
        try:
            for key, value in _entries(f):
                why = entry_problem(key, value)
                if why:
                    found.append(why)
        except HostileRepoError as exc:
            found.append(str(exc))
    return sorted(set(found))


# ------------------------------------------------------------- attribute drivers
_DRIVER = re.compile(r"(?:^|\s)(filter|diff|merge)=\S+")
MAX_ATTR_FILES = 20000


def _attr_problem(text: str, where: str) -> str | None:
    for line in text.splitlines():
        body = line.split("#", 1)[0] if not line.lstrip().startswith("[attr]") else line
        m = _DRIVER.search(body)
        if m:
            return f"{where}: declares a {m.group(1)}= driver ({m.group(0).strip()})"
    return None


def scan_attributes(repo, git_dir: Path) -> list[str]:
    """Refuse repos that declare filter/diff/merge drivers in ANY attribute source. (Run only after the config
    scan passed, because it invokes git for ls-tree/cat-file.)"""
    problems: list[str] = []
    common = common_git_dir(git_dir)
    for f in {git_dir / "info" / "attributes", common / "info" / "attributes"}:
        if f.is_file():
            p = _attr_problem(f.read_text(encoding="utf-8", errors="replace"), ".git/info/attributes")
            if p:
                problems.append(p)
    top = os.path.dirname(str(common)) if common.name == ".git" else str(repo)
    seen = 0
    for base, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d != ".git"]
        seen += len(files)
        if seen > MAX_ATTR_FILES:
            problems.append("too many files to audit attributes safely")
            break
        if ".gitattributes" in files:
            p = os.path.join(base, ".gitattributes")
            try:
                problems_here = _attr_problem(Path(p).read_text(encoding="utf-8", errors="replace"), os.path.relpath(p, top))
            except OSError:
                problems_here = f"{p}: unreadable"
            if problems_here:
                problems.append(problems_here)
    env = git_env()
    try:
        ls = subprocess.run([git_exe()] + HARDEN_ARGS + ["ls-tree", "-r", "--name-only", "-z", "HEAD"], cwd=top, env=env,
                            capture_output=True, timeout=60, shell=False, stdin=subprocess.DEVNULL)
        if ls.returncode == 0:
            for name in ls.stdout.decode("utf-8", "replace").split("\0"):
                if name and os.path.basename(name) == ".gitattributes":
                    blob = subprocess.run([git_exe()] + HARDEN_ARGS + ["cat-file", "blob", f"HEAD:{name}"], cwd=top, env=env,
                                          capture_output=True, timeout=30, shell=False, stdin=subprocess.DEVNULL)
                    p = _attr_problem(blob.stdout.decode("utf-8", "replace"), f"HEAD:{name}")
                    if p:
                        problems.append(p)
    except (OSError, subprocess.TimeoutExpired):
        problems.append("could not audit tracked .gitattributes")
    return sorted(set(problems))


def scan_repo(repo) -> list[str]:
    gd = find_git_dir(repo)
    if gd is None:
        return []
    cfg = scan_git_config(repo)
    if cfg:
        return cfg
    return scan_attributes(repo, gd)


def refuse_hostile(repo) -> None:
    bad = scan_repo(repo)
    if bad:
        raise HostileRepoError("repository git config/attributes can make git execute code or are not on the benign "
                               "allowlist: " + "; ".join(bad) + "; refusing to run any git command against it")
