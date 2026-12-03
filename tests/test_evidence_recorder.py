"""Run-evidence recorder (P1-R-02)."""
import json
import shutil
import subprocess
import sys

import pytest

from shabi_platform import evidence_recorder as er

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")


@pytest.fixture()
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "dev@example.com"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Dev"], check=True)
    (tmp_path / "VERSION").write_text("0.3.0\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "init"], check=True)
    return tmp_path


def test_passing_command_is_recorded_with_sha_env_versions(repo):
    rec, path = er.run_and_record(repo, [sys.executable, "-c", "print(1)"])
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert rec["result"] == "pass" and rec["exit_code"] == 0 and rec["reason"] is None
    assert rec["head_sha"] == head and rec["environment"]["python"] and rec["versions"]["platform_version_file"] == "0.3.0"
    assert json.loads(path.read_text(encoding="utf-8")) == rec
    assert path.parent == repo / er.RUNS_RELDIR


def test_failing_command_records_the_real_exit_code_and_a_reason(repo):
    rec, _ = er.run_and_record(repo, [sys.executable, "-c", "import sys; sys.exit(3)"])
    assert rec["result"] == "fail" and rec["exit_code"] == 3 and "3" in rec["reason"]


def test_timeout_is_a_fail_not_a_pass(repo):
    rec, _ = er.run_and_record(repo, [sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
    assert rec["result"] == "fail" and "timed out" in rec["reason"]


def test_skip_and_fail_require_a_reason_and_pass_cannot_carry_a_failure(repo):
    for result in ("skip", "fail"):
        with pytest.raises(er.EvidenceRecorderError):
            er.build_record(repo, ["x"], result)
    assert er.build_record(repo, ["x"], "skip", reason="needs docker")["reason"] == "needs docker"
    with pytest.raises(er.EvidenceRecorderError):
        er.build_record(repo, ["x"], "pass", exit_code=1)
    with pytest.raises(er.EvidenceRecorderError):
        er.build_record(repo, ["x"], "unknown")


def test_secrets_in_command_and_output_are_redacted(repo):
    secret = "ghp" + "_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    rec = er.build_record(repo, ["tool", "--auth", secret], "pass", exit_code=0, output="leaked " + secret)
    assert secret not in json.dumps(rec)


def test_records_are_never_overwritten_and_are_listed(repo):
    rec = er.build_record(repo, ["x"], "skip", reason="r")
    p = er.write_record(repo, rec)
    with pytest.raises(er.EvidenceRecorderError):
        er.write_record(repo, rec)
    assert p.exists() and len(er.read_records(repo)) == 1
    assert not list((repo / er.RUNS_RELDIR).glob("*.tmp"))


def test_missing_executable_is_recorded_as_fail(repo):
    rec, _ = er.run_and_record(repo, ["definitely-not-a-real-binary-xyz"])
    assert rec["result"] == "fail" and "could not start" in rec["reason"]
