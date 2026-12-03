"""Token observability: normalized usage records, aggregation, hash-chained ledger and local ingest.

Honesty rules (spec Part II section 10, Part I section I):
* a number is ``native`` only when a provider/harness reported it; a local ``chars/4`` guess is an
  ``estimate`` and is reported in a separate section, never mixed into native totals;
* a metric nobody reported is UNAVAILABLE (``None``), never zero;
* classes are disjoint: ``input_tokens`` is UNCACHED input, ``cached_input_tokens`` is cache reads,
  ``cache_write_tokens`` is cache creation, ``output_tokens`` includes reasoning, and
  ``reasoning_tokens`` is a SUBSET of output that is never added again;
* the ledger stores numbers and hashed/short identifiers only: no prompts, no completions.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable, Iterator, Mapping

from ..redaction import looks_secret

UNAVAILABLE = "UNAVAILABLE"
SOURCES = ("native", "estimate", "unavailable")
COUNT_METRICS = ("input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens",
                 "reasoning_tokens", "tool_tokens", "tool_calls", "repeated_reads", "large_outputs")
OTHER_METRICS = ("latency_ms", "cost_usd")
ALL_METRICS = COUNT_METRICS + OTHER_METRICS
GENESIS = "0" * 64
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
MAX_LINE_BYTES = 8 * 1024 * 1024      # one transcript line (anything longer is skipped, never buffered)
MAX_LEDGER_LINE_BYTES = 1024 * 1024   # one ledger line (anything longer is corrupt)
FORMAT_STATUS = {
    "claude-code": "OBSERVED_LOCAL_FORMAT (inspected on one workstation; not confirmed against vendor documentation) - NOT_VERIFIED",
    "codex": "OBSERVED_LOCAL_FORMAT (inspected on one workstation; not confirmed against vendor documentation) - NOT_VERIFIED",
}


class TokenError(ValueError):
    """Invalid token record or ledger (loud, specific)."""


# ------------------------------------------------------------------ estimator

_ESTIMATORS: dict[str, Callable[[str], int]] = {"chars4": lambda text: math.ceil(len(text) / 4)}


def register_estimator(name: str, fn: Callable[[str], int]) -> None:
    """Plug in a local tokenizer. It must be offline and return a non-negative int."""
    if not isinstance(name, str) or not name or name == "chars4":
        raise TokenError("estimator name must be a non-empty string other than the built-in 'chars4'")
    _ESTIMATORS[name] = fn


def estimate_tokens(text: str, method: str = "chars4") -> dict:
    """Privacy-preserving local estimate. ALWAYS labelled ``estimate``; never native telemetry."""
    if not isinstance(text, str):
        raise TokenError("estimate_tokens needs text")
    if method not in _ESTIMATORS:
        raise TokenError(f"unknown estimator {method!r}")
    n = _ESTIMATORS[method](text)
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise TokenError(f"estimator {method!r} returned an invalid count")
    return {"tokens": n, "source": "estimate", "method": method if method != "chars4" else "chars/4"}


def estimate_bytes(size_bytes: int) -> int:
    """chars/4 on a byte size (an upper bound for ASCII text; callers label it an estimate)."""
    return math.ceil(max(0, int(size_bytes)) / 4)


# --------------------------------------------------------------- normalization

def _num_ok(metric: str, value: Any) -> bool:
    """Finite, non-negative, non-bool number (Infinity/NaN are rejected for EVERY numeric field, incl. cost_usd)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    if value < 0:
        return False
    if metric in ("cost_usd", "latency_ms"):
        return True
    return isinstance(value, int) or float(value).is_integer()


def _safe_id(value: Any) -> str | None:
    """Identifiers are kept only if they look like ids; anything else is replaced by a short hash."""
    if value is None:
        return None
    s = str(value)
    if _ID_RE.match(s) and "@" not in s and not looks_secret(s):
        return s
    return "h:" + hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:16]


def _iso(ts: Any) -> str:
    if isinstance(ts, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", ts):
        return ts
    return datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_record(raw: Mapping[str, Any], *, default_source: str = "unavailable") -> dict:
    """Validate one usage mapping into the normalized record. Unknown keys are DROPPED (allowlist), which is
    what keeps prompts/completions out. Raises ``TokenError`` for impossible data."""
    if not isinstance(raw, Mapping):
        raise TokenError("record must be a mapping")
    # A record WITHOUT a source field is never assumed native: nobody said who measured it, so it is "unavailable" (counts
    # discarded) unless the caller explicitly vouches for a default source.
    source_missing = "source" not in raw or raw.get("source") is None
    source = default_source if source_missing else raw.get("source")
    if source not in SOURCES:
        raise TokenError(f"unknown source {source!r}; use native|estimate|unavailable")
    rec: dict[str, Any] = {"source": source}
    if source_missing:
        rec["source_note"] = f"no source field on the input record; treated as {source!r}, never as native"
    for k in ("provider", "model", "origin", "agent", "session_id", "task_id", "variant", "record_id",
              "compression_applied", "retrieval_applied"):  # applied flags are short labels (e.g. "none", "progressive")
        v = raw.get(k)
        if v is not None:
            rec[k] = _safe_id(v)
    rec["ts"] = _iso(raw.get("ts"))
    for m in ALL_METRICS:
        v = raw.get(m)
        if source == "unavailable" or v is None:
            rec[m] = None
            continue
        if not _num_ok(m, v):
            raise TokenError(f"invalid value for {m}: {str(v)[:40]!r}")
        rec[m] = int(v) if m in COUNT_METRICS else v
    if rec["reasoning_tokens"] is not None and rec["output_tokens"] is not None \
            and rec["reasoning_tokens"] > rec["output_tokens"]:
        raise TokenError("reasoning_tokens is a subset of output_tokens and cannot exceed it")
    if source == "native" and not any(rec[m] is not None for m in ALL_METRICS):
        raise TokenError("a native record must carry at least one reported metric")
    if rec.get("record_id") is None:
        body = json.dumps({k: rec[k] for k in sorted(rec) if k != "ts"}, sort_keys=True)
        rec["record_id"] = "r:" + hashlib.sha256(body.encode()).hexdigest()[:24]
    return rec


def from_anthropic_usage(usage: Mapping[str, Any], **ctx: Any) -> dict:
    """Anthropic-style usage: input_tokens EXCLUDES cache reads/writes (already disjoint)."""
    return normalize_record({
        "provider": "anthropic", "source": "native",
        "input_tokens": usage.get("input_tokens"),
        "cached_input_tokens": usage.get("cache_read_input_tokens"),
        "cache_write_tokens": usage.get("cache_creation_input_tokens"),
        "output_tokens": usage.get("output_tokens"), **ctx})


def from_openai_usage(usage: Mapping[str, Any], **ctx: Any) -> dict:
    """OpenAI/Codex-style usage: input_tokens INCLUDES cached tokens, so uncached = input - cached.
    ``reasoning`` is a subset of output."""
    inp, cached = usage.get("input_tokens"), usage.get("cached_input_tokens")
    if cached is None:
        details = usage.get("input_tokens_details") or usage.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, Mapping) else None
    reasoning = usage.get("reasoning_output_tokens")
    if reasoning is None:
        details = usage.get("output_tokens_details") or usage.get("completion_tokens_details")
        reasoning = details.get("reasoning_tokens") if isinstance(details, Mapping) else None
    uncached = inp
    if inp is not None and cached is not None:
        if not _num_ok("input_tokens", inp) or not _num_ok("cached_input_tokens", cached) or cached > inp:
            raise TokenError("cached_input_tokens cannot exceed input_tokens")
        uncached = inp - cached
    return normalize_record({
        "provider": "openai", "source": "native", "input_tokens": uncached, "cached_input_tokens": cached,
        "cache_write_tokens": usage.get("cache_write_input_tokens"),
        "output_tokens": usage.get("output_tokens"), "reasoning_tokens": reasoning, **ctx})


# ------------------------------------------------------------------ aggregation

def total_tokens(rec: Mapping[str, Any]) -> dict:
    """input(uncached) + cached + cache_write + output. Reasoning is a subset of output and is NOT added.
    Missing classes are listed, never assumed zero."""
    core = ("input_tokens", "output_tokens")
    if any(rec.get(m) is None for m in core):
        return {"value": UNAVAILABLE, "missing": [m for m in core if rec.get(m) is None]}
    optional = ("cached_input_tokens", "cache_write_tokens")
    missing = [m for m in optional if rec.get(m) is None]
    value = sum(rec[m] for m in core + optional if rec.get(m) is not None)
    return {"value": value, "complete": not missing, "missing": missing}


def _agg(rows: list[dict]) -> dict:
    out: dict[str, Any] = {"records": len(rows), "metrics": {}}
    for m in ALL_METRICS:
        vals = [r[m] for r in rows if r.get(m) is not None]
        out["metrics"][m] = ({"value": sum(vals), "records_reporting": len(vals)} if vals
                             else {"value": UNAVAILABLE, "records_reporting": 0})
    totals = [t for t in (total_tokens(r) for r in rows) if t["value"] != UNAVAILABLE]
    out["total_tokens"] = ({"value": sum(t["value"] for t in totals), "records_counted": len(totals),
                            "incomplete_records": sum(not t["complete"] for t in totals),
                            "composition": "input(uncached)+cached+cache_write+output; reasoning NOT added again"}
                           if totals else {"value": UNAVAILABLE, "records_counted": 0})
    return out


def aggregate(records: Iterable[Mapping[str, Any]], by: str | None = None) -> dict:
    """Aggregate normalized records. ``by`` in {None, task_id, session_id, agent, provider, model}.
    Native, estimate and unavailable records are kept in separate sections."""
    if by not in (None, "task_id", "session_id", "agent", "provider", "model"):
        raise TokenError(f"cannot group by {by!r}")
    seen: set[str] = set()
    uniq: list[dict] = []
    dupes = 0
    for r in records:
        rid = r.get("record_id")
        if rid is not None and rid in seen:
            dupes += 1
            continue
        if rid is not None:
            seen.add(rid)
        uniq.append(dict(r))

    def key_of(r: dict) -> str:
        return (str(r.get(by)) if r.get(by) is not None else "(none)") if by else "all"

    out: dict[str, Any] = {"group_by": by or "all", "duplicates_dropped": dupes, "groups": {}}
    for key in sorted({key_of(r) for r in uniq}) or ["all"]:
        grp = [r for r in uniq if key_of(r) == key]
        sections = {src: _agg([r for r in grp if r.get("source") == src]) for src in SOURCES}
        sections["estimate"]["label"] = "ESTIMATE - local guess, not native telemetry; never mixed into native totals"
        out["groups"][key] = sections
    return out


# --------------------------------------------------------------------- ledger

def ledger_home(explicit: str | os.PathLike | None = None) -> Path:
    if explicit:
        return Path(explicit)
    env = os.environ.get("SHABI_OBS_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "shabi" / "observability"


def _bounded_lines(fh: BinaryIO, limit: int) -> Iterator[bytes | None]:
    """Yield lines using ``readline(limit + 1)`` so memory stays bounded; an over-long line yields ``None`` (and the rest
    of it is discarded in ``limit``-sized chunks, never accumulated)."""
    while True:
        raw = fh.readline(limit + 1)
        if not raw:
            return
        if len(raw) > limit and not raw.endswith(b"\n"):
            while True:
                rest = fh.readline(limit + 1)
                if not rest or rest.endswith(b"\n"):
                    break
            yield None
            continue
        yield raw


def _chain(prev: str, rec: Mapping[str, Any]) -> str:
    body = json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256((prev + "|" + body).encode("utf-8")).hexdigest()


class TokenLedger:
    """Append-only JSONL, ``{"seq","prev","record","hash"}`` per line. Tamper-EVIDENT (unkeyed hash chain):
    it detects accidental corruption and naive edits, not a writer who recomputes the whole chain."""

    def __init__(self, home: str | os.PathLike | None = None, name: str = "token-ledger.jsonl"):
        self.dir = ledger_home(home)
        if self.dir.is_symlink():
            raise TokenError("ledger directory must not be a symbolic link")
        self.path = self.dir / name

    def _lines(self) -> Iterator[dict | None]:
        if not self.path.exists():
            return
        with open(self.path, "rb") as fh:
            for raw in _bounded_lines(fh, MAX_LEDGER_LINE_BYTES):
                if raw is None:  # over-long line: corrupt, never buffered
                    yield None
                    continue
                try:
                    e = json.loads(raw)
                    if (not isinstance(e, dict) or not {"seq", "prev", "record", "hash"} <= e.keys()
                            or not isinstance(e["record"], dict) or isinstance(e["seq"], bool) or not isinstance(e["seq"], int)
                            or not isinstance(e["prev"], str) or not isinstance(e["hash"], str)):
                        raise ValueError("shape")
                    yield e
                except (ValueError, RecursionError):  # RecursionError: deeply nested JSON ("[" * 200000)
                    yield None

    def _tail(self) -> tuple[int, str, set]:
        seq, prev, ids = 0, GENESIS, set()
        for e in self._lines():
            if e is None:
                continue
            seq, prev = e["seq"], e["hash"]
            ids.add(e["record"].get("record_id"))
        return seq, prev, ids

    def append(self, records: Iterable[Mapping[str, Any]]) -> dict:
        """Normalize (allowlist => redacted) then append. Duplicate record_ids are skipped."""
        prepared = [normalize_record(r) for r in records]
        seq, prev, ids = self._tail()
        self.dir.mkdir(parents=True, exist_ok=True)
        accepted = dupes = 0
        with open(self.path, "ab") as fh:
            for rec in prepared:
                if rec["record_id"] in ids:
                    dupes += 1
                    continue
                ids.add(rec["record_id"])
                seq += 1
                h = _chain(prev, rec)
                line = json.dumps({"seq": seq, "prev": prev, "record": rec, "hash": h},
                                  sort_keys=True, separators=(",", ":")) + "\n"
                fh.write(line.encode("utf-8"))
                prev = h
                accepted += 1
        return {"accepted": accepted, "duplicates": dupes, "path": str(self.path)}

    def read(self) -> dict:
        """Verify the chain. Returns records plus ``chain_ok``/``broken_at_line``; corrupt lines are counted."""
        records, prev, broken, corrupt, expect = [], GENESIS, None, 0, 1
        for i, e in enumerate(self._lines(), 1):
            if e is None:
                corrupt += 1
                broken = broken or i
                continue
            if e["seq"] != expect or e["prev"] != prev or e["hash"] != _chain(e["prev"], e["record"]):
                broken = broken or i
            prev, expect = e["hash"], e["seq"] + 1
            records.append(e["record"])
        return {"records": records, "chain_ok": broken is None, "broken_at_line": broken, "corrupt_lines": corrupt}


# ------------------------------------------------------------- ingest adapters

_DENY_NAME = re.compile(r"(auth|cred|secret|token|key|password|cookie)", re.I)
# Parent directories are checked too (a credentials file can be reached through its directory): well-known credential
# directories and credential-ish words. Deliberately NOT a bare substring of "key"/"token" so ordinary project names pass.
_DENY_PARENT = re.compile(r"(?i)^\.(ssh|aws|gnupg|gpg|kube|azure|gcloud|docker|npm|netrc|password-store)$|credential|secret|password|cookie|"
                          r"keychain|^\.?auth(entication)?([._-]|$)|^\.?(keys?|tokens?)$")


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    isj = getattr(os.path, "isjunction", None)  # Windows junctions (Python 3.12+)
    return bool(isj and isj(path))


def _check_log_path(path: str | os.PathLike) -> Path:
    p = Path(path)
    if p.suffix.lower() != ".jsonl":
        raise TokenError("only .jsonl transcript/usage logs are read")
    if _DENY_NAME.search(p.name):
        raise TokenError(f"refusing to read {p.name!r}: name looks like a credential/auth file")
    absp = Path(os.path.abspath(p))
    for parent in absp.parents:
        if parent.name and _DENY_PARENT.search(parent.name):
            raise TokenError(f"refusing to read below {parent.name!r}: directory looks like a credential store")
    for part in (absp, *absp.parents):
        if part.name and _is_link(part):
            raise TokenError(f"refusing a path through a symbolic link or junction: {part.name!r}")
    if not p.is_file():
        raise TokenError(f"not a regular file: {p.name}")
    return p


def _jsonl(path: Path) -> Iterator[dict]:
    with open(path, "rb") as fh:
        for raw in _bounded_lines(fh, MAX_LINE_BYTES):
            if raw is None:
                continue  # over-long line: treated as corrupt
            try:
                o = json.loads(raw)
            except (ValueError, RecursionError):  # RecursionError: deeply nested JSON
                continue
            if isinstance(o, dict):
                yield o


def parse_claude_code_transcript(path: str | os.PathLike) -> list[dict]:
    """Read ONLY ``message.usage`` numbers + ids/model/timestamp from a Claude Code local transcript.
    Message text, tool input/output and every other field are never copied. One record per
    (message.id, requestId): streamed duplicates collapse to the entry with the largest output."""
    p = _check_log_path(path)
    best: dict[str, dict] = {}
    for o in _jsonl(p):
        msg = o.get("message")
        if o.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            continue
        model = msg.get("model")
        if model == "<synthetic>":
            continue
        key = f"{msg.get('id')}|{o.get('requestId')}"
        try:
            rec = from_anthropic_usage(
                msg["usage"], model=model, ts=o.get("timestamp"), session_id=o.get("sessionId"),
                origin="claude-code-local-transcript",
                record_id="cc:" + hashlib.sha256(key.encode()).hexdigest()[:24])
        except TokenError:
            continue
        if key not in best or (rec["output_tokens"] or 0) >= (best[key]["output_tokens"] or 0):
            best[key] = rec
    return list(best.values())


def parse_codex_rollout(path: str | os.PathLike) -> list[dict]:
    """Read ONLY ``event_msg``/``token_count`` ``last_token_usage`` numbers from a Codex local rollout log.
    Repeated events with an unchanged cumulative total are collapsed. Auth files are refused by name."""
    p = _check_log_path(path)
    sid = _safe_id(re.sub(r"^rollout-", "", p.stem)[-36:])
    out, last_total, n = [], None, 0
    for o in _jsonl(p):
        pl = o.get("payload")
        if o.get("type") != "event_msg" or not isinstance(pl, dict) or pl.get("type") != "token_count":
            continue
        info = pl.get("info")
        if not isinstance(info, dict) or not isinstance(info.get("last_token_usage"), dict):
            continue
        tot = (info.get("total_token_usage") or {}).get("total_tokens")
        if tot is not None and tot == last_total:
            continue
        last_total = tot
        n += 1
        try:
            out.append(from_openai_usage(info["last_token_usage"], ts=o.get("timestamp"), session_id=sid,
                                         origin="codex-local-rollout", record_id=f"cx:{sid}:{n}"))
        except TokenError:
            continue
    return out


ADAPTERS = {"claude-code": parse_claude_code_transcript, "codex": parse_codex_rollout}


def ingest_log(fmt: str, path: str | os.PathLike) -> list[dict]:
    if fmt not in ADAPTERS:
        raise TokenError(f"no verified adapter for format {fmt!r}; supported: {sorted(ADAPTERS)} "
                         "(other formats: NOT_VERIFIED, supply normalized records instead)")
    return ADAPTERS[fmt](path)


# ------------------------------------------------------------ mission control

_EXTRA = ("cached_input_tokens", "cache_write_tokens", "reasoning_tokens")


def _mc_id(value: str, limit: int = 128) -> str:
    out = re.sub(r"[^A-Za-z0-9._-]", "_", value)[:limit]
    return out if out and out[0].isalnum() else "x" + out[:limit - 1]


def to_mission_control_events(records: Iterable[Mapping[str, Any]], project_id: str) -> list[dict]:
    """Map records to Mission Control ``usage`` events. ``tokens_input`` is UNCACHED input only (documented);
    cache/reasoning classes travel as extra numeric attributes. Unavailable records say so explicitly."""
    events = []
    for r in records:
        status = {"native": "known", "estimate": "estimated"}.get(r.get("source"), "unavailable")
        attrs: dict[str, Any] = {"model": r.get("model") or "unknown", "usage_status": status}
        if status != "unavailable":
            for src, dst in (("input_tokens", "tokens_input"), ("output_tokens", "tokens_output"), ("cost_usd", "cost_usd")):
                if r.get(src) is not None:
                    attrs[dst] = r[src]
            if not any(k in attrs for k in ("tokens_input", "tokens_output", "cost_usd")):
                attrs["usage_status"] = "unavailable"
            else:
                attrs.update({k: r[k] for k in _EXTRA if r.get(k) is not None})
        if r.get("agent"):
            attrs["agent"] = r["agent"]
        ev = {"schema_version": 1, "event_id": _mc_id(f"tok-{r['record_id']}"), "ts": r["ts"],
              "project_id": project_id, "session_id": _mc_id(r.get("session_id") or "unknown-session"),
              "type": "usage", "source": "observability.tokens", "attributes": attrs}
        if r.get("task_id"):
            ev["task_id"] = _mc_id(r["task_id"])
        events.append(ev)
    return events


def feed_mission_control(records: Iterable[Mapping[str, Any]], project_id: str,
                         home: str | os.PathLike | None = None) -> dict:
    """Feed Mission Control through its PUBLIC ingest function (validation, redaction and the HMAC chain stay there)."""
    from ..mission_control.store import MissionControlStore
    return MissionControlStore(home).ingest(project_id, to_mission_control_events(records, project_id))


# --------------------------------------------------------------------- report

def build_report(records: Iterable[Mapping[str, Any]], by: str | None = None, ledger: dict | None = None) -> dict:
    return {"result_type": "observability-report", "aggregation": aggregate(records, by),
            "notes": ["Metrics nobody reported are UNAVAILABLE, not zero.",
                      "Native, estimate and unavailable records are separate sections.",
                      "Cached input, uncached input, cache writes and output are disjoint; reasoning is a subset of output."],
            "ledger": ledger}
