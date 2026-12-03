"""Shared, content-addressed, versioned evidence references (spec Part I section I).

Agents pass a small reference (``sha256:<hex>`` plus optional ``name@version``) instead of copying whole repos,
diffs or logs into every prompt. The store keeps the exact bytes (so verification is a real re-hash) and a metadata
record: sha256, size, kind, redacted summary, created, source commit.

* Blobs live at ``objects/<hex>`` and are only ever addressed by their digest (no caller-controlled path segments).
* Secret-looking content is REDACTED before storage by default (``on_secret="refuse"`` refuses instead); the record says so.
* ``exists()`` makes the store usable as ``evidence_store`` for ``plan_lifecycle.verify_evidence_refs``. It proves only that a
  blob with a MATCHING HASH exists in this store - NOT that the claim the reference is attached to is true.
* Text is decoded (UTF-8, UTF-8-BOM, UTF-16/32) BEFORE redaction. Binary/undecodable content is REFUSED (``on_secret="refuse"``)
  or stored HASH-ONLY (metadata record, no blob) unless the caller opts in with ``binary="store"`` (unscanned, recorded).
* ``resolve()`` reads an existing ``execution.evidence.EvidenceStore`` READ-ONLY as a fallback; that class is not modified.
* PRODUCER ATTESTATION (round 9): ``put(..., attest={plan_id, task_id, evidence_name, producer})`` stores an HMAC
  (``keys.user_key('evidence-refs')``) binding blob hash + plan + task + evidence name + producer. ``put`` itself is
  unauthenticated, so the hook completion gate accepts ONLY attested records (``verified_attestations``). This stops a process
  that cannot read the per-user key from planting a record; a process running as the same user CAN read the key and sign
  (best effort, not a boundary).
* ``to_mission_control_event()`` maps a record to Mission Control's existing ``evidence`` event fields.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

import contextlib
import secrets

from . import redaction as _redaction
from .observability.tokens import ledger_home
from shabi_platform.fsutil import replace_retry

KINDS = ("repo-snapshot", "diff", "log", "test-output", "file", "report", "other")
MAX_BYTES = 16 * 1024 * 1024
SUMMARY_CHARS = 240
_HEX = re.compile(r"^[0-9a-f]{64}\Z")
_REF = re.compile(r"^sha256:([0-9a-f]{64})\Z")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z")
_NAMEREF = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,99})@([1-9][0-9]{0,8})\Z")
_COMMIT = re.compile(r"^[0-9a-f]{7,64}\Z")


ATTEST_PRODUCERS = ("execution-runner", "operator")
_KEY_PURPOSE = "evidence-refs"


class EvidenceRefError(ValueError):
    pass


def _attest_body(sha: str, plan_id: str, task_id: str, evidence_name: str, producer: str) -> dict:
    return {"sha256": sha, "plan_id": plan_id, "task_id": task_id, "evidence_name": evidence_name, "producer": producer}


def _attest_sign(body: Mapping[str, Any]) -> str:
    from .execution import keys
    return keys.sign(_KEY_PURPOSE, dict(body))


def _attest_ok(att: Any, sha: str) -> bool:
    if not isinstance(att, Mapping):
        return False
    try:
        body = _attest_body(sha, att["plan_id"], att["task_id"], att["evidence_name"], att["producer"])
        if not all(isinstance(v, str) and v for v in body.values()):
            return False
        from .execution import keys
        return keys.verify(_KEY_PURPOSE, body, att.get("hmac"))
    except Exception:  # noqa: BLE001 - an unverifiable attestation is no attestation
        return False


def default_home(explicit: str | os.PathLike | None = None) -> Path:
    return ledger_home(explicit) / "evidence-refs"


def redact_text(text: str) -> tuple[str, int]:
    """Return (redacted_text, number_of_redactions) using the ONE shared redactor (bare 40/64-hex digests are kept:
    commit ids and sha256 digests are public identifiers in evidence text)."""
    return _redaction.redact_text(text, keep_hashes=True)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name[:8] + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        replace_retry(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _hex(ref: str) -> str:
    m = _REF.match(ref) if isinstance(ref, str) else None
    if not m:
        raise EvidenceRefError(f"not a content address: {ref!r}")
    return m.group(1)


class EvidenceRefStore:
    def __init__(self, home: str | os.PathLike | None = None):
        self.root = default_home(home)
        self.objects = self.root / "objects"
        self.meta = self.root / "meta"
        self.names = self.root / "names"

    def _guard(self) -> None:
        for d in (self.root, self.objects, self.meta, self.names):
            if d.is_symlink() or getattr(d, "is_junction", lambda: False)():
                raise EvidenceRefError("evidence-ref directories must not be symbolic links or junctions")

    # ------------------------------------------------------------------ put
    def put(self, data: bytes | str, *, kind: str = "other", name: str | None = None, source_commit: str | None = None,
            summary: str | None = None, on_secret: str = "redact", max_bytes: int = MAX_BYTES, binary: str = "hash-only",
            attest: Mapping[str, Any] | None = None) -> dict:
        if attest is not None:
            if not isinstance(attest, Mapping) or attest.get("producer") not in ATTEST_PRODUCERS or not all(
                    isinstance(attest.get(k), str) and attest.get(k) for k in ("plan_id", "task_id", "evidence_name")):
                raise EvidenceRefError(f"attest needs plan_id, task_id, evidence_name and producer in {ATTEST_PRODUCERS}")
        if kind not in KINDS:
            raise EvidenceRefError(f"kind must be one of {KINDS}")
        if name is not None and not _NAME.match(name):
            raise EvidenceRefError("name must be a plain identifier (letters, digits, . _ -)")
        if source_commit is not None and not _COMMIT.match(source_commit):
            raise EvidenceRefError("source_commit must be 7-64 lowercase hex characters")
        if on_secret not in ("redact", "refuse"):
            raise EvidenceRefError("on_secret must be 'redact' or 'refuse'")
        if binary not in ("hash-only", "store"):
            raise EvidenceRefError("binary must be 'hash-only' or 'store'")
        blob = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        if len(blob) > max_bytes:
            raise EvidenceRefError(f"evidence larger than {max_bytes} bytes; store a smaller excerpt or split it")
        redactions = 0
        hash_only = False
        text = _redaction.decode_text(blob)
        if text is not None:
            red, redactions = redact_text(text)
            if redactions:
                if on_secret == "refuse":
                    raise EvidenceRefError(f"content contains {redactions} secret-looking value(s); refused")
                blob = red.encode("utf-8")
                text = red
        elif on_secret == "refuse":
            raise EvidenceRefError("binary/undecodable content cannot be scanned for secrets; refused")
        elif binary == "store":
            pass  # caller accepted unscanned binary
        else:
            hash_only = True
        self._guard()
        digest = hashlib.sha256(blob).hexdigest()
        obj = self.objects / digest
        if not hash_only and not obj.exists():
            _atomic_write(obj, blob)
        shown = (text if text is not None else f"<binary {len(blob)} bytes>")
        if summary is not None:
            shown = summary
        shown, extra = redact_text(shown)
        redactions += extra
        shown = " ".join(shown.split())[:SUMMARY_CHARS]
        mpath = self.meta / f"{digest}.json"
        rec = self._read_meta(digest)
        if rec is None:
            rec = {"schema": "shabi-evidence-ref/1", "ref": f"sha256:{digest}", "sha256": digest, "size": len(blob), "kind": kind,
                   "summary": shown, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "source_commit": source_commit, "redacted": bool(redactions), "redactions": redactions}
            if hash_only:
                rec["hash_only"] = True  # no blob stored: binary/undecodable content cannot be scanned for secrets
            _atomic_write(mpath, json.dumps(rec, sort_keys=True, indent=1).encode("utf-8"))
        if attest is not None:
            body = _attest_body(digest, attest["plan_id"], attest["task_id"], attest["evidence_name"], attest["producer"])
            atts = [a for a in (rec.get("attestations") or []) if isinstance(a, dict)]
            if not any(all(a.get(k) == v for k, v in body.items() if k != "sha256") and _attest_ok(a, digest) for a in atts):
                atts.append({**{k: v for k, v in body.items() if k != "sha256"}, "hmac": _attest_sign(body)})
                rec["attestations"] = atts
                _atomic_write(mpath, json.dumps(rec, sort_keys=True, indent=1).encode("utf-8"))
        out = dict(rec)
        if name is not None:
            out["name"], out["version"] = name, self._bind_name(name, digest)
            out["handle"] = f"{name}@{out['version']}"
        return out

    @contextlib.contextmanager
    def _names_lock(self, wait: float = 30.0, stale: float = 120.0):
        """Exclusive lock file around name->version binding (O_EXCL create; retry-release like engineering/worktrees.py)."""
        self.names.mkdir(parents=True, exist_ok=True)
        lock_path = str(self.names / ".names.lock")
        deadline = time.monotonic() + wait
        nonce = secrets.token_hex(8)
        while True:
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {nonce}".encode("ascii"))
                break
            except (FileExistsError, PermissionError):
                try:
                    age = time.time() - os.stat(lock_path).st_mtime
                except OSError:
                    age = 0.0
                if age > stale:
                    try:
                        os.unlink(lock_path)
                    except OSError:
                        pass
                    continue
                if time.monotonic() > deadline:
                    raise EvidenceRefError("evidence name lock busy")
                time.sleep(0.01)
        try:
            yield
        finally:
            os.close(fd)
            self._release_lock(lock_path, nonce)

    @staticmethod
    def _release_lock(lock_path: str, nonce: str) -> None:
        """Delete our own lock, retrying briefly (Windows can fail a delete transiently); never delete someone else's."""
        deadline = time.monotonic() + 10.0
        while True:
            try:
                if not Path(lock_path).read_text(encoding="ascii").endswith(nonce):
                    return
                os.unlink(lock_path)
                return
            except FileNotFoundError:
                return
            except OSError:
                if time.monotonic() > deadline:
                    raise EvidenceRefError(f"could not release evidence name lock: {lock_path}")
                time.sleep(0.02)

    def _bind_name(self, name: str, digest: str) -> int:
        """Atomic append of a new version (lock + os.replace). Same content as the latest version is idempotent."""
        npath = self.names / f"{name}.json"
        with self._names_lock():
            versions: list[dict] = []
            if npath.exists():
                try:
                    doc = json.loads(npath.read_text(encoding="utf-8"))
                    versions = list(doc.get("versions", [])) if isinstance(doc, dict) else []
                except (OSError, ValueError):
                    versions = []
            if versions and versions[-1]["sha256"] == digest:
                return versions[-1]["version"]
            v = (versions[-1]["version"] + 1) if versions else 1
            versions.append({"version": v, "sha256": digest, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            _atomic_write(npath, json.dumps({"name": name, "versions": versions}, indent=1).encode("utf-8"))
            return v

    def _read_meta(self, digest: str) -> dict | None:
        try:
            return json.loads((self.meta / f"{digest}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    # ------------------------------------------------------------------ get / verify
    def _digest_of(self, handle: str) -> str:
        if _REF.match(handle):
            return _hex(handle)
        m = _NAMEREF.match(handle) if isinstance(handle, str) else None
        name, version = (m.group(1), int(m.group(2))) if m else (handle, None)
        if not isinstance(name, str) or not _NAME.match(name):
            raise EvidenceRefError(f"not a reference: {handle!r}")
        try:
            versions = json.loads((self.names / f"{name}.json").read_text(encoding="utf-8"))["versions"]
            if version is None:
                return versions[-1]["sha256"]
            for v in versions:
                if v["version"] == version:
                    return v["sha256"]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise EvidenceRefError(f"unknown or corrupt evidence name {name!r}") from None
        raise EvidenceRefError(f"{name}@{version} does not exist")

    def get(self, handle: str, *, verify: bool = True) -> tuple[bytes, dict]:
        digest = self._digest_of(handle)
        try:
            blob = (self.objects / digest).read_bytes()
        except OSError:
            raise EvidenceRefError(f"evidence object sha256:{digest} is missing") from None
        if verify and hashlib.sha256(blob).hexdigest() != digest:
            raise EvidenceRefError(f"evidence object sha256:{digest} is corrupt (hash mismatch)")
        return blob, (self._read_meta(digest) or {})

    def verify(self, handle: str) -> dict:
        problems: list[str] = []
        try:
            digest = self._digest_of(handle)
        except EvidenceRefError as exc:
            return {"ok": False, "ref": handle, "problems": [str(exc)]}
        try:
            blob = (self.objects / digest).read_bytes()
        except OSError:
            meta0 = self._read_meta(digest) or {}
            why = "hash-only record: no blob was stored (binary/undecodable content)" if meta0.get("hash_only") else "object missing"
            return {"ok": False, "ref": f"sha256:{digest}", "problems": [why]}
        if hashlib.sha256(blob).hexdigest() != digest:
            problems.append("content hash does not match its address (tampered or corrupt)")
        meta = self._read_meta(digest)
        if meta is None:
            problems.append("metadata record missing or unreadable")
        else:
            if meta.get("size") != len(blob):
                problems.append("recorded size does not match content")
            if meta.get("sha256") != digest:
                problems.append("metadata sha256 does not match its address")
        return {"ok": not problems, "ref": f"sha256:{digest}", "size": len(blob), "problems": problems}

    def verified_attestations(self, handle: str) -> list[dict]:
        """Attestations on this blob whose HMAC verifies against the per-user key (and whose producer is a known one)."""
        try:
            digest = self._digest_of(handle)
        except EvidenceRefError:
            return []
        meta = self._read_meta(digest) or {}
        return [dict(a) for a in (meta.get("attestations") or []) if _attest_ok(a, digest) and a.get("producer") in ATTEST_PRODUCERS]

    def exists(self, ref: str) -> bool:
        """``plan_lifecycle.verify_evidence_refs`` compatible: True only for a present, hash-verified object."""
        try:
            return self.verify(ref)["ok"]
        except (EvidenceRefError, IndexError, KeyError, ValueError, TypeError, OSError):
            return False

    def list(self, *, kind: str | None = None, name: str | None = None) -> list[dict]:
        out: list[dict] = []
        if name is not None:
            try:
                versions = json.loads((self.names / f"{name}.json").read_text(encoding="utf-8"))["versions"]
            except (OSError, ValueError, KeyError, TypeError):
                return []
            for v in versions:
                try:
                    meta = self._read_meta(v["sha256"])
                    if meta and (kind is None or meta.get("kind") == kind):
                        out.append({**meta, "name": name, "version": v["version"]})
                except (KeyError, TypeError):
                    continue
            return out
        try:
            files = sorted(self.meta.glob("*.json"))
        except OSError:
            return out
        for p in files:
            try:
                meta = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if kind is None or meta.get("kind") == kind:
                out.append(meta)
        return out


# ------------------------------------------------------------------ integrations

def resolve(ref: str, store: EvidenceRefStore, evidence_store: Any = None) -> dict:
    """Resolve a ``sha256:`` ref from this store, then (read-only) from an execution EvidenceStore.
    Returns {source, ref, ok, ...}; never writes to either store."""
    try:
        blob, meta = store.get(ref)
        return {"ok": True, "source": "evidence-refs", "ref": ref, "size": len(blob), "kind": meta.get("kind")}
    except EvidenceRefError as first:
        if evidence_store is not None:
            try:
                data = evidence_store.get(ref)
                return {"ok": True, "source": "execution-evidence", "ref": ref, "kind": "execution-evidence",
                        "size": len(json.dumps(data, default=str))}
            except (OSError, ValueError) as exc:
                return {"ok": False, "ref": ref, "problems": [str(first), f"execution evidence store: {exc}"]}
        return {"ok": False, "ref": ref, "problems": [str(first)]}


def to_mission_control_event(rec: Mapping[str, Any], project_id: str, session_id: str, task_id: str | None = None) -> dict:
    """Mission Control ``evidence`` event using its existing attributes (evidence_ref / evidence_sha256)."""
    def mc_id(v: str) -> str:
        out = re.sub(r"[^A-Za-z0-9._-]", "_", v)[:128]
        return out if out and out[0].isalnum() else "x" + out[:127]

    attrs = {"evidence_ref": f"{rec['kind']}:{rec.get('handle') or rec['sha256'][:16]}"[:200], "evidence_sha256": rec["sha256"],
             "message": f"{rec['kind']} {rec['size']} bytes: {rec.get('summary', '')}"[:1000], "bytes_stored": rec["size"]}
    if rec.get("source_commit"):
        attrs["sha"] = rec["source_commit"]
    ev = {"schema_version": 1, "event_id": mc_id("evref-" + rec["sha256"][:24]),
          "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "project_id": project_id, "session_id": mc_id(session_id),
          "type": "evidence", "source": "evidence_refs", "attributes": attrs}
    if task_id:
        ev["task_id"] = mc_id(task_id)
    return ev


def feed_mission_control(records: Iterable[Mapping[str, Any]], project_id: str, session_id: str, task_id: str | None = None,
                         home: str | os.PathLike | None = None) -> dict:
    from .mission_control.store import MissionControlStore  # public ingest keeps validation/redaction/HMAC chain there
    return MissionControlStore(home).ingest(project_id, [to_mission_control_event(r, project_id, session_id, task_id) for r in records])
