"""Native LIVE-session evidence: what a harness result must be before it can count as VERIFIED (round 16).

The defect this replaces: ``tests/native/<harness>/evidence.yaml`` with a hand-written ``result: PASS`` was enough for the readiness
matrix to show VERIFIED. A text file anyone can type is not evidence. ``result: PASS`` now counts ONLY through a live record that
this module verifies from first principles. Levels:

* ``VERIFIED``                 every check below passes AND a pinned independent reviewer signed this exact record;
* ``LIVE_RECORDED_UNREVIEWED`` the record is complete, internally consistent and carries a valid platform signature, but there is no
                               valid independent authorization. LOCAL TAMPER EVIDENCE ONLY: the platform key is a same-OS-user HMAC key, so
                               anyone who can run code as you can forge such a record. Counts for NOTHING toward a native claim;
* ``INVALID``                  anything wrong: unsigned, forged, altered, replayed, stale, future-dated, wrong harness/version/tree,
                               missing or altered artifacts, a result that does not follow from the recorded commands, self-review;
* ``NOT_VERIFIED``             no record.

What a record binds (all re-checked at verification): harness id, installed version and executable sha256; a fresh execution id
(never reused across harnesses or records); the tested project's code-tree identity; the exact argv, exit code and timing of every
command as observed by the platform's own runner; sha256 of every stdout/stderr artifact (the files must exist and match, and the
scenario's expected markers must appear in them); a recomputed result; and a verification window (not stale, not future-dated).

Scope of "re-checked": the harness version and executable hash are checked as RECORDED (format, and against the installed binary only when
the caller passes ``installed=``); the scenario must equal the configured ``live_scenarios`` entry; the recorded command output must contain
the markers and the markers must not appear in the prompt (an echoing CLI cannot pass). The tested code-tree binding is nominal: the harness
runs in a scratch directory and does not exercise repository code.

Independent authorization: ``config/native-reviewers.yaml`` PINS reviewer Ed25519 public keys. A reviewer signs
``review_message(harness, execution_id, record_sha256, verdict, reviewed_at)`` with a private key this machine never holds. A reviewer
who is also the recorded executor is rejected. ``VERIFIED`` therefore means "the holder of a key the owner pinned signed THIS record";
whether that holder is truly independent is the owner's pinning decision, which a verifier cannot establish. The shipped pin list is
EMPTY, so no record can reach VERIFIED on a fresh checkout.

No harness is promoted by this module. ``run_live`` only RECORDS an authorized run (explicit paid-usage opt-in, installed binary,
configured scenario) and never writes ``evidence.yaml`` or a PASS.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from .registry import load_yaml, platform_root

SCHEMA = "shabi-native-live-record/1"
REVIEW_PREFIX = b"shabi-native-live-review/1\n"
SIG_PURPOSE = "native-live"
VERIFIED, UNREVIEWED, INVALID, NOT_VERIFIED = "VERIFIED", "LIVE_RECORDED_UNREVIEWED", "INVALID", "NOT_VERIFIED"
LEVELS = (VERIFIED, UNREVIEWED, INVALID, NOT_VERIFIED)
LIVE_DIR = "live"
MAX_ARTIFACT_BYTES = 5 * 1024 * 1024
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{1,63}\Z")
_FUTURE_SKEW = timedelta(minutes=5)
RECORD_KEYS = {"schema", "harness", "execution_id", "executor_id", "harness_identity", "project", "scenario", "commands", "result",
               "started_at", "finished_at", "platform", "sig", "independent_review"}


def reviewers_path(root: Path) -> Path:
    return root / "config" / "native-reviewers.yaml"


def load_policy(root: Path | None = None) -> dict[str, Any]:
    root = Path(root) if root else platform_root()
    try:
        data = load_yaml(reviewers_path(root))
    except (OSError, ValueError, yaml.YAMLError):
        data = {}
    data = data if isinstance(data, dict) else {}
    try:
        age = float(data.get("max_age_days", 90))
        mins = int(data.get("min_commands", 1))
        if not (0 < age < 3650) or not (1 <= mins <= 100):
            raise ValueError
    except (TypeError, ValueError):
        age, mins = 0.0, 10**6  # unreadable policy fails closed: every record is stale / has too few commands
    return {"max_age_days": age, "min_commands": mins, "reviewers": [r for r in (data.get("reviewers") or []) if isinstance(r, dict)]}


def canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def record_body(record: Mapping[str, Any]) -> dict[str, Any]:
    """The part the platform signature and the reviewer cover: everything except ``sig`` and ``independent_review``."""
    return {k: v for k, v in record.items() if k not in ("sig", "independent_review")}


def record_sha256(record: Mapping[str, Any]) -> str:
    return hashlib.sha256(canon(record_body(record))).hexdigest()


def review_message(harness: str, execution_id: str, rec_sha: str, verdict: str, reviewed_at: str) -> bytes:
    return REVIEW_PREFIX + "\n".join([harness, execution_id, rec_sha, verdict, reviewed_at]).encode("utf-8")


def sha256_file(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARTIFACT_BYTES:
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):  # YAML turns an unquoted timestamp into a datetime
        return value if value.tzinfo else None
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def _recomputed_result(record: Mapping[str, Any], artifacts_dir: Path) -> tuple[str, list[str]]:
    """PASS only if every command exited 0, none timed out, and every expected marker is present in the stdout artifacts."""
    problems: list[str] = []
    cmds = record.get("commands") or []
    expect = (record.get("scenario") or {}).get("expect_markers") or []
    seen_text = ""
    for c in cmds:
        if c.get("exit_code") != 0 or c.get("timed_out"):
            problems.append(f"command {c.get('seq')} did not exit 0 (exit_code={c.get('exit_code')}, timed_out={c.get('timed_out')})")
        f = (c.get("stdout") or {}).get("file")
        if isinstance(f, str) and _NAME.fullmatch(f):
            try:
                seen_text += (artifacts_dir / f).read_bytes().decode("utf-8", "replace")
            except OSError:
                pass
    missing = [m for m in expect if m not in seen_text]
    if missing or not expect:
        problems.append(f"expected markers not found in the recorded output: {missing or 'no markers declared'}")
    return ("PASS" if not problems else "FAIL"), problems


def verify_review(record: Mapping[str, Any], policy: Mapping[str, Any], rec_sha: str, now: datetime) -> tuple[bool, str]:
    """Check ``independent_review`` against the PINNED reviewer keys. Returns (valid, reason)."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return False, "the cryptography package is unavailable: reviewer signatures cannot be verified"
    rev = record.get("independent_review")
    if rev is None:
        return False, "absent"
    if not isinstance(rev, dict) or set(rev) - {"key_id", "verdict", "reviewed_at", "signature"} or rev.get("verdict") != "PASS":
        return False, "malformed or not a PASS verdict"
    pinned = next((r for r in policy.get("reviewers", []) if r.get("key_id") == rev.get("key_id") and r.get("alg") == "ed25519"), None)
    if pinned is None:
        return False, "reviewer key is not pinned in config/native-reviewers.yaml"
    reviewed_at = _parse_time(rev.get("reviewed_at"))
    nb, exp = _parse_time(pinned.get("not_before")), _parse_time(pinned.get("expires"))
    for field, parsed in (("not_before", nb), ("expires", exp)):
        if pinned.get(field) is not None and parsed is None:  # a validity bound that cannot be read must never be ignored
            return False, f"pinned key {field} is not a timezone-aware timestamp"
    if reviewed_at is None or reviewed_at > now + _FUTURE_SKEW or (nb and reviewed_at < nb) or (exp and reviewed_at > exp) or (exp and now > exp):
        return False, "review time is missing, in the future, or outside the pinned key's validity window"
    rid = str(pinned.get("reviewer_id") or "").strip().casefold()
    if not rid:
        return False, "the pinned key has no reviewer_id"
    if rid == str(record.get("executor_id") or "").strip().casefold():
        return False, "reviewer is the recorded executor (self-review is not independent)"
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(str(pinned["public_key"]), validate=True))
        sig = base64.b64decode(str(rev.get("signature")), validate=True)
        pub.verify(sig, review_message(str(record.get("harness")), str(record.get("execution_id")), rec_sha, "PASS", str(rev["reviewed_at"])))
    except (InvalidSignature, ValueError, KeyError, binascii.Error):
        return False, "reviewer signature does not verify over this exact record"
    return True, f"signed by pinned reviewer key {pinned.get('key_id')}"


def _configured_scenarios(root: Path, harness: str) -> list[dict[str, Any]] | None:
    try:
        from . import native_verify as nv
        sc = (nv.load_config(root).get("live_scenarios") or {}).get(harness)
        return list(sc) if isinstance(sc, list) else None
    except (OSError, ValueError, yaml.YAMLError):
        return None


def verify_live_record(root: Path | None, harness: str, record_path: Path, *, now: datetime | None = None, tree_id: str | None = None,
                       policy: Mapping[str, Any] | None = None, seen_execution_ids: set[str] | None = None,
                       installed: Mapping[str, Any] | None = None, scenarios: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Verify one record from first principles. Never raises. ``installed`` (optional ``{version, binary_sha256}``) additionally binds
    the record to what is installed NOW; ``seen_execution_ids`` is the set of execution ids already used by other records (replay)."""
    root = Path(root) if root else platform_root()
    now = now or datetime.now(timezone.utc)
    policy = policy if policy is not None else load_policy(root)
    out: dict[str, Any] = {"level": NOT_VERIFIED, "reasons": [], "independent_authorization": "absent",
                           "local_tamper_evidence": "not_checked", "scope": "live_session_record"}
    reasons = out["reasons"]

    def bad(msg: str) -> dict[str, Any]:
        reasons.append(msg)
        out["level"] = INVALID
        return out

    try:
        if record_path.is_symlink() or record_path.parent.is_symlink():
            out["reasons"].append("record path is a link")
            out["level"] = INVALID
            return out
        raw = record_path.read_text(encoding="utf-8")
        record = json.loads(raw)
    except (OSError, ValueError):
        out["reasons"].append("no readable live record")
        return out
    if not isinstance(record, dict) or set(record) - RECORD_KEYS:
        return bad("record is malformed or has unknown fields")
    if record.get("schema") != SCHEMA or record.get("harness") != harness:
        return bad("schema or harness does not match")
    eid = record.get("execution_id")
    try:
        if str(uuid.UUID(str(eid))) != str(eid):
            raise ValueError
    except ValueError:
        return bad("execution_id is not a canonical UUID")
    if seen_execution_ids is not None and eid in seen_execution_ids:
        return bad("execution_id is already used by another record (replay)")
    if record_path.parent.name != eid:
        return bad("record directory name does not equal its execution_id (moved or copied record)")
    # --- platform signature (LOCAL tamper evidence only)
    from .execution import keys
    out["record_sha256"] = rec_sha = record_sha256(record)
    if "sig" not in record:
        return bad("unsigned record (hand-written or edited records are not evidence)")
    out["local_tamper_evidence"] = "valid" if keys.verify_record(SIG_PURPOSE, {k: v for k, v in record.items() if k != "independent_review"}) else "invalid"
    if out["local_tamper_evidence"] != "valid":
        return bad("platform signature does not verify (forged, altered, or signed on another machine)")
    # --- structure
    ident, project, scenario, cmds = (record.get(k) for k in ("harness_identity", "project", "scenario", "commands"))
    if not (isinstance(ident, dict) and ident.get("installed_version") and _HEX64.fullmatch(str(ident.get("binary_sha256", "")))
            and isinstance(project, dict) and _HEX64.fullmatch(str(project.get("code_tree_id", "")))
            and isinstance(scenario, dict) and scenario.get("id") and isinstance(cmds, list)
            and len(cmds) >= int(policy.get("min_commands", 1)) and _ID.fullmatch(str(record.get("executor_id", "")))):
        return bad("missing harness identity/version, executable hash, project code-tree id, scenario, commands or executor id")
    out["tested_version"] = str(ident["installed_version"])
    # --- the scenario must be the CONFIGURED one (a record cannot choose its own markers or argv)
    configured = scenarios if scenarios is not None else _configured_scenarios(root, harness)
    conf = next((s for s in (configured or []) if s.get("id") == scenario.get("id")), None)
    if conf is None:
        return bad("the recorded scenario is not a configured live scenario for this harness")
    if (list(scenario.get("expect_markers") or []) != [str(x) for x in conf.get("expect_markers") or []]
            or list(scenario.get("argv_template") or []) != [str(a) for a in conf.get("argv") or []]):
        return bad("the recorded markers/argv do not equal the configured scenario")
    if not all(isinstance(m, str) and m for m in scenario.get("expect_markers") or []):
        return bad("expect_markers must be non-empty strings")
    # --- time window
    start, end = _parse_time(record.get("started_at")), _parse_time(record.get("finished_at"))
    if start is None or end is None or end < start:
        return bad("started_at/finished_at are missing, naive or out of order")
    if end > now + _FUTURE_SKEW:
        return bad("record is future-dated")
    out["date"] = end.date().isoformat()
    if now - end > timedelta(days=float(policy.get("max_age_days", 90))):
        return bad(f"record is stale (older than {policy.get('max_age_days', 90)} days)")
    # --- artifacts exist and match
    art_dir = record_path.parent
    for c in cmds:
        if not isinstance(c, dict) or not isinstance(c.get("argv"), list) or not isinstance(c.get("exit_code"), int) or isinstance(c.get("exit_code"), bool):
            return bad("a command record is malformed")
        for stream in ("stdout", "stderr"):
            a = c.get(stream) or {}
            f = a.get("file")
            if not (isinstance(f, str) and _NAME.fullmatch(f) and _HEX64.fullmatch(str(a.get("sha256", "")))):
                return bad(f"command {c.get('seq')} {stream} artifact is not declared with a file and sha256")
            if sha256_file(art_dir / f) != a["sha256"]:
                return bad(f"command {c.get('seq')} {stream} artifact is missing or does not match its recorded sha256 (altered)")
    # --- the result must FOLLOW from the commands (a typed PASS over a failing run is self-attestation)
    expected, problems = _recomputed_result(record, art_dir)
    if record.get("result") != expected:
        return bad(f"recorded result {record.get('result')!r} does not follow from the recorded commands/outputs ({expected})")
    if expected != "PASS":
        reasons.extend(problems)
        out["level"] = INVALID
        out["reasons"].append("the recorded run did not pass")
        return out
    # --- bindings to the tested code and the installed harness
    if tree_id is None:
        from .evidence_summary import code_tree_id
        tree_id = code_tree_id(root)
    if tree_id is None:
        reasons.append("code-tree identity cannot be computed here (not a git checkout): the record cannot be bound to the code under test")
        out["level"] = UNREVIEWED
        return out
    if project["code_tree_id"] != tree_id:
        return bad("record was made for a different code tree (stale: the code changed since this run)")
    if installed is not None and (str(installed.get("version")) != str(ident["installed_version"]) or installed.get("binary_sha256") != ident["binary_sha256"]):
        return bad("the installed harness version/executable differs from the one the record was made with")
    # --- independent authorization
    ok, why = verify_review(record, policy, rec_sha, now)
    if ok:
        out.update(level=VERIFIED, independent_authorization="valid")
        out["reasons"].append(why)
        return out
    out["independent_authorization"] = "absent" if why == "absent" else f"invalid: {why}"
    out["level"] = UNREVIEWED if why == "absent" else INVALID
    out["reasons"].append("no valid independent authorization: " + why if why != "absent" else
                          "no independent reviewer authorization; the platform signature is same-user tamper evidence, not independent verification")
    return out


def find_records(root: Path, harness: str) -> list[Path]:
    base = root / "tests" / "native" / harness / LIVE_DIR
    try:
        return sorted(p / "record.json" for p in base.iterdir() if p.is_dir() and (p / "record.json").is_file())
    except OSError:
        return []


def harness_live_level(root: Path | None, harness: str, **kw: Any) -> dict[str, Any]:
    """Best level over this harness's live records. A replayed execution id in a second record invalidates the later one."""
    root = Path(root) if root else platform_root()
    best: dict[str, Any] = {"level": NOT_VERIFIED, "reasons": ["no live record"]}
    seen: set[str] = set()
    latest = ""
    for p in find_records(root, harness):
        res = verify_live_record(root, harness, p, seen_execution_ids=set(seen), **kw)
        seen.add(p.parent.name)
        res["record"] = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
        try:
            finished = str(json.loads(p.read_text(encoding="utf-8")).get("finished_at", ""))
        except (OSError, ValueError, AttributeError):
            finished = ""
        # the NEWEST record decides: an older PASS must not shadow a newer failing or invalid run of the same harness
        if finished >= latest or best["level"] == NOT_VERIFIED:
            latest, best = finished, res
    return best


# ====================================================================== recording an AUTHORIZED live run
class LiveRunRefused(RuntimeError):
    pass


def run_live(harness: str, scenario_id: str, *, root: Path | None = None, native_cfg: Mapping[str, Any] | None = None,
             allow_paid_model_usage: bool = False, executor_id: str, which: Callable[[str], str | None] | None = None,
             now: Callable[[], datetime] | None = None) -> dict[str, Any]:
    """Run ONE configured scenario against the installed harness and RECORD what the platform observed. It never writes evidence.yaml
    and never produces VERIFIED. Refuses (nothing run) without the explicit paid-usage opt-in, an installed binary or a configured scenario."""
    from . import native_verify as nv
    from .evidence_summary import code_tree_id
    from .execution import keys, procs
    import platform
    import tempfile
    root = Path(root) if root else platform_root()
    clock = now or (lambda: datetime.now(timezone.utc))
    if not allow_paid_model_usage:
        raise LiveRunRefused("a live session consumes paid model usage and sends project content to an external service: pass --allow-paid-model-usage")
    if not _ID.fullmatch(executor_id or ""):
        raise LiveRunRefused("executor id must be 2-64 characters of letters, digits and ._@-")
    cfg = dict(native_cfg) if native_cfg is not None else nv.load_config(root)
    spec = (cfg.get("harnesses") or {}).get(harness)
    scenario = next((s for s in ((cfg.get("live_scenarios") or {}).get(harness) or []) if s.get("id") == scenario_id), None)
    if spec is None or scenario is None:
        raise LiveRunRefused(f"no configured live scenario {scenario_id!r} for harness {harness!r}")
    if any(str(m) in str(scenario.get("prompt", "")) for m in scenario.get("expect_markers") or []) or not scenario.get("expect_markers"):
        raise LiveRunRefused("the scenario's expected markers must not appear in its prompt (a CLI that echoes the prompt would pass)")
    exe = nv.resolve_executable(spec, which)
    if exe["status"] != "FOUND":
        raise LiveRunRefused(f"harness {harness!r} is not installed as a runnable binary ({exe['status']}); nothing was run")
    tree = code_tree_id(root)
    if tree is None:
        raise LiveRunRefused("code-tree identity cannot be computed (not a git checkout); nothing was run")
    binary_sha = sha256_file_any(Path(exe["path"]))
    neutral = tempfile.mkdtemp(prefix="shabi-native-ver-")
    ver = nv.run_probe(exe["path"], ["--version"], neutral, 60, 262144)
    first = next((ln.strip() for ln in str(ver.get("output", "")).splitlines() if ln.strip()), "")
    m = re.search(r"\d+\.\d+\.\d+", first)
    if ver.get("exit_code") != 0 or not m or binary_sha is None:
        raise LiveRunRefused("could not establish the installed harness version and executable hash; nothing was run")
    eid = str(uuid.uuid4())
    out_dir = root / "tests" / "native" / harness / LIVE_DIR / eid
    out_dir.mkdir(parents=True)
    work = Path(tempfile.mkdtemp(prefix="shabi-native-work-"))
    for rel, content in (scenario.get("workdir_files") or {}).items():
        target = (work / rel).resolve()
        if work.resolve() not in target.parents:
            raise LiveRunRefused("scenario workdir_files must stay inside the working directory")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
    env = {k: os.environ[k] for k in (cfg.get("live_env_passthrough") or []) if k in os.environ}  # values are never recorded
    argv = [exe["path"]] + [str(a).replace("{prompt}", str(scenario.get("prompt", ""))) for a in scenario["argv"]]
    started = clock()
    res = procs.run_bounded(argv, cwd=str(work), env=env, timeout=float(scenario.get("timeout", 300)),
                            max_output_bytes=int(scenario.get("max_output_bytes", 1048576)))
    finished = clock()
    files = {}
    from .redaction import redact_text
    secrets_seen = [v for v in env.values() if len(v) >= 8]
    for stream, data in (("stdout", res.stdout), ("stderr", res.stderr)):
        text = data.decode("utf-8", "replace")
        for s in secrets_seen:  # a harness debug line may echo a passed-through credential: never persist it
            text = text.replace(s, "[REDACTED]")
        data = redact_text(text, keep_hashes=True)[0].encode("utf-8")
        name = f"cmd1-{stream}.txt"
        (out_dir / name).write_bytes(data)
        files[stream] = {"file": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    prompt_sha = hashlib.sha256(str(scenario.get("prompt", "")).encode("utf-8")).hexdigest()
    record: dict[str, Any] = {
        "schema": SCHEMA, "harness": harness, "execution_id": eid, "executor_id": executor_id,
        "harness_identity": {"binary_name": os.path.basename(exe["path"]), "binary_sha256": binary_sha, "installed_version": m.group(0)},
        "project": {"name": "shabi-agent-platform", "code_tree_id": tree},
        "scenario": {"id": scenario_id, "argv_template": [str(a) for a in scenario["argv"]], "prompt_sha256": prompt_sha,
                     "expect_markers": [str(x) for x in scenario.get("expect_markers") or []]},
        "commands": [{"seq": 1, "argv": [os.path.basename(exe["path"])] + [str(a) if "{prompt}" not in str(a) else "<prompt>" for a in scenario["argv"]],
                      "exit_code": res.exit_code if res.exit_code is not None else -1, "timed_out": bool(res.timed_out),
                      "started_at": started.isoformat(), "finished_at": finished.isoformat(), "stdout": files["stdout"], "stderr": files["stderr"]}],
        "started_at": started.isoformat(), "finished_at": finished.isoformat(),
        "platform": {"python": platform.python_version(), "os": platform.system()},
    }
    record["result"] = _recomputed_result(record, out_dir)[0]
    record = keys.sign_record(SIG_PURPOSE, record)
    (out_dir / "record.json").write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    import shutil
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(neutral, ignore_errors=True)
    return record


def sha256_file_any(path: Path) -> str | None:
    """Hash of an installed executable (may exceed the artifact size cap)."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


__all__ = ["INVALID", "LEVELS", "LiveRunRefused", "NOT_VERIFIED", "UNREVIEWED", "VERIFIED", "find_records", "harness_live_level", "load_policy",
           "record_sha256", "review_message", "run_live", "verify_live_record"]
