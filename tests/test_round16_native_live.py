"""Round 16: a native VERIFIED result needs genuine execution evidence + independent authorization. A hand-written `result: PASS` never counts.

The "harness" here is the Python interpreter standing in for a real CLI (`--version` works, the scenario prints a marker): this proves the
verification LOGIC. No real harness, model or credential is involved and nothing here is a live native verification."""
from __future__ import annotations

import base64
import copy
import json
import time
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from shabi_platform import native_live as nl, readiness
from shabi_platform.execution import keys

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")

MARKER = "SHABI_LIVE_OK"
EXECUTOR = "operator-one"


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "keys"))
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def _cfg(print_text=MARKER):
    return {"harnesses": {"fake": {"binary": "python"}},
            "live_scenarios": {"fake": [{"id": "roundtrip", "argv": ["-c", f"print({print_text!r})"], "prompt": "p", "expect_markers": [MARKER], "timeout": 30}]},
            "live_env_passthrough": ["PATH", "SYSTEMROOT"]}


def _which(_name):
    return sys.executable


def _record(root, print_text=MARKER, executor=EXECUTOR):
    return nl.run_live("fake", "roundtrip", root=root, native_cfg=_cfg(print_text), allow_paid_model_usage=True, executor_id=executor, which=_which)


def _rec_path(root, rec):
    return root / "tests" / "native" / "fake" / nl.LIVE_DIR / rec["execution_id"] / "record.json"


def _keypair():
    priv = Ed25519PrivateKey.generate()
    pub = base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    return priv, pub


def _policy(pub, reviewer_id="reviewer-two", key_id="rk-1", **extra):
    entry = {"key_id": key_id, "reviewer_id": reviewer_id, "alg": "ed25519", "public_key": pub}
    entry.update(extra)
    return {"max_age_days": 90, "min_commands": 1, "reviewers": [entry]}


def _review(priv, rec, verdict="PASS", key_id="rk-1", when=None):
    when = when or datetime.now(timezone.utc).isoformat()
    sha = nl.record_sha256(rec)
    sig = base64.b64encode(priv.sign(nl.review_message(rec["harness"], rec["execution_id"], sha, verdict, when))).decode()
    return {"key_id": key_id, "verdict": verdict, "reviewed_at": when, "signature": sig}


def _write(root, rec):
    p = _rec_path(root, rec)
    p.write_text(json.dumps(rec, indent=2, sort_keys=True), encoding="utf-8")
    return p


def _verify(root, rec, **kw):
    kw.setdefault("tree_id", None)
    kw.setdefault("scenarios", _cfg()["live_scenarios"]["fake"])
    _write(root, rec)  # verify exactly the (possibly edited) record under test, as it would be read from disk
    return nl.verify_live_record(root, "fake", _rec_path(root, rec), **kw)


# ------------------------------------------------------------------ the run itself
def test_run_live_refuses_without_the_paid_usage_opt_in_and_creates_nothing(repo):
    with pytest.raises(nl.LiveRunRefused):
        nl.run_live("fake", "roundtrip", root=repo, native_cfg=_cfg(), allow_paid_model_usage=False, executor_id=EXECUTOR, which=_which)
    assert not (repo / "tests").exists()


def test_run_live_refuses_missing_binary_unknown_scenario_and_bad_executor(repo):
    with pytest.raises(nl.LiveRunRefused):
        nl.run_live("fake", "roundtrip", root=repo, native_cfg=_cfg(), allow_paid_model_usage=True, executor_id=EXECUTOR, which=lambda n: None)
    with pytest.raises(nl.LiveRunRefused):
        nl.run_live("fake", "nope", root=repo, native_cfg=_cfg(), allow_paid_model_usage=True, executor_id=EXECUTOR, which=_which)
    with pytest.raises(nl.LiveRunRefused):
        nl.run_live("fake", "roundtrip", root=repo, native_cfg=_cfg(), allow_paid_model_usage=True, executor_id="x y", which=_which)
    assert not (repo / "tests").exists()


def test_a_genuine_recorded_run_is_unreviewed_never_verified_and_never_writes_evidence_yaml(repo):
    rec = _record(repo)
    assert rec["result"] == "PASS" and rec["harness_identity"]["installed_version"] and len(rec["harness_identity"]["binary_sha256"]) == 64
    assert not (repo / "tests" / "native" / "fake" / "evidence.yaml").exists()
    res = _verify(repo, rec)
    assert res["level"] == nl.UNREVIEWED and res["local_tamper_evidence"] == "valid" and res["independent_authorization"] == "absent"
    assert "not independent" in " ".join(res["reasons"])


# ------------------------------------------------------------------ independent authorization
def test_verified_requires_a_pinned_independent_reviewer_signature_over_this_exact_record(repo):
    rec = _record(repo)
    priv, pub = _keypair()
    rec["independent_review"] = _review(priv, rec)
    _write(repo, rec)
    res = _verify(repo, rec, policy=_policy(pub))
    assert res["level"] == nl.VERIFIED and res["independent_authorization"] == "valid" and res["tested_version"]


def test_shipped_reviewer_pin_list_is_empty_so_nothing_can_verify_out_of_the_box():
    root = Path(__file__).resolve().parents[1]
    assert nl.load_policy(root)["reviewers"] == []
    assert yaml.safe_load((root / "config" / "native-reviewers.yaml").read_text(encoding="utf-8"))["reviewers"] == []


def test_review_by_an_unpinned_key_is_invalid(repo):
    rec = _record(repo)
    priv, pub = _keypair()
    other, other_pub = _keypair()
    rec["independent_review"] = _review(other, rec)
    res = _verify(repo, rec, policy=_policy(pub))
    assert res["level"] == nl.INVALID and "signature does not verify" in " ".join(res["reasons"])
    rec["independent_review"] = _review(priv, rec, key_id="rk-unpinned")
    assert "not pinned" in " ".join(_verify(repo, rec, policy=_policy(pub))["reasons"])


def test_self_review_by_the_recorded_executor_is_rejected(repo):
    rec = _record(repo, executor="same-person")
    priv, pub = _keypair()
    rec["independent_review"] = _review(priv, rec)
    res = _verify(repo, rec, policy=_policy(pub, reviewer_id="same-person"))
    assert res["level"] == nl.INVALID and "self-review" in " ".join(res["reasons"])


def test_review_does_not_survive_any_change_to_the_record(repo):
    rec = _record(repo)
    priv, pub = _keypair()
    rec["independent_review"] = _review(priv, rec)
    forged = copy.deepcopy(rec)
    forged["executor_id"] = "mallory-x"  # edited after review; re-sign with the platform key to defeat the local MAC
    forged.pop("independent_review")
    forged = keys.sign_record(nl.SIG_PURPOSE, forged)
    forged["independent_review"] = rec["independent_review"]
    _write(repo, forged)
    res = _verify(repo, forged, policy=_policy(pub))
    assert res["level"] == nl.INVALID and "signature does not verify over this exact record" in " ".join(res["reasons"])


@pytest.mark.parametrize("bad", ["fail_verdict", "expired_key", "future_review", "not_yet_valid", "extra_field"])
def test_review_variants_are_invalid(repo, bad):
    rec = _record(repo)
    priv, pub = _keypair()
    now = datetime.now(timezone.utc)
    extra = {}
    when = None
    if bad == "fail_verdict":
        rec["independent_review"] = _review(priv, rec, verdict="FAIL")
    else:
        if bad == "expired_key":
            extra["expires"] = (now - timedelta(days=1)).isoformat()
        if bad == "not_yet_valid":
            extra["not_before"] = (now + timedelta(days=1)).isoformat()
        if bad == "future_review":
            when = (now + timedelta(days=3)).isoformat()
        rec["independent_review"] = _review(priv, rec, when=when)
        if bad == "extra_field":
            rec["independent_review"]["note"] = "x"
    res = _verify(repo, rec, policy=_policy(pub, **extra))
    assert res["level"] == nl.INVALID and res["independent_authorization"].startswith("invalid")


# ------------------------------------------------------------------ fabricated / altered / replayed / stale records
def test_hand_written_unsigned_record_is_invalid(repo):
    rec = _record(repo)
    rec.pop("sig")
    _write(repo, rec)
    res = _verify(repo, rec)
    assert res["level"] == nl.INVALID and "unsigned" in " ".join(res["reasons"])


def test_record_signed_with_another_key_is_invalid(repo, tmp_path, monkeypatch):
    rec = _record(repo)
    monkeypatch.setenv("SHABI_KEY_DIR", str(tmp_path / "other-keys"))  # a different machine/user key
    res = _verify(repo, rec)
    assert res["level"] == nl.INVALID and res["local_tamper_evidence"] == "invalid"


@pytest.mark.parametrize("field,value", [("result", "FAIL"), ("executor_id", "someone-else"), ("scenario", {"id": "x"}), ("started_at", "2020-01-01T00:00:00+00:00")])
def test_altering_a_signed_field_breaks_the_signature(repo, field, value):
    rec = _record(repo)
    rec[field] = value
    assert _verify(repo, rec)["level"] == nl.INVALID


def test_altered_output_artifact_is_detected_by_its_hash(repo):
    rec = _record(repo)
    art = _rec_path(repo, rec).parent / rec["commands"][0]["stdout"]["file"]
    art.write_text(MARKER + " plus tampering\n", encoding="utf-8")
    res = _verify(repo, rec)
    assert res["level"] == nl.INVALID and "altered" in " ".join(res["reasons"])
    art.unlink()
    assert _verify(repo, rec)["level"] == nl.INVALID  # missing artifact


def test_a_forger_with_the_platform_key_still_cannot_make_a_failing_run_pass(repo):
    """Same-user forgery: re-signing is possible, but the recorded commands/outputs must still support the result."""
    rec = _record(repo, print_text="something else entirely")  # marker never printed
    assert rec["result"] == "FAIL"
    forged = copy.deepcopy(rec)
    forged["result"] = "PASS"
    forged = keys.sign_record(nl.SIG_PURPOSE, {k: v for k, v in forged.items() if k != "sig"})
    _write(repo, forged)
    res = _verify(repo, forged, scenarios=_cfg("something else entirely")["live_scenarios"]["fake"])
    assert res["level"] == nl.INVALID and "does not follow from the recorded commands" in " ".join(res["reasons"])


def test_nonzero_exit_recorded_as_pass_is_invalid(repo):
    rec = _record(repo)
    forged = copy.deepcopy(rec)
    forged["commands"][0]["exit_code"] = 1
    forged = keys.sign_record(nl.SIG_PURPOSE, {k: v for k, v in forged.items() if k != "sig"})
    _write(repo, forged)
    assert _verify(repo, forged)["level"] == nl.INVALID


def test_a_failed_real_run_can_never_be_verified_even_with_a_reviewer(repo):
    rec = _record(repo, print_text="nope")
    priv, pub = _keypair()
    rec["independent_review"] = _review(priv, rec)
    res = _verify(repo, rec, policy=_policy(pub), scenarios=_cfg("nope")["live_scenarios"]["fake"])
    assert res["level"] == nl.INVALID and "did not pass" in " ".join(res["reasons"])


def test_copied_record_is_a_replay_and_is_rejected(repo):
    rec = _record(repo)
    src = _rec_path(repo, rec).parent
    moved = src.parent / str(uuid.uuid4())
    shutil.copytree(src, moved)  # same content, different directory
    res = nl.verify_live_record(repo, "fake", moved / "record.json", tree_id=None)
    assert res["level"] == nl.INVALID and "execution_id" in " ".join(res["reasons"])
    other = repo / "tests" / "native" / "other" / nl.LIVE_DIR
    other.parent.mkdir(parents=True)
    shutil.copytree(src.parent, other)  # copied under another harness
    assert nl.verify_live_record(repo, "other", other / rec["execution_id"] / "record.json", tree_id=None)["level"] == nl.INVALID


def test_a_reused_execution_id_invalidates_the_second_record(repo):
    rec = _record(repo)
    assert _verify(repo, rec, seen_execution_ids=set())["level"] == nl.UNREVIEWED
    res = _verify(repo, rec, seen_execution_ids={rec["execution_id"]})
    assert res["level"] == nl.INVALID and "replay" in " ".join(res["reasons"])


def test_stale_and_future_dated_records_are_invalid(repo):
    rec = _record(repo)
    later = datetime.now(timezone.utc) + timedelta(days=100)
    res = _verify(repo, rec, now=later)
    assert res["level"] == nl.INVALID and "stale" in " ".join(res["reasons"])
    earlier = datetime.now(timezone.utc) - timedelta(days=2)
    res = _verify(repo, rec, now=earlier)
    assert res["level"] == nl.INVALID and "future" in " ".join(res["reasons"])


def test_record_for_a_different_code_tree_is_stale(repo):
    rec = _record(repo)
    (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")  # the tested code changed after the run
    res = nl.verify_live_record(repo, "fake", _rec_path(repo, rec), scenarios=_cfg()["live_scenarios"]["fake"])
    assert res["level"] == nl.INVALID and "different code tree" in " ".join(res["reasons"])


def test_recording_a_run_does_not_change_the_code_tree_identity(repo):
    from shabi_platform.evidence_summary import code_tree_id
    before = code_tree_id(repo)
    _record(repo)
    assert code_tree_id(repo) == before  # evidence records are excluded from the identity, otherwise they could never be current


def test_installed_harness_version_or_binary_change_is_detected(repo):
    rec = _record(repo)
    ident = rec["harness_identity"]
    assert _verify(repo, rec, installed={"version": ident["installed_version"], "binary_sha256": ident["binary_sha256"]})["level"] == nl.UNREVIEWED
    assert _verify(repo, rec, installed={"version": "99.0.0", "binary_sha256": ident["binary_sha256"]})["level"] == nl.INVALID
    assert _verify(repo, rec, installed={"version": ident["installed_version"], "binary_sha256": "0" * 64})["level"] == nl.INVALID


def test_unknown_fields_and_malformed_structure_are_invalid(repo):
    rec = _record(repo)
    rec2 = dict(rec, surprise=1)
    _write(repo, rec2)
    assert _verify(repo, rec2)["level"] == nl.INVALID
    p = _rec_path(repo, rec)
    p.write_text("{not json", encoding="utf-8")
    assert nl.verify_live_record(repo, "fake", p)["level"] == NOT_VERIFIED_LEVEL


NOT_VERIFIED_LEVEL = nl.NOT_VERIFIED


# ------------------------------------------------------------------ readiness integration
def test_typed_pass_in_evidence_yaml_is_rejected_and_explained(repo):
    d = repo / "tests" / "native" / "claude"
    d.mkdir(parents=True)
    (d / "evidence.yaml").write_text("harness: claude\ntested_version: '1.0'\ndate: '2026-01-01'\nresult: PASS\n", encoding="utf-8")
    st = readiness._native_status(repo, "claude")
    assert st["level"] == "NOT_VERIFIED" and "not backed by a verified live record" in st["rejected"]
    assert readiness._native_evidence_exists(repo, "claude") is False


def test_readiness_reports_verified_only_for_a_fully_verified_record(repo):
    harness = "claude"
    (repo / "config" / "native-verification.yaml").write_text(
        yaml.safe_dump({"harnesses": {}, "live_scenarios": {harness: _cfg()["live_scenarios"]["fake"]}}), encoding="utf-8")  # tracked config: written BEFORE the run
    rec = _record(repo)
    # re-home the record under the harness id readiness asks about
    harness = "claude"
    rec_c = copy.deepcopy(rec)
    rec_c["harness"] = harness
    rec_c.pop("independent_review", None)
    rec_c = keys.sign_record(nl.SIG_PURPOSE, {k: v for k, v in rec_c.items() if k != "sig"})
    dest = repo / "tests" / "native" / harness / nl.LIVE_DIR / rec_c["execution_id"]
    shutil.copytree(_rec_path(repo, rec).parent, dest)
    (dest / "record.json").write_text(json.dumps(rec_c, sort_keys=True), encoding="utf-8")
    assert readiness._native_status(repo, harness)["level"] == "NOT_VERIFIED"  # unreviewed: counts for nothing
    priv, pub = _keypair()
    rec_c["independent_review"] = _review(priv, rec_c)
    (dest / "record.json").write_text(json.dumps(rec_c, sort_keys=True), encoding="utf-8")
    (repo / "config" / "native-reviewers.yaml").write_text(yaml.safe_dump(_policy(pub)), encoding="utf-8")
    st = readiness._native_status(repo, harness)
    assert st["level"] == "VERIFIED", (st, nl.harness_live_level(repo, harness))
    assert st["authorization"] == "independent_reviewer_signature"


def test_scenario_must_equal_the_configured_one(repo):
    rec = _record(repo)
    other = [dict(_cfg()["live_scenarios"]["fake"][0], expect_markers=["SOMETHING_ELSE"])]
    assert _verify(repo, rec, scenarios=other)["level"] == nl.INVALID
    assert _verify(repo, rec, scenarios=[])["level"] == nl.INVALID  # not a configured scenario at all


def test_markers_that_appear_in_the_prompt_are_refused_so_an_echoing_cli_cannot_pass(repo):
    cfg = _cfg()
    cfg["live_scenarios"]["fake"][0]["prompt"] = "say " + MARKER
    with pytest.raises(nl.LiveRunRefused):
        nl.run_live("fake", "roundtrip", root=repo, native_cfg=cfg, allow_paid_model_usage=True, executor_id=EXECUTOR, which=_which)


def test_reviewer_checks_casefold_require_an_id_and_bounds_must_parse(repo):
    rec = _record(repo, executor="Alice")
    priv, pub = _keypair()
    rec["independent_review"] = _review(priv, rec)
    assert _verify(repo, rec, policy=_policy(pub, reviewer_id="alice"))["level"] == nl.INVALID  # case variant of the executor
    assert _verify(repo, rec, policy=_policy(pub, reviewer_id=""))["level"] == nl.INVALID  # a pin without an id
    assert _verify(repo, rec, policy=_policy(pub, expires="not-a-date"))["level"] == nl.INVALID  # unreadable bound never fails open
    assert _verify(repo, rec, policy=_policy(pub, expires="2999-01-01"))["level"] == nl.INVALID  # naive
    aware = datetime.now(timezone.utc) + timedelta(days=30)
    assert _verify(repo, rec, policy=_policy(pub, expires=aware))["level"] == nl.VERIFIED  # YAML datetime object is honoured


def test_artifacts_are_redacted_before_they_are_hashed_and_written(repo, monkeypatch):
    secret = "tok-" + "Q7rT9xLm" + "2VbN4pZk"
    monkeypatch.setenv("PASSED_KEY_XYZ", secret)
    cfg = _cfg(MARKER + " " + secret)
    cfg["live_env_passthrough"] = ["PATH", "SYSTEMROOT", "PASSED_KEY_XYZ"]
    rec = nl.run_live("fake", "roundtrip", root=repo, native_cfg=cfg, allow_paid_model_usage=True, executor_id=EXECUTOR, which=_which)
    art = _rec_path(repo, rec).parent / rec["commands"][0]["stdout"]["file"]
    assert secret not in art.read_text(encoding="utf-8") and MARKER in art.read_text(encoding="utf-8")


def test_newest_record_decides_so_an_old_pass_cannot_shadow_a_new_failure(repo):
    first = _record(repo)
    time.sleep(0.05)
    second = _record(repo, print_text="no marker here")  # a newer, failing run
    res = nl.harness_live_level(repo, "fake", scenarios=_cfg()["live_scenarios"]["fake"])
    assert res["level"] == nl.INVALID and first["execution_id"] != second["execution_id"]


def test_tests_native_code_files_still_count_toward_the_tree_identity(repo):
    from shabi_platform.evidence_summary import code_tree_id, is_record
    assert is_record("tests/native/claude/live/x/record.json") and is_record("tests/native/claude/evidence.yaml")
    assert not is_record("tests/native/conftest.py") and not is_record("tests/native/claude/test_x.py")
    before = code_tree_id(repo)
    (repo / "tests" / "native").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "native" / "conftest.py").write_text("x = 1" + chr(10), encoding="utf-8")
    assert code_tree_id(repo) != before
