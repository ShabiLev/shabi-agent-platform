"""Test-first (Red-Green-Refactor) evidence-contract validator (spec D2).

Pure and deterministic: this module NEVER runs tests, touches git, the network
or the filesystem (except loading the default config). It only checks that
supplied evidence records are internally consistent and honest.

All policy lives in `config/tdd-evidence.yaml` (phases, outcomes, reason
classes, exception categories). Python only interprets schema keys.

Result: {"status": VALID | EXCEPTION_APPROVED | INVALID, "violations": [...],
"exceptions": [...]}. Nothing here deletes or rewrites user code.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from .registry import load_yaml, platform_root

VALID = "VALID"
EXCEPTION_APPROVED = "EXCEPTION_APPROVED"
INVALID = "INVALID"

CONFIG_REL = ("config", "tdd-evidence.yaml")
_CONFIG_KEYS = ("required_fields", "sha_pattern", "phases", "outcomes",
                "failure_reason_classes", "exceptions")
_COUNT_KEYS = ("tests_before", "tests_after", "assertions_before", "assertions_after")


class TddConfigError(ValueError):
    """Raised loudly when the evidence config is malformed."""


def load_config(path=None) -> dict:
    p = path if path is not None else platform_root().joinpath(*CONFIG_REL)
    return _check_config(load_yaml(Path(p)))


def _check_config(cfg: dict) -> dict:
    if not isinstance(cfg, dict):
        raise TddConfigError("tdd-evidence config must be a mapping")
    for key in _CONFIG_KEYS:
        if key not in cfg:
            raise TddConfigError(f"tdd-evidence config missing key: {key}")
    if not isinstance(cfg["phases"], dict) or not cfg["phases"]:
        raise TddConfigError("tdd-evidence config 'phases' must be a non-empty mapping")
    for name, rule in cfg["phases"].items():
        if not isinstance(rule, dict) or "outcome" not in rule or "sha_role" not in rule:
            raise TddConfigError(f"phase {name} needs 'outcome' and 'sha_role'")
        if rule["sha_role"] not in ("base", "target", "non_base"):
            raise TddConfigError(f"phase {name} has unknown sha_role {rule['sha_role']!r}")
        if rule["outcome"] not in cfg["outcomes"]:
            raise TddConfigError(f"phase {name} outcome {rule['outcome']!r} is not a declared outcome")
    return cfg


def _v(code, message, index=None, waivable=False):
    item = {"code": code, "message": message, "waivable": waivable}
    if index is not None:
        item["record"] = index
    return item


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


# ------------------------------------------------------------------ assertion weakening (from the real test source)

import operator as _op

_CMP = {ast.Eq: _op.eq, ast.NotEq: _op.ne, ast.Lt: _op.lt, ast.LtE: _op.le, ast.Gt: _op.gt, ast.GtE: _op.ge,
        ast.Is: _op.is_, ast.IsNot: _op.is_not, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}


def _constant_value(node):
    """(known, truthiness) of an expression built only from literals (no names/calls/attributes); never uses eval."""
    try:
        return True, bool(ast.literal_eval(node))
    except Exception:  # noqa: BLE001 - not a plain literal
        pass
    try:
        if isinstance(node, ast.Compare):
            left = ast.literal_eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = ast.literal_eval(comp)
                if type(op) not in _CMP or not _CMP[type(op)](left, right):
                    return True, False
                left = right
            return True, True
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            known, value = _constant_value(node.operand)
            return (True, not value) if known else (False, None)
    except Exception:  # noqa: BLE001
        pass
    return False, None


def is_trivial_assert(node) -> bool:
    """Asserts that can never fail: ``assert True``/``assert 1``/``assert "x"``/``assert not False``, a non-empty TUPLE
    (``assert (cond, "msg")`` is always true), ``assert x or True`` (any always-true ``or`` operand), and any pure-constant
    expression that evaluates true (``assert 1 == 1``)."""
    if not isinstance(node, ast.Assert):
        return False
    return _always_true(node.test)


def _always_true(t) -> bool:
    if isinstance(t, ast.Tuple):
        return bool(t.elts)
    if isinstance(t, ast.BoolOp):
        if isinstance(t.op, ast.Or):
            return any(_always_true(v) for v in t.values)
        return all(_always_true(v) for v in t.values)
    known, value = _constant_value(t)
    return bool(known and value)


_DISABLING = ("skip", "xfail")


def _decorator_disables(dec) -> bool:
    """``@pytest.mark.skip`` / ``skipif(<true>)`` / ``xfail`` / ``unittest.skip``: the test no longer runs or cannot fail."""
    call = dec if isinstance(dec, ast.Call) else None
    target = call.func if call else dec
    name = target.attr if isinstance(target, ast.Attribute) else (target.id if isinstance(target, ast.Name) else "")
    if name in ("skipif", "skipIf"):
        if call and call.args:
            known, value = _constant_value(call.args[0])
            return not (known and not value)  # an unknown or true condition disables; a constant-false one does not
        return True
    return name in _DISABLING or name in ("skipUnless", "expectedFailure")


def _module_disabled(tree) -> bool:
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in n.targets):
            vals = n.value.elts if isinstance(n.value, (ast.List, ast.Tuple)) else [n.value]
            if any(_decorator_disables(v) for v in vals):
                return True
    return False


def _reachable_nodes(fn):
    """AST nodes of a test function that can execute: statements after an unconditional top-level ``return`` are dead code."""
    for stmt in fn.body:
        yield from ast.walk(stmt)
        if isinstance(stmt, ast.Return):
            return


def _test_functions(source):
    tree = ast.parse(source)
    module_off = _module_disabled(tree)
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
            nodes = list(_reachable_nodes(n))
            disabled = module_off or any(_decorator_disables(d) for d in n.decorator_list)
            meaningful = 0 if disabled else sum(1 for a in nodes if isinstance(a, ast.Assert) and not is_trivial_assert(a))
            trivial = sum(1 for a in nodes if is_trivial_assert(a)) + (1 if disabled else 0)
            out[n.name] = (meaningful, trivial)
    return out


def detect_assertion_weakening(before_source: str, after_source: str) -> list[dict]:
    """Compare the test source before and after a change (AST, not claimed text). Reports removed tests, fewer
    meaningful assertions in a test, and assertions replaced by always-true ones (tuple asserts, ``or True``, constant
    expressions), assertions made unreachable by an early ``return``, and tests disabled by skip/xfail decorators. Unparseable
    or pathological (RecursionError/MemoryError) source fails closed."""
    try:
        before, after = _test_functions(before_source), _test_functions(after_source)
    except SyntaxError as exc:
        return [_v("UNPARSEABLE_TEST_SOURCE", f"test source does not parse: {exc.msg}")]
    except (RecursionError, MemoryError, ValueError, OverflowError) as exc:
        return [_v("UNPARSEABLE_TEST_SOURCE", f"test source could not be analysed ({type(exc).__name__}); failing closed")]
    out = []
    for name, (m_before, _t_before) in sorted(before.items()):
        if name not in after:
            out.append(_v("TESTS_REMOVED", f"test {name} was removed"))
            continue
        m_after, t_after = after[name]
        if m_after < m_before:
            kind = "replaced by an always-true assert or disabled" if t_after > _t_before else "removed"
            out.append(_v("WEAKENED_ASSERTIONS", f"{name}: meaningful assertions {m_before} -> {m_after} ({kind})"))
    return out


# ------------------------------------------------------------------ record integrity

def _check_record(rec, idx, cfg):
    """Return (violations, usable). Unusable records are excluded from phase logic."""
    out = []
    if not isinstance(rec, dict):
        return [_v("INVALID_RECORD", "evidence record must be a mapping", idx)], False
    missing = [f for f in cfg["required_fields"] if f not in rec or rec[f] is None]
    if missing:
        return [_v("MISSING_FIELD", f"record missing required fields: {', '.join(missing)}", idx)], False
    ok = True
    for f in ("test_id", "base_sha", "target_sha", "executed_sha"):
        if f in cfg["required_fields"] and _blank(rec[f]):
            out.append(_v("MISSING_FIELD", f"{f} must be a non-empty string", idx))
            ok = False
    pat = re.compile(cfg["sha_pattern"])
    for f in ("base_sha", "target_sha", "executed_sha"):
        if isinstance(rec.get(f), str) and rec[f].strip() and not pat.match(rec[f]):
            out.append(_v("BAD_SHA", f"{f} is not a valid commit id", idx))
            ok = False
    cmd = rec["command"]
    if (not isinstance(cmd, list) or not cmd
            or not all(isinstance(a, str) and a.strip() for a in cmd)):
        out.append(_v("BAD_COMMAND", "command must be a non-empty argv list of non-empty strings", idx))
        ok = False
    if rec["phase"] not in cfg["phases"]:
        out.append(_v("UNKNOWN_PHASE", f"unknown phase {rec['phase']!r}", idx))
        ok = False
    if rec["outcome"] not in cfg["outcomes"]:
        out.append(_v("UNKNOWN_OUTCOME", f"unknown outcome {rec['outcome']!r}", idx))
        ok = False
    if not _is_int(rec["exit_status"]):
        out.append(_v("BAD_EXIT_STATUS", "exit_status must be an int (bool is not accepted)", idx))
        ok = False
    if ok:
        rule = cfg["outcomes"][rec["outcome"]]["exit"]
        zero = rec["exit_status"] == 0
        if (rule == "zero") != zero:
            out.append(_v("OUTCOME_EXIT_MISMATCH",
                          f"outcome {rec['outcome']!r} is inconsistent with exit status {rec['exit_status']}", idx))
            ok = False
    return out, ok


def _check_phase_rules(rec, idx, cfg):
    out = []
    rule = cfg["phases"][rec["phase"]]
    non_pass = set(cfg.get("non_pass_outcomes", []))
    if rec["outcome"] != rule["outcome"]:
        if rule["outcome"] == "passed" and rec["outcome"] in non_pass:
            out.append(_v("SKIPPED_AS_PASS",
                          f"{rec['phase']} outcome {rec['outcome']!r} is not a pass", idx))
        else:
            out.append(_v("WRONG_PHASE_OUTCOME",
                          f"{rec['phase']} requires outcome {rule['outcome']!r}, got {rec['outcome']!r}", idx))
    elif rec["outcome"] == "passed":
        for counter in cfg.get("non_pass_counters", []):
            n = rec.get(counter)
            if n is not None and (not _is_int(n) or n < 0):
                out.append(_v("BAD_COUNTER", f"{counter} must be a non-negative int", idx))
            elif n:
                out.append(_v("SKIPPED_AS_PASS",
                              f"outcome passed but {counter}={n}: skipped/expected-failure relabeled as pass", idx))
    role = rule["sha_role"]
    if role == "base" and rec["executed_sha"] != rec["base_sha"]:
        out.append(_v("SHA_MISMATCH", f"{rec['phase']} must run on base_sha", idx))
    elif role == "target" and rec["executed_sha"] != rec["target_sha"]:
        out.append(_v("SHA_MISMATCH", f"{rec['phase']} must run on target_sha", idx))
    elif role == "non_base" and rec["executed_sha"] == rec["base_sha"]:
        out.append(_v("SHA_MISMATCH", f"{rec['phase']} must not run on base_sha", idx))
    if rule.get("requires_intended_reason"):
        reason = rec.get("failure_reason")
        classes = cfg["failure_reason_classes"]
        if _blank(reason):
            out.append(_v("RED_MISSING_REASON", "RED needs a failure_reason class", idx))
        elif reason in classes["intended"]:
            pass
        elif reason in classes["unintended"]:
            out.append(_v("RED_WRONG_REASON",
                          f"RED failed for the wrong reason ({reason}); the intended behavior was not tested", idx))
        else:
            out.append(_v("RED_WRONG_REASON", f"unrecognized failure_reason {reason!r}", idx))
    return out


# ------------------------------------------------------------------ exceptions

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)


def _expiry_problem(value, now):
    import datetime as _dt
    if _blank(value):
        return "has no expiry date (expires: YYYY-MM-DD)"
    if not _ISO_DATE.fullmatch(value):  # NOTHING is stripped or truncated: "2999-01-01junk" is not a date
        return f"expiry {value!r} is not an ISO date"
    try:
        when = _dt.date.fromisoformat(value)
    except ValueError:
        return f"expiry {value!r} is not an ISO date"
    today = now if isinstance(now, _dt.date) else _dt.date.today()
    return "has expired" if when < today else None


EXCEPTION_KEY_NAME = "tdd-exception"
_ATTEST_FIELDS = ("category", "reason", "approver", "author", "expires", "scope", "characterization_tests")


def _exception_body(exc):
    return {k: exc.get(k) for k in _ATTEST_FIELDS}


def sign_exception(exc: dict) -> dict:
    """Approver-side tooling: attach an HMAC attestation (platform key store, purpose ``tdd-exception``) over the exception
    fields. Without an ``approver_check`` (an ApprovalAuthority hook) only an attested exception is accepted: an approver name
    typed into a file is not a verified approver."""
    from .execution import keys as _keys
    return {**exc, "attestation": _keys.sign(EXCEPTION_KEY_NAME, _exception_body(exc))}


def exception_attested(exc) -> bool:
    from .execution import keys as _keys
    try:
        return _keys.verify(EXCEPTION_KEY_NAME, _exception_body(exc), exc.get("attestation"))
    except Exception:  # noqa: BLE001
        return False


_BROAD_SCOPE = {"*", "**", "**/*", ".", "./", "/", "*.*"}


def _scope_problem(scope):
    if not isinstance(scope, list) or not scope or not all(isinstance(x, str) and x.strip() for x in scope):
        return "scope must be a non-empty list of path patterns (what the exception covers)"
    if any(x.strip() in _BROAD_SCOPE for x in scope):
        return "scope is too broad (a bare wildcard covers the whole repository)"
    return None


def _scope_covers(scope, changed_paths):
    import fnmatch
    return [p for p in changed_paths if not any(fnmatch.fnmatchcase(p.replace("\\", "/"), pat.strip()) for pat in scope)]


def validate_exceptions(exceptions, cfg, *, now=None, approver_check=None, changed_paths=None):
    """Return (accepted_exceptions, violations). ``approver_check(approver) -> bool`` lets a caller verify the approver
    through plan_lifecycle.ApprovalAuthority (e.g. ``lambda a: authority._key(a) is not None``); ``now`` pins the date."""
    ecfg = cfg["exceptions"]
    accepted, out = [], []
    for i, exc in enumerate(exceptions or []):
        if not isinstance(exc, dict):
            out.append(_v("BAD_EXCEPTION", f"exception #{i} must be a mapping"))
            continue
        missing = [f for f in ecfg["required_fields"] if _blank(exc.get(f))]
        if missing:
            out.append(_v("BAD_EXCEPTION", f"exception #{i} missing/blank: {', '.join(missing)}"))
            continue
        if exc["category"] not in ecfg["categories"]:
            out.append(_v("BAD_EXCEPTION", f"exception #{i} category {exc['category']!r} is not declared"))
            continue
        if len(exc["reason"].strip()) < int(ecfg.get("min_reason_length", 1)):
            out.append(_v("BAD_EXCEPTION", f"exception #{i} reason is too short to be a real justification"))
            continue
        if exc["approver"].strip().casefold() == exc["author"].strip().casefold():
            out.append(_v("BAD_EXCEPTION", f"exception #{i} is self-approved (approver == author)"))
            continue
        if ecfg.get("require_expiry"):
            problem = _expiry_problem(exc.get("expires"), now)
            if problem:
                out.append(_v("BAD_EXCEPTION", f"exception #{i} {problem}"))
                continue
        if ecfg.get("require_scope", True):
            problem = _scope_problem(exc.get("scope"))
            if problem:
                out.append(_v("BAD_EXCEPTION", f"exception #{i} {problem}"))
                continue
            if changed_paths is not None:
                outside = _scope_covers(exc["scope"], list(changed_paths))
                if outside:
                    out.append(_v("BAD_EXCEPTION", f"exception #{i} does not cover changed paths: {sorted(outside)[:5]}"))
                    continue
        cat = ecfg["categories"][exc["category"]]
        if cat.get("requires_characterization"):
            tests = exc.get("characterization_tests")
            if not isinstance(tests, list) or not tests or not all(isinstance(t, str) and t.strip() for t in tests):
                out.append(_v("BAD_EXCEPTION", f"exception #{i} (category {exc['category']}) needs characterization_tests: "
                                               "the existing-behaviour tests that pin the legacy code"))
                continue
        if approver_check is not None:
            if not approver_check(exc["approver"]):
                out.append(_v("BAD_EXCEPTION", f"exception #{i} approver {exc['approver']!r} is not a verified approver"))
                continue
        elif ecfg.get("require_verified_approver", True) and not exception_attested(exc):
            out.append(_v("BAD_EXCEPTION", f"exception #{i} approver {exc['approver']!r} is not verified: supply an "
                                           "approver_check (ApprovalAuthority) or an attested exception (sign_exception)"))
            continue
        accepted.append(exc)
    return accepted, out


# ------------------------------------------------------------------ cycle

def validate_cycle(records, *, exceptions=None, config=None, now=None, approver_check=None, changed_paths=None) -> dict:
    cfg = _check_config(config) if config is not None else load_config()
    if not isinstance(records, (list, tuple)):
        records = []
    violations = []
    usable = []
    for idx, rec in enumerate(records):
        vs, ok = _check_record(rec, idx, cfg)
        violations.extend(vs)
        if ok:
            usable.append((idx, rec))
            violations.extend(_check_phase_rules(rec, idx, cfg))

    by_phase = {name: [(i, r) for i, r in usable if r["phase"] == name] for name in cfg["phases"]}
    required = [n for n, r in cfg["phases"].items() if r.get("required")]
    red_name, green_name = _phase_names(cfg)

    if usable:
        bases = {r["base_sha"] for _, r in usable}
        targets = {r["target_sha"] for _, r in usable}
        if len(bases) > 1 or len(targets) > 1:
            violations.append(_v("SHA_MISMATCH", "records bind different base/target SHAs"))
        if any(r["base_sha"] == r["target_sha"] for _, r in usable):
            violations.append(_v("BASE_EQUALS_TARGET",
                                 "target_sha equals base_sha: no code change is bound to this evidence"))

    for name in required:
        if not by_phase[name]:
            violations.append(_v(f"MISSING_{name}", f"no {name} evidence", waivable=True))

    reds, greens = by_phase.get(red_name, []), by_phase.get(green_name, [])
    if reds and greens:
        red_by_id = {}
        for _, r in reds:
            red_by_id.setdefault(r["test_id"], []).append(r)
        for i, g in greens:
            peers = red_by_id.get(g["test_id"])
            if not peers:
                violations.append(_v("GREEN_WITHOUT_RED",
                                     f"GREEN test {g['test_id']!r} has no RED with the same identity", i, True))
            elif not any(p["command"] == g["command"] for p in peers):
                violations.append(_v("COMMAND_MISMATCH",
                                     f"RED and GREEN for {g['test_id']!r} used different commands", i))
        green_ids = {g["test_id"] for _, g in greens}
        for tid in red_by_id:
            if tid not in green_ids:
                violations.append(_v("GREEN_WITHOUT_RED",
                                     f"RED test {tid!r} has no GREEN with the same identity", waivable=True))

    if greens:
        found = False
        for i, g in greens:
            pairs = {k: g.get(k) for k in _COUNT_KEYS}
            for k, val in pairs.items():
                if val is not None and (not _is_int(val) or val < 0):
                    violations.append(_v("BAD_COUNTER", f"{k} must be a non-negative int", i))
            tb, ta, ab, aa = (pairs[k] for k in _COUNT_KEYS)
            if all(_is_int(x) for x in (tb, ta, ab, aa)):
                found = True
                if ta < tb:
                    violations.append(_v("TESTS_REMOVED", f"tests decreased {tb} -> {ta} between RED and GREEN", i))
                if aa < ab:
                    violations.append(_v("WEAKENED_ASSERTIONS",
                                         f"assertion count decreased {ab} -> {aa} between RED and GREEN", i))
        if not found and cfg.get("require_counts", False):
            violations.append(_v("MISSING_COUNTS",
                                 "GREEN evidence must carry tests_before/after and assertions_before/after"))

    for trigger, follow in cfg.get("phase_requires_follow_up", {}).items():
        trig = by_phase.get(trigger, [])
        if not trig:
            continue
        last_idx, last_rec = trig[-1]
        last_sha = last_rec["executed_sha"]
        if not any(r["executed_sha"] == last_sha and i > last_idx for i, r in by_phase.get(follow, [])):
            violations.append(_v("MISSING_FOLLOW_UP",
                                 f"{trigger} requires a later passing {follow} record on the same code ({last_sha[:12]})",
                                 waivable=True))

    accepted, exc_viol = validate_exceptions(exceptions, cfg, now=now, approver_check=approver_check, changed_paths=changed_paths)
    violations.extend(exc_viol)
    # characterization path: a legacy-code exception only counts when passing GREEN records exist for every test it names
    green_ids = {r["test_id"] for _, r in by_phase.get(green_name, [])}
    kept = []
    for e in accepted:
        if cfg["exceptions"]["categories"][e["category"]].get("requires_characterization"):
            missing = sorted(set(e["characterization_tests"]) - green_ids)
            if missing:
                violations.append(_v("BAD_EXCEPTION", f"characterization tests have no passing GREEN record: {missing}"))
                continue
        kept.append(e)
    accepted = kept

    waived_codes = set()
    for e in accepted:
        waived_codes.update(cfg["exceptions"]["categories"][e["category"]].get("waives", []))
    applied = []
    if accepted and violations:
        remaining = []
        for v in violations:
            if v.get("waivable") and v["code"] in waived_codes:
                applied.append(v["code"])
            else:
                remaining.append(v)
        if not remaining and applied:
            return {"status": EXCEPTION_APPROVED, "violations": [],
                    "waived": sorted(set(applied)), "exceptions": [_public(e) for e in accepted]}
        violations = remaining
    if violations:
        return {"status": INVALID, "violations": violations, "waived": [],
                "exceptions": [_public(e) for e in accepted]}
    return {"status": VALID, "violations": [], "waived": [], "exceptions": [_public(e) for e in accepted]}


def _phase_names(cfg):
    """RED/GREEN are the phases with sha_role base/target respectively."""
    red = next((n for n, r in cfg["phases"].items() if r["sha_role"] == "base"), "RED")
    green = next((n for n, r in cfg["phases"].items() if r["sha_role"] == "target"), "GREEN")
    return red, green


def _public(exc):
    return {k: exc[k] for k in ("category", "reason", "approver", "author", "expires", "scope", "characterization_tests") if k in exc}
