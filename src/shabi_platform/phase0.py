"""Phase-0 inspection record generator (P1-B-01 / P2-0-01).

``python -m shabi_platform.phase0 [--write] [--check-fresh]`` inspects the repository READ-ONLY and renders
``docs/release/v0.4.0/PHASE0_BASELINE.md``: remote, default branch, head SHA, VERSION, open PRs (``gh``, read-only), tags,
CI state, dirty state and tool versions. Anything that cannot be observed is written as ``NOT_VERIFIED`` with the reason; nothing is
estimated. The committed record carries its generation time and head SHA so a test can reject a stale record.
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

BASELINE_RELPATH = "docs/release/v0.4.0/PHASE0_BASELINE.md"
MAX_AGE_DAYS = 30
NOT_VERIFIED = "NOT_VERIFIED"
REQUIRED_FIELDS = ("Generated", "Remote", "Default branch", "Branch", "Head SHA", "VERSION", "Open PRs", "Tags", "CI state", "Working tree", "Tool versions",
                   "Tree", "pyproject version", "Registries", "Validation run")
Runner = Callable[[Sequence[str], Path], "tuple[int, str]"]


def run(argv: Sequence[str], cwd: Path) -> tuple[int, str]:
    try:
        cp = subprocess.run(list(argv), cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, shell=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, type(exc).__name__
    return cp.returncode, (cp.stdout or cp.stderr or "").strip()


def _first_line(text: str) -> str:
    return text.splitlines()[0].strip() if text.strip() else ""


def collect(root: Path, runner: Runner = run, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)

    def git(*a: str) -> tuple[int, str]:
        return runner(["git", "-C", str(root), *a], root)

    def nv(rc: int, out: str, why: str) -> str:
        return out if rc == 0 and out else f"{NOT_VERIFIED} ({why})"

    rc, remote = git("remote", "get-url", "origin")
    remote = re.sub(r"//[^/@]+@", "//", remote) if rc == 0 else remote  # never record embedded credentials
    rc_h, head = git("rev-parse", "HEAD")
    rc_b, branch = git("rev-parse", "--abbrev-ref", "HEAD")
    rc_d, default = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    rc_t, tags = git("tag", "--sort=-creatordate")
    rc_s, porcelain = git("status", "--porcelain")
    try:
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        version = f"{NOT_VERIFIED} (VERSION unreadable)"
    gh_rc, gh_ver = runner(["gh", "--version"], root)
    pr_rc, pr_out = runner(["gh", "pr", "list", "--state", "open", "--json", "number,title,headRefName", "--limit", "50"], root) if gh_rc == 0 else (1, "gh not available")
    if pr_rc == 0:
        try:
            items = json.loads(pr_out)
            prs = "none" if not items else "; ".join(f"#{i['number']} {i['headRefName']}" for i in items)
        except (ValueError, KeyError, TypeError):
            prs = f"{NOT_VERIFIED} (unparseable gh output)"
    else:
        prs = f"{NOT_VERIFIED} (gh pr list failed: {_first_line(pr_out)[:120] or 'unavailable'})"
    if gh_rc == 0 and rc_b == 0:
        ci_rc, ci_out = runner(["gh", "run", "list", "--branch", branch, "--limit", "1", "--json", "status,conclusion,headSha"], root)
    else:
        ci_rc, ci_out = 1, "gh not available"
    ci = f"{NOT_VERIFIED} (gh run list failed: {_first_line(ci_out)[:120] or 'unavailable'})"
    if ci_rc == 0:
        try:
            runs = json.loads(ci_out)
            ci = "no CI runs for this branch" if not runs else f"{runs[0].get('status')}/{runs[0].get('conclusion') or 'n/a'} at {str(runs[0].get('headSha'))[:7]}"
        except (ValueError, AttributeError):
            ci = f"{NOT_VERIFIED} (unparseable gh output)"
    dirty = [ln for ln in porcelain.splitlines() if ln.strip()] if rc_s == 0 else []
    rc_l, listing = git("ls-files")
    tree = f"{len(listing.splitlines())} tracked files" if rc_l == 0 else f"{NOT_VERIFIED} (git ls-files failed)"
    try:
        import tomllib
        pyproject = str(tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("project", {}).get("version", f"{NOT_VERIFIED} (no project.version)"))
    except (OSError, ValueError, ImportError):
        pyproject = f"{NOT_VERIFIED} (pyproject.toml unreadable)"
    try:
        from .registry import load_bundle
        b = load_bundle(root)
        registries = f"{len(b.agents)} agents, {len(b.skills)} skills" + "".join(f", {len(getattr(b, k))} {k}" for k in ("tools", "workflows", "policies") if hasattr(b, k))
    except Exception as exc:  # noqa: BLE001 - an unreadable registry is recorded, never hidden
        registries = f"{NOT_VERIFIED} (registry load failed: {type(exc).__name__})"
    v_rc, v_out = runner([sys.executable, "-m", "shabi_platform.cli", "audit"], root)
    validation = ("pass: shabi audit exit 0" if v_rc == 0 else f"fail: shabi audit exit {v_rc} ({_first_line(v_out)[:100]})")
    tools = {"python": platform.python_version(), "platform": platform.platform(), "git": _first_line(git("--version")[1]) or NOT_VERIFIED,
             "gh": _first_line(gh_ver) if gh_rc == 0 else NOT_VERIFIED}
    for name in ("claude", "codex"):
        r, o = runner([name, "--version"], root)
        tools[name] = _first_line(o) if r == 0 and o else f"{NOT_VERIFIED} (not installed or not on PATH)"
    return {
        "generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "remote": nv(rc, remote, "no origin"), "default_branch": nv(rc_d, default, "origin/HEAD not set locally"),
        "branch": nv(rc_b, branch, "git failed"), "head": nv(rc_h, head, "git failed"), "version": version, "prs": prs,
        "tags": ", ".join(tags.splitlines()[:20]) if rc_t == 0 and tags else ("none" if rc_t == 0 else f"{NOT_VERIFIED} (git failed)"), "ci": ci,
        "tree": tree, "pyproject": pyproject, "registries": registries, "validation": validation,
        "dirty": ("NOT_VERIFIED (git status failed)" if rc_s != 0 else ("clean" if not dirty else f"dirty: {len(dirty)} path(s) changed or untracked")), "tools": tools,
    }


def render(info: dict) -> str:
    tools = "; ".join(f"{k} {v}" for k, v in info["tools"].items())
    return "\n".join([
        "# v0.4.0 Phase 0 - Baseline & Reality Check (regenerated)", "",
        "Generated by `python -m shabi_platform.phase0 --write`; do not hand-edit. Values that could not be observed read `NOT_VERIFIED`.", "",
        f"- Generated: {info['generated']}", f"- Remote: {info['remote']}", f"- Default branch: {info['default_branch']}", f"- Branch: {info['branch']}",
        f"- Head SHA: {info['head']}", f"- VERSION: {info['version']}", f"- Open PRs: {info['prs']}", f"- Tags: {info['tags']}", f"- CI state: {info['ci']}",
        f"- Working tree: {info['dirty']}", f"- Tool versions: {tools}", f"- Tree: {info['tree']}", f"- pyproject version: {info['pyproject']}",
        f"- Registries: {info['registries']}", f"- Validation run: {info['validation']}", ""])


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^- ([A-Za-z ]+): (.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def staleness(text: str, *, now: datetime, known_shas: set[str] | None = None, max_age_days: int = MAX_AGE_DAYS) -> list[str]:
    """Problems that make a committed baseline record stale or unusable (empty list = fresh)."""
    f = parse(text)
    problems = [f"missing field: {k}" for k in REQUIRED_FIELDS if k not in f]
    if problems:
        return problems
    try:
        gen = datetime.strptime(f["Generated"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if (now - gen).days > max_age_days:
            problems.append(f"record is {(now - gen).days} days old (max {max_age_days})")
        if gen > now:
            problems.append("record is dated in the future")
    except ValueError:
        problems.append("unparseable Generated timestamp")
    sha = f["Head SHA"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        problems.append("Head SHA is not a 40-hex commit id")
    elif known_shas is not None and sha not in known_shas:
        problems.append("Head SHA is not in this repository's history")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(os.environ.get("SHABI_PLATFORM_ROOT") or Path(__file__).resolve().parents[2])
    if "--check-fresh" in args:
        problems = staleness((root / BASELINE_RELPATH).read_text(encoding="utf-8"), now=datetime.now(timezone.utc))
        for p in problems:
            print(f"STALE: {p}")
        return 1 if problems else 0
    text = render(collect(root))
    if "--write" in args:
        (root / BASELINE_RELPATH).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {BASELINE_RELPATH}")
        return 0
    print(text)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
