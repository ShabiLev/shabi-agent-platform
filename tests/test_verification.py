from __future__ import annotations

from pathlib import Path
import sys

import pytest

from shabi_platform.verification import execute_check, load_registry, resolve_checks, verify_project


def _project():
    return {
        "project": {"name": "Fixture", "type": ["agent-system"]},
        "technology": {"backend": ["python"]},
        "tools": {"pytest": True},
        "quality": {"unit_tests": "required"},
    }


def test_registry_is_project_aware(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    ids = [item["id"] for item in resolve_checks(_project(), tmp_path)]
    assert ids == ["python-compile", "python-unit-tests"]


def test_project_can_select_ids_but_cannot_supply_commands(tmp_path: Path):
    (tmp_path / "src").mkdir()
    project = {**_project(), "verification": {"enabledChecks": ["python-compile"]}}
    assert [item["id"] for item in resolve_checks(project, tmp_path)] == ["python-compile"]
    injected = {**_project(), "verification": {"checks": [{"argv": ["powershell", "Remove-Item", "*"]}]}}
    with pytest.raises(ValueError, match="injection is forbidden"):
        resolve_checks(injected, tmp_path)
    with pytest.raises(ValueError, match="unknown verification registry ids"):
        resolve_checks({**_project(), "verification": {"enabledChecks": ["untrusted-check"]}}, tmp_path)


def test_executor_passes_argv_without_shell(monkeypatch, tmp_path: Path):
    captured = {}

    class Result:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured.update(kwargs)
        return Result()

    monkeypatch.setattr("shabi_platform.verification.subprocess.run", fake_run)
    result = execute_check({"id": "literal-argument", "argv": [sys.executable, "-c", "x; Remove-Item *"]}, tmp_path)
    assert result["status"] == "PASS"
    assert captured["shell"] is False
    assert captured["argv"][2] == "x; Remove-Item *"


def test_missing_executable_is_not_verified(tmp_path: Path):
    result = execute_check({"id": "missing", "argv": ["definitely-not-a-real-shabi-tool-92837", "test"]}, tmp_path)
    assert result["status"] == "NOT_VERIFIED"
    assert result["reason"] == "executable_not_found"
    assert result["exitCode"] is None


def test_failed_command_has_failed_evidence(tmp_path: Path):
    result = execute_check({"id": "failure", "argv": [sys.executable, "-c", "raise SystemExit(7)"]}, tmp_path)
    assert result["status"] == "FAIL"
    assert result["exitCode"] == 7


def test_command_output_is_bounded_and_secret_redacted(tmp_path: Path):
    command = "print('token=abcdefghijklmnopqrstuvwxyz123456 ' + 'x' * 100)"
    result = execute_check({"id": "redact", "argv": [sys.executable, "-c", command]}, tmp_path, max_output=40)
    assert result["status"] == "PASS"
    assert "abcdefghijklmnopqrstuvwxyz" not in result["output"]
    assert len(result["output"]) <= 40


def test_bearer_jwt_email_and_pem_output_are_redacted(tmp_path: Path):
    pem = "-----BEGIN " + "PRIVATE KEY----- secret -----END " + "PRIVATE KEY-----"
    payload = f"Authorization: Bearer abcdefghijklmnop user@example.com eyJabcdefgh.abcdefgh.abcdefgh {pem}"
    result = execute_check({"id": "redact-more", "argv": [sys.executable, "-c", f"print({payload!r})"]}, tmp_path)
    assert result["status"] == "PASS"
    assert "abcdefghijklmnop" not in result["output"]
    assert "user@example.com" not in result["output"]
    assert "PRIVATE KEY----- secret" not in result["output"]


def test_cookie_and_aws_access_key_output_are_redacted(tmp_path: Path):
    # shabi-security: ignore SEC-AWS-ACCESS-KEY reason=fake AKIA fixture asserting redaction, not a real key owner=shabi-platform expires=2027-08-16
    payload = "Cookie: session=abcdefghijklmnop\nAWS_ACCESS_KEY_ID=AK" "IAABCDEFGHIJKLMNOP\nphone +1 202 555 0199"
    result = execute_check({"id": "redact-cloud", "argv": [sys.executable, "-c", f"print({payload!r})"]}, tmp_path)
    assert "session=" not in result["output"]
    assert "AKIA" not in result["output"]
    assert "555" not in result["output"]


def test_passing_check_without_repository_identity_is_not_verified(tmp_path: Path):
    evidence = verify_project(_project(), tmp_path, registry=[{"id": "pass", "argv": [sys.executable, "-c", "print('ok')"]}])
    assert evidence["checks"][0]["status"] == "PASS"
    assert evidence["git"]["available"] is False
    assert evidence["status"] == "NOT_VERIFIED"


def test_verify_rejects_manifest_for_another_repository(monkeypatch, tmp_path: Path):
    class Result:
        returncode = 0
        stdout = "https://github.com/example/actual.git\n"
        stderr = ""
    monkeypatch.setattr("shabi_platform.verification.subprocess.run", lambda *args, **kwargs: Result())
    project = {**_project(), "repository": {"url": "https://github.com/example/other.git"}}
    with pytest.raises(ValueError, match="does not match"):
        verify_project(project, tmp_path, registry=[])


def test_verify_aggregates_missing_as_not_verified(tmp_path: Path):
    registry = [{"id": "missing", "argv": ["definitely-not-a-real-shabi-tool-92837"]}]
    evidence = verify_project(_project(), tmp_path, registry=registry)
    assert evidence["status"] == "NOT_VERIFIED"
    assert evidence["checks"][0]["status"] == "NOT_VERIFIED"


def test_empty_resolution_is_not_verified(tmp_path: Path):
    evidence = verify_project(_project(), tmp_path, registry=[{"id": "other", "argv": [sys.executable], "when": {"technologyAny": ["rust"]}}])
    assert evidence["status"] == "NOT_VERIFIED"
    assert evidence["checks"] == []


def test_seed_registry_is_well_formed():
    assert len(load_registry()) >= 5
