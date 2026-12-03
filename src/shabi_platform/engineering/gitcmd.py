"""Command-text gates for git invocations (hook push/commit gates).

PUSH GATE = ALLOWLIST, FAIL CLOSED (round 8). Parsing a command line to find "the dangerous push" failed review twice
(regexes, then argv parsing). The push gate no longer tries to understand a command: it recognises the ONE simple form it
can verify and denies every other command that mentions git and a push-capable word (see ``assess_push``). This is a
best-effort speed bump for an agent's tool calls; the real control is server-side branch protection.

The structured parser below (``classify`` / ``git_subcommands``) is kept to detect other subcommands (``commit``) and to
resolve aliases for the push gate. Original notes follow.

Regexes over a command string are bypassable (``git -C . push --force``, ``git --git-dir=x push -f``,
``git -c x=y push -f``, ``git push origin +main``, quoted/escaped forms, wrappers such as ``env``/``sudo``/``bash -c``,
config aliases). This module tokenises with ``shlex`` (including operator splitting), strips env assignments and
wrappers, recurses into ``sh -c`` style strings, skips git GLOBAL options properly, resolves aliases (``-c alias.x=push``,
``GIT_CONFIG_*`` env, and an injected repo-config resolver) and classifies push arguments.

Fail closed: anything that cannot be resolved statically (unbalanced quotes, ``$``/backtick in the subcommand
position, unresolvable shell aliases) is reported as ``unresolved`` and callers treat it as a force push.
"""
from __future__ import annotations

import fnmatch
import os
import re
import shlex
import unicodedata
from typing import Any, Callable, Mapping

_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = {"env", "command", "builtin", "exec", "sudo", "doas", "nohup", "time", "nice", "timeout", "stdbuf", "setsid",
             "caffeinate", "ionice", "chronic", "unbuffer", "xargs"}
_WRAPPER_VALUE_FLAGS = {"-u", "-g", "-n", "-C", "-s", "-p", "-t", "-k", "-S", "-i", "-o", "-e", "-a", "-d", "-P", "-I"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "ash", "busybox"}
_WIN_SHELLS = {"cmd": ("/c", "/k", "/r"), "powershell": ("-command", "-c", "-encodedcommand"), "pwsh": ("-command", "-c", "-encodedcommand")}
_OPS = {";", "&&", "||", "|", "&", "|&", "(", ")", "\n", "{", "}", "!", "&;", ";;"}
# git GLOBAL options that take a separate value argument
_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source",
                      "--exec-path"}
_GLOBAL_FLAGS = {"-p", "--paginate", "-P", "--no-pager", "--bare", "--no-replace-objects", "--literal-pathspecs",
                 "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks", "--no-advice",
                 "--no-lazy-fetch"}
_BUILTIN = {"add", "am", "archive", "bisect", "blame", "branch", "bundle", "checkout", "cherry-pick", "clean", "clone", "commit",
            "config", "describe", "diff", "fetch", "format-patch", "gc", "grep", "init", "log", "ls-files", "ls-remote", "merge",
            "mv", "pull", "push", "rebase", "reflog", "remote", "reset", "restore", "revert", "rm", "show", "stash", "status",
            "submodule", "switch", "tag", "worktree", "rev-parse", "rev-list", "cat-file", "apply", "notes", "lfs", "help",
            "version", "maintenance", "sparse-checkout", "update-ref", "symbolic-ref", "hash-object", "read-tree", "write-tree"}


# Evaluation limits (round 11). Parsing cost grows faster than linearly with one huge token (a 1 MB token took ~80 s), so a command over
# the cap is NOT evaluated: when it mentions a destructive-capable tool it is reported (fail closed). Control characters (NUL, form
# feed, ...) make a command unparseable for the same reason. Nested shells (``sh -c`` x5) fail closed instead of being ignored.
MAX_COMMAND_CHARS = 32_768
MAX_SHELL_DEPTH = 4
_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TOOL_HINT = re.compile(r"(?<![a-z0-9_-])(?:git|rm|rmdir|rd|del|erase|remove-item|ri)(?![a-z0-9_-])")
_UNEVALUABLE = "command is too long, contains control characters, or nests shells too deeply to evaluate (fail closed)"


def _mentions_tool(cmd: str) -> bool:
    return bool(_TOOL_HINT.search(normalize_command(cmd)))


def _unevaluable(cmd: str) -> bool:
    """Over the length cap or containing control characters, AND mentioning git / a deletion tool: cannot be classified -> fail closed."""
    return isinstance(cmd, str) and (len(cmd) > MAX_COMMAND_CHARS or bool(_CTRL.search(cmd))) and _mentions_tool(cmd)


def _tokenize(cmd: str) -> list[str] | None:
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()\n")
        lex.whitespace_split = True
        lex.whitespace = " \t\r"
        return list(lex)
    except ValueError:
        return None


def split_simple_commands(cmd: str) -> list[list[str]] | None:
    """Simple commands (argv lists) of a shell command line; None when it cannot be tokenised."""
    toks = _tokenize(cmd)
    if toks is None:
        return None
    out: list[list[str]] = []
    cur: list[str] = []
    for t in toks:
        if t and set(t) <= set(";&|()\n") or t in _OPS:
            if cur:
                out.append(cur)
                cur = []
            continue
        if t in ("{", "}", "!", "then", "do", "else", "fi", "done") and not cur:
            continue
        cur.append(t)
    if cur:
        out.append(cur)
    return out


def _basename(tok: str) -> str:
    b = os.path.basename(tok.replace("\\", "/")).casefold()
    return b[:-4] if b.endswith(".exe") else b


def _strip_wrappers(argv: list[str], env: dict[str, str]) -> list[str]:
    i = 0
    while i < len(argv):
        t = argv[i]
        if _ENV_ASSIGN.match(t):
            k, _, v = t.partition("=")
            env[k] = v
            i += 1
            continue
        if _basename(t) in _WRAPPERS:
            name = _basename(t)
            i += 1
            while i < len(argv) and (argv[i].startswith("-") or _ENV_ASSIGN.match(argv[i])
                                     or (name in ("timeout", "nice") and re.fullmatch(r"\d+[smhd]?", argv[i]))):
                if _ENV_ASSIGN.match(argv[i]):
                    k, _, v = argv[i].partition("=")
                    env[k] = v
                    i += 1
                    continue
                flag = argv[i]
                i += 1
                if flag in _WRAPPER_VALUE_FLAGS and i < len(argv):
                    i += 1
            continue
        break
    return argv[i:]


def _alias_map(globals_c: list[str], env: Mapping[str, str]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for kv in globals_c:
        k, _, v = kv.partition("=")
        if k.casefold().startswith("alias."):
            aliases[k[6:].casefold()] = v
    params = env.get("GIT_CONFIG_PARAMETERS", "")
    for m in re.finditer(r"'alias\.([^'=]+)=?([^']*)'|'alias\.([^']+)'='([^']*)'", params):
        name = m.group(1) or m.group(3)
        val = m.group(2) if m.group(1) else m.group(4)
        aliases[name.casefold()] = val
    try:
        n = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
    except ValueError:
        n = 0
    for idx in range(max(0, min(n, 64))):
        key = env.get(f"GIT_CONFIG_KEY_{idx}", "")
        if key.casefold().startswith("alias."):
            aliases[key[6:].casefold()] = env.get(f"GIT_CONFIG_VALUE_{idx}", "")
    return aliases


def _git_invocation(argv: list[str], env: Mapping[str, str], alias_resolver, depth: int) -> dict | None:
    """Parse one simple command that starts with git. Returns {sub, args, unresolved, force_config} or None."""
    rest = argv[1:]
    cfg: list[str] = []
    unresolved = False
    i = 0
    while i < len(rest):
        t = rest[i]
        if t in ("-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source"):
            i += 2
            continue
        if t == "-c":
            if i + 1 < len(rest):
                cfg.append(rest[i + 1])
            i += 2
            continue
        if t.startswith("-c") and len(t) > 2 and "=" in t:  # -ckey=value
            cfg.append(t[2:])
            i += 1
            continue
        if t.startswith("--") and "=" in t and t.split("=", 1)[0] in _GLOBAL_WITH_VALUE | {"--exec-path"}:
            i += 1
            continue
        if t == "--exec-path" or t in _GLOBAL_FLAGS:
            i += 1
            continue
        if t.startswith("-") and t not in ("-h", "--help", "--version", "-v"):
            # unknown global option: cannot know whether it takes a value -> unresolved (fail closed)
            unresolved = True
            i += 1
            continue
        break
    if i >= len(rest):
        return {"sub": None, "args": [], "unresolved": unresolved, "cfg": cfg}
    sub, args = rest[i], rest[i + 1:]
    if re.search(r"[$`*?]", sub):
        return {"sub": None, "args": args, "unresolved": True, "cfg": cfg}
    aliases = _alias_map(cfg, env)
    for _ in range(5):
        key = sub.casefold()
        val = aliases.get(key)
        if val is None and key not in _BUILTIN and alias_resolver is not None:
            try:
                val = alias_resolver(sub)
            except Exception:  # noqa: BLE001 - resolver failure is unresolved, not allow
                return {"sub": None, "args": args, "unresolved": True, "cfg": cfg}
        if val is None:
            break
        if val.startswith("!"):
            inner = classify(val[1:], env=env, alias_resolver=alias_resolver, _depth=depth + 1)
            res = {"sub": None, "args": args, "unresolved": inner["unresolved"], "cfg": cfg}
            if inner["git"]:  # a shell alias that itself runs git push ...
                first = inner["git"][0]
                res.update(sub=first["sub"], args=first["args"] + args, unresolved=res["unresolved"] or first["unresolved"])
            return res
        try:
            parts = shlex.split(val)
        except ValueError:
            return {"sub": None, "args": args, "unresolved": True, "cfg": cfg}
        if not parts:
            break
        sub, args = parts[0], parts[1:] + args
    return {"sub": sub, "args": args, "unresolved": unresolved, "cfg": cfg}


def classify(cmd: str, *, env: Mapping[str, str] | None = None, alias_resolver: Callable[[str], str | None] | None = None,
             _depth: int = 0) -> dict[str, Any]:
    """{"git": [{"sub","args","unresolved","force"}...], "unresolved": bool}. Never raises."""
    result: dict[str, Any] = {"git": [], "gh": [], "unresolved": False, "too_complex": False}
    if not isinstance(cmd, str) or not cmd.strip():
        return result
    if _unevaluable(cmd):
        result.update(unresolved=True, too_complex=True)
        return result
    if len(cmd) > MAX_COMMAND_CHARS or _CTRL.search(cmd):  # unevaluable but no git / deletion tool in it: nothing to gate
        return result
    if _depth > MAX_SHELL_DEPTH:
        result["unresolved"] = True
        result["too_complex"] = _mentions_tool(cmd)
        return result
    simple = split_simple_commands(cmd)
    if simple is None:  # unbalanced quotes etc.
        if re.search(r"(?i)\bgit\b", cmd):
            result["unresolved"] = True
        return result
    for argv in simple:
        local_env: dict[str, str] = dict(env or {})
        argv = _strip_wrappers(argv, local_env)
        if not argv:
            continue
        exe = _basename(argv[0])
        if exe == "git":
            inv = _git_invocation(argv, local_env, alias_resolver, _depth)
            if inv is None:
                continue
            sub = (inv["sub"] or "").casefold() or None
            inv.update(sub=sub)
            if inv["unresolved"] or sub is None and inv["args"]:
                result["unresolved"] = True
            result["git"].append(inv)
            continue
        if exe == "gh":
            result["gh"].append(argv[1:])
            continue
        inner = None
        if exe in _SHELLS:
            for j, t in enumerate(argv[1:], 1):
                if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", t) and j + 1 < len(argv):
                    inner = argv[j + 1]
                    break
        elif exe in _WIN_SHELLS:
            flags = _WIN_SHELLS[exe]
            for j, t in enumerate(argv[1:], 1):
                if t.casefold() in flags and j + 1 < len(argv):
                    inner = " ".join(argv[j + 1:])
                    break
        elif exe == "eval":
            inner = " ".join(argv[1:])
        if inner:
            sub_res = classify(inner, env=local_env, alias_resolver=alias_resolver, _depth=_depth + 1)
            result["git"].extend(sub_res["git"])
            result["gh"].extend(sub_res["gh"])
            result["unresolved"] = result["unresolved"] or sub_res["unresolved"]
            result["too_complex"] = result["too_complex"] or sub_res["too_complex"]
    return result


def git_subcommands(cmd: str, **kw) -> set[str]:
    res = classify(cmd, **kw)
    subs = {g["sub"] for g in res["git"] if g["sub"]}
    if res["unresolved"]:
        subs.add("push")  # fail closed: an unresolvable git command is gated as a push
    return subs


# ------------------------------------------------------------------ destructive local git operations (P1-A1-04)

def _flags(args: list[str]) -> tuple[set[str], list[str]]:
    """(short-flag letters + long flags, positional args) of a git argument list; everything after ``--`` is positional."""
    flags: set[str] = set()
    pos: list[str] = []
    rest = False
    for a in args:
        if rest:
            pos.append(a)
        elif a == "--":
            rest = True
            pos.append(a)
        elif a.startswith("--"):
            flags.add(a.split("=", 1)[0])
        elif a.startswith("-") and len(a) > 1:
            flags.update("-" + c for c in a[1:])
        else:
            pos.append(a)
    return flags, pos


def _expand_long(flag: str, known: tuple) -> str:
    """Resolve a git long-option abbreviation (``--har`` -> ``--hard``) against the known long options of a subcommand.
    An ambiguous or unknown prefix is returned unchanged."""
    name = flag.split("=", 1)[0]
    if name in known or not name.startswith("--") or len(name) < 3:
        return name
    hits = [k for k in known if k.startswith(name)]
    return hits[0] if len(hits) == 1 else name


_LONG_OPTS = {
    "reset": ("--hard", "--merge", "--soft", "--mixed", "--keep", "--patch", "--quiet"),
    "clean": ("--force", "--dry-run", "--quiet", "--interactive"),
    "checkout": ("--force", "--discard-changes", "--ours", "--theirs", "--merge", "--detach", "--orphan", "--patch"),
    "switch": ("--force", "--discard-changes", "--create", "--force-create", "--detach", "--orphan", "--merge"),
    "restore": ("--staged", "--worktree", "--source", "--patch", "--ours", "--theirs", "--overlay", "--no-overlay"),
    "branch": ("--delete", "--force", "--move", "--copy"),
    "worktree": ("--force",),
    "checkout-index": ("--force", "--all", "--prefix"),
    "update-ref": ("--delete", "--no-deref", "--stdin"),
    "rm": ("--force", "--cached", "--recursive", "--dry-run"),
    "gc": ("--prune", "--aggressive", "--auto"),
    "read-tree": ("--reset", "--merge", "--aggressive", "--prefix", "--index-output", "--empty", "--no-sparse-checkout"),
    "tag": ("--delete", "--force", "--annotate", "--sign", "--list", "--verify", "--message", "--file", "--contains", "--merged"),
    "commit": ("--amend", "--all", "--allow-empty", "--allow-empty-message", "--author", "--branch", "--cleanup", "--date", "--dry-run",
               "--edit", "--file", "--fixup", "--gpg-sign", "--include", "--interactive", "--long", "--message", "--no-edit",
               "--no-gpg-sign", "--no-post-rewrite", "--no-verify", "--null", "--only", "--patch", "--porcelain", "--quiet",
               "--reedit-message", "--reset-author", "--reuse-message", "--short", "--signoff", "--squash", "--status", "--template",
               "--trailer", "--untracked-files", "--verbose"),
    "fetch": ("--force", "--prune", "--all", "--tags", "--depth", "--quiet", "--dry-run", "--append", "--atomic", "--multiple"),
    "pull": ("--force", "--rebase", "--no-rebase", "--ff-only", "--no-ff", "--prune", "--all", "--tags", "--quiet", "--autostash"),
    "rebase": ("--interactive", "--root", "--onto", "--continue", "--abort", "--autosquash", "--exec"),
    "stash": ("--include-untracked", "--all", "--keep-index", "--patch", "--message"),
    "submodule": ("--force", "--all"),
    "update-index": ("--force-remove", "--add", "--remove", "--refresh"),
    "replace": ("--delete", "--force", "--graft", "--edit"),
    "prune": ("--dry-run", "--expire", "--verbose"),
}
_DESTRUCTIVE_WORDS = frozenset({"reset", "clean", "checkout", "restore", "switch", "branch", "worktree", "rm", "stash", "reflog",
                                "gc", "checkout-index", "update-ref", "read-tree", "filter-branch", "filter-repo", "rebase", "submodule",
                                "update-index", "prune"})
_REV_LIKE = re.compile(r"^(?:HEAD|@|FETCH_HEAD|ORIG_HEAD|MERGE_HEAD)(?:[~^@{].*)?$|^[0-9a-f]{7,40}$", re.I)


def _unresolvable_command_word(cmd: str, _depth: int = 0) -> str | None:
    """A simple command whose command word is built by expansion (``$g reset --hard``, a backtick or ``$(..)`` word) and
    whose arguments name a destructive git subcommand cannot be classified statically: fail closed."""
    simple = split_simple_commands(cmd)
    if simple is None:
        mentions = any(re.search(r"(?<![A-Za-z0-9_-])" + w + r"(?![A-Za-z0-9_-])", cmd) for w in _DESTRUCTIVE_WORDS)
        return "unparseable command mentioning git" if mentions and re.search(r"(?i)\bgit\b", cmd) else None
    for argv in simple:
        words = [t for t in argv if not _ENV_ASSIGN.match(t)]
        if not words:
            continue
        if _basename(words[0]) in (_SHELLS | {"eval"}):
            for t in words[1:]:  # ``bash -c "$CMD reset --hard"``: classify the inner command string too
                if " " in t.strip():
                    if _depth >= MAX_SHELL_DEPTH:  # nested deeper than we evaluate: fail closed when it names git / a destructive word
                        if _mentions_tool(t) or any(w in t for w in _DESTRUCTIVE_WORDS):
                            return _UNEVALUABLE
                        continue
                    why = _unresolvable_command_word(t, _depth + 1)
                    if why:
                        return why
        destructive_arg = any(w in _DESTRUCTIVE_WORDS for w in words[1:])
        if re.search(r"[$`]", words[0]) and destructive_arg:
            return "unresolvable command word (variable/command substitution) with a destructive git subcommand"
        if destructive_arg and _basename(words[0]) in (_SHELLS | {"eval", "xargs", "env"}) and any(
                re.search(r"[$`]", t) for t in words[1:]):
            return "unresolvable wrapper argument with a destructive git subcommand"
    return None


def _destructive_inv(inv: dict) -> str | None:
    sub = inv.get("sub")
    known = _LONG_OPTS.get(sub or "", ())
    args = []
    for a in list(inv.get("args") or []):
        if a.startswith("--") and a != "--":
            tail = ("=" + a.split("=", 1)[1]) if "=" in a else ""
            a = _expand_long(a, known) + tail
        args.append(a)
    flags, pos = _flags(args)
    dry = bool({"-n", "--dry-run"} & flags)
    non_opt = [p for p in pos if p != "--"]
    if any(c.partition("=")[0].casefold().startswith("alias.") and c.partition("=")[2].startswith("!") for c in inv.get("cfg") or []):
        return "git -c alias.<name>=!<shell> defines a shell alias that can run anything"
    if sub == "config" and any(p.casefold().startswith("alias.") for p in non_opt):
        return "git config alias.<name> defines or changes a git alias (a '!' alias runs arbitrary shell)"
    if sub == "reset" and ("--hard" in flags or "--merge" in flags or "--keep" in flags):
        return "git reset --hard/--merge/--keep discards or moves uncommitted work"
    if sub == "rebase" and ({"-i", "--interactive", "--root"} & flags):
        return "git rebase -i / --root rewrites history"
    if sub == "submodule" and non_opt[:1] == ["deinit"] and ({"-f", "--force", "--all"} & flags):
        return "git submodule deinit -f/--all discards submodule working trees"
    if sub == "update-index" and "--force-remove" in flags:
        return "git update-index --force-remove drops index entries"
    if sub == "replace" and ({"-d", "--delete"} & flags):
        return "git replace -d removes a replacement ref"
    if sub == "prune" and not dry:
        return "git prune permanently removes unreachable objects"
    if sub == "clean" and ({"-f", "--force"} & flags) and not dry:
        return "git clean -f deletes untracked files"
    if sub in ("checkout", "switch"):
        if {"-f", "--force", "--discard-changes"} & flags:
            return f"git {sub} -f/--discard-changes discards working-tree changes"
        if sub == "checkout" and "-B" in flags:
            return "git checkout -B force-resets a branch"
        if sub == "switch" and ({"-C", "--force-create"} & flags):
            return "git switch -C force-resets a branch"
        if sub == "checkout":
            if "--" in pos or pos[-1:] == ["."] or "--ours" in flags or "--theirs" in flags:
                return "git checkout discards working-tree changes"
            creating = bool({"-b", "-B", "--orphan", "--detach", "-p", "--patch"} & flags)
            if not creating and len(non_opt) >= 2:  # git checkout <tree-ish> <path>... (HEAD, a branch, a sha)
                return "git checkout <tree-ish> <path> overwrites working-tree files"
    if sub == "restore" and non_opt and ("--worktree" in flags or "-W" in flags or not ({"--staged", "-S"} & flags)):
        return "git restore overwrites working-tree files"
    if sub == "checkout-index" and ({"-f", "--force"} & flags):
        return "git checkout-index -f overwrites working-tree files"
    if sub == "rm" and ({"-f", "--force"} & flags) and not dry:
        return "git rm -f deletes tracked files"
    if sub == "rm" and ({"-r", "--recursive"} & flags) and ("." in non_opt or "*" in non_opt) and not dry:
        return "git rm -r . deletes tracked files"
    if sub == "branch" and ("-D" in flags or {"-M", "-C"} & flags or ({"-m", "--move"} & flags and len(non_opt) >= 2) or ({"-f", "--force"} & flags and non_opt)
                            or ({"-d", "--delete"} & flags and {"-f", "--force"} & flags)):
        return "git branch -D / -f deletes or moves a branch irreversibly"
    if sub == "worktree" and non_opt[:1] in (["remove"], ["prune"]) and ({"-f", "--force"} & flags or non_opt[:1] == ["prune"]):
        return "git worktree remove --force / prune discards a working tree"
    if sub == "update-ref":
        return "git update-ref writes or deletes a ref directly (bypasses every ref safety check)"
    if sub in ("filter-branch", "filter-repo"):
        return f"git {sub} rewrites history"
    if sub == "read-tree" and "--reset" in flags and "-u" in flags:
        return "git read-tree --reset -u overwrites the index and working tree"
    if sub == "tag" and ({"-d", "--delete", "-f", "--force"} & flags):
        return "git tag -d/-f deletes or moves a tag"
    if sub == "commit" and "--amend" in flags:
        return "git commit --amend rewrites the last commit"
    if sub == "fetch" and (any(p.startswith("+") for p in non_opt) or {"-f", "--force"} & flags):
        return "git fetch with a forced refspec (+src:dst / --force) overwrites local refs"
    if sub == "pull" and ({"-f", "--force"} & flags or any(p.startswith("+") for p in non_opt)):
        return "git pull --force overwrites local refs"
    if sub == "stash" and non_opt[:1] in (["drop"], ["clear"]):
        return "git stash drop/clear discards stashed work"
    if sub == "reflog" and non_opt[:1] in (["expire"], ["delete"]):
        return "git reflog expire removes recovery points"
    if sub == "gc" and any(a.startswith("--prune=now") or a == "--prune" for a in args):
        return "git gc --prune=now removes unreachable objects"
    return None


_RM_TARGETS = {".", "./", "*", "./*", "..", "../", ".git", "./.git", "/", "/*", "~", "~/", "~/*", "$home", "$home/", "$home/*", "${home}",
               "${home}/", "${home}/*", "%userprofile%", "%userprofile%\*"}
_DRIVE_ROOT = re.compile(r"^[a-z]:[/\\]?\*?$", re.I)
_CMD_SWITCHES = re.compile(r"^(?:/[a-z])+$", re.I)


def _non_git_reason(exe: str, rest: list[str]) -> str | None:
    """Deletion tools outside git: ``rm -r`` of the tree root / ``/`` / ``~``, PowerShell ``Remove-Item -Recurse -Force``, cmd ``rd /s /q``."""
    if exe == "rm":
        recursive = any(re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", a) or a == "--recursive" for a in rest)
        targets = [a.casefold() for a in rest if not a.startswith("-")]
        if recursive and any(t in _RM_TARGETS or _DRIVE_ROOT.match(t) for t in targets):
            return "rm -r on the working tree root, /, ~ or a drive root"
        if recursive and "--no-preserve-root" in rest:
            return "rm -r --no-preserve-root"
    if exe in ("remove-item", "ri"):  # PowerShell parameters match by unique case-insensitive prefix (-r/-rec = -Recurse, -fo = -Force)
        names = [a.lstrip("-").split(":", 1)[0].casefold() for a in rest if re.match(r"^-[A-Za-z]", a)]
        if any(n and "recurse".startswith(n) for n in names) and any(len(n) >= 2 and "force".startswith(n) for n in names):
            return "PowerShell Remove-Item -Recurse -Force deletes a tree without confirmation"
    if exe in ("rd", "rmdir", "del", "erase"):
        sw = {c.casefold() for a in rest if _CMD_SWITCHES.match(a) for c in a.replace("/", "")}
        if exe in ("rd", "rmdir") and {"s", "q"} <= sw:
            return "rd /s /q deletes a tree without confirmation"
        if exe in ("del", "erase") and "s" in sw and ({"q", "f"} & sw):
            return "del /s /q|/f deletes files recursively without confirmation"
    return None


def _rm_rf_dot(cmd: str, _depth: int = 0) -> str | None:
    """Non-git deletion of the same class (``rm -rf .`` / ``/`` / ``~``, PowerShell ``Remove-Item -Recurse -Force``, ``rd /s /q``), found
    in the parsed command including nested ``sh -c`` / ``cmd /c`` / ``powershell -Command`` / ``eval`` strings."""
    for argv in split_simple_commands(cmd) or []:
        argv = _strip_wrappers(list(argv), {})
        if not argv:
            continue
        exe = _basename(argv[0])
        why = _non_git_reason(exe, argv[1:])
        if why:
            return why
        inner = None
        if exe in _SHELLS:
            for j, t in enumerate(argv[1:], 1):
                if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", t) and j + 1 < len(argv):
                    inner = argv[j + 1]
                    break
        elif exe in _WIN_SHELLS:
            for j, t in enumerate(argv[1:], 1):
                if t.casefold() in _WIN_SHELLS[exe] and j + 1 < len(argv):
                    inner = " ".join(argv[j + 1:])
                    break
        elif exe == "eval":
            inner = " ".join(argv[1:])
        if inner:
            if _depth >= MAX_SHELL_DEPTH:
                if _mentions_tool(inner):
                    return _UNEVALUABLE
                continue
            why = _rm_rf_dot(inner, _depth + 1)
            if why:
                return why
    return None


def destructive_reason(cmd: str, *, env: Mapping[str, str] | None = None,
                       alias_resolver: Callable[[str], str | None] | None = None) -> str | None:
    """Why this command line contains a destructive LOCAL git operation (hard reset, forced clean, discarding checkout/
    switch/restore, forced branch delete/move, worktree remove --force, checkout-index -f, update-ref -d, stash drop/clear,
    reflog expiry, ``rm -rf .``), parsed from the git argv (global options, wrappers, ``sh -c``, aliases and long-option
    abbreviations resolved) -- never a regex over the command string. A command word built by expansion that is followed by a
    destructive subcommand name is reported (fail closed). None when there is none. Never raises.

    ADVISORY: a best-effort speed bump for an agent's tool calls, not a security boundary (server-side branch protection and
    filesystem permissions are the real controls)."""
    try:
        if _unevaluable(cmd):
            return _UNEVALUABLE
        if isinstance(cmd, str) and (len(cmd) > MAX_COMMAND_CHARS or _CTRL.search(cmd)):
            return None  # not evaluated (cost) and mentions neither git nor a deletion tool: nothing to gate
        res = classify(cmd, env=env, alias_resolver=alias_resolver)
        if res["too_complex"]:
            return _UNEVALUABLE
        for inv in res["git"]:
            why = _destructive_inv(inv)
            if why:
                return why
        return _rm_rf_dot(cmd) or _unresolvable_command_word(cmd)
    except Exception:  # noqa: BLE001
        return "unparseable command (fail closed)" if isinstance(cmd, str) and re.search(r"(?i)\bgit\b", cmd) else None


# ------------------------------------------------------------------ push gate: allowlist, fail closed

DENY_REASON = "unverifiable git push (fail closed); use the plain form or push from a human shell"
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍‎‏⁠﻿­᠎\x00"), None)
_WORD = r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"
_GIT_TOKEN = re.compile(_WORD % r"git(?:\.exe)?")
_PUSH_WORDS = re.compile(r"(?<![A-Za-z0-9_])(?:push|send-pack|receive-pack|pushurl|alias|--mirror|--mir\w*)(?![A-Za-z0-9_])")
_PUSH_WORD = re.compile(_WORD % "push")
_EXPANSION = re.compile(r"[$`]")
# an interpreter/shell wrapper whose argument is built by expansion (``bash -c "$CMD"``, ``eval $X``) is opaque -> push-class
_OPAQUE_WRAPPER = re.compile(_WORD % r"(?:sh|bash|zsh|dash|ksh|fish|ash|cmd|powershell|pwsh|eval|python[0-9.]*|node|perl|ruby|env|xargs)(?:\.exe)?")
_PLAIN = r"[A-Za-z0-9._][A-Za-z0-9._/-]*"
_SIMPLE = re.compile(
    r"git(?:\.exe)?(?: -C (?P<path>[A-Za-z0-9._/\\:][A-Za-z0-9._/\\:-]*))? push"
    r"(?: (?:-u|--set-upstream))?(?: (?P<a>" + _PLAIN + r"))?(?: (?P<b>" + _PLAIN + r"))?")
DEFAULT_PROTECTED = ("main", "master")


def normalize_command(cmd: str) -> str:
    """Collapse backslash-newline continuations, drop zero-width characters, NFKC-fold (full-width letters), casefold."""
    text = unicodedata.normalize("NFKC", cmd)
    text = re.sub(r"\\\r?\n", "", text)
    return text.translate(_ZERO_WIDTH).casefold()


def _variants(text: str) -> list[str]:
    q = text.replace("'", "").replace('"', "")
    return [text, q.replace("\\", ""), q.replace("\\", "/")]


def is_push_class(cmd: str, *, env: Mapping[str, str] | None = None,
                  alias_resolver: Callable[[str], str | None] | None = None) -> bool:
    """True when the command mentions git (any quoting/path/.exe form, anywhere) together with a push-capable word."""
    if not isinstance(cmd, str) or not cmd.strip():
        return False
    if len(cmd) > MAX_COMMAND_CHARS or _CTRL.search(cmd):  # not evaluated (cost / unparseable): push-class when it mentions git or gh
        return bool(re.search(r"(?<![a-z0-9_])(?:git|gh)(?![a-z0-9_])", normalize_command(cmd)))
    variants = _variants(normalize_command(cmd))
    has_git = any(_GIT_TOKEN.search(v) for v in variants)
    if has_git and any(_PUSH_WORDS.search(v) for v in variants):
        return True
    if any(_OPAQUE_WRAPPER.search(v) and _EXPANSION.search(v) for v in variants):
        return True
    if not has_git and any(_EXPANSION.search(v) and _PUSH_WORD.search(v) for v in variants):
        return True  # the executable may be hidden behind an expansion (``$G push``)
    try:
        return _hardening_reason(cmd, variants, has_git, env, alias_resolver) is not None
    except Exception:  # noqa: BLE001 - parser failure fails closed
        return True


# ------------------------------------------------------------------ round 9 hardening (still ADVISORY, not a boundary)

# A git subcommand outside this list is treated as push-class ("unrecognised git subcommand"): the gate cannot tell what an
# unknown word, alias or expansion-built name does. ``remote`` and ``config`` are only safe in their read-only forms.
SAFE_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "add", "commit", "checkout", "switch", "branch", "fetch", "pull", "stash", "restore",
    "merge-base", "rev-parse", "tag", "remote", "config", "ls-files", "blame", "describe", "merge", "rebase", "reset", "clean",
    "cherry-pick", "revert", "mv", "rm", "rev-list", "cat-file", "grep", "ls-remote", "ls-tree", "reflog", "shortlog", "version",
    "help", "init", "clone", "show-ref", "for-each-ref", "name-rev", "diff-tree", "apply", "am", "format-patch", "worktree",
    "bisect", "gc", "notes", "sparse-checkout", "maintenance"})
_SHELL_META = re.compile(r"[{}^%\[\]~!#`" + "\\\\" + r"]")
_REV_SUFFIX = re.compile(r"[~^]\d*(?=\s|$)|@\{\d+\}")
_FMT_ARG = re.compile(r"--(?:format|pretty|date)=\S*")
_MSG_ARG = re.compile(r"""(?:^|\s)(?:-m|--message)(?:=|\s+)(?:"[^"]*"|'[^']*'|\S+)""")
_WIN_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[/" + "\\\\" + r"][^\s\"']*")
_GH_WRITE_METHODS = {"PUT", "POST", "PATCH", "DELETE"}


def _config_read_only(args: list[str]) -> bool:
    return bool(args) and args[0] in ("--get", "--get-all", "--list", "-l", "--get-regexp") and "push" not in " ".join(args).casefold()


def _unsafe_git(inv: dict) -> bool:
    sub = inv.get("sub")
    if inv.get("unresolved"):
        return True
    if sub is None:
        return bool(inv.get("args"))
    if sub == "push":
        return True
    if sub not in SAFE_SUBCOMMANDS:
        return True
    args = inv.get("args") or []
    if sub == "remote":
        return args not in ([], ["-v"], ["--verbose"], ["show"])
    if sub == "config":
        return not _config_read_only(args)
    return False


def gh_write_reason(argv: list[str]) -> str | None:
    """Why a ``gh`` invocation is push-class (it can merge/publish/delete server-side), or None for read-only forms."""
    toks = [t for t in argv if t]
    pos = [t for t in toks if not t.startswith("-")]
    low = [t.casefold() for t in pos]
    if low[:2] == ["pr", "merge"]:
        return "gh pr merge"
    if low[:2] == ["release", "create"]:
        return "gh release create"
    if low[:1] == ["repo"] and len(low) > 1 and low[1] in ("delete", "edit", "archive"):
        return f"gh repo {low[1]}"
    if low[:1] == ["api"]:
        for i, t in enumerate(toks):
            m = None
            if t in ("-X", "--method") and i + 1 < len(toks):
                m = toks[i + 1]
            elif t.startswith("--method="):
                m = t.split("=", 1)[1]
            elif t.startswith("-X") and len(t) > 2:
                m = t[2:]
            if m is not None and m.upper() in _GH_WRITE_METHODS:
                return f"gh api -X {m.upper()}"
            if t in ("-f", "-F", "--field", "--raw-field", "--input") or t.startswith(("--field=", "--raw-field=", "--input=")):
                return "gh api with a request body (implies POST)"
    return None


def _hardening_reason(cmd: str, variants: list[str], has_git: bool, env, alias_resolver) -> str | None:
    """Reason a command with a git/gh invocation is push-class beyond the literal ``push`` word, else None."""
    res = classify(cmd, env=env, alias_resolver=alias_resolver)
    for argv in res.get("gh", []):
        why = gh_write_reason(argv)
        if why:
            return why
    if not has_git:
        return None
    if res["unresolved"]:
        return "unresolved git command"
    for inv in res["git"]:
        if inv.get("sub") == "push":
            return "git push"
        if _unsafe_git(inv):
            return "unrecognised git subcommand"
    if _SIMPLE.fullmatch(cmd.strip(" ")):
        return None
    scrub = _FMT_ARG.sub("", _REV_SUFFIX.sub("", _WIN_PATH.sub(" ", _MSG_ARG.sub(" ", cmd))))
    if _SHELL_META.search(scrub):
        return "shell metacharacters in a git command"
    return None


def _branch_protected(name: str, protected: Any) -> bool:
    n = name.casefold()
    for pre in ("refs/heads/", "heads/"):
        if n.startswith(pre):
            n = n[len(pre):]
    for pat in protected or ():
        p = str(pat).casefold()
        if fnmatch.fnmatchcase(n, p) or (name.casefold().startswith("refs/") and n.rsplit("/", 1)[-1] == p):
            return True
    return False


def assess_push(cmd: str, *, protected: Any = DEFAULT_PROTECTED,
                branch_resolver: Callable[[str | None], str | None] | None = None,
                env: Mapping[str, str] | None = None,
                alias_resolver: Callable[[str], str | None] | None = None) -> dict[str, Any]:
    """Allowlist verdict. ``{"push_class", "allowed", "reason", "destination"}``.

    A push-class command is ALLOWED only when it is exactly ``git [-C <plain path>] push [-u|--set-upstream] [<remote>]
    [<branch>|HEAD]`` (one simple command, no shell metacharacters/newlines/wrappers, no other options, no ``+``/``:``
    refspec) AND the resolved destination (the branch token, or the current branch for ``HEAD``/no branch) is not
    protected. ``branch_resolver(path)`` returns the current branch (``path`` = the ``-C`` value or None); a missing
    resolver or a failure fails closed. Everything else push-class is denied with ``DENY_REASON``.
    """
    if not is_push_class(cmd, env=env, alias_resolver=alias_resolver):
        return {"push_class": False, "allowed": True, "reason": "", "destination": None}
    deny = {"push_class": True, "allowed": False, "reason": DENY_REASON, "destination": None}
    if len(cmd) > MAX_COMMAND_CHARS or _CTRL.search(cmd):
        return deny
    try:
        why = _hardening_reason(cmd, _variants(normalize_command(cmd)), True, env, alias_resolver)
    except Exception:  # noqa: BLE001
        why = None
    if why and why != "git push":
        deny["reason"] = f"{DENY_REASON} [{why}]"
    text = cmd.strip(" ")
    if unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH) != text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return deny  # zero-width/full-width/control characters, tabs, newlines, continuations
    m = _SIMPLE.fullmatch(text)
    if m is None:
        return deny
    a, b = m.group("a"), m.group("b")
    path = m.group("path")
    if b is not None:
        dest = b
    elif a is not None:
        dest = a if _branch_protected(a, protected) else "HEAD"  # a lone token is the remote unless it names a protected branch
    else:
        dest = "HEAD"
    if dest == "HEAD" or dest.casefold() == "head":
        if branch_resolver is None:
            return deny
        try:
            dest = branch_resolver(path) or ""
        except Exception:  # noqa: BLE001 - resolver failure is unverifiable
            dest = ""
        if not dest:
            return deny
    if _branch_protected(dest, protected):
        return {"push_class": True, "allowed": False, "destination": dest,
                "reason": f"push to protected branch {dest!r} is not allowed from an agent command; open a PR "
                          "(server-side branch protection is the real control)"}
    return {"push_class": True, "allowed": True, "reason": "", "destination": dest}
