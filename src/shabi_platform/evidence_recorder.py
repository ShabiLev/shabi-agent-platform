"""Run-evidence recorder (P1-R-02): one JSON record per recorded command under ``docs/release/v0.4.0/evidence/runs/``.

A record carries the command (redacted), environment, tool versions, the exact head SHA and tree state, and a result of ``pass``, ``fail`` or
``skip``. ``fail`` and ``skip`` REQUIRE a reason; ``pass`` is derived from an exit code of 0 only. Nothing is estimated: when the recorder runs the
command itself the exit code is the process exit code, and when a result is ingested the record says so (``source``). Output is stored only as a
bounded, redacted tail. Records are written atomically and never overwritten.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from .fsutil import replace_retry
from .redaction import redact_text

RUNS_RELDIR = "docs/release/v0.4.0/evidence/runs"
SCHEMA = "shabi-run-evidence/1"
RESULTS = ("pass", "fail", "skip")
MAX_TAIL = 4000


class EvidenceRecorderError(ValueError):
    pass


def _git(root: Path, *args: str) -> tuple[int, str]:
    try:
        cp = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return cp.returncode, cp.stdout.strip()


def environment() -> dict[str, str]:
    return {"platform": platform.platform(), "python": platform.python_version(), "implementation": platform.python_implementation()}


def _versions(root: Path) -> dict[str, str]:
    try:
        platform_version = (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        platform_version = "NOT_RECORDED"
    rc, gv = _git(root, "--version")
    return {"platform_version_file": platform_version, "git": gv if rc == 0 else "NOT_RECORDED"}


def scrub(text: str, root: Path) -> str:
    """Make a record portable and free of personal paths: the interpreter becomes ``python``, the repo ``<repo>``, the home directory ``<home>``."""
    pairs = [(sys.executable, "python"), (str(root), "<repo>"), (str(Path.home()), "<home>")]
    for needle, repl in pairs:
        for variant in {needle, needle.replace("\\", "/"), needle.replace("\\", "\\\\")}:
            if variant:
                text = text.replace(variant, repl)
    return text


def build_record(root: str | os.PathLike, command: Sequence[str], result: str, *, exit_code: int | None = None, reason: str | None = None,
                 output: str | None = None, seconds: float | None = None, source: str = "ingested (the recorder did not run this command)") -> dict[str, Any]:
    root = Path(root).resolve()
    if result not in RESULTS:
        raise EvidenceRecorderError(f"result must be one of {RESULTS}")
    if result in ("fail", "skip") and not (reason or "").strip():
        raise EvidenceRecorderError(f"a {result} record requires a reason")
    if result == "pass" and exit_code not in (0, None):
        raise EvidenceRecorderError("a pass record cannot carry a non-zero exit code")
    if not command:
        raise EvidenceRecorderError("command must not be empty")
    rc, head = _git(root, "rev-parse", "HEAD")
    _, porcelain = _git(root, "status", "--porcelain")
    cmd_text, _ = redact_text(scrub(" ".join(str(c) for c in command), root))
    tail, _ = redact_text(scrub((output or "")[-MAX_TAIL:], root))
    return {
        "schema": SCHEMA, "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "command": cmd_text,
        "result": result, "exit_code": exit_code, "reason": (reason or "").strip() or None, "seconds": None if seconds is None else round(seconds, 2),
        "head_sha": head if rc == 0 and head else None, "tree_clean": (porcelain == "") if rc == 0 else None,
        "environment": environment(), "versions": _versions(root), "source": source, "output_tail": tail,
    }


def write_record(root: str | os.PathLike, record: Mapping[str, Any]) -> Path:
    root = Path(root).resolve()
    directory = root / RUNS_RELDIR
    directory.mkdir(parents=True, exist_ok=True)
    body = json.dumps(record, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:10]
    stamp = str(record["recorded_at"]).replace(":", "").replace("-", "")
    path = directory / f"{stamp}-{str(record.get('head_sha') or 'nohead')[:7]}-{digest}.json"
    if path.exists():
        raise EvidenceRecorderError(f"refusing to overwrite {path.name}")
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(body, encoding="utf-8", newline="\n")
    replace_retry(tmp, path)
    return path


def run_and_record(root: str | os.PathLike, command: Sequence[str], *, timeout: int = 600) -> tuple[dict[str, Any], Path]:
    """Run ``command`` (argv list, no shell) in ``root`` and record the real exit code. A timeout is recorded as ``fail`` with the reason."""
    root = Path(root).resolve()
    t0 = time.monotonic()
    try:
        cp = subprocess.run(list(command), cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, shell=False)
        result = "pass" if cp.returncode == 0 else "fail"
        rec = build_record(root, command, result, exit_code=cp.returncode, reason=None if result == "pass" else f"exit code {cp.returncode}",
                           output=(cp.stdout or "") + (cp.stderr or ""), seconds=time.monotonic() - t0, source="executed by the recorder")
    except subprocess.TimeoutExpired:
        rec = build_record(root, command, "fail", exit_code=None, reason=f"timed out after {timeout}s", seconds=time.monotonic() - t0, source="executed by the recorder")
    except OSError as exc:
        rec = build_record(root, command, "fail", exit_code=None, reason=f"could not start: {type(exc).__name__}", source="executed by the recorder")
    return rec, write_record(root, rec)


def key_commands() -> list[list[str]]:
    """The candidate's key commands (P1-R-02). The full test suite is deliberately NOT here: it is recorded by its own run."""
    py = sys.executable
    return [[py, "-m", "shabi_platform.cli", "audit"], [py, "-m", "shabi_platform.cli", "security-scan", "."],
            [py, "-m", "shabi_platform.docs_gen", "--check"], [py, "-m", "shabi_platform.cli", "backlog", "validate"]]


def record_key_commands(root: str | os.PathLike, *, timeout: int = 600) -> list[tuple[dict[str, Any], Path]]:
    """Run each key command through the recorder (real exit codes, nothing hand-written) and add an explicit ``skip`` record naming the
    full suite with the reason it was not run here."""
    root = Path(root).resolve()
    out = [run_and_record(root, cmd, timeout=timeout) for cmd in key_commands()]
    rec = build_record(root, ["pytest", "tests"], "skip", reason="the full test suite is not executed by the key-command recorder; "
                       "its result is recorded separately (evidence/test-summary.json) and must be re-run at the release SHA")
    out.append((rec, write_record(root, rec)))
    return out


def read_records(root: str | os.PathLike) -> list[dict[str, Any]]:
    directory = Path(root) / RUNS_RELDIR
    out: list[dict[str, Any]] = []
    for p in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            out.append({"schema": "INVALID", "file": p.name})
    return out


if __name__ == "__main__":  # pragma: no cover - maintenance entry point: python -m shabi_platform.evidence_recorder -- <argv...>
    argv = sys.argv[1:]
    if argv[:1] == ["--key-commands"]:
        results = record_key_commands(Path.cwd())
        for r, w in results:
            print(f"{r['result']:4} {r['command'][:80]} -> {w.name}")
        sys.exit(0 if all(r["result"] != "fail" for r, _ in results) else 1)
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if not argv:
        sys.exit("usage: python -m shabi_platform.evidence_recorder (--key-commands | -- <command> [args...])")
    record, written = run_and_record(Path.cwd(), argv)
    print(f"{record['result']} -> {written}")
    sys.exit(0 if record["result"] == "pass" else 1)
