"""Structured systematic-debugging record and validator (spec D3, strengthens root-cause-analysis).

A record captures: reproduction, a layer-by-layer trace with input/output evidence, a hypothesis list
where every dismissed hypothesis carries a falsification (expected vs observed + evidence) and the
confirmed one carries confirming evidence, the blast radius, a regression-test reference bound to RED
and GREEN evidence, and the escalation state. ``validate_record`` is pure and deterministic:

* it never accepts a speculative PRODUCTION edit as evidence for a hypothesis (hypotheses are tested
  with read-only inspection, a test, characterization or temporary instrumentation -- never by
  changing production code to "see what happens");
* it rejects unfalsified hypotheses in a resolved record and a confirmation while alternatives remain
  unfalsified;
* it refuses a fix attempt that is not tied to a confirmed hypothesis;
* after ``escalate_after_failed_fixes`` failed fixes (config) it requires escalation and refuses more fixes.

Evidence references are content addresses (``sha256:<64 hex>``) or plain refs; with an evidence store
supplied, content addresses must resolve.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Mapping

from .common import EngineeringError, load_config

SCHEMA = "shabi-debug-record/1"
VALID = "VALID"
INVALID = "INVALID"
ESCALATE = "ESCALATE_REQUIRED"
_REF = re.compile(r"^[A-Za-z0-9_.:/\-]{3,200}\Z")
_CAS = re.compile(r"^sha256:[0-9a-f]{64}\Z")
STATUSES = ("investigating", "escalated", "resolved")
HYP_STATUSES = ("open", "falsified", "confirmed")
# kinds of experiment an evidence item may come from
ALLOWED_PROBE_KINDS = ("read-only", "test-only", "instrumentation", "characterization")
FORBIDDEN_PROBE_KINDS = ("production-edit",)


class DebugConfigError(EngineeringError):
    pass


def load_debug_config(root=None) -> dict:
    cfg = load_config("engineering.yaml", "debugging", root)
    for k, floor in (("escalate_after_failed_fixes", 1), ("min_trace_layers", 1), ("min_hypotheses", 1), ("min_reason_length", 1)):
        v = cfg.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < floor:
            raise DebugConfigError(f"debugging.{k} must be an integer >= {floor}")
    return cfg


def new_record(record_id: str, symptom: str) -> dict:
    return {"schema": SCHEMA, "id": record_id, "symptom": symptom, "status": "investigating", "reproduction": {},
            "trace": [], "hypotheses": [], "attempts": [], "impact": {}, "regression_test": {}, "root_cause": {},
            "escalation": {}}


def _blank(v: Any) -> bool:
    return not isinstance(v, str) or not v.strip()


def _v(code: str, message: str) -> dict:
    return {"code": code, "message": message}


def failed_fix_count(record: Mapping[str, Any]) -> int:
    return sum(1 for a in record.get("attempts") or [] if isinstance(a, Mapping) and a.get("kind") == "fix"
               and a.get("outcome") == "fail")


def needs_escalation(record: Mapping[str, Any], config: Mapping[str, Any] | None = None) -> bool:
    cfg = config if config is not None else load_debug_config()
    return failed_fix_count(record) >= cfg["escalate_after_failed_fixes"]


def escalate(record: Mapping[str, Any], reason: str, to: str) -> dict:
    new = copy.deepcopy(dict(record))
    new["status"] = "escalated"
    new["escalation"] = {"reason": reason, "to": to, "failed_fixes": failed_fix_count(record)}
    return new


def _ref_problem(ref: Any, store: Any, label: str) -> str | None:
    if not isinstance(ref, str) or not _REF.match(ref):
        return f"{label}: evidence_ref missing or malformed"
    if store is not None and _CAS.match(ref) and not store.exists(ref):
        return f"{label}: evidence {ref} not found or corrupt in the evidence store"
    return None


def _check_experiment(label: str, exp: Any, store: Any, out: list[dict], *, need_expected: bool) -> bool:
    if not isinstance(exp, Mapping):
        out.append(_v("MISSING_EVIDENCE", f"{label}: experiment evidence required"))
        return False
    ok = True
    kind = exp.get("kind")
    if kind in FORBIDDEN_PROBE_KINDS:
        out.append(_v("SPECULATIVE_PRODUCTION_EDIT",
                      f"{label}: a production edit is not valid evidence for a hypothesis; probe with a read-only check, "
                      "a test, characterization or temporary instrumentation"))
        ok = False
    elif kind not in ALLOWED_PROBE_KINDS:
        out.append(_v("BAD_EXPERIMENT_KIND", f"{label}: kind must be one of {ALLOWED_PROBE_KINDS}"))
        ok = False
    for f in ("experiment", "observed") + (("expected",) if need_expected else ()):
        if _blank(exp.get(f)):
            out.append(_v("MISSING_EVIDENCE", f"{label}: {f} required"))
            ok = False
    prob = _ref_problem(exp.get("evidence_ref"), store, label)
    if prob:
        out.append(_v("MISSING_EVIDENCE", prob))
        ok = False
    return ok


def validate_record(record: Any, *, evidence_store: Any = None, config: Mapping[str, Any] | None = None) -> dict:
    cfg = config if config is not None else load_debug_config()
    if not isinstance(record, Mapping):
        return {"status": INVALID, "violations": [_v("BAD_RECORD", "record must be a mapping")], "failed_fixes": 0}
    out: list[dict] = []
    if record.get("schema") != SCHEMA:
        out.append(_v("BAD_SCHEMA", f"schema must be {SCHEMA}"))
    if _blank(record.get("id")):
        out.append(_v("MISSING_FIELD", "id required"))
    if _blank(record.get("symptom")):
        out.append(_v("MISSING_FIELD", "symptom required"))
    status = record.get("status")
    if status not in STATUSES:
        out.append(_v("BAD_STATUS", f"status must be one of {STATUSES}"))
    resolved = status == "resolved"

    # ---- reproduction
    rep = record.get("reproduction") if isinstance(record.get("reproduction"), Mapping) else {}
    steps = rep.get("steps")
    if not isinstance(steps, list) or not steps or not all(isinstance(s, str) and s.strip() for s in steps):
        out.append(_v("NO_REPRODUCTION", "reproduction.steps must list how the failure is reproduced"))
    if rep.get("reproducible") is True:
        if _blank(rep.get("observed")):
            out.append(_v("NO_REPRODUCTION", "reproduction.observed (what was seen) required"))
        prob = _ref_problem(rep.get("evidence_ref"), evidence_store, "reproduction")
        if prob:
            out.append(_v("NO_REPRODUCTION", prob))
    elif rep.get("reproducible") is False:
        if _blank(rep.get("justification")) or len(rep["justification"].strip()) < cfg["min_reason_length"]:
            out.append(_v("NO_REPRODUCTION", "an irreproducible failure needs a written justification"))
        if resolved:
            out.append(_v("NO_REPRODUCTION", "an irreproducible failure cannot be marked resolved"))
    else:
        out.append(_v("NO_REPRODUCTION", "reproduction.reproducible must be true or false"))
    cmd = rep.get("command")
    if cmd is not None and (not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) and c for c in cmd)):
        out.append(_v("BAD_COMMAND", "reproduction.command must be an argv list, never a shell string"))

    # ---- trace: layer-by-layer input/output evidence
    trace = record.get("trace") if isinstance(record.get("trace"), list) else []
    good_layers = 0
    for i, layer in enumerate(trace):
        if not isinstance(layer, Mapping) or _blank(layer.get("layer")) or _blank(layer.get("input")) or _blank(layer.get("output")):
            out.append(_v("BAD_TRACE", f"trace[{i}] needs layer, input and output"))
            continue
        prob = _ref_problem(layer.get("evidence_ref"), evidence_store, f"trace[{i}]")
        if prob:
            out.append(_v("BAD_TRACE", prob))
            continue
        good_layers += 1
    if good_layers < cfg["min_trace_layers"]:
        out.append(_v("NO_TRACE", f"need at least {cfg['min_trace_layers']} traced layers with input/output evidence "
                                  f"(found {good_layers})"))

    # ---- hypotheses
    hyps = record.get("hypotheses") if isinstance(record.get("hypotheses"), list) else []
    ids: set[str] = set()
    by_status: dict[str, list[str]] = {s: [] for s in HYP_STATUSES}
    for i, h in enumerate(hyps):
        label = f"hypotheses[{i}]"
        if not isinstance(h, Mapping) or _blank(h.get("id")) or _blank(h.get("statement")):
            out.append(_v("BAD_HYPOTHESIS", f"{label} needs id and statement"))
            continue
        if h["id"] in ids:
            out.append(_v("BAD_HYPOTHESIS", f"duplicate hypothesis id {h['id']!r}"))
        ids.add(h["id"])
        st = h.get("status")
        if st not in HYP_STATUSES:
            out.append(_v("BAD_HYPOTHESIS", f"{label} status must be one of {HYP_STATUSES}"))
            continue
        by_status[st].append(h["id"])
        if st == "falsified":
            if not _check_experiment(f"{label} ({h['id']}) falsification", h.get("falsification"), evidence_store, out,
                                     need_expected=True):
                out.append(_v("UNFALSIFIED_HYPOTHESIS", f"{h['id']} is marked falsified without valid falsification evidence"))
        elif st == "confirmed":
            _check_experiment(f"{label} ({h['id']}) confirmation", h.get("confirmation"), evidence_store, out, need_expected=False)
        elif resolved:
            out.append(_v("UNFALSIFIED_HYPOTHESIS", f"{h['id']} is still open in a resolved record: falsify or confirm it"))
    need = cfg["min_hypotheses"] if resolved or by_status["confirmed"] else 1
    if len(hyps) < need:
        out.append(_v("NO_HYPOTHESES", f"need at least {need} competing hypotheses (found {len(hyps)})"))
    if by_status["confirmed"]:
        if len(by_status["confirmed"]) > 1:
            out.append(_v("BAD_HYPOTHESIS", "more than one hypothesis is confirmed as THE root cause"))
        if by_status["open"]:
            out.append(_v("UNFALSIFIED_HYPOTHESIS", f"a root cause is confirmed while alternatives are unfalsified: {by_status['open']}"))
        if not by_status["falsified"]:
            out.append(_v("UNFALSIFIED_HYPOTHESIS", "a confirmed root cause needs at least one alternative that was falsified"))
    if resolved and not by_status["confirmed"]:
        out.append(_v("NO_ROOT_CAUSE", "a resolved record needs a confirmed hypothesis"))
    rc = record.get("root_cause") if isinstance(record.get("root_cause"), Mapping) else {}
    if resolved and by_status["confirmed"] and rc.get("hypothesis_id") != by_status["confirmed"][0]:
        out.append(_v("NO_ROOT_CAUSE", "root_cause.hypothesis_id must name the confirmed hypothesis"))

    # ---- attempts / escalation
    attempts = record.get("attempts") if isinstance(record.get("attempts"), list) else []
    threshold = cfg["escalate_after_failed_fixes"]
    failed = 0
    for i, a in enumerate(attempts):
        label = f"attempts[{i}]"
        if not isinstance(a, Mapping) or a.get("kind") not in ("probe", "fix") or _blank(a.get("id")):
            out.append(_v("BAD_ATTEMPT", f"{label} needs id and kind probe|fix"))
            continue
        if a["kind"] == "probe" and a.get("edits_production") is True:
            out.append(_v("SPECULATIVE_PRODUCTION_EDIT", f"{label} is a probe that edits production code"))
        if a["kind"] == "fix":
            if failed >= threshold:
                out.append(_v("FIX_AFTER_ESCALATION_THRESHOLD",
                              f"{label}: {failed} fixes already failed; escalate or change approach before another fix"))
            hid = a.get("hypothesis_id")
            if hid not in by_status["confirmed"]:
                out.append(_v("FIX_WITHOUT_CONFIRMED_HYPOTHESIS",
                              f"{label}: a fix must target a confirmed hypothesis, not a guess ({hid!r})"))
            if a.get("outcome") not in ("pass", "fail"):
                out.append(_v("BAD_ATTEMPT", f"{label}: outcome must be pass or fail"))
            prob = _ref_problem(a.get("evidence_ref"), evidence_store, label)
            if prob:
                out.append(_v("MISSING_EVIDENCE", prob))
            if a.get("outcome") == "fail":
                failed += 1
    esc_required = failed >= threshold and status != "escalated" and not resolved
    if esc_required:
        out.append(_v("ESCALATION_REQUIRED", f"{failed} failed fixes (limit {threshold}): escalate or change approach"))
    if status == "escalated":
        esc = record.get("escalation") if isinstance(record.get("escalation"), Mapping) else {}
        if _blank(esc.get("reason")) or _blank(esc.get("to")):
            out.append(_v("MISSING_FIELD", "an escalated record needs escalation.reason and escalation.to"))
    if resolved and failed >= threshold and not any(a.get("outcome") == "pass" and a.get("kind") == "fix" for a in attempts
                                                    if isinstance(a, Mapping)):
        out.append(_v("ESCALATION_REQUIRED", "resolved without a passing fix after repeated failures"))

    # ---- impact + regression test (required to resolve)
    imp = record.get("impact") if isinstance(record.get("impact"), Mapping) else {}
    if resolved:
        files, cons = imp.get("files"), imp.get("consumers")
        if not isinstance(files, list) or not isinstance(cons, list) or _blank(imp.get("summary")) \
                or not (files or imp.get("none_justified")):
            out.append(_v("NO_IMPACT", "impact.files, impact.consumers and impact.summary are required (an empty scope needs "
                                       "impact.none_justified)"))
        reg = record.get("regression_test") if isinstance(record.get("regression_test"), Mapping) else {}
        if _blank(reg.get("test_id")):
            out.append(_v("NO_REGRESSION_TEST", "regression_test.test_id required"))
        rcmd = reg.get("command")
        if not isinstance(rcmd, list) or not rcmd or not all(isinstance(c, str) and c for c in rcmd):
            out.append(_v("NO_REGRESSION_TEST", "regression_test.command must be an argv list"))
        for f in ("red_evidence_ref", "green_evidence_ref"):
            prob = _ref_problem(reg.get(f), evidence_store, f"regression_test.{f}")
            if prob:
                out.append(_v("NO_REGRESSION_TEST", prob))
        if reg.get("red_evidence_ref") and reg.get("red_evidence_ref") == reg.get("green_evidence_ref"):
            out.append(_v("NO_REGRESSION_TEST", "RED and GREEN evidence must be different runs"))
        tv = reg.get("tdd_validation")
        if tv is not None and tv not in ("VALID", "EXCEPTION_APPROVED"):
            out.append(_v("NO_REGRESSION_TEST", f"regression test TDD validation is {tv!r}, not VALID/EXCEPTION_APPROVED"))

    if esc_required and not any(v["code"] == "ESCALATION_REQUIRED" for v in out):
        out.append(_v("ESCALATION_REQUIRED", "escalation required"))
    codes = {v["code"] for v in out}
    st = ESCALATE if codes & {"ESCALATION_REQUIRED", "FIX_AFTER_ESCALATION_THRESHOLD"} else (INVALID if out else VALID)
    return {"status": st, "violations": out, "failed_fixes": failed, "escalation_threshold": threshold}
