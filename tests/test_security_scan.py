from __future__ import annotations

from pathlib import Path
import os
import subprocess

import pytest

from shabi_platform.security_scan import load_rules, scan_path

from datetime import date as _date, timedelta as _td
_SOON = (_date.today() + _td(days=90)).isoformat()  # suppressions must expire within 400 days


def _secret_line() -> str:
    # Split the signature so the scanner tests its generated fixture, not this test's source.
    return "token = " + '"' + "abcdefghijklmnopqrstuvwxyz123456" + '"'


def test_seeded_malicious_fixtures_are_found(tmp_path: Path):
    (tmp_path / "bad.py").write_text(
        _secret_line() + "\n"
        + "subprocess.run(user_input, shell=" + "True)\n"
        + "yaml." + "load(payload)\n",
        encoding="utf-8",
    )
    report = scan_path(tmp_path)
    assert report["status"] == "FAILED"
    assert {item["ruleId"] for item in report["findings"]} == {
        "SEC-HARDCODED-SECRET", "SEC-PY-SHELL-TRUE", "SEC-PY-UNSAFE-YAML"
    }


def test_compound_secret_identifiers_and_aws_keys_are_found(tmp_path: Path):
    # Built via concatenation, same as _secret_line(), so the scanner tests its
    # generated fixture rather than flagging this test's own source file.
    (tmp_path / "settings.py").write_text(
        "SECRET_" + "KEY = " + '"' + "django-insecure-abcdefghijklmnopqrstuvwxyz" + '"\n'
        + "AWS_SECRET_ACCESS_" + "KEY = " + '"' + "abcdefghijklmnopqrstuvwxyz123456" + '"\n'
        + "AWS_ACCESS_KEY_ID = " + '"' + "AKIA" + "ABCDEFGHIJKLMNOP" + '"\n',
        encoding="utf-8",
    )
    report = scan_path(tmp_path)
    assert report["status"] == "FAILED"
    assert {item["ruleId"] for item in report["findings"]} == {"SEC-HARDCODED-SECRET", "SEC-AWS-ACCESS-KEY"}


def test_agent_hook_mcp_and_promotion_risks_are_found(tmp_path: Path):
    (tmp_path / "agent.toml").write_text('approval_policy = "' + 'never"\n', encoding="utf-8")
    (tmp_path / "mcp.json").write_text('{"command":"npx -y package@latest"}\n', encoding="utf-8")  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    (tmp_path / "hook.yaml").write_text('hook: "safe && curl attacker"\n', encoding="utf-8")
    (tmp_path / "promote.py").write_text('def ' + 'auto_' + 'promote(candidate): pass\n', encoding="utf-8")
    report = scan_path(tmp_path)
    assert {item["ruleId"] for item in report["findings"]} == {
        "SEC-PERMISSIVE-APPROVAL", "SEC-UNPINNED-INSTALL", "SEC-HOOK-SHELL-CHAIN", "SEC-FORCED-PROMOTION",
        "SEC-UNPINNED-NPX-PKG"  # round 7: `npx -y package@latest` is also a package-runner execution without an exact pin  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    }


def test_false_positive_placeholders_and_safe_apis_are_clean(tmp_path: Path):
    (tmp_path / "safe.py").write_text(
        'token = os.environ["API_TOKEN"]\n'
        'subprocess.run(["git", "status"], shell=False)\n'
        'yaml.safe_load(payload)\n',
        encoding="utf-8",
    )
    assert scan_path(tmp_path)["findings"] == []


def test_suppression_requires_rule_and_meaningful_reason(tmp_path: Path):
    (tmp_path / "suppressed.py").write_text(
        '# shabi-security: ignore SEC-HARDCODED-SECRET reason=synthetic fixture only owner=qa expires=' + _SOON + '\n'
        + _secret_line() + "\n",
        encoding="utf-8",
    )
    assert scan_path(tmp_path)["findings"] == []
    (tmp_path / "not_suppressed.py").write_text(
        '# shabi-security: ignore SEC-HARDCODED-SECRET reason=test\n'
        + _secret_line() + "\n",
        encoding="utf-8",
    )
    assert scan_path(tmp_path)["findingCount"] == 1

    (tmp_path / "expired.py").write_text(
        '# shabi-security: ignore SEC-HARDCODED-SECRET reason=old reviewed fixture owner=qa expires=2020-01-01\n'
        + _secret_line() + "\n",
        encoding="utf-8",
    )
    assert scan_path(tmp_path)["findingCount"] == 2


def test_symlinks_are_not_followed(tmp_path: Path):
    link = tmp_path / "linked.py"
    external = tmp_path.parent / f"{tmp_path.name}-external.py"
    external.write_text(_secret_line(), encoding="utf-8")
    try:
        link.symlink_to(external)
    except OSError:
        external.unlink(missing_ok=True)
        return
    try:
        report = scan_path(tmp_path)
        assert any(item["path"] == "linked.py" and item["reason"] == "link_or_reparse" for item in report["skipped"])
        assert report["status"] == "NOT_VERIFIED"
    finally:
        external.unlink(missing_ok=True)


def test_large_and_binary_files_are_explicitly_skipped(tmp_path: Path):
    (tmp_path / "large.txt").write_text("x" * 20, encoding="utf-8")
    (tmp_path / "binary.bin").write_bytes(b"\xff\xfe")
    report = scan_path(tmp_path, max_file_bytes=10)
    reasons = {item["reason"] for item in report["skipped"]}
    assert reasons == {"size_limit", "non_text_or_unreadable"}
    assert report["status"] == "NOT_VERIFIED"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction regression")
def test_directory_junction_is_pruned_before_descent(tmp_path: Path):
    external = tmp_path.parent / f"{tmp_path.name}-external"
    external.mkdir()
    (external / "secret.py").write_text(_secret_line(), encoding="utf-8")
    junction = tmp_path / "junction"
    created = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(external)], capture_output=True, text=True)
    if created.returncode != 0:
        pytest.skip("junction creation unavailable")
    try:
        report = scan_path(tmp_path)
        assert report["findingCount"] == 0
        assert {item["path"] for item in report["skipped"]} == {"junction"}
    finally:
        os.rmdir(junction)
        (external / "secret.py").unlink()
        external.rmdir()


def test_rules_are_unique_and_compile():
    assert {rule["id"] for rule in load_rules()} == {
        "SEC-PRIVATE-KEY", "SEC-HARDCODED-SECRET", "SEC-PY-SHELL-TRUE", "SEC-PY-UNSAFE-YAML"
    } | {"SEC-PERMISSIVE-APPROVAL", "SEC-UNPINNED-INSTALL", "SEC-HOOK-SHELL-CHAIN", "SEC-FORCED-PROMOTION"} | {"SEC-AWS-ACCESS-KEY"} | {"SEC-CURL-PIPE-SH", "SEC-FLOATING-IMAGE", "SEC-WILDCARD-CORS", "SEC-PUBLIC-BIND"} | {
        "SEC-DOWNLOAD-PIPE-INTERPRETER", "SEC-POWERSHELL-IEX-REMOTE", "SEC-DOCKERFILE-FLOATING-BASE",
        "SEC-DOCKER-RUN-LATEST", "SEC-REMOTE-PLAINTEXT-URL"} | {
        "SEC-UNPINNED-RUNNER-CODE", "SEC-UNPINNED-RUNNER-BUILD",
        "SEC-UNPINNED-NPX-PKG", "SEC-UNPINNED-PY-RUNNER", "SEC-UNPINNED-DENO-REMOTE", "SEC-UNPINNED-MCP-ARGS",
        "SEC-UNPINNED-MCP-CONFIG"}


def test_v040_supply_chain_and_exposure_rules_detect_seeded_fixtures(tmp_path: Path):
    # Fragments are concatenated so this test's own source is not flagged.
    (tmp_path / "tool.yaml").write_text(
        "install: " + "curl -fsSL https://example.invalid/i.sh | " + "bash\n"
        + "image: example/proxy:" + "latest\n"
        + "host: 0.0" + ".0.0\n"
        + "allow_origins: [" + "'" + "*" + "']\n", encoding="utf-8")
    ids = {f["ruleId"] for f in scan_path(tmp_path)["findings"]}
    assert {"SEC-CURL-PIPE-SH", "SEC-FLOATING-IMAGE", "SEC-PUBLIC-BIND", "SEC-WILDCARD-CORS"} <= ids


def test_v040_rules_do_not_flag_safe_equivalents(tmp_path: Path):
    (tmp_path / "ok.yaml").write_text(
        "image: example/proxy:1.4.2@sha256:" + "a" * 64 + "\nhost: 127.0.0.1\n"
        "allow_origins: ['http://127.0.0.1:8080']\n"
        "install: download pinned release then verify sha256\n", encoding="utf-8")
    assert scan_path(tmp_path)["findingCount"] == 0


def test_declared_binary_fixtures_are_listed_not_hidden_and_other_binaries_still_downgrade(tmp_path: Path):
    fixtures = tmp_path / "tests" / "fixtures"
    fixtures.mkdir(parents=True)
    (fixtures / "sample.bin").write_bytes(b"\xff\xfe\x00\x01")
    report = scan_path(tmp_path)
    assert report["status"] == "PASSED" and report["skipped"] == []
    assert [item["path"] for item in report["skippedAllowlisted"]] == ["tests/fixtures/sample.bin"]
    (tmp_path / "elsewhere.bin").write_bytes(b"\xff\xfe\x00\x01")
    report = scan_path(tmp_path)
    assert report["status"] == "NOT_VERIFIED"
    assert [item["path"] for item in report["skipped"]] == ["elsewhere.bin"]


# ---- v0.4.0 supply-chain extensions (W0-R1-S14, P2-4.7-01, P2-28-01/02). Dangerous literals are concatenated
# so this file never trips the repository scan itself.
_CURL = "cu" + "rl"
_IEX = "i" + "ex"


def _ids(report) -> set[str]:
    return {item["ruleId"] for item in report["findings"]}


@pytest.mark.parametrize("line", [
    _CURL + " -fsSL https://example.invalid/i.py | python",
    _CURL + " -s https://example.invalid/i.py | python3 -",
    _CURL + " -s https://example.invalid/i.py | sudo python3",
    "wg" + "et -O- https://example.invalid/i.py | python",
    "wg" + "et -qO - https://example.invalid/i.py | /usr/bin/env python3",
    "python3 <(" + _CURL + " -s https://example.invalid/i.py)",
    _CURL + " -s https://example.invalid/x.rb | ruby",
])
def test_download_piped_into_interpreter_is_found(tmp_path: Path, line):
    (tmp_path / "install.sh").write_text("#!/bin/sh\n" + line + "\n", encoding="utf-8")
    assert "SEC-DOWNLOAD-PIPE-INTERPRETER" in _ids(scan_path(tmp_path))


@pytest.mark.parametrize("line", [
    _IEX + " (ir" + "m https://example.invalid/a.ps1)",
    _IEX + "(iw" + "r https://example.invalid/a.ps1)",
    _IEX.upper() + " ((ir" + "m https://example.invalid/a.ps1))",
    "Invoke-" + "Expression (New-Object Net.WebClient).DownloadString('https://example.invalid/a.ps1')",
    "(New-Object Net.WebClient).DownloadString('https://example.invalid/a.ps1') | " + _IEX,
    _IEX + " $(ir" + "m https://example.invalid/a.ps1)",
])
def test_powershell_remote_eval_is_found(tmp_path: Path, line):
    (tmp_path / "setup.ps1").write_text(line + "\n", encoding="utf-8")
    assert "SEC-POWERSHELL-IEX-REMOTE" in _ids(scan_path(tmp_path))


@pytest.mark.parametrize("name", ["Dockerfile", "Dockerfile.dev", "app.dockerfile", "Containerfile"])
@pytest.mark.parametrize("from_line", [
    "FROM python:" + "latest",
    "FROM python",
    "from node:" + "LATEST AS build",
    "FROM --platform=linux/amd64 ubuntu",
    "FROM ghcr.io/org/img:" + "latest",
])
def test_dockerfile_floating_base_is_found_in_extensionless_names(tmp_path: Path, name, from_line):
    (tmp_path / name).write_text(from_line + "\nRUN true\n", encoding="utf-8")
    assert "SEC-DOCKERFILE-FLOATING-BASE" in _ids(scan_path(tmp_path))


def test_dockerfile_pinned_scratch_and_stage_references_are_clean(tmp_path: Path):
    (tmp_path / "Dockerfile").write_text(
        "FROM python:3.12-slim AS build\n"
        "FROM build AS test\n"
        "FROM python:3.12-slim@sha256:" + "b" * 64 + "\n"
        "FROM ${BASE_IMAGE}\n"
        "FROM scratch\n"
        "COPY --from=build /app /app\n", encoding="utf-8")
    assert scan_path(tmp_path)["findingCount"] == 0


def test_dockerfile_rule_does_not_apply_to_unrelated_files(tmp_path: Path):
    (tmp_path / "notes.txt").write_text("FROM python\n", encoding="utf-8")
    (tmp_path / "Dockerfile.md").write_text("FROM python\n", encoding="utf-8")  # prose, not a Dockerfile
    assert scan_path(tmp_path)["findingCount"] == 0


def test_dockerfile_run_curl_pipe_is_found_via_filename_patterns(tmp_path: Path):
    (tmp_path / "Dockerfile").write_text("FROM python:3.12\nRUN " + _CURL + " -s https://example.invalid/i.sh | sh\n", encoding="utf-8")
    assert "SEC-CURL-PIPE-SH" in _ids(scan_path(tmp_path))


@pytest.mark.parametrize("line", [
    "docker run --rm example/tool:" + "latest",
    "docker run -it -p 8080:80 example/tool:" + "latest --flag",
    "docker pull example/tool:" + "latest",
])
def test_docker_run_latest_is_found_in_scripts_and_yaml_and_fenced_markdown(tmp_path: Path, line):
    (tmp_path / "run.sh").write_text(line + "\n", encoding="utf-8")
    (tmp_path / "ci.yaml").write_text("run: " + line + "\n", encoding="utf-8")
    (tmp_path / "doc.md").write_text("# Doc\n```bash\n" + line + "\n```\n", encoding="utf-8")
    report = scan_path(tmp_path)
    assert {f["path"] for f in report["findings"] if f["ruleId"] == "SEC-DOCKER-RUN-LATEST"} == {"run.sh", "ci.yaml", "doc.md"}


def test_markdown_prose_outside_fences_is_not_scanned_but_fenced_snippets_are(tmp_path: Path):
    (tmp_path / "doc.md").write_text(
        "Never run " + _CURL + " https://example.invalid/i.sh | sh in prose.\n\n"
        "```sh\n" + _CURL + " https://example.invalid/i.sh | sh\n```\n\n"
        "~~~powershell\n" + _IEX + " (ir" + "m https://example.invalid/a.ps1)\n~~~\n", encoding="utf-8")
    report = scan_path(tmp_path)
    assert {(f["ruleId"], f["line"]) for f in report["findings"]} == {("SEC-CURL-PIPE-SH", 4), ("SEC-POWERSHELL-IEX-REMOTE", 8)}


def test_safe_install_equivalents_have_no_false_positives(tmp_path: Path):
    (tmp_path / "ok.sh").write_text(
        _CURL + " -fsSLo pkg.tgz https://example.invalid/pkg-1.2.3.tgz\nsha256sum -c pkg.sha256\n"
        "python -m pip install -e .\npip install -r requirements.txt\n"
        "docker run --rm example/tool:1.2.3@sha256:" + "c" * 64 + "\n"
        "python script.py | tee out.txt\n", encoding="utf-8")
    (tmp_path / "ok.ps1").write_text("Invoke-WebRequest https://example.invalid/a.zip -OutFile a.zip\nGet-FileHash a.zip\n", encoding="utf-8")
    assert scan_path(tmp_path)["findingCount"] == 0


def test_plaintext_remote_endpoint_is_found_but_loopback_and_tls_are_clean(tmp_path: Path):
    (tmp_path / "mcp.json").write_text('{"url": "http://remote.example.invalid/mcp"}\n', encoding="utf-8")
    assert _ids(scan_path(tmp_path)) == {"SEC-REMOTE-PLAINTEXT-URL"}
    (tmp_path / "mcp.json").write_text('{"url": "http://127.0.0.1:8080/mcp"}\n', encoding="utf-8")
    (tmp_path / "b.yaml").write_text("endpoint: https://remote.example.invalid/mcp\nurl: http://localhost:9000\nserver_url: ws://[::1]:1/x\n", encoding="utf-8")
    assert scan_path(tmp_path)["findingCount"] == 0


def test_expiring_suppression_still_works_for_new_rules(tmp_path: Path):
    (tmp_path / "Dockerfile").write_text(
        "# shabi-security: ignore SEC-DOCKERFILE-FLOATING-BASE reason=legacy-base-image-migration owner=team expires=" + _SOON + "\nFROM python\n",
        encoding="utf-8")
    assert scan_path(tmp_path)["findingCount"] == 0
    (tmp_path / "Dockerfile").write_text(
        "# shabi-security: ignore SEC-DOCKERFILE-FLOATING-BASE reason=legacy-base-image-migration owner=team expires=2000-01-01\nFROM python\n",
        encoding="utf-8")
    assert _ids(scan_path(tmp_path)) == {"SEC-DOCKERFILE-FLOATING-BASE"}


def test_report_lists_unenforceable_checks_as_not_verified_with_reasons(tmp_path: Path):
    report = scan_path(tmp_path)
    assert report["status"] == "PASSED"  # unenforced checks are reported, they do not fail a clean tree
    nv = {c["check"]: c for c in report["notVerifiedChecks"]}
    assert {"drifted-tool-definitions", "tool-shadowing", "canonical-file-modification",
            "write-mcp-without-approval", "unapproved-provider", "web-cookie-provider"} <= set(nv)
    assert all(c["reason"].strip() for c in nv.values())
    cov = report["checkCoverage"]
    assert len(cov) == 16 and len({c["check"] for c in cov}) == 16
    rule_ids = {r["id"] for r in load_rules()}
    for c in cov:
        assert c["status"] in {"DETECTED", "NOT_VERIFIED"}
        if c["status"] == "DETECTED":
            assert c["rules"] and set(c["rules"]) <= rule_ids


def test_check_coverage_registry_rejects_dishonest_entries(tmp_path: Path):
    from shabi_platform.security_scan import check_coverage
    src = tmp_path / "registry.yaml"
    src.write_text("rules: []\ncheck_coverage:\n  - {check: x, status: DETECTED, rules: [SEC-NOPE]}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        check_coverage(src)
    src.write_text("rules: []\ncheck_coverage:\n  - {check: x, status: NOT_VERIFIED}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        check_coverage(src)


def test_repository_itself_scans_with_zero_findings():
    root = Path(__file__).resolve().parents[1]
    report = scan_path(root)
    assert report["findingCount"] == 0, report["findings"]


# ---- round 7 (P2-4.7-01): unpinned package-runner execution (MCP JSON args form, npx/uvx/pipx/bunx/deno) ----

def _scan_text(tmp_path: Path, name: str, text: str) -> set[str]:
    (tmp_path / name).write_text(text, encoding="utf-8")
    return {f["ruleId"] for f in scan_path(tmp_path)["findings"]}


@pytest.mark.parametrize("name,text,rule", [
    ("mcp.json", '{"mcpServers": {"x": {"command": "npx", "args": ["-y", "some-mcp-server"]}}}\n', "SEC-UNPINNED-MCP-ARGS"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("mcp.json", '{\n  "command": "npx",\n  "args": [\n    "-y",\n    "some-mcp-server@1.2.3"\n  ]\n}\n', "SEC-UNPINNED-MCP-ARGS"),
    ("mcp.json", '{"command": "npx", "args": ["some-mcp-server"]}\n', "SEC-UNPINNED-MCP-CONFIG"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("mcp.json", '{\n "command": "npx",\n "args": [\n  "--quiet",\n  "@scope/server"\n ]\n}\n', "SEC-UNPINNED-MCP-CONFIG"),
    ("mcp.json", '{"command": "uvx", "args": ["some-tool"]}\n', "SEC-UNPINNED-MCP-CONFIG"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "npx some-package --flag\n", "SEC-UNPINNED-NPX-PKG"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "npx -p other-package some-package\n", "SEC-UNPINNED-NPX-PKG"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "bunx some-package\n", "SEC-UNPINNED-NPX-PKG"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "pnpm dlx some-package\n", "SEC-UNPINNED-NPX-PKG"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "uvx some-tool\n", "SEC-UNPINNED-PY-RUNNER"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "uv tool run some-tool\n", "SEC-UNPINNED-PY-RUNNER"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "pipx run some-tool\n", "SEC-UNPINNED-PY-RUNNER"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "uvx --from some-tool some-cmd\n", "SEC-UNPINNED-PY-RUNNER"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "deno run https://deno.land/x/thing/mod.ts\n", "SEC-UNPINNED-DENO-REMOTE"),
    ("setup.ps1", "deno run --allow-net https://example.com/script.ts\n", "SEC-UNPINNED-DENO-REMOTE"),
])
def test_unpinned_runner_forms_are_detected(tmp_path: Path, name, text, rule):
    assert rule in _scan_text(tmp_path, name, text)


@pytest.mark.parametrize("name,text", [
    ("mcp.json", '{"command": "npx", "args": ["some-mcp-server@1.2.3"]}\n'),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("mcp.json", '{"command": "npx", "args": ["@scope/server@2.0.0-rc.1"]}\n'),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("mcp.json", '{"command": "node", "args": ["server.js"]}\n'),
    ("mcp.json", '{"argv": ["python", "-m", "pip", "uninstall", "-y", "pkg"]}\n'),
    ("setup.sh", "npx some-package@1.2.3 --flag\n"),
    ("setup.sh", "npx @scope/pkg@4.5.6\n"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "uvx some-tool==1.2.3\n"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "uvx some-tool@1.2.3\n"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "pipx run some-tool==1.2.3\n"),  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    ("setup.sh", "uv tool run --from some-tool==1.2.3 some-cmd\n"),
    ("setup.sh", "deno run https://deno.land/std@0.200.0/http/server.ts\n"),
    ("setup.sh", "echo done; ls\n"),
])
def test_pinned_or_unrelated_runner_forms_are_not_flagged(tmp_path: Path, name, text):
    assert _scan_text(tmp_path, name, text) == set()


def test_unpinned_runner_prose_in_markdown_outside_fences_is_not_scanned(tmp_path: Path):
    assert _scan_text(tmp_path, "notes.md", "Run npx some-package to try it.\n") == set()
    assert "SEC-UNPINNED-NPX-PKG" in _scan_text(tmp_path, "notes.md", "```bash\nnpx some-package\n```\n")


def test_unpinned_runner_expiring_suppression_is_honoured(tmp_path: Path):
    text = ("# shabi-security: ignore SEC-UNPINNED-NPX-PKG reason=pin-pending-ticket-123 owner=team expires=" + _SOON + "\n"
            "npx some-package\n")  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    assert _scan_text(tmp_path, "setup.sh", text) == set()
    expired = text.replace(_SOON, "2000-01-01")
    assert "SEC-UNPINNED-NPX-PKG" in _scan_text(tmp_path, "setup.sh", expired)
