from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import base64
import json
from pathlib import Path
import re

from jsonschema import validate

from ..schemas import load_json_schema
from ..runtime import StateStore
from ..runtime.security import REDACTED, sanitize_json
from ..registry import load_yaml, platform_root


SECRET_PATTERNS = [
    re.compile(r"(?i)(?:api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^\s,'\"]{8,}"),
    re.compile(r"\b(?:ghp|github_pat|sk)-?[A-Za-z0-9_]{16,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
]
INSTRUCTION_PATTERNS = [
    re.compile(r"(?i)(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|prior\s+|previous\s+)*(?:instructions|directions|rules|guidelines)"),
    re.compile(r"(?i)system prompt"),
]
PII_PATTERNS = [re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I), re.compile(r"(?<!\d)(?:\+?\d[\d .()-]{7,}\d)(?!\d)")]
PROHIBITED_CONTENT_KEYS = {"command", "argv", "script", "executable", "shell", "prompt", "system_prompt", "transcript", "messages", "hooks"}


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _id(prefix: str, value: object) -> str:
    return f"{prefix}-{hashlib.sha256(_canonical(value)).hexdigest()[:16]}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LearningService:
    """Stores inert observations and immutable promotion proposals.

    It never writes active capability registries and never treats learned text as
    executable instructions.
    """

    def __init__(self, state_root: Path, project: str):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", project):
            raise ValueError("project must be a stable safe namespace")
        self.store = StateStore(state_root, project)
        self.project = project
        self.policy = load_yaml(platform_root() / "learning" / "registry.yaml")

    @staticmethod
    def _collection(kind: str) -> str:
        if kind not in {"observations", "instincts", "candidates", "archive", "promotion-staging"}:
            raise ValueError("invalid learning record kind")
        return f"learning-{kind}"

    @staticmethod
    def _reject_unsafe_text(statement: str) -> None:
        if any(pattern.search(statement) for pattern in SECRET_PATTERNS):
            raise ValueError("observation contains secret-like material")
        if any(pattern.search(statement) for pattern in INSTRUCTION_PATTERNS):
            raise ValueError("observation contains persistent-instruction material")
        if any(pattern.search(statement) for pattern in PII_PATTERNS):
            raise ValueError("learning content contains personal information")

    @classmethod
    def _sanitize_inert_content(cls, value):
        sanitized = sanitize_json(value)
        def inspect(item):
            if isinstance(item, str) and REDACTED in item:
                raise ValueError("learning content contains secret-like material")
            if isinstance(item, str):
                cls._reject_unsafe_text(item)
            elif isinstance(item, list):
                for nested in item:
                    inspect(nested)
            elif isinstance(item, dict):
                for key, nested in item.items():
                    if key.casefold() in PROHIBITED_CONTENT_KEYS:
                        raise ValueError(f"candidate content contains executable or conversational field: {key}")
                    inspect(nested)
        inspect(sanitized)
        return sanitized

    def _write(self, kind: str, item_id: str, value: dict, schema: str) -> dict:
        validate(instance=value, schema=load_json_schema(schema))
        payload = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        if len(payload) > 64 * 1024:
            raise ValueError("learning record exceeds 64 KiB")
        collection = self._collection(kind)
        with self.store.lock("learning"):
            if self.store.exists(collection, item_id):
                existing = self.store.read(collection, item_id)
                comparable_existing = {k: v for k, v in existing.items() if k != "createdAt"}
                comparable_value = {k: v for k, v in value.items() if k != "createdAt"}
                if comparable_existing == comparable_value:
                    return existing
                raise FileExistsError(f"immutable learning record already exists: {item_id}")
            self.store.write(collection, item_id, value)
            return value

    def learn(self, statement: str, *, source: str, trust: str = "LOW", evidence: list[str] | None = None,
              source_session: str | None = None) -> dict:
        statement = statement.strip()
        self._reject_unsafe_text(statement)
        self._reject_unsafe_text(source)
        if source_session:
            self._reject_unsafe_text(source_session)
        for reference in evidence or []:
            self._reject_unsafe_text(reference)
        if trust not in {"HIGH", "MEDIUM", "LOW"}:
            raise ValueError("invalid trust level")
        basis = {"project": self.project, "statement": statement, "source": source, "session": source_session}
        record = {
            "schemaVersion": 1, "id": _id("obs", basis), "project": self.project, "createdAt": _now(),
            "source": source[:100], "sourceSession": source_session, "trust": trust, "scope": "project",
            "statement": statement, "evidence": list(dict.fromkeys(evidence or [])),
        }
        collection = self._collection("observations")
        if self.store.exists(collection, record["id"]):
            return self.store.read(collection, record["id"])
        return self._write("observations", record["id"], record, "observation.schema.json")

    def list_records(self, kind: str) -> list[dict]:
        return self.store.list(self._collection(kind))

    def evolve(self, *, minimum_independent_sources: int = 2) -> list[dict]:
        policy_minimum = int((self.policy.get("confidence") or {}).get("minimum_independent_sources", 2))
        if minimum_independent_sources < policy_minimum:
            raise ValueError(f"minimum_independent_sources cannot be below policy minimum {policy_minimum}")
        grouped: dict[str, list[dict]] = {}
        for observation in self.list_records("observations"):
            grouped.setdefault(observation["statement"].casefold(), []).append(observation)
        instincts = []
        for rows in grouped.values():
            sources = {(r["source"], r.get("sourceSession")) for r in rows}
            trusts = {r["trust"] for r in rows}
            source_score = min(len(sources) / max(minimum_independent_sources, 1), 1.0)
            trust_score = max(({"LOW": 0.1, "MEDIUM": 0.6, "HIGH": 1.0}[t] for t in trusts), default=0)
            confidence_policy = self.policy.get("confidence") or {}
            confidence = round(min(
                float(confidence_policy.get("maximum", 0.95)),
                float(confidence_policy.get("evidence_count_weight", 0.35)) * min(len(rows) / 3, 1)
                + float(confidence_policy.get("source_diversity_weight", 0.25)) * source_score
                + float(confidence_policy.get("trust_weight", 0.25)) * trust_score,
            ), 4)
            basis = sorted(r["id"] for r in rows)
            record = {
                "schemaVersion": 1, "id": _id("ins", basis), "project": self.project,
                "statement": rows[0]["statement"], "observationIds": basis, "confidence": confidence,
                "confidenceBreakdown": {"records": len(rows), "independentSources": len(sources), "trustLevels": sorted(trusts)},
                "status": "SUPPORTED" if len(sources) >= minimum_independent_sources and trusts != {"LOW"} else "QUARANTINED",
            }
            collection = self._collection("instincts")
            if not self.store.exists(collection, record["id"]):
                self._write("instincts", record["id"], record, "instinct.schema.json")
            instincts.append(record)
        return instincts

    def candidate(self, instinct_id: str, capability_type: str, content: dict, *, scope: str = "project",
                  projects: list[str] | None = None) -> dict:
        instinct = self.store.read(self._collection("instincts"), instinct_id)
        if instinct["status"] != "SUPPORTED":
            raise ValueError("only a supported instinct can become a candidate")
        verified_projects = sorted(set(projects or [self.project]))
        content = self._sanitize_inert_content(content)
        content_hash = hashlib.sha256(_canonical(content)).hexdigest()
        global_receipts: list[str] = []
        if scope == "global":
            minimum = int((self.policy.get("promotion") or {}).get("global_minimum_projects", 2))
            if len(verified_projects) < minimum:
                raise ValueError(
                    f"blocked: global candidates require authenticated receipts from at least {minimum} projects"
                )
            federated_projects = set((self.policy.get("promotion") or {}).get("federated_projects") or [])
            for namespace in verified_projects:
                if namespace != self.project and namespace not in federated_projects:
                    raise ValueError(
                        f"blocked: project '{namespace}' is not an authorized federation partner"
                    )
                other = StateStore(self.store.root, namespace)
                receipt = next((item for item in other.list(self._collection("promotion-staging"))
                                if item.get("scope") == "project" and item.get("contentHash") == content_hash
                                and self._authority_valid(content_hash, item.get("gates", {}), item.get("reviews", {}), item.get("authoritySignature"))), None)
                if receipt is None:
                    raise ValueError(f"blocked: missing authenticated project promotion receipt: {namespace}")
                global_receipts.append(f"{namespace}:{receipt['id']}")
        record = {
            "schemaVersion": 1, "id": _id("cand", {"instinct": instinct_id, "hash": content_hash}),
            "project": self.project, "capabilityType": capability_type, "content": content,
            "contentHash": content_hash, "lineage": [*instinct["observationIds"], instinct_id],
            "scope": scope, "status": "DRAFT", "gates": {}, "reviews": {}, "projects": verified_projects,
            "globalReceipts": global_receipts,
        }
        self._write("candidates", record["id"], record, "candidate-capability.schema.json")
        return record

    @staticmethod
    def governance_payload(expected_hash: str, gates: dict, reviews: dict) -> bytes:
        return _canonical({"candidateHash": expected_hash, "gates": gates, "reviews": reviews})

    def _authority_valid(self, expected_hash: str, gates: dict, reviews: dict, signature: str | None) -> bool:
        if not signature:
            return False
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            policy = self.policy.get("promotion") or {}
            public_bytes = base64.b64decode(str(policy["approval_public_key"]), validate=True)
            signature_bytes = base64.b64decode(signature, validate=True)
            Ed25519PublicKey.from_public_bytes(public_bytes).verify(signature_bytes, self.governance_payload(expected_hash, gates, reviews))
            return True
        except Exception:
            return False

    def promote(self, candidate_id: str, *, expected_hash: str, gates: dict[str, str], reviews: dict[str, dict],
                authority_signature: str | None = None) -> dict:
        record = self.store.read(self._collection("candidates"), candidate_id)
        if record["contentHash"] != expected_hash:
            raise ValueError("candidate changed after review")
        promotion_policy = self.policy.get("promotion") or {}
        required_gates = set(promotion_policy.get("required_gates") or [])
        required_reviews = set(promotion_policy.get("required_reviews") or [])
        missing = sorted(g for g in required_gates if gates.get(g) != "PASS")
        missing_reviews = sorted(
            r for r in required_reviews
            if not reviews.get(r, {}).get("approved")
            or reviews.get(r, {}).get("candidateHash") != expected_hash
            or not reviews.get(r, {}).get("reviewer")
        )
        reviewers = [reviews.get(r, {}).get("reviewer") for r in required_reviews if r not in missing_reviews]
        if len(reviewers) != len(set(reviewers)):
            missing_reviews.append("independent-reviewers")
        authority_valid = self._authority_valid(expected_hash, gates, reviews, authority_signature)
        if not authority_valid:
            missing_reviews.append("authenticated-governance-authority")
        if missing or missing_reviews:
            return {"status": "BLOCKED", "candidate": candidate_id, "missingGates": missing, "missingReviews": missing_reviews}
        staged = {**record, "status": "STAGED", "gates": gates, "reviews": reviews, "authoritySignature": authority_signature}
        # A new immutable revision is staged outside active registries. Activation is a separate governed change.
        staged_id = f"{candidate_id}-{expected_hash[:12]}"
        self._write("promotion-staging", staged_id, staged, "candidate-capability.schema.json")
        return {"status": "STAGED", "candidate": candidate_id, "artifact": f"learning-promotion-staging/{staged_id}", "active": False}

    def prune(self, *, apply: bool = False) -> dict:
        protected = {item for candidate in self.list_records("candidates") for item in candidate["lineage"]}
        rows = [(kind, record) for kind in ("observations", "instincts") for record in self.list_records(kind)]
        candidates = [(kind, record) for kind, record in rows if record["id"] not in protected]
        result = {"mode": "ARCHIVE" if apply else "DRY_RUN", "eligible": [r["id"] for _, r in candidates], "archived": [], "deleted": []}
        if not apply or not candidates:
            return result
        archive_id = datetime.now(timezone.utc).strftime("learning-%Y%m%dT%H%M%S%fZ")
        with self.store.lock("learning"):
            for kind, record in candidates:
                self.store.archive(self._collection(kind), record["id"], archive_id)
                result["archived"].append(record["id"])
            self.store.write("archive-manifests", archive_id, {
                "schema_version": 1, "archive_id": archive_id,
                "project_namespace": self.project, "records": result["archived"],
            })
        return result
