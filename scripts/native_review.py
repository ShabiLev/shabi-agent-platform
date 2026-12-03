"""Reviewer-side tool for native live records (run by the INDEPENDENT REVIEWER on THEIR machine; the private key must never be on the machine
that recorded the run).

    python scripts/native_review.py keygen --out-dir <dir> --key-id <id>
        creates <dir>/<id>.private.pem (owner-only) and prints the PUBLIC key plus the config/native-reviewers.yaml entry for the owner to pin.
    python scripts/native_review.py inspect --record tests/native/<harness>/live/<uuid>/record.json
        prints what the record claims and re-hashes its artifacts, so the reviewer sees exactly what they are about to sign.
    python scripts/native_review.py sign --record <record.json> --private-key <pem> --key-id <id> --i-reviewed-the-artifacts [--verdict PASS|FAIL]
        writes the `independent_review` block (Ed25519 over the exact record hash). It refuses without the explicit attestation flag.

Signing is an attestation by a human who read the artifacts; this tool cannot establish that. The owner decides whose public key is pinned."""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from shabi_platform import native_live as nl  # noqa: E402


def keygen(out_dir: Path, key_id: str) -> dict:
    if not nl._ID.fullmatch(key_id):
        raise SystemExit("key id must be 2-64 characters of letters, digits and ._@-")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{key_id}.private.pem"
    if target.exists():
        raise SystemExit(f"refusing to overwrite {target}")
    priv = Ed25519PrivateKey.generate()
    pem = priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)
    pub = base64.b64encode(priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode("ascii")
    return {"private_key_file": str(target), "public_key": pub, "pin_entry": {"key_id": key_id, "reviewer_id": "<your handle: must differ from the executor>",
            "alg": "ed25519", "public_key": pub, "not_before": datetime.now(timezone.utc).isoformat(timespec="seconds"), "expires": "<ISO timestamp with timezone>"}}


def inspect(record_path: Path) -> dict:
    rec = json.loads(record_path.read_text(encoding="utf-8"))
    arts = []
    for c in rec.get("commands", []):
        for stream in ("stdout", "stderr"):
            a = c.get(stream) or {}
            arts.append({"file": a.get("file"), "recorded_sha256": a.get("sha256"), "actual_sha256": nl.sha256_file(record_path.parent / str(a.get("file")))})
    return {"harness": rec.get("harness"), "execution_id": rec.get("execution_id"), "executor_id": rec.get("executor_id"), "result": rec.get("result"),
            "installed_version": (rec.get("harness_identity") or {}).get("installed_version"), "binary_sha256": (rec.get("harness_identity") or {}).get("binary_sha256"),
            "code_tree_id": (rec.get("project") or {}).get("code_tree_id"), "scenario": (rec.get("scenario") or {}).get("id"),
            "record_sha256": nl.record_sha256(rec), "artifacts": arts, "artifacts_match": all(a["recorded_sha256"] == a["actual_sha256"] for a in arts)}


def sign(record_path: Path, private_pem: Path, key_id: str, verdict: str = "PASS") -> dict:
    rec = json.loads(record_path.read_text(encoding="utf-8"))
    priv = serialization.load_pem_private_key(private_pem.read_bytes(), password=None)
    when = datetime.now(timezone.utc).isoformat()
    sig = base64.b64encode(priv.sign(nl.review_message(str(rec["harness"]), str(rec["execution_id"]), nl.record_sha256(rec), verdict, when))).decode("ascii")
    rec["independent_review"] = {"key_id": key_id, "verdict": verdict, "reviewed_at": when, "signature": sig}
    record_path.write_text(json.dumps(rec, indent=2, sort_keys=True), encoding="utf-8")
    return rec["independent_review"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="native_review")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out-dir", required=True)
    k.add_argument("--key-id", required=True)
    i = sub.add_parser("inspect")
    i.add_argument("--record", required=True)
    s = sub.add_parser("sign")
    s.add_argument("--record", required=True)
    s.add_argument("--private-key", required=True)
    s.add_argument("--key-id", required=True)
    s.add_argument("--verdict", choices=["PASS", "FAIL"], default="PASS")
    s.add_argument("--i-reviewed-the-artifacts", action="store_true", dest="attest")
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        print(json.dumps(keygen(Path(a.out_dir), a.key_id), indent=2))
    elif a.cmd == "inspect":
        info = inspect(Path(a.record))
        print(json.dumps(info, indent=2))
        return 0 if info["artifacts_match"] else 1
    else:
        if not a.attest:
            print("REFUSED: signing is an attestation that you read the recorded artifacts; pass --i-reviewed-the-artifacts after inspecting them")
            return 1
        info = inspect(Path(a.record))
        if not info["artifacts_match"]:
            print("REFUSED: an artifact does not match its recorded hash")
            return 1
        print(json.dumps(sign(Path(a.record), Path(a.private_key), a.key_id, a.verdict), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
