"""Round 17: the reviewer-side tool closes the loop: keygen -> owner pins -> record -> inspect -> sign -> VERIFIED, with every refusal path."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from shabi_platform import native_live as nl
import test_round16_native_live as r16

ROOT = Path(__file__).resolve().parents[1]
TOOL = [sys.executable, str(ROOT / "scripts" / "native_review.py")]
repo = r16.repo  # the fixture


def _run(*args):
    return subprocess.run([*TOOL, *args], capture_output=True, text=True, cwd=str(ROOT))


def _pin(tmp_path, kg, reviewer_id="reviewer-two"):
    return {"max_age_days": 90, "min_commands": 1, "reviewers": [dict(kg["pin_entry"], reviewer_id=reviewer_id, expires="2999-01-01T00:00:00+00:00")]}


def test_keygen_inspect_sign_then_verify(repo, tmp_path):
    kg = json.loads(_run("keygen", "--out-dir", str(tmp_path / "keys"), "--key-id", "rev-1").stdout)
    assert Path(kg["private_key_file"]).is_file() and "PRIVATE" not in json.dumps(kg)  # the private key is never printed
    rec = r16._record(repo)
    path = r16._rec_path(repo, rec)
    info = json.loads(_run("inspect", "--record", str(path)).stdout)
    assert info["artifacts_match"] is True and info["record_sha256"] == nl.record_sha256(rec)
    refused = _run("sign", "--record", str(path), "--private-key", kg["private_key_file"], "--key-id", "rev-1")
    assert refused.returncode == 1 and "REFUSED" in refused.stdout and "independent_review" not in path.read_text(encoding="utf-8")
    ok = _run("sign", "--record", str(path), "--private-key", kg["private_key_file"], "--key-id", "rev-1", "--i-reviewed-the-artifacts")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    res = nl.verify_live_record(repo, "fake", path, policy=_pin(tmp_path, kg), scenarios=r16._cfg()["live_scenarios"]["fake"])
    assert res["level"] == nl.VERIFIED and res["independent_authorization"] == "valid"
    # a reviewer whose pinned id equals the executor is still rejected
    assert nl.verify_live_record(repo, "fake", path, policy=_pin(tmp_path, kg, reviewer_id=r16.EXECUTOR), scenarios=r16._cfg()["live_scenarios"]["fake"])["level"] == nl.INVALID


def test_signing_refuses_a_record_whose_artifact_was_altered(repo, tmp_path):
    kg = json.loads(_run("keygen", "--out-dir", str(tmp_path / "keys"), "--key-id", "rev-2").stdout)
    rec = r16._record(repo)
    path = r16._rec_path(repo, rec)
    (path.parent / rec["commands"][0]["stdout"]["file"]).write_text("tampered", encoding="utf-8")
    r = _run("sign", "--record", str(path), "--private-key", kg["private_key_file"], "--key-id", "rev-2", "--i-reviewed-the-artifacts")
    assert r.returncode == 1 and "does not match" in r.stdout


def test_keygen_refuses_to_overwrite_and_validates_ids(tmp_path):
    assert _run("keygen", "--out-dir", str(tmp_path), "--key-id", "k-1").returncode == 0
    assert _run("keygen", "--out-dir", str(tmp_path), "--key-id", "k-1").returncode != 0
    assert _run("keygen", "--out-dir", str(tmp_path), "--key-id", "bad id").returncode != 0
