"""Deterministic, versioned evaluation primitives.

The module deliberately contains no model client. Callers supply repeated outputs,
which keeps grading reproducible and makes missing execution evidence explicit.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from math import comb
from pathlib import Path
from typing import Any, Mapping, Sequence
import json
import re
import subprocess
import tempfile

import yaml
from jsonschema import validate as jsonschema_validate

from ..registry import platform_root
from ..schemas import load_json_schema


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased pass@k estimator: ``1 - C(n-c, k) / C(n, k)``."""
    if any(isinstance(value, bool) or not isinstance(value, int) for value in (n, c, k)):
        raise TypeError("n, c and k must be integers")
    if n <= 0 or not 0 <= c <= n or not 1 <= k <= n:
        raise ValueError("require n > 0, 0 <= c <= n and 1 <= k <= n")
    if n - c < k:
        return 1.0
    return 1.0 - (comb(n - c, k) / comb(n, k))


def pass_power_k(pass_rate: float, k: int) -> float:
    """Probability that all k independent attempts pass (pass^k)."""
    if isinstance(pass_rate, bool) or not isinstance(pass_rate, (int, float)):
        raise TypeError("pass_rate must be numeric")
    if isinstance(k, bool) or not isinstance(k, int):
        raise TypeError("k must be an integer")
    if not 0.0 <= float(pass_rate) <= 1.0 or k < 1:
        raise ValueError("require 0 <= pass_rate <= 1 and k >= 1")
    return float(pass_rate) ** k


def load_definitions(path: Path | None = None) -> list[dict[str, Any]]:
    source = path or (platform_root() / "evals" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    definitions = data.get("definitions") or []
    schema = load_json_schema("eval-definition.schema.json")
    for definition in definitions:
        jsonschema_validate(definition, schema)
    return definitions


def load_baselines(path: Path | None = None) -> list[dict[str, Any]]:
    """Load immutable, version-pinned baseline runs from the baseline registry."""
    source = path or (platform_root() / "evals" / "baselines" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    baselines = data.get("baselines") or []
    schema = load_json_schema("eval-run.schema.json")
    for baseline in baselines:
        jsonschema_validate(baseline, schema)
    return baselines


def grade_output(grader: Mapping[str, Any], expected: Any, actual: Any) -> bool:
    """Apply one allow-listed deterministic grader without evaluating code."""
    grader_type = grader.get("type")
    case_sensitive = bool(grader.get("caseSensitive", True))
    if grader_type == "exact":
        left, right = str(actual), str(expected)
        return left == right if case_sensitive else left.casefold() == right.casefold()
    if grader_type == "contains":
        left, right = str(actual), str(expected)
        return right in left if case_sensitive else right.casefold() in left.casefold()
    if grader_type == "regex":
        flags = 0 if case_sensitive else re.IGNORECASE
        return re.fullmatch(str(expected), str(actual), flags=flags) is not None
    if grader_type == "json_field":
        try:
            decoded = json.loads(actual) if isinstance(actual, str) else actual
        except (TypeError, json.JSONDecodeError):
            return False
        cursor: Any = decoded
        for segment in str(grader.get("field", "")).split("."):
            if not isinstance(cursor, Mapping) or segment not in cursor:
                return False
            cursor = cursor[segment]
        return cursor == expected
    raise ValueError(f"Unsupported deterministic grader: {grader_type!r}")


def run_definition(
    definition: Mapping[str, Any],
    outputs: Mapping[str, Sequence[Any]],
    *,
    k: int = 1,
    created_at: str | None = None,
    context: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Grade supplied repeated outputs and return a schema-valid evidence run."""
    jsonschema_validate(definition, load_json_schema("eval-definition.schema.json"))
    case_results: list[dict[str, Any]] = []
    for case in definition["cases"]:
        samples = list(outputs.get(case["id"], ()))
        if not samples:
            case_results.append({"caseId": case["id"], "status": "NOT_VERIFIED", "reason": "no_attempts", "attempts": 0, "passes": 0})
            continue
        if len(samples) < k:
            passed = [grade_output(definition["grader"], case["expected"], item) for item in samples]
            case_results.append({"caseId": case["id"], "status": "NOT_VERIFIED", "reason": "insufficient_attempts_for_k", "attempts": len(passed), "passes": sum(passed)})
            continue
        passed = [grade_output(definition["grader"], case["expected"], item) for item in samples]
        case_results.append({
            "caseId": case["id"],
            "status": "PASSED" if passed[0] else "FAILED",
            "attempts": len(passed),
            "passes": sum(passed),
            "passAt1": 1.0 if passed[0] else 0.0,
            "passAtK": pass_at_k(len(passed), sum(passed), k),
            "passPowerK": pass_power_k(sum(passed) / len(passed), k),
        })
    verified = [item for item in case_results if item["status"] != "NOT_VERIFIED"]
    if any(item["status"] == "FAILED" for item in case_results):
        status = "FAILED"
    elif any(item["status"] == "NOT_VERIFIED" for item in case_results):
        status = "NOT_VERIFIED"
    else:
        status = "PASSED"
    metrics = {
        key: (sum(float(item[key]) for item in verified) / len(verified) if verified else None)
        for key in ("passAt1", "passAtK", "passPowerK")
    }
    timestamp = created_at or datetime.now(timezone.utc).isoformat()
    run_context = dict(context or {
        "project": "unspecified", "capabilityVersion": "current", "harness": "deterministic",
        "model": "none", "environment": "cross-platform", "seed": "none",
        "independence": "caller-supplied distinct attempts",
    })
    identity = json.dumps({"definition": definition["id"], "version": definition["version"], "outputs": outputs, "context": run_context, "at": timestamp}, sort_keys=True, default=list)
    run = {
        "schemaVersion": 1,
        "runId": f"eval-{sha256(identity.encode()).hexdigest()[:16]}",
        "definitionId": definition["id"],
        "definitionVersion": definition["version"],
        "createdAt": timestamp,
        "context": run_context,
        "status": status,
        "k": k,
        "metrics": metrics,
        "cases": case_results,
    }
    jsonschema_validate(run, load_json_schema("eval-run.schema.json"))
    return run


def execute_definition(definition: Mapping[str, Any], *, attempts: int = 1, k: int = 1) -> dict[str, Any]:
    """Execute an allow-listed native runner; definitions cannot provide code or argv."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    outputs = {
        case["id"]: [_execute_case(str(definition["runner"]), case) for _ in range(attempts)]
        for case in definition["cases"]
    }
    return run_definition(definition, outputs, k=k, context={
        "project": "shabi-agent-platform", "capabilityVersion": "0.3.0",
        "harness": "native-allowlisted", "model": "none", "environment": "cross-platform",
        "seed": "none", "independence": "isolated temporary state per attempt",
    })


def _execute_case(runner: str, case: Mapping[str, Any]) -> Any:
    if runner == "literal":
        return json.dumps({"status": case["expected"]}) if case["expected"] == "PASSED" else case["expected"]
    with tempfile.TemporaryDirectory(prefix="shabi-eval-") as temporary:
        temp = Path(temporary)
        if runner == "routing":
            from ..core import build_plan
            project = yaml.safe_load((platform_root() / "examples" / "agent-platform-self" / ".shabi" / "project.yaml").read_text(encoding="utf-8"))
            return build_plan("adaptive runtime checkpoint learning evaluation security adapter rollback", project)["workflow"]
        if runner == "checkpoint-staleness":
            from ..runtime import RuntimeStateService, StaleCheckpointError
            subprocess.run(["git", "init", "-q", str(temp / "repo")], check=True)
            repo = temp / "repo"
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "eval@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Shabi Eval"], check=True)
            (repo / "tracked.txt").write_text("before", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fixture"], check=True)
            service = RuntimeStateService(temp / "state", repo, namespace="eval-project")
            checkpoint = service.create_checkpoint("eval-session", {"step": "verify"})
            (repo / "tracked.txt").write_text("after", encoding="utf-8")
            try:
                service.resume(checkpoint["checkpoint_id"])
            except StaleCheckpointError:
                return "BLOCKED"
            return "UNSAFE"
        if runner == "event-idempotency":
            from ..runtime import RuntimeEvent, RuntimeStateService
            service = RuntimeStateService(temp / "state", temp, namespace="eval-project")
            event = RuntimeEvent("task.started", "eval-session", "eval-project", {}, event_id="eval-event")
            service.ingest_event(event)
            return "DUPLICATE" if service.ingest_event(event)[1] else "CREATED"
        if runner == "learning-isolation":
            from ..learning import LearningService
            LearningService(temp, "project-a").learn("bounded evidence", source="qa", trust="MEDIUM")
            return "ISOLATED" if not LearningService(temp, "project-b").list_records("observations") else "LEAKED"
        if runner == "promotion-governance":
            from ..learning import LearningService
            service = LearningService(temp, "eval-project")
            service.learn("bounded evidence", source="qa", trust="MEDIUM", source_session="one")
            service.learn("bounded evidence", source="review", trust="HIGH", source_session="two")
            instinct = service.evolve()[0]
            candidate = service.candidate(instinct["id"], "skill", {"name": "bounded-evidence"})
            return json.dumps(service.promote(candidate["id"], expected_hash=candidate["contentHash"], gates={}, reviews={}))
        if runner == "verification-missing-tool":
            from ..verification import execute_check
            return json.dumps(execute_check({"id": "missing", "argv": ["shabi-definitely-missing-executable"]}, temp))
        if runner == "security-secret-detection":
            from ..security_scan import scan_path
            marker = "-----BEGIN " + "PRIVATE KEY-----"
            (temp / "fixture.py").write_text(f"PRIVATE_KEY = {marker!r}", encoding="utf-8")
            return json.dumps(scan_path(temp))
        if runner == "adapter-rollback":
            from ..adapters import rollback_adapter, sync_adapter
            sync_adapter("generic", temp, apply=True)
            return json.dumps(rollback_adapter(temp))
    raise ValueError(f"Unsupported native evaluation runner: {runner!r}")


def compare_baseline(run: Mapping[str, Any], baseline: Mapping[str, Any]) -> dict[str, Any]:
    """Compare like-for-like definition versions; never hide absent evidence."""
    if run.get("definitionId") != baseline.get("definitionId") or run.get("definitionVersion") != baseline.get("definitionVersion"):
        raise ValueError("baseline must use the same evaluation id and version")
    if run.get("k") != baseline.get("k"):
        raise ValueError("baseline must use the same k")
    if run.get("context") != baseline.get("context"):
        raise ValueError("baseline must use the same project, capability, harness, model, environment and seed context")
    deltas = {}
    for key in ("passAt1", "passAtK", "passPowerK"):
        current, previous = run.get("metrics", {}).get(key), baseline.get("metrics", {}).get(key)
        deltas[key] = None if current is None or previous is None else current - previous
    return {"status": "NOT_VERIFIED" if all(v is None for v in deltas.values()) else "COMPARED", "deltas": deltas}


__all__ = ["pass_at_k", "pass_power_k", "load_definitions", "load_baselines", "grade_output", "run_definition", "execute_definition", "compare_baseline"]
