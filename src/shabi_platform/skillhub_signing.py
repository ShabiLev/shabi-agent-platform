"""Detached Ed25519 signature verification for third-party skill folders (P1-E-10).

A signature file is a small JSON document supplied NEXT TO (never inside) the skill folder::

    {"schema": "shabi-skill-signature/1", "alg": "ed25519", "key_id": "<id>",
     "tree_sha256": "<hex content digest of the folder>", "signature": "<base64 of the 64-byte signature>"}

The signed message is ``MESSAGE_PREFIX + tree_sha256``. Verification (never executes anything from the folder):

1. the signature file must parse, carry the expected schema/alg and a 64-hex digest and a canonical base64 signature;
2. the digest is RECOMPUTED from the folder and must equal ``tree_sha256`` (otherwise ``TAMPERED``);
3. ``key_id`` must exist in the PINNED trust store (otherwise ``UNTRUSTED_SIGNER``: the signature is not evaluated, because
   a key the operator never pinned proves nothing);
4. the Ed25519 signature must verify under the pinned public key (otherwise ``INVALID``).

Only ``VERIFIED`` means "this exact content was signed by a key the operator pinned". No signature file -> ``UNSIGNED``.
Anything but ``VERIFIED`` leaves the skill untrusted; verification never approves, enables or promotes anything.
Trust store entries: ``{"key_id": str, "alg": "ed25519", "public_key": "<base64 of the 32-byte raw public key>"}``.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SCHEMA = "shabi-skill-signature/1"
ALG = "ed25519"
MESSAGE_PREFIX = b"shabi-skill-signature/1\n"
MAX_SIGNATURE_FILE_BYTES = 4096

VERIFIED, UNSIGNED, INVALID, TAMPERED, UNTRUSTED_SIGNER = "VERIFIED", "UNSIGNED", "INVALID", "TAMPERED", "UNTRUSTED_SIGNER"
STATUSES = (VERIFIED, UNSIGNED, INVALID, TAMPERED, UNTRUSTED_SIGNER)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_KEY_ID = re.compile(r"^[A-Za-z0-9._:@-]{1,128}$")


def _b64(value: Any, expect_len: int) -> bytes | None:
    if not isinstance(value, str):
        return None
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return None
    return raw if len(raw) == expect_len and base64.b64encode(raw).decode("ascii") == value else None


def normalize_trust_store(entries: Iterable[Mapping[str, Any]] | None) -> tuple[dict[str, bytes], list[str]]:
    """Return ({key_id: raw public key}, problems). Malformed entries are reported, never silently trusted."""
    store: dict[str, bytes] = {}
    problems: list[str] = []
    for i, e in enumerate(entries or []):
        if not isinstance(e, Mapping) or not isinstance(e.get("key_id"), str) or not _KEY_ID.match(e["key_id"]):
            problems.append(f"trusted_signers[{i}]: key_id must be 1-128 chars of letters, digits or ._:@-")
            continue
        if e.get("alg", ALG) != ALG:
            problems.append(f"trusted_signers[{i}]: only {ALG} is supported")
            continue
        raw = _b64(e.get("public_key"), 32)
        if raw is None:
            problems.append(f"trusted_signers[{i}]: public_key must be canonical base64 of 32 raw bytes")
            continue
        if e["key_id"] in store:
            problems.append(f"trusted_signers[{i}]: duplicate key_id {e['key_id']!r}")
            continue
        store[e["key_id"]] = raw
    return store, problems


def _result(status: str, **kw: Any) -> dict[str, Any]:
    return {"status": status, "alg": ALG, "verified": status == VERIFIED, "trusted": status == VERIFIED, **kw}


def verify_signature_file(tree_sha256: str, signature_path: str | Path | None, trusted_signers: Iterable[Mapping[str, Any]] | None) -> dict[str, Any]:
    """Verify a detached signature over ``tree_sha256`` (the freshly recomputed folder digest)."""
    if signature_path is None:
        return _result(UNSIGNED, reason="no signature supplied")
    p = Path(signature_path)
    try:
        if not p.is_file() or p.is_symlink() or p.stat().st_size > MAX_SIGNATURE_FILE_BYTES:
            return _result(INVALID, reason="signature file missing, a link or larger than the size limit")
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return _result(INVALID, reason="signature file is not valid UTF-8 JSON")
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or doc.get("alg") != ALG:
        return _result(INVALID, reason=f"signature file must declare schema {SCHEMA!r} and alg {ALG!r}")
    key_id, declared, sig = doc.get("key_id"), doc.get("tree_sha256"), _b64(doc.get("signature"), 64)
    if not isinstance(key_id, str) or not _KEY_ID.match(key_id) or not isinstance(declared, str) or not _HEX64.match(declared) or sig is None:
        return _result(INVALID, reason="key_id, tree_sha256 (64 lowercase hex) and a canonical base64 64-byte signature are required")
    if declared != tree_sha256:
        return _result(TAMPERED, key_id=key_id, reason="the folder content no longer matches the digest that was signed", declared_tree_sha256=declared, actual_tree_sha256=tree_sha256)
    store, _ = normalize_trust_store(trusted_signers)
    raw = store.get(key_id)
    if raw is None:
        return _result(UNTRUSTED_SIGNER, key_id=key_id, reason="key_id is not in the pinned trusted signer list; the signature was not evaluated")
    try:
        Ed25519PublicKey.from_public_bytes(raw).verify(sig, MESSAGE_PREFIX + tree_sha256.encode("ascii"))
    except (InvalidSignature, ValueError):
        return _result(INVALID, key_id=key_id, reason="Ed25519 signature does not verify under the pinned key")
    return _result(VERIFIED, key_id=key_id, tree_sha256=tree_sha256, reason="signature verifies under a pinned trusted key for exactly this content")


# ---- signer side (tooling and tests; the private key is never stored by the platform)

def generate_keypair() -> tuple[Ed25519PrivateKey, str]:
    key = Ed25519PrivateKey.generate()
    return key, base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")


def make_signature_doc(private_key: Ed25519PrivateKey, key_id: str, tree_sha256: str) -> dict[str, str]:
    sig = private_key.sign(MESSAGE_PREFIX + tree_sha256.encode("ascii"))
    return {"schema": SCHEMA, "alg": ALG, "key_id": key_id, "tree_sha256": tree_sha256, "signature": base64.b64encode(sig).decode("ascii")}
