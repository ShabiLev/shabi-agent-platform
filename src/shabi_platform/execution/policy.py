"""Trusted command policy.

Plan ``commands`` are PLAN-AUTHOR code, so the plan's own list is never the allowlist.
A command is auto-run only if its argv matches a reviewed template in
``config/execution.yaml: command_policy``. Template tokens:

* a literal string (exact match);
* ``{path}``          a relative, non-option path inside the sandbox (no ``..``, no drive/ADS);
* ``{pytest_target}`` ``path`` or ``path::test_name[::...]``;
* ``{any}``           exactly one arbitrary argument (NOT in the shipped config);
* ``{rest}``          zero or more remaining arguments (NOT in the shipped config).

Interpreter eval flags (``-c``/``-e``/``--eval``), ``git -c``, pytest ``-p``/``-c`` plugin or
config injection and environment injection are therefore denied by construction: no shipped
template contains them, and unknown spec keys (e.g. ``env``) are rejected.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

_PATH_PART_BAD = re.compile(r"^(\.\.|)\Z")
_TARGET_NAME = re.compile(r"^[A-Za-z0-9_\[\]\-.,]+\Z")
DEFAULT_SPEC_KEYS = ("name", "argv", "expect", "evidence", "tdd_phase", "test_id", "timeout")


def safe_relpath(value: str) -> bool:
    if not value or value.startswith("-") or "\x00" in value or len(value) > 260:
        return False
    if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value) or ":" in value:
        return False
    return not any(_PATH_PART_BAD.match(p) for p in re.split(r"[\\/]+", value) if p != ".") and "//" not in value


def _token_match(token: str, arg: str) -> bool:
    if token == "{path}":
        return safe_relpath(arg)
    if token == "{pytest_target}":
        head, *names = arg.split("::")
        return safe_relpath(head) and all(_TARGET_NAME.match(n) for n in names)
    if token == "{any}":
        return True
    return token == arg


def match_template(argv: list[str], templates: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    for tpl in templates:
        toks = list(tpl["argv"])
        if toks and toks[-1] == "{rest}":
            fixed = toks[:-1]
            if len(argv) >= len(fixed) and all(_token_match(t, a) for t, a in zip(fixed, argv)):
                return tpl
        elif len(toks) == len(argv) and all(_token_match(t, a) for t, a in zip(toks, argv)):
            return tpl
    return None


def spec_problems(spec: Mapping[str, Any], policy: Mapping[str, Any]) -> list[str]:
    """Why a declared command may NOT be auto-run (empty list == authorized)."""
    problems: list[str] = []
    allowed_keys = set(policy.get("allowed_spec_keys") or DEFAULT_SPEC_KEYS)
    extra = sorted(set(spec) - allowed_keys)
    if extra:
        problems.append(f"command spec has disallowed keys {extra} (environment/option injection is not accepted)")
    argv = spec.get("argv")
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv) or not argv:
        return problems + ["argv must be a non-empty list of strings"]
    tpl = match_template(argv, policy.get("templates") or [])
    if tpl is None:
        problems.append("argv matches no reviewed command template (unlisted commands are never auto-run)")
    elif spec.get("tdd_phase") and tpl.get("kind") != "pytest":
        problems.append("a tdd_phase command must be a pytest invocation run by the runner (junit-verified)")
    return problems


def plan_policy_problems(plan: Mapping[str, Any], policy: Mapping[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for t in plan.get("tasks") or []:
        for i, c in enumerate(t.get("commands") or []):
            probs = spec_problems(c, policy) if isinstance(c, Mapping) else ["command must be a mapping"]
            if probs:
                out.setdefault(str(t.get("id")), []).extend(f"commands[{i}]: {p}" for p in probs)
    return out
