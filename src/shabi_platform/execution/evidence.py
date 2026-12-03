"""Content-addressed evidence store and evidence derivation from REAL actions.

Evidence blobs are canonical JSON stored at ``<evidence_dir>/<sha256-hex>.json``
and referenced as ``sha256:<hex>``. Evidence is derived only from the
boundary's action ledger (exit codes, output hashes, SHAs) -- never from
provider claims.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping
from shabi_platform.fsutil import replace_retry


def canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode("utf-8")


class EvidenceStore:
    def __init__(self, directory: str | os.PathLike):
        self.dir = Path(directory)

    def put(self, data: Any) -> str:
        blob = canonical(data)
        digest = hashlib.sha256(blob).hexdigest()
        path = self.dir / f"{digest}.json"
        if not path.exists():
            self.dir.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=digest[:8] + ".", suffix=".tmp", dir=str(self.dir))
            with os.fdopen(fd, "wb") as fh:
                fh.write(blob)
                fh.flush()
                os.fsync(fh.fileno())
            replace_retry(tmp, path)
        return f"sha256:{digest}"

    def get(self, ref: str) -> Any:
        digest = self._digest(ref)
        blob = (self.dir / f"{digest}.json").read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError(f"evidence object {ref} is corrupt (hash mismatch)")
        return json.loads(blob)

    @staticmethod
    def _digest(ref: str) -> str:
        if not isinstance(ref, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", ref):
            raise ValueError(f"not a content address: {ref!r}")
        return ref.split(":", 1)[1]

    def exists(self, ref: str) -> bool:
        try:
            self.get(ref)
            return True
        except (OSError, ValueError):
            return False

    def verify(self, evidence: Mapping[str, Any] | None) -> list[str]:
        """Re-hash every referenced object; returns problems (empty == verified)."""
        problems: list[str] = []
        if not isinstance(evidence, Mapping) or not evidence:
            return ["no evidence"]
        for name, item in sorted(evidence.items()):
            ref = item.get("ref") if isinstance(item, Mapping) else None
            try:
                self.get(ref)
            except (OSError, ValueError) as exc:
                problems.append(f"evidence {name!r}: {exc}")
        return problems


# --------------------------------------------------------- classification

def classify_failure(output: str, rules: list[Mapping[str, Any]], *, timed_out: bool = False) -> str:
    if timed_out:
        return "timeout"
    for rule in rules:
        if re.search(rule["regex"], output, re.MULTILINE):
            return rule["class"]
    return "unknown"


_SUMMARY = re.compile(r"(\d+) (passed|failed|skipped|xfailed|xpassed|error|errors|deselected)")


def parse_pytest_counts(output: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    lines = [ln for ln in output.splitlines() if re.search(r"\b(passed|failed|error|errors|skipped)\b", ln) and " in " in ln]
    for key, name in _SUMMARY.findall(lines[-1] if lines else ""):
        counts[name.replace("errors", "error")] = int(key)
    return counts


def count_assertions(root: str | os.PathLike) -> int:
    """Number of NON-TRIVIAL ``assert`` statements in test files under ``root`` (ast based; ``assert True`` does not count)."""
    from ..tdd_evidence import is_trivial_assert
    total = 0
    for dirpath, dirs, files in os.walk(str(root)):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", ".pytest_cache"}]
        for f in files:
            if f.startswith("test_") and f.endswith(".py") or f.endswith("_test.py"):
                try:
                    tree = ast.parse(Path(dirpath, f).read_text(encoding="utf-8"))
                except (OSError, SyntaxError, UnicodeDecodeError):
                    continue
                total += sum(isinstance(n, ast.Assert) and not is_trivial_assert(n) for n in ast.walk(tree))
    return total


JUNIT_MAX_BYTES = 5 * 1024 * 1024


def parse_junit(path: str | os.PathLike | None) -> dict | None:
    """Parse the pytest junit report the RUNNER injected (``--junitxml=<runner-owned path>``).
    Returns None when missing/oversized/unparseable -- never trusts stdout instead."""
    if not path:
        return None
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size > JUNIT_MAX_BYTES:
            return None
        raw = p.read_bytes()
        import xml.etree.ElementTree as ET
        root = ET.fromstring(raw)
    except (OSError, ValueError, Exception):  # malformed XML of any kind => no report
        return None
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    cases = []
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for suite in suites:
        for k in totals:
            try:
                totals[k] += int(suite.get(k, 0))
            except ValueError:
                pass
        for tc in suite.iter("testcase"):
            outcome, typ, text, msg = "passed", None, "", ""
            for child in tc:
                if child.tag in ("failure", "error", "skipped"):
                    outcome = {"failure": "failed", "error": "error", "skipped": "skipped"}[child.tag]
                    typ = child.get("type") or ""
                    msg = (child.get("message") or "")[:1000]
                    text = (msg + "\n" + (child.text or ""))[:4000]
                    break
            cases.append({"classname": tc.get("classname", ""), "name": tc.get("name", ""), "outcome": outcome,
                          "type": typ, "message": msg, "text": text})
    return {"sha256": hashlib.sha256(raw).hexdigest(), "totals": totals, "cases": cases[:500]}


def junit_cases_for(test_id: str, cases: list[dict]) -> list[dict]:
    """junit testcases that correspond to a pytest node id (``tests/test_x.py::test_y``)."""
    head, _, rest = str(test_id).partition("::")
    module = head[:-3] if head.endswith(".py") else head
    module = module.replace("\\", "/").strip("/").replace("/", ".")
    name = rest.split("::")[-1].split("[")[0] if rest else None
    out = []
    for c in cases:
        cn = c["classname"]
        if cn == module or cn.startswith(module + "."):
            if name is None or c["name"].split("[")[0] == name:
                out.append(c)
    return out


def _assertion(case: dict) -> bool:
    """A real assertion failure: pytest's failure MESSAGE (reprcrash line) starts with ``assert`` or
    ``AssertionError``. The traceback body is deliberately NOT searched: a test body can print anything."""
    return case["outcome"] == "failed" and (
        bool(re.match(r"\s*(assert\b|AssertionError)", case.get("message") or "")) or (case.get("type") or "") == "AssertionError")


def evaluate_action(spec: Mapping[str, Any], rec: Mapping[str, Any], stdout: bytes, stderr: bytes,
                    rules: list[Mapping[str, Any]], junit: dict | None = None) -> dict:
    """Decide from a REAL ledger record whether the declared expectation was met.

    For pytest commands the verdict comes from the runner-injected junit report, never from
    stdout (a command can print anything). A tdd_phase command without a parsable report fails."""
    expect = spec.get("expect", "zero")
    text = (stdout + b"\n" + stderr).decode("utf-8", "replace")
    exit_code = rec.get("exit_code")
    reasons: list[str] = []
    failure_reason = None
    bad_run = rec.get("timed_out") or rec.get("cancelled") or rec.get("output_limit_exceeded") or rec.get("error") \
        or exit_code is None
    if bad_run:
        reasons.append("run did not complete (timeout/cancel/output cap/launch error)")
    is_pytest = rec.get("template") is not None and str(rec.get("template")).startswith("pytest")
    tdd = bool(spec.get("tdd_phase"))
    matched: list[dict] = []
    if is_pytest and junit is None and tdd and not bad_run:
        reasons.append("no verifiable junit report from the runner-injected --junitxml; test outcome cannot be trusted")
    if exit_code != 0:
        if is_pytest and junit is not None:
            matched = junit_cases_for(spec.get("test_id", ""), junit["cases"]) if tdd else []
            failing = [c for c in junit["cases"] if c["outcome"] in ("failed", "error")]
            if matched and all(_assertion(c) for c in matched if c["outcome"] == "failed") and any(
                    c["outcome"] == "failed" for c in matched):
                failure_reason = "assertion_failure"
            else:
                blob = "\n".join((c.get("type") or "") + "\n" + (c.get("text") or "") for c in failing)
                failure_reason = classify_failure(blob, rules, timed_out=bool(rec.get("timed_out")))
                if failure_reason == "assertion_failure":
                    # text in a traceback body proves nothing (a test can print/contain anything);
                    # only the junit failure MESSAGE of the declared test counts, handled above.
                    failure_reason = "unknown"
                if failure_reason == "unknown" and not failing and tdd:
                    failure_reason = "collection_error" if not junit["cases"] else "unknown"
        elif not is_pytest:
            failure_reason = classify_failure(text, rules, timed_out=bool(rec.get("timed_out")))
        else:
            failure_reason = "unknown" if not rec.get("timed_out") else "timeout"
    if is_pytest and junit is not None and tdd and not bad_run:
        matched = junit_cases_for(spec.get("test_id", ""), junit["cases"])
        if not matched and failure_reason in (None, "assertion_failure"):
            reasons.append(f"test id {spec.get('test_id')!r} does not appear in the junit report")
        if exit_code == 0 and matched and not all(c["outcome"] == "passed" for c in matched):
            reasons.append("exit status 0 but the declared test did not pass in the junit report")
    if not bad_run:
        if expect == "zero" and exit_code != 0:
            reasons.append(f"expected exit 0, got {exit_code}")
        elif expect == "zero" and is_pytest and junit is not None and (
                junit["totals"]["failures"] or junit["totals"]["errors"]):
            reasons.append("junit report records failures/errors despite exit 0")
        elif expect == "nonzero":
            if exit_code == 0:
                reasons.append("expected a failing run, but it passed")
            elif spec.get("tdd_phase") == "RED" and failure_reason != "assertion_failure":
                reasons.append(f"RED failed for the wrong reason ({failure_reason}); not an assertion failure")
    if rec.get("violations"):
        reasons.append("changed paths outside allowed_paths")
    return {"passed": not reasons, "reasons": reasons, "failure_reason": failure_reason}


def build_evidence_object(task: Mapping[str, Any], spec: Mapping[str, Any], rec: Mapping[str, Any], verdict: Mapping[str, Any],
                          stdout: bytes, stderr: bytes, *, base_sha: str, tests: dict | None, assertions: int | None,
                          plan_id: str = "", task_content_hash: str = "", junit: dict | None = None) -> dict:
    return {
        "plan_id": plan_id, "task_content_hash": task_content_hash,
        "task_id": task["id"], "evidence_name": spec.get("evidence"), "name": spec.get("name"),
        "argv": list(spec.get("argv") or []), "exit_code": rec.get("exit_code"), "expect": spec.get("expect", "zero"),
        "timed_out": bool(rec.get("timed_out")), "stdout_sha256": rec.get("stdout_sha256"),
        "stderr_sha256": rec.get("stderr_sha256"), "stdout_tail": stdout[-2000:].decode("utf-8", "replace"),
        "base_sha": base_sha, "executed_sha": rec.get("executed_sha"), "started_at": rec.get("started_at"),
        "finished_at": rec.get("finished_at"), "tdd_phase": spec.get("tdd_phase"), "test_id": spec.get("test_id"),
        "failure_reason": verdict.get("failure_reason"), "passed": verdict["passed"], "reasons": verdict.get("reasons", []),
        "tests": tests, "assertions": assertions, "changed_files": rec.get("changed_files", []),
        "contained": rec.get("contained"), "template": rec.get("template"),
        "junit": ({"sha256": junit["sha256"], "totals": junit["totals"], "cases": junit["cases"][:50]} if junit else None),
    }


def tdd_records_from_store(plan: Mapping[str, Any], store: EvidenceStore) -> list[dict]:
    """Assemble ``tdd_evidence`` records from stored evidence objects of tasks that
    carry a tdd_phase. Only objects whose hash verifies are used."""
    objs: list[dict] = []
    for t in plan["tasks"]:
        for item in (t.get("evidence") or {}).values():
            try:
                obj = store.get(item.get("ref"))
            except (OSError, ValueError, AttributeError):
                continue
            if obj.get("tdd_phase"):
                objs.append(obj)
    objs.sort(key=lambda o: o.get("started_at") or 0)
    greens = [o for o in objs if o["tdd_phase"] == "GREEN"]
    target = greens[-1]["executed_sha"] if greens else (objs[-1]["executed_sha"] if objs else None)
    records = []
    for o in objs:
        outcome = "passed" if o["exit_code"] == 0 else ("error" if o["failure_reason"] in
                                                      ("import_error", "collection_error", "syntax_error") else "failed")
        counts = o.get("tests") or {}
        rec = {"test_id": o["test_id"], "base_sha": o["base_sha"], "target_sha": target, "executed_sha": o["executed_sha"],
               "command": o["argv"], "exit_status": o["exit_code"], "outcome": outcome, "phase": o["tdd_phase"],
               "skipped": counts.get("skipped", 0), "xfailed": counts.get("xfailed", 0),
               "trust": o.get("trust") or "target_code_self_reported"}
        if o["exit_code"] != 0:
            rec["failure_reason"] = o["failure_reason"]
        records.append((o, rec))
    # tests/assertions before/after: RED supplies "before", GREEN "after"
    reds = [o for o, _ in records if o["tdd_phase"] == "RED"]
    if reds:
        before_tests = sum((reds[0].get("tests") or {}).get(k, 0) for k in ("passed", "failed", "error", "skipped", "xfailed"))
        before_asserts = reds[0].get("assertions")
        for o, rec in records:
            if o["tdd_phase"] == "GREEN":
                rec["tests_before"] = before_tests
                rec["tests_after"] = sum((o.get("tests") or {}).get(k, 0) for k in ("passed", "failed", "error", "skipped", "xfailed"))
                if before_asserts is not None and o.get("assertions") is not None:
                    rec["assertions_before"], rec["assertions_after"] = before_asserts, o["assertions"]
    return [r for _, r in records]
