"""Append-only, bounded, redacted, tamper-evident per-project event log.

Layout: ``<home>/projects/<project_id>/events-000001.jsonl`` ... One JSON object per line::

    {"seq": n, "prev": "<hash of previous line>", "event": {...}, "hash": sha256(prev|canon(event)), "sig": hmac}

``sig`` is an HMAC (per-user key, ``execution/keys.py``) over seq|prev|hash, so a line cannot be forged or edited
by anything without the key; ``prev`` chains lines so deletion/reordering shows up as a chain gap. Each line is
verified on read; bad lines are QUARANTINED (counted, located, never silently dropped or trusted). A torn final
line (crash mid-write) is ignored while it is the file tail and quarantined once a later append terminates it.
Honest limit: a process running as the same OS user that can read the key file can forge lines.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

import jsonschema

from ..execution import keys
from .config import McError, McRedactor, content_stub, event_schema, load_config, valid_project_id

SEG_RE = re.compile(r"^events-(\d{6})\.jsonl\Z")
_THREAD_LOCKS: dict[str, threading.Lock] = {}
_TL_GUARD = threading.Lock()
_SEEN: dict[str, tuple[tuple, set]] = {}
GENESIS = "0" * 64
REQUIRED = ("schema_version", "event_id", "ts", "project_id", "session_id", "type")


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode("utf-8")


def _thread_lock(key: str) -> threading.Lock:
    with _TL_GUARD:
        return _THREAD_LOCKS.setdefault(key, threading.Lock())


@lru_cache(maxsize=1)
def _validator() -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(event_schema())


def normalize_event(raw: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict:
    """Map OTel GenAI attribute names to Mission Control names (pinned mapping in config); reduce content to hashes."""
    if not isinstance(raw, Mapping):
        raise McError("event must be a JSON object")
    ev = dict(raw)
    attrs_in = ev.get("attributes", {})
    if attrs_in is None:
        attrs_in = {}
    if not isinstance(attrs_in, Mapping):
        raise McError("attributes must be an object")
    reverse = {otel: mc for mc, otel in cfg["otel_genai"]["mapping"].items()}
    content_keys = set(cfg["capture"]["content_keys"])
    attrs: dict[str, Any] = {}
    for k, v in attrs_in.items():
        k = str(k)
        name = reverse.get(k, k)
        if k in content_keys or name in content_keys:
            # Sizes/hashes only. Text capture is intentionally not implemented, even if capture.content is set.
            attrs[k if k in content_keys else name] = content_stub(v)
            continue
        attrs[name] = v
    status = attrs.get("usage_status")
    has_num = any(k in attrs for k in ("tokens_input", "tokens_output", "cost_usd"))
    if ev.get("type") == "usage" or status is not None or has_num:
        if status is None:
            raise McError("usage numbers require usage_status known|estimated (never assumed)")
        if status == "unavailable":
            for k in ("tokens_input", "tokens_output", "cost_usd"):
                attrs.pop(k, None)
        elif status in ("known", "estimated") and not has_num:
            raise McError(f"usage_status {status!r} requires tokens_input, tokens_output or cost_usd")
    ev["attributes"] = attrs
    ev.setdefault("schema_version", 1)
    return ev


def validate_event(ev: Mapping[str, Any]) -> None:
    err = next(iter(_validator().iter_errors(dict(ev))), None)
    if err is not None:
        where = "/".join(str(p) for p in err.absolute_path) or "event"
        raise McError(f"invalid event ({where}): {err.message[:200]}")
    # '$' in a schema pattern tolerates one trailing newline; identifiers must not.
    attrs = ev.get("attributes") or {}
    for key, v in [(k, ev.get(k)) for k in ("event_id", "ts", "project_id", "session_id", "task_id")] + \
                  [(k, attrs.get(k)) for k in ("sha", "evidence_sha256")]:
        if isinstance(v, str) and v.endswith("\n"):
            raise McError(f"invalid event ({key}): trailing newline")


def prepare_event(raw: Mapping[str, Any], cfg: Mapping[str, Any] | None = None, red: McRedactor | None = None) -> dict:
    cfg = cfg or load_config()
    red = red or McRedactor(cfg)
    ev = normalize_event(raw, cfg)
    ev = red.value(ev)
    validate_event(ev)  # validated AFTER redaction: what is stored is exactly what was validated
    if len(_canon(ev)) > int(cfg["eventlog"]["max_event_bytes"]):
        raise McError("event exceeds max_event_bytes")
    return ev


@dataclass
class ReadResult:
    events: list[dict] = field(default_factory=list)
    quarantined: list[dict] = field(default_factory=list)
    chain_gaps: int = 0
    partial_tail: bool = False
    segments: int = 0
    signature: tuple = ()
    last_write: float | None = None

    def counts(self) -> dict:
        by: dict[str, int] = {}
        for q in self.quarantined:
            by[q["reason"]] = by.get(q["reason"], 0) + 1
        return {"events": len(self.events), "quarantined": len(self.quarantined), "quarantine_reasons": by,
                "chain_gaps": self.chain_gaps, "partial_tail": self.partial_tail, "segments": self.segments}


class EventLog:
    def __init__(self, home: str | os.PathLike, project_id: str, config: Mapping[str, Any] | None = None):
        if not valid_project_id(project_id):
            raise McError(f"invalid project id {project_id!r}")
        self.cfg = dict(config) if config else load_config()
        self.project_id = project_id
        self.home = Path(home)
        self.dir = self.home / "projects" / project_id
        self.purpose = str(self.cfg["eventlog"]["hmac_key_purpose"])
        self.red = McRedactor(self.cfg)
        self._key: bytes | None = None
        # the id is validated (no separators / dots-only), so the partition is a direct child; also refuse links
        for part in (self.home / "projects", self.dir):
            if part.is_symlink():
                raise McError("project partition must not be a symbolic link")

    # ------------------------------------------------------------- helpers
    def segments(self) -> list[Path]:
        try:
            names = [p for p in self.dir.iterdir() if SEG_RE.match(p.name) and p.is_file() and not p.is_symlink()]
        except OSError:
            return []
        return sorted(names, key=lambda p: p.name)

    def _line_sig(self, seq: int, prev: str, h: str) -> str:
        if self._key is None:
            self._key = keys.user_key(self.purpose)  # read once per instance (reading the key file per line is slow)
        return hmac.new(self._key, f"{seq}|{prev}|{h}".encode(), hashlib.sha256).hexdigest()

    @contextlib.contextmanager
    def _lock(self, wait: float = 15.0, stale: float = 60.0):
        self.dir.mkdir(parents=True, exist_ok=True)
        lock = self.dir / ".append.lock"
        with _thread_lock(str(lock)):
            deadline = time.monotonic() + wait
            while True:
                try:
                    fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    break
                except (FileExistsError, PermissionError):
                    try:
                        if time.time() - lock.stat().st_mtime > stale:
                            lock.unlink()
                            continue
                    except OSError:
                        pass
                    if time.monotonic() > deadline:
                        raise McError("event log is locked by another writer")
                    time.sleep(0.01)
            try:
                yield
            finally:
                os.close(fd)
                with contextlib.suppress(OSError):
                    lock.unlink()

    def _tail_state(self) -> tuple[int, str, bool]:
        """(last verified seq, its hash, whether the newest segment ends without a newline)."""
        segs = self.segments()
        needs_nl = False
        if segs:
            data = segs[-1].read_bytes()
            needs_nl = bool(data) and not data.endswith(b"\n")
        for s in reversed(segs):
            for raw in reversed(s.read_bytes().split(b"\n")):
                rec = self._parse_line(raw)
                if rec is not None:
                    return rec["seq"], rec["hash"], needs_nl
        return 0, GENESIS, needs_nl

    def _parse_line(self, raw: bytes) -> dict | None:
        if not raw.strip():
            return None
        try:
            rec = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return None
        if (not isinstance(rec, dict) or not isinstance(rec.get("seq"), int) or isinstance(rec.get("seq"), bool)
                or not isinstance(rec.get("event"), dict) or not isinstance(rec.get("prev"), str)):
            return None
        want = hashlib.sha256(rec["prev"].encode() + b"|" + _canon(rec["event"])).hexdigest()
        if rec.get("hash") != want:
            return None
        if not hmac.compare_digest(self._line_sig(rec["seq"], rec["prev"], rec["hash"]), str(rec.get("sig"))):
            return None
        return rec

    # ------------------------------------------------------------- append
    def append(self, raw_events: Iterable[Mapping[str, Any]]) -> dict:
        """Validate + redact + append (all-or-nothing on validation). Duplicate event_ids are skipped."""
        limit = int(self.cfg["eventlog"]["max_batch_events"])
        prepared = []
        for i, raw in enumerate(raw_events):
            if i >= limit:
                raise McError(f"batch exceeds max_batch_events ({limit})")
            ev = prepare_event(raw, self.cfg, self.red)
            if ev["project_id"] != self.project_id:
                raise McError(f"event project_id {ev['project_id']!r} does not match partition {self.project_id!r}")
            prepared.append(ev)
        accepted = duplicates = 0
        if not prepared:
            return {"accepted": 0, "duplicates": 0}
        with self._lock():
            key = str(self.dir)
            sig = self.signature()
            cached = _SEEN.get(key)
            if cached and cached[0] == sig:
                seen = cached[1]
            else:
                seen = {e["event_id"] for e in self.read().events} if sig else set()
            seq, prev, needs_nl = self._tail_state()
            segs = self.segments()
            max_bytes = int(self.cfg["eventlog"]["segment_max_bytes"])
            cur = segs[-1] if segs else self.dir / "events-000001.jsonl"
            if segs and cur.stat().st_size >= max_bytes:
                cur = self.dir / f"events-{int(SEG_RE.match(cur.name).group(1)) + 1:06d}.jsonl"
                needs_nl = False
            lines = []
            for ev in prepared:
                if ev["event_id"] in seen:
                    duplicates += 1
                    continue
                seen.add(ev["event_id"])
                seq += 1
                h = hashlib.sha256(prev.encode() + b"|" + _canon(ev)).hexdigest()
                rec = {"seq": seq, "prev": prev, "event": ev, "hash": h, "sig": self._line_sig(seq, prev, h)}
                lines.append(json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() + b"\n")
                prev = h
                accepted += 1
            if lines:
                blob = (b"\n" if needs_nl else b"") + b"".join(lines)
                with open(cur, "ab") as fh:
                    fh.write(blob)
                    fh.flush()
                    os.fsync(fh.fileno())
            self._retain()
            _SEEN[key] = (self.signature(), seen)
        return {"accepted": accepted, "duplicates": duplicates}

    def _retain(self) -> list[str]:
        removed: list[str] = []
        segs = self.segments()
        max_seg = int(self.cfg["eventlog"]["max_segments"])
        age = float(self.cfg["eventlog"]["max_age_days"]) * 86400
        now = time.time()
        for s in segs[:-1]:  # the newest segment is never deleted
            too_many = len(segs) - len(removed) > max_seg
            try:
                too_old = now - s.stat().st_mtime > age
            except OSError:
                continue
            if too_many or too_old:
                with contextlib.suppress(OSError):
                    s.unlink()
                    removed.append(s.name)
        return removed

    # ------------------------------------------------------------- read
    def signature(self) -> tuple:
        sig = []
        for s in self.segments():
            try:
                st = s.stat()
                sig.append((s.name, st.st_size, st.st_mtime_ns))
            except OSError:
                pass
        return tuple(sig)

    def read(self) -> ReadResult:
        res = ReadResult()
        res.signature = self.signature()
        prev_hash: str | None = None

        def quarantine(seg: Path, ln: int, reason: str, raw: bytes) -> None:
            res.quarantined.append({"segment": seg.name, "line": ln, "reason": reason, "bytes": len(raw),
                                    "sha256": hashlib.sha256(raw).hexdigest()})

        for seg in self.segments():
            res.segments += 1
            try:
                data = seg.read_bytes()
                res.last_write = max(res.last_write or 0, seg.stat().st_mtime)
            except OSError:
                quarantine(seg, 0, "unreadable", b"")
                continue
            lines = data.split(b"\n")
            tail = lines.pop()  # text after the last newline ('' when the file ends with a newline)
            if tail.strip():
                res.partial_tail = True  # in-flight append or crash-torn line: ignored, never trusted
            for ln, raw in enumerate(lines, 1):
                if not raw.strip():
                    continue
                rec = self._parse_line(raw)
                if rec is None:
                    reason = "malformed"
                    try:
                        obj = json.loads(raw)
                        if isinstance(obj, dict) and "hash" in obj and "sig" in obj and isinstance(obj.get("event"), dict):
                            want = hashlib.sha256(str(obj.get("prev", "")).encode() + b"|" + _canon(obj["event"])).hexdigest()
                            reason = "signature_invalid" if obj.get("hash") == want else "hash_mismatch"
                    except (ValueError, UnicodeDecodeError):
                        pass
                    quarantine(seg, ln, reason, raw)
                    continue
                ev = rec["event"]
                if any(k not in ev for k in REQUIRED):
                    quarantine(seg, ln, "schema_invalid", raw)
                    continue
                if ev.get("project_id") != self.project_id:
                    quarantine(seg, ln, "foreign_project", raw)
                    continue
                if prev_hash is not None and rec["prev"] != prev_hash:
                    res.chain_gaps += 1
                prev_hash = rec["hash"]
                res.events.append({**ev, "_seq": rec["seq"]})
        return res
