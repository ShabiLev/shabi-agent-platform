"""Release gate tooling: a machine-readable PRELIMINARY readiness assessment (spec sections 47-50, Part I R/S).

This module never issues a release verdict. ``evaluate_release`` reads evidence that is on disk and answers one
question: is every locally checkable criterion met so that the INDEPENDENT Release Quality Gatekeeper can be
commissioned? Its only outcomes are ``NOT_READY`` (with the exact blockers) and ``CANDIDATE_FOR_GATE``.

Invariants (each has tests in tests/test_release_gate.py):

* The assessment status is never GO. A recorded independent verdict (``docs/release/v0.4.0/gate/verdict.yaml``,
  written only by a human or an independent reviewer) is *echoed*, and only when it matches the head SHA, was
  issued by an identity that is not an implementer of the branch, cites evidence with provenance, and (for
  GO / GO WITH MONITORING) every mandatory requirement is verified and exact-head CI is green on a clean tree.
* Backlog: IMPLEMENTED_AND_VERIFIED requires an INDEPENDENT_ROUND review; NOT_APPLICABLE / CANDIDATE_DISABLED
  require a recorded disposition; every other status (BLOCKED_EXTERNAL, BLOCKED, NOT_STARTED, PARTIAL,
  IMPLEMENTED_NOT_VERIFIED) is unmet.
* The version may equal the target only when every mandatory requirement is verified (no early bump claim).
* CI evidence must be for the EXACT head SHA, via a pluggable ``CIProvider``; unavailable is NOT_VERIFIED.
* FlowProof, when the project manifest enables it, is read from an independent record and never computed.
* Server-side branch protection of the default branch (``shabi branch-protection``) must be PROTECTED; UNPROTECTED / PARTIAL /
  NOT_VERIFIED block CANDIDATE_FOR_GATE with the exact operator action (spec section R: required independent gate and branch policy).
  The hook push gate is advisory only; this is the real control.
* Nothing here publishes, tags, pushes or changes visibility. Git and ``gh`` are invoked read-only, with fixed argv.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Mapping, Sequence

import yaml

from . import backlog as bk
from . import branch_protection as bp

GATE_DIR = "docs/release/v0.4.0/gate"
VERDICT_RELPATH = f"{GATE_DIR}/verdict.yaml"
FLOWPROOF_RELPATH = f"{GATE_DIR}/flowproof-verdict.yaml"
BACKLOG_RELPATH = "docs/release/v0.4.0/backlog.yaml"

VERDICTS = ("GO", "GO WITH MONITORING", "FIX BEFORE RELEASE", "CANNOT CONFIRM")
POSITIVE_VERDICTS = frozenset({"GO", "GO WITH MONITORING"})
FLOWPROOF_VERDICTS = ("PASS", "FAIL", "NOT_RUN")
NOT_READY = "NOT_READY"
CANDIDATE = "CANDIDATE_FOR_GATE"
# Identities that would mean the record was synthesized by tooling rather than issued by a reviewer.
SYNTHETIC_IDENTITIES = frozenset({"release_gate", "release-gate", "shabi", "shabi release-gate", "shabi-release-gate",
                                  "automation", "automated", "ci", "github-actions", "github actions", "bot", "unknown", ""})
EVIDENCE_KINDS = ("repo_file", "ci_run", "external_tool_output")
COMPLETE = bk.COMPLETE_STATUSES
_HEX = re.compile(r"^[0-9a-f]{7,64}$")
_TRAILER = re.compile(r"(?im)^\s*co-authored-by:\s*(.+?)\s*<([^>]*)>\s*$")
_GIT_TIMEOUT = 30


# ----------------------------------------------------------------------------------------------- git (read-only)
def _git(repo: Path, *args: str) -> tuple[int, str]:
    """Fixed-argv, read-only git invocation. Returns (returncode, stdout); (127, '') when git is unavailable."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    try:
        proc = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=_GIT_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return proc.returncode, proc.stdout


def git_state(repo: Path) -> dict[str, Any]:
    rc, sha = _git(repo, "rev-parse", "HEAD")
    sha = sha.strip().lower()
    if rc != 0 or not re.fullmatch(r"[0-9a-f]{40,64}", sha):
        return {"sha": None, "branch": None, "clean": False, "dirty_paths": [], "error": "not a git repository or git unavailable"}
    _, branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    rc2, status = _git(repo, "status", "--porcelain", "--untracked-files=all")
    dirty = [line[3:].strip() for line in status.splitlines() if line.strip()] if rc2 == 0 else []
    return {"sha": sha, "branch": branch.strip() or None, "clean": rc2 == 0 and not dirty,
            "dirty_paths": dirty[:20], "dirty_count": len(dirty),
            "error": None if rc2 == 0 else "git status failed"}


def _norm_sha(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    return v if _HEX.fullmatch(v) else None


def shas_match(recorded: Any, head: str | None) -> bool:
    """True only for an exact full-SHA match, or a prefix of at least 12 hex chars of the full head SHA."""
    a, b = _norm_sha(recorded), _norm_sha(head)
    if not a or not b:
        return False
    if len(a) == len(b):
        return a == b
    return len(a) >= 12 and len(a) < len(b) and b.startswith(a)


def check_evidence_sha(evidence: Any, head_sha: str | None) -> dict[str, Any]:
    """P1-A1-06: refuse when evidence names a SHA that differs from head (or names none).

    ``evidence`` is a mapping with ``head_sha`` (or ``sha``) or a list of such mappings; every entry must match."""
    entries = [evidence] if isinstance(evidence, Mapping) else list(evidence or [])
    if not entries:
        return {"ok": False, "reason": "no evidence supplied"}
    for item in entries:
        recorded = (item.get("head_sha") or item.get("sha")) if isinstance(item, Mapping) else None
        if not shas_match(recorded, head_sha):
            return {"ok": False, "reason": f"evidence SHA {recorded!r} does not match head {head_sha!r}"}
    return {"ok": True, "reason": "all evidence SHAs match head"}


def implementer_identities(repo: Path, limit: int = 2000) -> set[str]:
    """Authors, committers and Co-Authored-By trailers of commits in the repository (casefolded names and emails).

    Commits that touch only the gate record directory are the reviewer's own and are not implementation."""
    rc, out = _git(repo, "log", f"-n{limit}", "--name-only", "--format=%x1e%an%x1f%ae%x1f%cn%x1f%ce%x1f%b%x1f")
    ids: set[str] = set()
    if rc != 0:
        return ids
    for chunk in out.split("\x1e"):
        parts = chunk.split("\x1f")
        if len(parts) < 6:
            continue
        files = [f.strip() for f in parts[5].splitlines() if f.strip()]
        if files and all(f.startswith(GATE_DIR + "/") for f in files):
            continue
        for value in parts[:4]:
            if value.strip():
                ids.add(value.strip().casefold())
        for name, email in _TRAILER.findall(parts[4]):
            ids.update(v.strip().casefold() for v in (name, email) if v.strip())
    return ids


def check_distinct_identity(reviewer_identity: Any, implementers: set[str]) -> dict[str, Any]:
    """P2-2-02: the primary implementer never issues the final independent verdict."""
    ident = str(reviewer_identity or "").strip().casefold()
    if ident in SYNTHETIC_IDENTITIES:
        return {"ok": False, "reason": f"reviewer identity {ident!r} is missing or looks synthesized"}
    if ident in implementers:
        return {"ok": False, "reason": "reviewer identity is also an author/committer/co-author of the implementation"}
    return {"ok": True, "reason": "reviewer identity differs from every implementer identity"}


# ----------------------------------------------------------------------------------------------- backlog
def _disposition(req: Mapping[str, Any]) -> str:
    notes = req.get("notes") or []
    text = " ".join(str(n) for n in notes) if isinstance(notes, list) else str(notes)
    return (text.strip() or str(req.get("next_action") or "").strip())


def requirement_problem(req: Mapping[str, Any]) -> str | None:
    """Why this requirement does not count as met, or None when it does."""
    status = req.get("status")
    if status == bk.IMPLEMENTED_AND_VERIFIED:
        if not str(req.get("review_status", "")).startswith("INDEPENDENT_ROUND_"):
            return "verified without an independent review round"
        if not req.get("evidence"):
            return "verified without evidence"
        return None
    if status in ("NOT_APPLICABLE", "CANDIDATE_DISABLED"):
        return None if _disposition(req) else "no recorded disposition"
    return f"status {status}"


def requirement_assessment(backlog: Mapping[str, Any]) -> dict[str, Any]:
    reqs = list(backlog.get("requirements") or [])
    unmet = []
    by_status: dict[str, int] = {}
    for req in reqs:
        by_status[str(req.get("status"))] = by_status.get(str(req.get("status")), 0) + 1
        problem = requirement_problem(req)
        if problem:
            unmet.append({"id": req.get("id"), "status": req.get("status"), "review_status": req.get("review_status"), "reason": problem})
    return {"total": len(reqs), "met": len(reqs) - len(unmet), "unmet_count": len(unmet), "unmet": unmet, "by_status": dict(sorted(by_status.items()))}


def refuse_go_if_mandatory_incomplete(backlog: Mapping[str, Any]) -> dict[str, Any]:
    """P1-C-02: a GO is refused while any mandatory requirement is not verified (every backlog item is mandatory)."""
    assessment = requirement_assessment(backlog)
    refused = assessment["unmet_count"] > 0 or assessment["total"] == 0
    return {"refused": refused, "reason": ("no requirements recorded" if assessment["total"] == 0 else
                                           f"{assessment['unmet_count']} mandatory requirement(s) not verified") if refused else "all mandatory requirements verified",
            "unmet": assessment["unmet"]}


def verdict(backlog: Mapping[str, Any]) -> dict[str, Any]:
    """P1-S-03: list every non-verified item; the best this function can say is that GO is not refused by the backlog."""
    refusal = refuse_go_if_mandatory_incomplete(backlog)
    return {"go_refused_by_backlog": refusal["refused"], "reason": refusal["reason"], "non_verified": refusal["unmet"],
            "allowed_verdicts": list(VERDICTS), "issued_by": "NOBODY: only a recorded independent gate record can carry a verdict"}


# ----------------------------------------------------------------------------------------------- CI evidence
class CIProvider:
    """Source of CI results for an exact commit. Implementations must be read-only."""

    def check(self, repo: Path, sha: str) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError


class UnavailableCIProvider(CIProvider):
    def __init__(self, reason: str = "no CI provider configured") -> None:
        self.reason = reason

    def check(self, repo: Path, sha: str) -> dict[str, Any]:
        return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "reason": self.reason}


GH_RUN_FIELDS = "databaseId,workflowName,status,conclusion,headSha,url,event"
_OK_CONCLUSIONS = frozenset({"success", "skipped", "neutral"})


def classify_runs(runs: Sequence[Mapping[str, Any]], sha: str) -> dict[str, Any]:
    """Decide from run records. Runs whose headSha is not exactly ``sha`` are ignored (never counted as evidence)."""
    exact = [r for r in runs if isinstance(r, Mapping) and shas_match(r.get("headSha"), sha) and len(str(r.get("headSha", ""))) == len(sha)]
    ignored = len(runs) - len(exact)
    summary = [{"workflow": r.get("workflowName"), "status": r.get("status"), "conclusion": r.get("conclusion"),
                "url": r.get("url"), "event": r.get("event")} for r in exact]
    if not exact:
        return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "ignored_other_sha_runs": ignored,
                "reason": "no CI run recorded for the exact head SHA"}
    if any(r.get("status") != "completed" for r in exact):
        return {"status": "PENDING", "sha": sha, "runs": summary, "ignored_other_sha_runs": ignored, "reason": "a CI run for head has not completed"}
    failed = [r for r in exact if r.get("conclusion") not in _OK_CONCLUSIONS]
    if failed:
        return {"status": "FAIL", "sha": sha, "runs": summary, "ignored_other_sha_runs": ignored, "reason": f"{len(failed)} CI run(s) did not succeed"}
    if not any(r.get("conclusion") == "success" for r in exact):
        return {"status": "NOT_VERIFIED", "sha": sha, "runs": summary, "ignored_other_sha_runs": ignored, "reason": "no successful CI run for head"}
    return {"status": "PASS", "sha": sha, "runs": summary, "ignored_other_sha_runs": ignored, "reason": "all CI runs for the exact head SHA succeeded"}


class GitHubCLIProvider(CIProvider):
    """Reads CI runs with the GitHub CLI. Fixed argv, read-only (``gh run list``), no shell, bounded time."""

    def __init__(self, runner: Callable[..., Any] | None = None, timeout: int = 60) -> None:
        self._runner = runner or subprocess.run
        self.timeout = timeout

    @staticmethod
    def argv(sha: str) -> list[str]:
        return ["gh", "run", "list", "--commit", sha, "--json", GH_RUN_FIELDS, "--limit", "100"]

    def check(self, repo: Path, sha: str) -> dict[str, Any]:
        if not re.fullmatch(r"[0-9a-f]{40,64}", sha or ""):
            return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "reason": "head SHA is not a full commit id"}
        env = dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
        try:
            proc = self._runner(self.argv(sha), cwd=str(repo), capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=self.timeout, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "reason": f"gh unavailable: {type(exc).__name__}"}
        if getattr(proc, "returncode", 1) != 0:
            return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "reason": "gh run list failed (not authenticated, offline or no remote)"}
        try:
            runs = json.loads(proc.stdout or "[]")
        except ValueError:
            return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "reason": "gh returned unparseable output"}
        if not isinstance(runs, list):
            return {"status": "NOT_VERIFIED", "sha": sha, "runs": [], "reason": "gh returned an unexpected shape"}
        return classify_runs(runs, sha)


# ----------------------------------------------------------------------------------------------- independent records
def _load_record(path: Path) -> tuple[Any, str | None]:
    if not path.is_file():
        return None, None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, f"unreadable record: {type(exc).__name__}"


GATE_KEY_NAME = "gate-record"


def sign_gate_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Operator-side: attach an HMAC attestation (platform key store, purpose ``gate-record``) to a verdict / FlowProof /
    browser-evidence / test-summary record. A record is *authenticated* only when this verifies; committing a YAML/JSON file
    proves nothing (anyone can commit one)."""
    from .execution import keys as _keys
    return _keys.sign_record(GATE_KEY_NAME, dict(record))


def record_authenticated(record: Any) -> bool:
    """True when the record carries a valid operator-key HMAC (see ``sign_gate_record``). Never raises."""
    try:
        from .execution import keys as _keys
        return isinstance(record, Mapping) and _keys.verify_record(GATE_KEY_NAME, dict(record))
    except Exception:  # noqa: BLE001 - an unreadable key store means unauthenticated, never authenticated
        return False


UNAUTH_NOTE = ("unauthenticated: the record is not HMAC-attested by the operator key (committing a file is not proof); "
               "it can support CANDIDATE_FOR_GATE only and must not be read as an independent verdict")


def _evidence_refs_problems(refs: Any, repo: Path) -> list[str]:
    problems: list[str] = []
    if not isinstance(refs, list) or not refs:
        return ["evidence refs must be a non-empty list"]
    independent = 0
    for item in refs:
        entry = {"path": item, "kind": "repo_file"} if isinstance(item, str) else item
        if not isinstance(entry, Mapping):
            problems.append("evidence ref must be a path or a mapping")
            continue
        kind = entry.get("kind", "repo_file")
        path = entry.get("path") or entry.get("ref")
        if kind not in EVIDENCE_KINDS:
            problems.append(f"evidence kind {kind!r} is not one of {list(EVIDENCE_KINDS)}")
            continue
        if not isinstance(path, str) or not path.strip():
            problems.append("evidence ref needs a path/ref")
            continue
        if kind == "external_tool_output":
            if not str(entry.get("provenance") or "").strip():
                problems.append(f"external tool output {path!r} carries no provenance (tool, version, retrieval)")
            continue
        independent += 1
        if kind == "repo_file":
            problem = bk._evidence_problem(path, repo)
            if problem:
                problems.append(problem)
    if independent == 0 and not problems:
        problems.append("a gate cannot be satisfied by external-tool output alone; cite at least one repository file or CI run")
    return problems


def _record_only_successor(repo: Path, reviewed: str, head: str) -> bool:
    """True when ``reviewed`` is an ancestor of ``head`` and everything since touched only the gate record directory
    (committing the record itself necessarily creates a new commit)."""
    rc, full = _git(repo, "rev-parse", "--verify", f"{reviewed}^{{commit}}")
    if rc != 0:
        return False
    rc, _ = _git(repo, "merge-base", "--is-ancestor", full.strip(), head)
    if rc != 0:
        return False
    rc, names = _git(repo, "diff", "--name-only", full.strip(), head)
    files = [n.strip() for n in names.splitlines() if n.strip()]
    return rc == 0 and bool(files) and all(f.startswith(GATE_DIR + "/") for f in files)


def validate_gate_record(record: Any, repo: Path, head: str | None, *, verdicts: Sequence[str], implementers: set[str],
                         today: date | None = None, kind: str = "release gate") -> dict[str, Any]:
    """Validate an independent record. state: VALID | STALE | INVALID. A STALE record is structurally sound but was
    issued for a different SHA; it is reported and never promoted."""
    problems: list[str] = []
    if not isinstance(record, Mapping):
        return {"state": "INVALID", "problems": [f"{kind} record is not a mapping"]}
    value = record.get("verdict")
    if value not in verdicts:
        problems.append(f"verdict {value!r} is not one of {list(verdicts)}")
    reviewer = record.get("reviewer")
    ident = reviewer.get("identity") if isinstance(reviewer, Mapping) else None
    if not isinstance(ident, str) or not ident.strip():
        problems.append("reviewer.identity is required")
    else:
        distinct = check_distinct_identity(ident, implementers)
        if not distinct["ok"]:
            problems.append(distinct["reason"])
    if isinstance(reviewer, Mapping) and not str(reviewer.get("role") or "").strip():
        problems.append("reviewer.role is required")
    elif not isinstance(reviewer, Mapping):
        problems.append("reviewer must be a mapping with identity and role")
    reviewed = record.get("head_sha")
    if not _norm_sha(reviewed):
        problems.append("head_sha (the SHA reviewed) is required")
    when = record.get("date")
    try:
        parsed = when if isinstance(when, date) and not isinstance(when, datetime) else (when.date() if isinstance(when, datetime) else date.fromisoformat(str(when)[:10]))
        if parsed > (today or date.today()) + timedelta(days=1):
            problems.append("record date is in the future")
    except (ValueError, TypeError):
        problems.append("date must be an ISO date")
    problems += _evidence_refs_problems(record.get("evidence"), repo)
    if problems:
        return {"state": "INVALID", "problems": problems, "verdict": value if value in verdicts else None}
    auth = record_authenticated(record)
    if shas_match(reviewed, head):
        return {"state": "VALID", "problems": [], "verdict": value, "head_sha_reviewed": reviewed, "reviewer": dict(reviewer), "date": str(when),
                "authenticated": auth}
    if head and _record_only_successor(repo, str(reviewed), head):
        return {"state": "VALID", "problems": [], "verdict": value, "head_sha_reviewed": reviewed, "reviewer": dict(reviewer),
                "date": str(when), "note": "head differs from the reviewed SHA only by gate-record commits", "authenticated": auth}
    return {"state": "STALE", "problems": [f"record was issued for {reviewed!r}, head is {head!r}"], "verdict": None,
            "recorded_verdict": value, "head_sha_reviewed": reviewed}


def flowproof_state(repo: Path, head: str | None, manifest_path: Path | None, implementers: set[str], today: date | None) -> dict[str, Any]:
    """FlowProof is an external, independent gate: this function only reads its recorded verdict, never produces one."""
    manifest = manifest_path or (repo / ".shabi" / "project.yaml")
    data, err = _load_record(manifest)
    enabled = isinstance(data, Mapping) and isinstance((data.get("flowproof")), Mapping) and data["flowproof"].get("enabled") is True
    if err:
        return {"enabled": None, "state": "NOT_VERIFIED", "reason": f"project manifest {err}", "blocking": True}
    if not enabled:
        return {"enabled": False, "state": "NOT_APPLICABLE", "reason": "FlowProof not enabled by the project manifest (or no manifest)", "blocking": False}
    record, rerr = _load_record(repo / FLOWPROOF_RELPATH)
    if record is None and rerr is None:
        return {"enabled": True, "state": "NOT_RUN", "reason": "no independent FlowProof verdict record exists; the platform never synthesizes one", "blocking": True}
    if rerr:
        return {"enabled": True, "state": "INVALID", "reason": rerr, "blocking": True}
    checked = validate_gate_record(record, repo, head, verdicts=FLOWPROOF_VERDICTS, implementers=implementers, today=today, kind="FlowProof")
    if checked["state"] != "VALID":
        return {"enabled": True, "state": checked["state"], "reason": "; ".join(checked["problems"]), "blocking": True}
    if checked["verdict"] != "PASS":
        return {"enabled": True, "state": checked["verdict"], "reason": "independent FlowProof verdict is not PASS", "blocking": True,
                "reviewer": checked.get("reviewer")}
    auth = bool(checked.get("authenticated"))
    return {"enabled": True, "state": "PASS", "blocking": False, "reviewer": checked.get("reviewer"), "authenticated": auth,
            "reason": "independent FlowProof record matches head" + ("" if auth else "; " + UNAUTH_NOTE)}


# ----------------------------------------------------------------------------------------------- version
def _read_versions(repo: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"VERSION": None, "pyproject": None}
    try:
        out["VERSION"] = (repo / "VERSION").read_text(encoding="utf-8").strip() or None
    except OSError:
        pass
    try:
        import tomllib
        out["pyproject"] = (tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8")).get("project") or {}).get("version")
    except (OSError, ValueError, ImportError):
        pass
    return out


def target_version(backlog: Mapping[str, Any]) -> str | None:
    explicit = backlog.get("target_version")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().lstrip("v")
    rel = backlog.get("release")
    return str(rel).strip().lstrip("v") if isinstance(rel, str) and rel.strip() else None


def _changelog_finalized(repo: Path, target: str) -> bool:
    try:
        text = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    except OSError:
        return False
    for line in text.splitlines():
        if re.match(rf"^##\s*\[?v?{re.escape(target)}\b", line) and not re.search(r"unreleased|in progress", line, re.I):
            return True
    return False


# ----------------------------------------------------------------------------------------------- evaluation
DEFAULT_BRANCH = "main"


def default_branch_protection_provider() -> "bp.Provider":
    """Production source of the branch-protection document (``gh api``, read-only). Tests replace this seam."""
    return bp.GhCLIProvider()


# Functional UI files (P1-H-14). Tests, docs, fixtures and vendored libraries are not functional UI.
UI_SUFFIXES = (".html", ".htm", ".css", ".scss", ".sass", ".less", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx",
               ".vue", ".svelte", ".astro")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbd7a1b6"
UI_EXCLUDED_PREFIXES = ("tests/", "docs/", "benchmarks/", "examples/", "generated/", "prompts/")
BROWSER_EVIDENCE_GLOB = "docs/release/v0.4.0/evidence/*browser*.json"


def is_functional_ui_path(path: str) -> bool:
    p = path.replace("\\", "/").lstrip("./")
    return p.lower().endswith(UI_SUFFIXES) and not p.startswith(UI_EXCLUDED_PREFIXES) and "/vendor/" not in p


def _changed_paths(repo: Path, rev_range: str) -> list[str] | None:
    rc, out = _git(repo, "diff", "--name-only", *rev_range.split())
    return [x.strip() for x in out.splitlines() if x.strip()] if rc == 0 else None


def browser_evidence_assessment(repo: Path, head: str | None, base: str = DEFAULT_BRANCH) -> dict[str, Any]:
    """Changed functional UI files without passing real-browser evidence recorded at/after the last UI change are NOT VERIFIED."""
    rc, mb = _git(repo, "merge-base", base, "HEAD")
    mb = mb.strip()
    baseline = base
    if rc == 0 and head and mb and shas_match(mb, head):
        # HEAD IS the default branch (or is contained in it): ``merge-base base HEAD`` is HEAD itself and would make every
        # change invisible (NOT_APPLICABLE). Compare against the previous release ref instead: the latest tag reachable from
        # HEAD, else the empty tree (every functional UI file then counts: fail closed, never silently NOT_APPLICABLE).
        rct, tag = _git(repo, "describe", "--tags", "--abbrev=0", "HEAD")
        tag = tag.strip()
        mb, baseline = (tag, f"tag {tag}") if rct == 0 and tag else (EMPTY_TREE, "the empty tree (no release tag)")
    if rc != 0 or not head or not mb:
        return {"state": "NOT_VERIFIED", "ui_files": [], "reason": f"cannot determine the changes against {base} (no merge-base)", "blocking": False}
    if mb == EMPTY_TREE:  # no baseline at all: every tracked file counts as changed
        rcl, listing = _git(repo, "ls-tree", "-r", "--name-only", "HEAD")
        changed = [x.strip() for x in listing.splitlines() if x.strip()] if rcl == 0 else None
    else:
        changed = _changed_paths(repo, f"{mb}..HEAD")
    if changed is None:
        return {"state": "NOT_VERIFIED", "ui_files": [], "baseline": baseline, "blocking": True,
                "reason": f"cannot list the changes against {baseline}: unknown changes are never assumed to be UI-free"}
    ui = sorted(p for p in (changed or []) if is_functional_ui_path(p))
    if not ui:
        return {"state": "NOT_APPLICABLE", "ui_files": [], "reason": f"no functional UI file changed against {baseline}", "baseline": baseline, "blocking": False}
    for path in sorted(repo.glob(BROWSER_EVIDENCE_GLOB)):
        rec, err = _load_record(path)
        summary = rec.get("summary") if isinstance(rec, Mapping) else None
        if err or not isinstance(summary, Mapping) or summary.get("failed") != 0 or not summary.get("passed"):
            continue
        rc2, _ = _git(repo, "merge-base", "--is-ancestor", str(rec.get("head_sha", "")), "HEAD")
        later = _changed_paths(repo, f"{rec.get('head_sha')}..HEAD") if rc2 == 0 else None
        if later is not None and not any(is_functional_ui_path(x) for x in later):
            auth = record_authenticated(rec)
            return {"state": "VERIFIED", "ui_files": ui, "evidence": path.relative_to(repo).as_posix(), "evidence_sha": rec["head_sha"], "blocking": False,
                    "authenticated": auth, "baseline": baseline,
                    "reason": "passing real-browser evidence recorded after the last functional UI change"
                              + ("" if auth else "; " + UNAUTH_NOTE)}
    return {"state": "NOT_VERIFIED", "ui_files": ui, "blocking": True,
            "reason": f"{len(ui)} functional UI file(s) changed against {baseline} without passing real-browser evidence at a SHA that includes them "
                      f"(expected {BROWSER_EVIDENCE_GLOB} with failed=0)"}


def evaluate_release(repo: str | os.PathLike, *, ci_provider: CIProvider | None = None, backlog_path: str | os.PathLike | None = None,
                     manifest_path: str | os.PathLike | None = None, today: date | None = None,
                     branch_protection_provider: "bp.Provider | None" = None,
                     protected_repo: str | None = None, protected_branch: str = DEFAULT_BRANCH) -> dict[str, Any]:
    """Preliminary readiness assessment. Output status is NOT_READY or CANDIDATE_FOR_GATE; never GO."""
    root = Path(repo).resolve()
    blockers: list[dict[str, str]] = []
    warnings: list[str] = []

    def block(code: str, detail: str) -> None:
        blockers.append({"code": code, "detail": detail})

    git = git_state(root)
    if git["error"] and git["sha"] is None:
        block("GIT_UNAVAILABLE", git["error"])
    elif not git["clean"]:
        block("DIRTY_TREE", f"{git.get('dirty_count', 'unknown')} uncommitted or untracked path(s): {git['dirty_paths'][:5]}")

    bpath = Path(backlog_path) if backlog_path else root / BACKLOG_RELPATH
    backlog: Mapping[str, Any] | None = None
    try:
        backlog = bk.load_backlog(bpath)
    except (bk.BacklogError, OSError, ValueError, yaml.YAMLError) as exc:
        block("BACKLOG_UNREADABLE", f"{type(exc).__name__}: {exc}")
    reqs: dict[str, Any] = {"total": 0, "met": 0, "unmet_count": 0, "unmet": [], "by_status": {}}
    target = None
    if backlog is not None:
        errors = bk.validate_backlog(backlog, root)
        if errors:
            block("BACKLOG_INVALID", f"{len(errors)} validation error(s); first: {errors[0]}")
        reqs = requirement_assessment(backlog)
        if reqs["total"] == 0:
            block("NO_REQUIREMENTS", "backlog lists no requirements")
        if reqs["unmet_count"]:
            block("REQUIREMENTS_UNMET", f"{reqs['unmet_count']} of {reqs['total']} mandatory requirements are not verified or dispositioned")
        target = target_version(backlog)

    versions = _read_versions(root)
    all_verified = bool(backlog is not None and reqs["total"] and reqs["unmet_count"] == 0)
    version: dict[str, Any] = {"target": target, "VERSION": versions["VERSION"], "pyproject": versions["pyproject"], "in_sync": False,
                               "bumped_to_target": False, "early_bump": False, "changelog_finalized": None}
    if versions["VERSION"] is None or versions["pyproject"] is None:
        block("VERSION_UNREADABLE", "VERSION or pyproject.toml project.version is missing")
    elif versions["VERSION"] != versions["pyproject"]:
        block("VERSION_OUT_OF_SYNC", f"VERSION {versions['VERSION']} != pyproject {versions['pyproject']}")
    else:
        version["in_sync"] = True
        if target:
            version["bumped_to_target"] = versions["VERSION"] == target
            if version["bumped_to_target"] and not all_verified:
                version["early_bump"] = True
                block("VERSION_BUMPED_EARLY", f"VERSION is {target} while mandatory requirements are not all verified; the bump claim is refused")
            elif not version["bumped_to_target"]:
                block("VERSION_NOT_AT_TARGET", f"VERSION is {versions['VERSION']}, target is {target}")
    if target:
        version["changelog_finalized"] = _changelog_finalized(root, target)
        if not version["changelog_finalized"]:
            block("CHANGELOG_NOT_FINALIZED", f"CHANGELOG.md has no finalized (non-Unreleased) section for {target}")

    head = git["sha"]
    provider = ci_provider or UnavailableCIProvider("no CI provider configured")
    ci = provider.check(root, head) if head else {"status": "NOT_VERIFIED", "sha": None, "runs": [], "reason": "no head SHA"}
    if not isinstance(ci, Mapping) or ci.get("status") not in ("PASS", "FAIL", "PENDING", "NOT_VERIFIED"):
        ci = {"status": "NOT_VERIFIED", "sha": head, "runs": [], "reason": "CI provider returned an invalid result"}
    elif ci.get("status") == "PASS" and (not head or not shas_match(ci.get("sha"), head)):
        ci = {"status": "NOT_VERIFIED", "sha": head, "runs": [], "reason": "CI provider reported a PASS for a different SHA"}
    if ci["status"] != "PASS":
        block("CI_NOT_GREEN_AT_HEAD", f"CI status at exact head is {ci['status']}: {ci.get('reason')}")

    bprot = bp.assess(protected_repo, protected_branch, root=root,
                      provider=branch_protection_provider if branch_protection_provider is not None else default_branch_protection_provider())
    if bprot["verdict"] != bp.PROTECTED:
        block("BRANCH_PROTECTION_" + bprot["verdict"],
              f"server-side protection of {bprot['repo'] or 'the repository'}:{bprot['branch']} is {bprot['verdict']} ({bprot['reason']}); "
              f"operator action: {bprot['operator_action']}")

    ui = browser_evidence_assessment(root, head)
    if ui["blocking"]:
        block("UI_CHANGES_WITHOUT_BROWSER_EVIDENCE", "NOT VERIFIED: " + ui["reason"] + f"; first files: {ui['ui_files'][:5]}")
    elif ui["state"] == "NOT_VERIFIED":
        warnings.append("browser evidence rule NOT VERIFIED: " + ui["reason"])

    implementers = implementer_identities(root) if head else set()
    flow = flowproof_state(root, head, Path(manifest_path) if manifest_path else None, implementers, today)
    if flow["blocking"]:
        block("FLOWPROOF_" + flow["state"], flow["reason"])

    record, rerr = _load_record(root / VERDICT_RELPATH)
    reported: dict[str, Any]
    gate_record: dict[str, Any]
    if rerr:
        gate_record = {"state": "INVALID", "problems": [rerr]}
    elif record is None:
        gate_record = {"state": "NOT_RECORDED", "problems": []}
    else:
        gate_record = validate_gate_record(record, root, head, verdicts=VERDICTS, implementers=implementers, today=today)
    if gate_record["state"] == "INVALID":
        block("GATE_RECORD_INVALID", "; ".join(gate_record["problems"]))
    elif gate_record["state"] == "STALE":
        warnings.append("gate verdict record is STALE (issued for another SHA); a new independent gate is required: " + "; ".join(gate_record["problems"]))
    elif gate_record["state"] == "VALID" and gate_record["verdict"] not in POSITIVE_VERDICTS:
        block("GATE_VERDICT_" + gate_record["verdict"].replace(" ", "_"), f"the independent gate recorded {gate_record['verdict']}")

    if gate_record["state"] == "VALID":
        if gate_record["verdict"] in POSITIVE_VERDICTS:
            reasons = [b["detail"] for b in blockers if b["code"] != "GATE_RECORD_INVALID"]
            reported = ({"state": "REFUSED", "verdict": None, "recorded_verdict": gate_record["verdict"],
                         "reasons": reasons} if reasons else
                        {"state": "RECORDED_INDEPENDENT_VERDICT", "verdict": gate_record["verdict"], "reviewer": gate_record["reviewer"],
                         "head_sha_reviewed": gate_record["head_sha_reviewed"], "date": gate_record["date"]})
        else:
            reported = {"state": "RECORDED_INDEPENDENT_VERDICT", "verdict": gate_record["verdict"], "reviewer": gate_record["reviewer"],
                        "head_sha_reviewed": gate_record["head_sha_reviewed"], "date": gate_record["date"]}
    else:
        reported = {"state": gate_record["state"], "verdict": None}
    unauth: list[str] = []
    if gate_record["state"] == "VALID":
        reported["authenticated"] = bool(gate_record.get("authenticated"))
        if not reported["authenticated"]:
            unauth.append("gate verdict record")
    if flow.get("state") == "PASS" and not flow.get("authenticated"):
        unauth.append("FlowProof record")
    if ui.get("state") == "VERIFIED" and not ui.get("authenticated"):
        unauth.append("browser evidence")
    for what in unauth:
        warnings.append(f"{what}: {UNAUTH_NOTE}")

    return {
        "schema": "shabi-release-gate-assessment/1",
        "release": backlog.get("release") if backlog is not None else None,
        "status": NOT_READY if blockers else CANDIDATE,
        "nature": "PRELIMINARY assessment from on-disk evidence; not a release verdict and never a GO",
        "head": {"sha": head, "branch": git["branch"], "clean": git["clean"], "dirty_paths": git["dirty_paths"]},
        "version": version,
        "requirements": {k: reqs[k] for k in ("total", "met", "unmet_count", "by_status")} | {"unmet": reqs["unmet"]},
        "ci": dict(ci),
        "branch_protection": bprot,
        "flowproof": flow,
        "browser_evidence": ui,
        "gate_record": gate_record,
        "reported_verdict": reported,
        "evidence_authentication": {"unauthenticated": unauth, "all_authenticated": not unauth,
                                    "note": "records without an operator-key attestation are CANDIDATE-strength at most"},
        "blockers": blockers,
        "warnings": warnings,
        "public_actions": "NONE: this tool never pushes, tags, publishes or changes visibility",
    }


def render_text(result: Mapping[str, Any]) -> str:
    lines = [f"Release gate (preliminary): {result['status']}", f"  head: {result['head']['sha']} on {result['head']['branch']} (clean={result['head']['clean']})",
             f"  requirements: {result['requirements']['met']}/{result['requirements']['total']} met",
             f"  CI at head: {result['ci']['status']}", f"  branch protection: {result['branch_protection']['verdict']}",
             f"  FlowProof: {result['flowproof']['state']}",
             f"  independent verdict: {result['reported_verdict']['state']}" + (f" -> {result['reported_verdict']['verdict']}" if result['reported_verdict'].get('verdict') else "")]
    if result["blockers"]:
        lines.append("Blockers:")
        lines += [f"  - [{b['code']}] {b['detail']}" for b in result["blockers"]]
    lines += [f"Warning: {w}" for w in result["warnings"]]
    return "\n".join(lines)


__all__ = ["sign_gate_record", "record_authenticated", "browser_evidence_assessment", "is_functional_ui_path", "CIProvider", "GitHubCLIProvider", "UnavailableCIProvider", "check_distinct_identity", "check_evidence_sha", "classify_runs",
           "evaluate_release", "refuse_go_if_mandatory_incomplete", "render_text", "requirement_assessment", "shas_match", "validate_gate_record", "verdict"]
