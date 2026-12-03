"""Project-aware verification using only trusted, argv-based registry entries."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping
import json
import os
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

import yaml
from jsonschema import validate as jsonschema_validate

from ..registry import platform_root
from ..schemas import load_json_schema

STATUSES = {"PASS", "FAIL", "WARNING", "BLOCKED", "NOT_RUN", "NOT_VERIFIED", "UNSUPPORTED"}


def load_registry(path: Path | None = None) -> list[dict[str, Any]]:
    source = path or (platform_root() / "verification" / "registry.yaml")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    checks = data.get("checks") or []
    seen: set[str] = set()
    for check in checks:
        _validate_check(check)
        if check["id"] in seen:
            raise ValueError(f"duplicate verification check id: {check['id']}")
        seen.add(check["id"])
    return checks


def _validate_check(check: Mapping[str, Any]) -> None:
    if not isinstance(check.get("id"), str) or not check["id"]:
        raise ValueError("verification check requires a non-empty id")
    variants = [check.get("argv"), *(check.get("argvByPlatform") or {}).values()]
    if not any(variants):
        raise ValueError(f"verification check {check['id']} has no argv")
    for argv in (value for value in variants if value is not None):
        if not isinstance(argv, list) or not argv or not all(isinstance(value, str) and value and "\x00" not in value for value in argv):
            raise ValueError(f"verification check {check['id']} argv must be a non-empty string array")


def _flatten(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, Mapping):
        for nested in value.values():
            found |= _flatten(nested)
    elif isinstance(value, list):
        for nested in value:
            found |= _flatten(nested)
    elif isinstance(value, str):
        found.add(value.casefold())
    return found


def resolve_checks(project: Mapping[str, Any], root: Path, registry: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Resolve checks from trusted registry conditions, never manifest commands."""
    verification_config = project.get("verification") or {}
    if any(key in verification_config for key in ("argv", "command", "commands", "checks")):
        raise ValueError("project verification may select enabledChecks only; command/argv injection is forbidden")
    enabled_ids = verification_config.get("enabledChecks")
    if enabled_ids is not None and (not isinstance(enabled_ids, list) or not all(isinstance(x, str) for x in enabled_ids)):
        raise ValueError("verification.enabledChecks must be an array of registry ids")
    technology = _flatten(project.get("technology") or {}) | _flatten((project.get("project") or {}).get("type") or [])
    tools = {key.casefold() for key, enabled in (project.get("tools") or {}).items() if enabled is True}
    quality = project.get("quality") or {}
    available = load_registry() if registry is None else registry
    if enabled_ids is not None:
        unknown = sorted(set(enabled_ids) - {check["id"] for check in available})
        if unknown:
            raise ValueError(f"unknown verification registry ids: {', '.join(unknown)}")
    resolved = []
    for check in available:
        if enabled_ids is not None and check["id"] not in enabled_ids:
            continue
        when = check.get("when") or {}
        if when.get("technologyAny") and not technology.intersection(str(x).casefold() for x in when["technologyAny"]):
            continue
        if when.get("toolAny") and not tools.intersection(str(x).casefold() for x in when["toolAny"]):
            continue
        quality_key = when.get("qualityKey")
        if quality_key and quality.get(quality_key) in (False, "false", None):
            continue
        if check.get("pathExists") and not (root / check["pathExists"]).exists():
            continue
        resolved.append(dict(check))
    return resolved


def _argv_for_platform(check: Mapping[str, Any]) -> list[str]:
    platform_key = "windows" if os.name == "nt" else "posix"
    return list((check.get("argvByPlatform") or {}).get(platform_key) or check.get("argv") or [])


def _executable_available(executable: str, root: Path) -> bool:
    candidate = Path(executable)
    if candidate.is_absolute():
        return candidate.is_file()
    if any(separator in executable for separator in ("/", "\\")):
        return (root / candidate).is_file()
    return (root / candidate).is_file() or shutil.which(executable) is not None


def execute_check(check: Mapping[str, Any], root: Path, *, timeout: int = 300, max_output: int = 16_000) -> dict[str, Any]:
    _validate_check(check)
    argv = _argv_for_platform(check)
    if argv[0] == "{python}":
        argv[0] = sys.executable
    started = datetime.now(timezone.utc)
    common = {"checkId": check["id"], "argv": argv, "startedAt": started.isoformat()}
    if not _executable_available(argv[0], root):
        return {**common, "status": "NOT_VERIFIED", "reason": "executable_not_found", "exitCode": None, "durationMs": 0, "output": ""}
    try:
        completed = subprocess.run(argv, cwd=root, shell=False, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        output = _redact_output(completed.stdout + completed.stderr)[-max_output:]
        return {**common, "status": "PASS" if completed.returncode == 0 else "FAIL", "reason": "completed", "exitCode": completed.returncode, "durationMs": int((datetime.now(timezone.utc) - started).total_seconds() * 1000), "output": output}
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        output = _redact_output(stdout + stderr)[-max_output:]
        return {**common, "status": "NOT_VERIFIED", "reason": "timeout", "exitCode": None, "durationMs": int((datetime.now(timezone.utc) - started).total_seconds() * 1000), "output": output}
    except OSError as exc:
        return {**common, "status": "NOT_VERIFIED", "reason": f"execution_error:{type(exc).__name__}", "exitCode": None, "durationMs": int((datetime.now(timezone.utc) - started).total_seconds() * 1000), "output": ""}


def verify_project(project: Mapping[str, Any], root: Path, *, registry: list[dict[str, Any]] | None = None, timeout: int = 300) -> dict[str, Any]:
    resolved_root = root.resolve()
    identity_verified = _validate_repository_identity(project, resolved_root)
    checks = resolve_checks(project, resolved_root, registry)
    results = [execute_check(check, resolved_root, timeout=timeout) for check in checks]
    required_gates = sorted(key for key, value in (project.get("quality") or {}).items() if value == "required")
    satisfied_gates = {
        str((check.get("when") or {}).get("qualityKey"))
        for check, result in zip(checks, results)
        if result["status"] == "PASS" and (check.get("when") or {}).get("qualityKey")
    }
    unverified_items = [f"required quality gate: {gate}" for gate in required_gates if gate not in satisfied_gates]
    if any(item["status"] == "FAIL" for item in results):
        status = "FAIL"
    elif unverified_items or not identity_verified or not results or any(item["status"] == "NOT_VERIFIED" for item in results):
        status = "NOT_VERIFIED"
    else:
        status = "PASS"
    git = _git_identity(resolved_root)
    created_at = datetime.now(timezone.utc).isoformat()
    digest = sha256(json.dumps({"root": str(resolved_root), "git": git, "results": results}, sort_keys=True).encode()).hexdigest()
    evidence = {"schemaVersion": 1, "evidenceId": f"verify-{digest[:16]}", "createdAt": created_at, "project": str((project.get("project") or {}).get("name", "unknown")), "root": str(resolved_root), "git": git, "status": status, "checks": results, "requiredGates": required_gates, "unverifiedItems": unverified_items}
    jsonschema_validate(evidence, load_json_schema("verification-evidence.schema.json"))
    return evidence


def _git_identity(root: Path) -> dict[str, Any]:
    def run(*args: str) -> tuple[int, str]:
        try:
            completed = subprocess.run(["git", "-C", str(root), *args], shell=False, capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace")
            return completed.returncode, completed.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return 1, ""
    head_code, head = run("rev-parse", "HEAD")
    branch_code, branch = run("branch", "--show-current")
    status_code, dirty = run("status", "--porcelain=v1")
    return {"available": head_code == 0, "branch": branch if branch_code == 0 else "", "head": head if head_code == 0 else "", "dirty": bool(dirty) if status_code == 0 else False}


def _canonical_remote(value: str) -> str:
    value = value.strip().replace("\\", "/")
    if "://" in value:
        parsed = urlsplit(value)
        value = f"{parsed.hostname or ''}{parsed.path}"
    else:
        import re
        match = re.fullmatch(r"[^@/]+@([^:]+):(.+)", value)
        if match:
            value = f"{match.group(1)}/{match.group(2)}"
    return value.removesuffix(".git").rstrip("/").casefold()


def _validate_repository_identity(project: Mapping[str, Any], root: Path) -> bool:
    expected = str((project.get("repository") or {}).get("url") or "").strip()
    if not expected:
        return False
    try:
        completed = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], shell=False, capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("verification cannot prove repository identity")
    actual = completed.stdout.strip() if completed.returncode == 0 else ""
    if not actual:
        raise ValueError("verification cannot prove repository identity because --repo has no origin")
    if actual and _canonical_remote(actual) != _canonical_remote(expected):
        raise ValueError("verification manifest repository does not match --repo origin")
    return True


def _redact_output(output: str) -> str:
    """Redact common credential assignments before persisting evidence."""
    import re
    output = re.sub(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", "[REDACTED PRIVATE KEY]", output)
    output = re.sub(r"(?i)\bAuthorization\s*:\s*Bearer\s+[^\s,;]+", "Authorization: Bearer [REDACTED]", output)
    output = re.sub(r"(?i)\b(?:Cookie|Set-Cookie)\s*:\s*[^\r\n]+", "Cookie: [REDACTED]", output)
    output = re.sub(r"\bAKIA[0-9A-Z]{16}\b", "[REDACTED AWS ACCESS KEY]", output)
    output = re.sub(r"\b(?:ghp|github_pat|sk)-?[A-Za-z0-9_]{16,}\b", "[REDACTED TOKEN]", output)
    output = re.sub(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b", "[REDACTED JWT]", output)
    output = re.sub(r"(?i)(https?://)[^/@\s:]+:[^/@\s]+@", r"\1[REDACTED]@", output)
    output = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[REDACTED EMAIL]", output, flags=re.I)
    output = re.sub(r"(?<!\w)(?:\+?\d{1,3}[ .()-])(?:\d[ .()-]?){6,}\d(?!\w)", "[REDACTED PHONE]", output)
    return re.sub(
        r"(?i)\b(api[_-]?key|secret|token|password)\s*[:=]\s*([^\s,;]+)",
        lambda match: f"{match.group(1)}=[REDACTED]",
        output,
    )


__all__ = ["load_registry", "resolve_checks", "execute_check", "verify_project", "STATUSES"]
