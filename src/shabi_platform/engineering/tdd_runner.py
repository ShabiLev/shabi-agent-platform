"""Runs the RED / GREEN / REFACTOR cycle for real by composing the execution runner (spec D2).

``run_tdd_cycle`` builds a small plan -- RED (the test, expected to fail at the base SHA for an
assertion reason), GREEN (the declared implementation commands, then the SAME test, expected to pass at
the new SHA), optional REFACTOR (declared refactor commands + the test again) and a broader run -- and
executes it through ``execution.runner.execute_plan`` with the given provider. Evidence is derived by the
runner from REAL recorded actions (exit codes, executed SHAs, pytest counts); the records handed to
``tdd_evidence.validate_cycle`` are assembled from the content-addressed evidence store, never from
anything the caller or a provider claims. Consequently:

* a RED that passes, or fails for an unintended reason (ImportError, collection error, ...), is not
  proven -> ``RED_NOT_PROVEN``; there is no way to supply a RED record by hand;
* weakened/removed assertions, skipped-as-pass and post-fix-only evidence are rejected by the validator;
* ``verify_records_against_store`` rejects externally supplied records that do not match stored evidence;
* approved exceptions are only ever applied through ``tdd_evidence`` rules.

Nothing here deletes or rewrites user code; the user's repository is only read (the runner clones it).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

from .. import plan_lifecycle as pl
from ..execution import runner as rn
from ..execution.evidence import EvidenceStore
from ..execution.provider import CONNECTED
from ..execution.sandbox import inspect_repo, SandboxError
from .. import tdd_evidence as te
from .common import EngineeringError

TDD_VERIFIED = "TDD_VERIFIED"
TDD_UNISOLATED = "TDD_UNISOLATED"  # cycle ran, but evidence is only self-reported by the target code
RED_NOT_PROVEN = "RED_NOT_PROVEN"
TDD_INVALID = "TDD_INVALID"
BASE_MISMATCH = "BASE_MISMATCH"


class TddRunnerError(EngineeringError):
    pass


def _cmd(name, argv, expect="zero", evidence=None, phase=None, test_id=None, timeout=None) -> dict:
    c: dict[str, Any] = {"name": name, "argv": list(argv), "expect": expect}
    if evidence:
        c["evidence"] = evidence
    if phase:
        c["tdd_phase"] = phase
        c["test_id"] = test_id
    if timeout:
        c["timeout"] = timeout
    return c


def build_cycle_plan(plan_id: str, root: str, *, test_id: str, test_argv: list[str], fix_commands: list[Mapping[str, Any]],
                     allowed_paths: list[str], refactor_commands: list[Mapping[str, Any]] | None = None,
                     broader_argv: list[str] | None = None, owner: str = "implementer") -> dict:
    if not test_id or not test_argv or not isinstance(test_argv, list):
        raise TddRunnerError("test_id and an argv test_argv are required")
    if not allowed_paths:
        raise TddRunnerError("allowed_paths are required: the cycle may only change declared paths")
    base = {"owner": owner, "risk": "low", "allowed_paths": list(allowed_paths), "max_retries": 0}
    tasks = [{**base, "id": "red", "acceptance_criteria": ["the test fails at the base SHA for an assertion reason"],
              "expected_evidence": ["red_run"],
              "commands": [_cmd("red_test", test_argv, "nonzero", "red_run", "RED", test_id)]}]
    green_cmds = [dict(c, expect=c.get("expect", "zero")) for c in fix_commands]
    green_cmds.append(_cmd("green_test", test_argv, "zero", "green_run", "GREEN", test_id))
    green = {**base, "id": "green", "deps": ["red"], "acceptance_criteria": ["the same test passes at the new SHA"],
             "expected_evidence": ["green_run"], "commands": green_cmds}
    tasks.append(green)
    last = green
    if refactor_commands:
        ref_cmds = [dict(c, expect=c.get("expect", "zero")) for c in refactor_commands]
        ref_cmds.append(_cmd("refactor_test", test_argv, "zero", "refactor_run", "REFACTOR", test_id))
        refactor = {**base, "id": "refactor", "deps": ["green"], "acceptance_criteria": ["tests still pass after refactoring"],
                    "expected_evidence": ["refactor_run"], "commands": ref_cmds}
        tasks.append(refactor)
        last = refactor
    if broader_argv:  # the broader run must include the declared test: the runner demands it in the junit report
        last["expected_evidence"] = list(last["expected_evidence"]) + ["broader_run"]
        last["commands"] = list(last["commands"]) + [_cmd("broader_tests", broader_argv, "zero", "broader_run", "BROADER",
                                                          test_id)]
    return pl.new_plan(plan_id, root, tasks)


def run_tdd_cycle(repo: str | os.PathLike, state_dir: str | os.PathLike, provider, *, test_id: str, test_argv: list[str],
                  fix_commands: list[Mapping[str, Any]], allowed_paths: list[str],
                  refactor_commands: list[Mapping[str, Any]] | None = None, broader_argv: list[str] | None = None,
                  expected_base_sha: str | None = None, plan_id: str = "tdd-cycle", classification: str | None = None,
                  exceptions: list[Mapping[str, Any]] | None = None, config: Mapping[str, Any] | None = None,
                  cancel_token: rn.CancelToken | None = None, keep_sandbox: bool = False,
                  accept_untrusted_code: bool = False) -> dict:
    repo = os.path.realpath(str(repo))
    plan = build_cycle_plan(plan_id, repo, test_id=test_id, test_argv=test_argv, fix_commands=fix_commands,
                            allowed_paths=allowed_paths, refactor_commands=refactor_commands, broader_argv=broader_argv)
    st = provider.status()
    if st.status != CONNECTED:
        return {"status": st.status, "ran": False, "records": [], "message": f"provider {provider.name} is {st.status}: "
                f"{st.reason}. No test was run; no TDD evidence exists."}
    try:
        head = inspect_repo(repo)["head"]
    except SandboxError as exc:
        return {"status": rn.INVALID, "ran": False, "records": [], "errors": [str(exc)]}
    if expected_base_sha and not head.startswith(expected_base_sha.lower()):
        return {"status": BASE_MISMATCH, "ran": False, "records": [],
                "message": f"repo HEAD is {head}, RED must run at the declared base {expected_base_sha}"}
    store = pl.PlanStore(Path(state_dir) / "runs" / plan_id / "plan.json", sign=True)  # done-state claims need a signed store
    res = rn.execute_plan(plan, provider, store, cancel_token=cancel_token, repo=repo, state_dir=state_dir, config=config,
                          classification=classification, keep_sandbox=keep_sandbox,
                          accept_untrusted_code=accept_untrusted_code)
    out: dict[str, Any] = {"ran": res.get("ran", False), "runner_status": res["status"], "tasks": res.get("tasks"),
                           "errors": res.get("errors", []), "base_sha": head}
    records = res.get("tdd_records") or []
    out["records"] = records
    if res["status"] in rn.SELF_REPORTED_STATUSES:
        # repo not operator-trusted (or an agent provider): pytest ran code the operator did not attest, so the
        # exit codes/junit are self-reported. Never TDD_VERIFIED; the validator result is informational.
        out["tdd_validation"] = te.validate_cycle(records, exceptions=exceptions) if records else None
        out["status"] = TDD_UNISOLATED
        out["trust"] = "target_code_self_reported"
        out["message"] = "evidence is self-reported by the target code; the operator can attest a clean tree with `shabi trust add`"
        out["evidence_dir"] = str(store.path.parent / "evidence")
        return out
    states = list((res.get("tasks") or {}).values())
    all_done = bool(states) and all(s in pl.DONE for s in states)
    if not all_done:
        red_state = (res.get("tasks") or {}).get("red")
        out["status"] = RED_NOT_PROVEN if red_state == "failed" else res["status"]
        out["tdd_validation"] = te.validate_cycle(records, exceptions=exceptions) if records else None
        out["message"] = ("RED was not proven: the test did not fail for the intended (assertion) reason at the base SHA"
                          if out["status"] == RED_NOT_PROVEN else f"runner status {res['status']}")
        return out
    verdict = te.validate_cycle(records, exceptions=exceptions)
    out["tdd_validation"] = verdict
    out["trust"] = "operator-trusted"
    out["status"] = TDD_VERIFIED if verdict["status"] in (te.VALID, te.EXCEPTION_APPROVED) else TDD_INVALID
    out["evidence_dir"] = str(store.path.parent / "evidence")
    return out


# ------------------------------------------------------------------ guarding externally supplied records

def verify_records_against_store(records: list[Mapping[str, Any]], evidence_dir: str | os.PathLike) -> dict:
    """Every record must correspond to a hash-verified evidence object produced from a real recorded
    action (same phase, test, executed SHA, command and exit status). Anything else is FABRICATED."""
    store = EvidenceStore(evidence_dir)
    objs: list[dict] = []
    d = Path(evidence_dir)
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            try:
                obj = store.get("sha256:" + p.stem)
            except (OSError, ValueError):
                continue
            if isinstance(obj, dict) and obj.get("tdd_phase"):
                objs.append(obj)
    problems: list[dict] = []
    for i, rec in enumerate(records):
        if not isinstance(rec, Mapping):
            problems.append({"record": i, "code": "FABRICATED_RECORD", "message": "record is not a mapping"})
            continue
        match = [o for o in objs if o.get("tdd_phase") == rec.get("phase") and o.get("test_id") == rec.get("test_id")
                 and o.get("executed_sha") == rec.get("executed_sha") and o.get("argv") == rec.get("command")
                 and o.get("exit_code") == rec.get("exit_status") and o.get("base_sha") == rec.get("base_sha")]
        if not match:
            problems.append({"record": i, "code": "FABRICATED_RECORD",
                             "message": f"{rec.get('phase')} record for {rec.get('test_id')!r} matches no stored, hash-verified "
                                        "evidence of a real run"})
        elif rec.get("phase") == "RED" and not any(o.get("passed") and o.get("failure_reason") == "assertion_failure" for o in match):
            problems.append({"record": i, "code": "FABRICATED_RED",
                             "message": "stored RED evidence does not show an assertion failure"})
    return {"status": "VERIFIED" if not problems else "REJECTED", "problems": problems, "evidence_objects": len(objs)}


def record_exception(category: str, reason: str, approver: str, author: str, *, config: Mapping[str, Any] | None = None,
                     expires: str | None = None, approver_check=None, scope: list[str] | None = None,
                     characterization_tests: list[str] | None = None) -> dict:
    """Build an exception record and validate its STRUCTURE with the tdd_evidence rules (no self-approval, real reason,
    declared category, a ``scope`` naming what it covers, characterization tests for legacy code). Raises TddRunnerError if the
    rules reject it. This does NOT verify the approver: ``validate_cycle`` does that (an ``approver_check`` or an attested
    exception, ``tdd_evidence.sign_exception``); an unattested record never waives anything there."""
    import datetime as _dt
    exc = {"category": category, "reason": reason, "approver": approver, "author": author, "scope": scope,
           "expires": expires or (_dt.date.today() + _dt.timedelta(days=30)).isoformat()}  # exceptions always expire
    if characterization_tests is not None:
        exc["characterization_tests"] = characterization_tests
    cfg = config if config is not None else te.load_config()
    accepted, violations = te.validate_exceptions([exc], cfg, approver_check=approver_check or (lambda _a: True))
    if violations or not accepted:
        raise TddRunnerError("exception rejected: " + "; ".join(v["message"] for v in violations))
    return exc
