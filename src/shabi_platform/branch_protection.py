"""Read-only verification of SERVER-SIDE branch protection (the real control behind the advisory hook push gate).

``shabi branch-protection [--repo owner/name] [--branch main] [--json]`` reads
``gh api repos/<owner>/<repo>/branches/<branch>/protection`` (a GET with fixed argv; nothing is ever written, no token is read
by this code) through a pluggable provider and reports:

* required approving reviews (count), dismiss stale reviews, code-owner reviews,
* required status checks (names),
* enforce for admins, allow force pushes, allow deletions, required conversation resolution.

Verdicts (never guessed):

``PROTECTED``     every criterion below holds.
``PARTIAL``       protection exists but one or more criteria are missing (``gaps`` lists them).
``UNPROTECTED``   GitHub answered "Branch not protected": the branch has NO protection rule.
``NOT_VERIFIED``  the answer could not be obtained (gh missing, not authenticated, no permission, 403, a bare 404 that cannot be told
                  apart from "no access", network error, unparseable output). Nothing is concluded about the branch.

PROTECTED criteria: >= 1 required approving review, dismiss-stale-reviews, >= 1 required status check, enforce for admins, force pushes
NOT allowed, deletions NOT allowed, required conversation resolution. A field the API did not report counts as NOT satisfied.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping

PROTECTED, PARTIAL, UNPROTECTED, NOT_VERIFIED = "PROTECTED", "PARTIAL", "UNPROTECTED", "NOT_VERIFIED"
VERDICTS = (PROTECTED, PARTIAL, UNPROTECTED, NOT_VERIFIED)
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\Z")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}\Z")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z")
_REMOTE = re.compile(r"github\.com[:/]+([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?\Z")


class Provider:
    """Source of the protection document. Implementations MUST be read-only."""

    def fetch(self, owner: str, repo: str, branch: str) -> dict[str, Any]:  # pragma: no cover - interface
        """``{"status": "OK", "data": {...}}`` | ``{"status": "UNPROTECTED"|"NOT_VERIFIED", "reason": str}``."""
        raise NotImplementedError


class UnavailableProvider(Provider):
    def __init__(self, reason: str = "no branch-protection provider configured") -> None:
        self.reason = reason

    def fetch(self, owner: str, repo: str, branch: str) -> dict[str, Any]:
        return {"status": NOT_VERIFIED, "reason": self.reason}


class GhCLIProvider(Provider):
    """``gh api repos/<o>/<r>/branches/<b>/protection`` (default method GET). Fixed argv, no shell, bounded time."""

    def __init__(self, runner: Callable[..., Any] | None = None, timeout: int = 60) -> None:
        self._runner = runner or subprocess.run
        self.timeout = timeout

    @staticmethod
    def argv(owner: str, repo: str, branch: str) -> list[str]:
        return ["gh", "api", f"repos/{owner}/{repo}/branches/{branch}/protection"]

    def fetch(self, owner: str, repo: str, branch: str) -> dict[str, Any]:
        env = dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
        try:
            proc = self._runner(self.argv(owner, repo, branch), capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=self.timeout, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"status": NOT_VERIFIED, "reason": f"gh unavailable: {type(exc).__name__}"}
        rc = getattr(proc, "returncode", 1)
        text = ((getattr(proc, "stderr", "") or "") + " " + (getattr(proc, "stdout", "") or "")).strip()
        if rc == 0:
            try:
                data = json.loads(proc.stdout or "")
            except ValueError:
                return {"status": NOT_VERIFIED, "reason": "gh returned unparseable output"}
            if not isinstance(data, dict):
                return {"status": NOT_VERIFIED, "reason": "gh returned an unexpected shape"}
            return {"status": "OK", "data": data}
        low = text.casefold()
        if "branch not protected" in low:
            return {"status": UNPROTECTED, "reason": "GitHub reports: Branch not protected (no protection rule)"}
        if "upgrade to github pro" in low or "make this repository public to enable" in low:
            # an ACCOUNT-PLAN limit, not a permission problem: no login can read or set protection here until the plan changes
            return {"status": NOT_VERIFIED, "reason": "branch protection and rulesets are not available for this private repository on the current GitHub plan (upgrade the plan or make the repository public)"}
        if "403" in low or "resource not accessible" in low or "must have admin" in low or "forbidden" in low:
            return {"status": NOT_VERIFIED, "reason": "no permission to read branch protection (needs repository admin)"}
        if "404" in low or "not found" in low:
            return {"status": NOT_VERIFIED,
                    "reason": "404 Not Found: the repository/branch does not exist OR the token has no access; cannot be told apart"}
        if "gh auth login" in low or "authentication" in low or "not logged" in low or "401" in low:
            return {"status": NOT_VERIFIED, "reason": "gh is not authenticated"}
        return {"status": NOT_VERIFIED, "reason": "gh api failed (offline or unexpected error)"}


def _enabled(block: Any) -> bool | None:
    if isinstance(block, Mapping) and isinstance(block.get("enabled"), bool):
        return block["enabled"]
    return None


def summarize(data: Mapping[str, Any]) -> dict[str, Any]:
    """Facts from a protection document; a field the API did not report is None."""
    reviews = data.get("required_pull_request_reviews")
    checks = data.get("required_status_checks")
    names: list[str] = []
    if isinstance(checks, Mapping):
        names += [str(c) for c in (checks.get("contexts") or []) if isinstance(c, str)]
        names += [str(c.get("context")) for c in (checks.get("checks") or []) if isinstance(c, Mapping) and c.get("context")]
    return {
        "required_reviews": reviews.get("required_approving_review_count") if isinstance(reviews, Mapping) else None,
        "dismiss_stale_reviews": reviews.get("dismiss_stale_reviews") if isinstance(reviews, Mapping) else None,
        "require_code_owner_reviews": reviews.get("require_code_owner_reviews") if isinstance(reviews, Mapping) else None,
        "required_status_checks": sorted(set(names)) if isinstance(checks, Mapping) else None,
        "strict_status_checks": checks.get("strict") if isinstance(checks, Mapping) else None,
        "enforce_admins": _enabled(data.get("enforce_admins")),
        "allow_force_pushes": _enabled(data.get("allow_force_pushes")),
        "allow_deletions": _enabled(data.get("allow_deletions")),
        "required_conversation_resolution": _enabled(data.get("required_conversation_resolution")),
    }


def gaps_of(s: Mapping[str, Any]) -> list[str]:
    g: list[str] = []
    if not isinstance(s["required_reviews"], int) or isinstance(s["required_reviews"], bool) or s["required_reviews"] < 1:
        g.append("require at least 1 approving pull-request review")
    if s["dismiss_stale_reviews"] is not True:
        g.append("dismiss stale pull-request approvals when new commits are pushed")
    if not s["required_status_checks"]:
        g.append("require status checks to pass (at least one check)")
    if s["enforce_admins"] is not True:
        g.append("enforce these rules for administrators")
    if s["allow_force_pushes"] is not False:
        g.append("block force pushes")
    if s["allow_deletions"] is not False:
        g.append("block branch deletion")
    if s["required_conversation_resolution"] is not True:
        g.append("require conversation resolution before merging")
    return g


def operator_action(verdict: str, repo: str | None, branch: str, gaps: list[str] | None = None, reason: str | None = None) -> str:
    where = f"{repo}:{branch}" if repo else f"branch {branch}"
    if verdict == PROTECTED:
        return "none"
    if verdict == UNPROTECTED:
        return (f"Enable branch protection on {where} (GitHub > Settings > Branches): require a pull request with >= 1 approving review, "
                "dismiss stale approvals, require status checks, enforce for administrators, block force pushes and deletions, require "
                "conversation resolution. The hook push gate is advisory only; this is the real control.")
    if verdict == PARTIAL:
        return f"Complete the protection of {where}: " + "; ".join(gaps or []) + "."
    return (f"Branch protection of {where} could NOT be verified ({reason}). Run `shabi branch-protection --repo OWNER/NAME --branch {branch}` "
            "from a shell where `gh auth status` succeeds for an account with repository admin rights (or verify it in the GitHub UI "
            "and record that), then re-run.")


def parse_remote(url: str) -> tuple[str, str] | None:
    m = _REMOTE.search((url or "").strip())
    return (m.group(1), m.group(2)) if m else None


def detect_repo(root: Path) -> str | None:
    """``owner/name`` from the ``origin`` remote of ``root`` (read-only git), or None."""
    try:
        proc = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=30, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.SubprocessError):
        return None
    parsed = parse_remote(proc.stdout) if proc.returncode == 0 else None
    return f"{parsed[0]}/{parsed[1]}" if parsed else None


def assess(repo: str | None, branch: str = "main", *, provider: Provider | None = None, root: Path | None = None) -> dict[str, Any]:
    """Verify ``repo`` (``owner/name``; detected from the origin remote of ``root`` when omitted) / ``branch``. Never raises."""
    base: dict[str, Any] = {"schema": "shabi-branch-protection/1", "repo": repo, "branch": branch, "read_only": True}
    if not repo and root is not None:
        repo = base["repo"] = detect_repo(root)
    owner, _, name = (repo or "").partition("/")
    if not (_OWNER.match(owner) and _REPO.match(name) and name not in (".", "..") and _BRANCH.match(branch or "") and ".." not in branch):
        reason = "no valid GitHub owner/name could be determined (pass --repo owner/name)" if not repo else "invalid repo or branch name"
        return {**base, "verdict": NOT_VERIFIED, "reason": reason, "facts": None, "gaps": [],
                "operator_action": operator_action(NOT_VERIFIED, repo, branch, reason=reason)}
    try:
        res = (provider or UnavailableProvider()).fetch(owner, name, branch)
    except Exception as exc:  # noqa: BLE001 - a provider failure is NOT_VERIFIED, never a pass
        res = {"status": NOT_VERIFIED, "reason": f"provider error: {type(exc).__name__}"}
    status = res.get("status") if isinstance(res, Mapping) else None
    if status == "OK" and isinstance(res.get("data"), Mapping):
        facts = summarize(res["data"])
        gaps = gaps_of(facts)
        verdict = PROTECTED if not gaps else PARTIAL
        return {**base, "verdict": verdict, "reason": "protection rule read from GitHub", "facts": facts, "gaps": gaps,
                "operator_action": operator_action(verdict, repo, branch, gaps)}
    if status == UNPROTECTED:
        return {**base, "verdict": UNPROTECTED, "reason": str(res.get("reason") or ""), "facts": None, "gaps": [],
                "operator_action": operator_action(UNPROTECTED, repo, branch)}
    reason = str((res or {}).get("reason") or "provider returned no usable answer") if isinstance(res, Mapping) else "provider returned no usable answer"
    return {**base, "verdict": NOT_VERIFIED, "reason": reason, "facts": None, "gaps": [],
            "operator_action": operator_action(NOT_VERIFIED, repo, branch, reason=reason)}


def render_text(rep: Mapping[str, Any]) -> str:
    lines = [f"Branch protection {rep['repo'] or '?'}:{rep['branch']} -> {rep['verdict']}", f"  {rep['reason']}"]
    f = rep.get("facts")
    if f:
        lines += [f"  required approving reviews: {f['required_reviews']}", f"  dismiss stale reviews: {f['dismiss_stale_reviews']}",
                  f"  required status checks: {f['required_status_checks']}", f"  enforce admins: {f['enforce_admins']}",
                  f"  allow force pushes: {f['allow_force_pushes']}", f"  allow deletions: {f['allow_deletions']}",
                  f"  required conversation resolution: {f['required_conversation_resolution']}"]
    lines += [f"  gap: {g}" for g in rep.get("gaps") or []]
    if rep["verdict"] != PROTECTED:
        lines.append(f"  operator action: {rep['operator_action']}")
    return "\n".join(lines)


# ------------------------------------------------------------------ CLI (registered from cli.py)
def cmd_branch_protection(args) -> int:
    rep = assess(args.repo, args.branch, provider=GhCLIProvider(), root=Path(args.path).resolve())
    out = json.dumps(rep, indent=2, ensure_ascii=False) if args.json else render_text(rep)
    import sys
    sys.stdout.buffer.write((out + "\n").encode("utf-8"))
    return 0 if rep["verdict"] == PROTECTED else 1


def register(sub) -> None:
    x = sub.add_parser("branch-protection", help="Read-only check of server-side branch protection via `gh api` (PROTECTED/PARTIAL/UNPROTECTED/NOT_VERIFIED); exit 1 unless PROTECTED")
    x.add_argument("--repo", default=None, help="owner/name (default: the origin remote of --path)")
    x.add_argument("--branch", default="main")
    x.add_argument("--path", default=".", help="repository directory used to detect the origin remote")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_branch_protection)


__all__ = ["GhCLIProvider", "NOT_VERIFIED", "PARTIAL", "PROTECTED", "Provider", "UNPROTECTED", "UnavailableProvider", "assess", "register"]
