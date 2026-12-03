"""Round 8 (HIGH): every scanner rule is linear-time on adversarial 1 MB inputs; runner pin detection needs an EXACT version."""
import re
import time
from pathlib import Path

import pytest

from shabi_platform import security_scan as ss

RULES = ss.load_rules()
MB = 1_000_000
BUDGET = 8.0  # a quadratic rule takes minutes on 1 MB; the margin keeps this stable under parallel load + coverage

TOKENS = ["npx ", "npx -y ", "npx -a -b -c ", "bunx ", "pnpm dlx ", "yarn dlx ", "uvx ", "uv tool run ", "pipx run ", "deno run ",
          "deno install ", "http://", "https://", "args: [", '"args": [', '"command": "npx", ', '"command": "npx",\n"args": [',
          '"-y", ', "-y ", "--yes ", "@", "@1", "FROM ", "curl ", "| sh", "docker run ", ":latest", "  ", "\t", '"', "'", ",", "[",
          "a", "-", "=", "token = ", "password: ", "AKIA", "-----BEGIN ", "command: ", "&&", "; rm ", "latest", "0.0.0.0", "*"]  # shabi-security: ignore SEC-PUBLIC-BIND reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30


def _payloads():
    for tok in TOKENS:
        yield f"rep:{tok!r}", (tok * (MB // max(1, len(tok))))[:MB]
    mixed = "".join(TOKENS) * (MB // len("".join(TOKENS)))
    yield "mixed-oneline", mixed[:MB]
    yield "mixed-lines", "\n".join(mixed[i:i + 90] for i in range(0, MB, 90))
    yield "a-then-trigger", ("npx " + "-" * 1000 + " ") * 900
    yield "deno-http", ("deno run " + "x " * 500 + "http://" + "a" * 300 + "\n") * 600
    yield "deno-long-gap", "deno run " + "x" * (MB - 40) + " http://"
    yield "deno-http-rep", "deno run " + "http://a" * (MB // 8)
    yield "args-ws", 'args: [' + " " * (MB - 20) + "x"
    yield "args-ws-rep", ('args: [' + " " * 200) * (MB // 210)
    yield "cmd-chain", '"command": "npx", ' + '"-x", ' * (MB // 6)
    yield "cmd-chain-nl", '"command": "npx",\n"args": [\n' + '"-x",\n' * (MB // 6)


def _scan(rule, text):
    """The exact matching strategy of ``scan_path`` for one rule (multiline: whole text; else per line)."""
    matcher = re.compile(rule["pattern"])
    if rule.get("multiline"):
        return sum(1 for _ in matcher.finditer(text))
    n = 0
    for line in text.splitlines():
        if matcher.search(line):
            n += 1
    return n


@pytest.mark.parametrize("rule", RULES, ids=[r["id"] for r in RULES])
def test_every_rule_is_linear_time_on_adversarial_1mb_inputs(rule):
    worst = (0.0, "")
    for name, text in _payloads():
        t0 = time.perf_counter()
        _scan(rule, text)
        dt = time.perf_counter() - t0
        if dt > worst[0]:
            worst = (dt, name)
        assert dt < BUDGET, f"{rule['id']} took {dt:.2f}s on {name}"


def test_multiline_rules_have_bounded_gaps_and_no_unbounded_nested_quantifiers():
    multi = [r for r in RULES if r.get("multiline")]
    assert multi, "expected at least one multiline rule"
    for rule in multi:
        pat = rule["pattern"]
        assert not re.search(r"\[\^[^\]]*\][*+]", pat), f"{rule['id']}: unbounded negated-class gap"
        assert not re.search(r"\)[*+]", pat), f"{rule['id']}: unbounded repeated group (nested quantifier)"
        assert not re.search(r"\.[*+]", pat), f"{rule['id']}: unbounded dot gap"


def test_no_rule_has_an_unbounded_gap_followed_by_a_second_unbounded_gap():
    for rule in RULES:
        pat = rule["pattern"]
        assert not re.search(r"\)[*+]", re.sub(r"\(\?[:=!<]", "(", pat)) or rule["id"] in {"SEC-FLOATING-IMAGE"}, rule["id"]


# ------------------------------------------------------------------ pin detection requires an exact version


def _hits(rule_id, line):
    rule = next(r for r in RULES if r["id"] == rule_id)
    return bool(re.compile(rule["pattern"]).search(line))


@pytest.mark.parametrize("line", ["npx somepkg", "npx somepkg@1", "npx somepkg@1.2", "npx somepkg@^1.2.3", "npx somepkg@latest",  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
                                  "npx somepkg\x401x", "npx somepkg\x401.2.x", "npx somepkg\x401.2.3.4x", "npx $PKG", "npx ${PKG}", "npx $PKG\x401.2.3",  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
                                  "npx \"$PKG\"", "bunx pkg@1", "pnpm dlx pkg@2", "npx -p pkg@1 other"])  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
def test_npx_without_exact_version_is_flagged(line):
    assert _hits("SEC-UNPINNED-NPX-PKG", line), line


@pytest.mark.parametrize("line", ["npx somepkg@1.2.3", "npx @scope/pkg@1.2.3", "npx somepkg@1.2.3-rc.1", "bunx pkg@0.0.1", "pnpm dlx pkg@10.20.30"])  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
def test_npx_with_exact_version_is_not_flagged(line):
    assert not _hits("SEC-UNPINNED-NPX-PKG", line), line


@pytest.mark.parametrize("line", ["uvx pkg", "uvx pkg@1", "uvx pkg>=1.0", "uvx pkg==1", "uvx pkg==1.2", "pipx run pkg", "uvx $PKG", "uvx pkg@latest"])  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
def test_py_runner_without_exact_version_is_flagged(line):
    assert _hits("SEC-UNPINNED-PY-RUNNER", line), line


@pytest.mark.parametrize("line", ["uvx pkg==1.2.3", "uvx pkg@1.2.3", "pipx run pkg==1.2.3"])
def test_py_runner_with_exact_version_is_not_flagged(line):
    assert not _hits("SEC-UNPINNED-PY-RUNNER", line), line


@pytest.mark.parametrize("line", ["deno run https://x.example/mod.ts", "deno run https://x.example/mod.ts@1", "deno run https://x.example/mod.ts@1.2",
                                  "deno install -g https://x.example/m.ts@latest"])
def test_deno_remote_without_exact_version_is_flagged(line):
    assert _hits("SEC-UNPINNED-DENO-REMOTE", line), line


def test_deno_remote_with_exact_version_is_not_flagged():
    assert not _hits("SEC-UNPINNED-DENO-REMOTE", "deno run https://x.example/mod.ts@1.2.3")


# ------------------------------------------------------------------ runner rules scan code/build files too


@pytest.mark.parametrize("name", ["tool.py", "run.js", "run.ts", "build.bat", "build.cmd", "Makefile", "rules.mk", "GNUmakefile"])
def test_runner_rules_scan_code_and_build_files(tmp_path, name):
    (tmp_path / name).write_text('subprocess.run(["x"]); os.system("npx somepkg --flag")\nnpx somepkg\n', encoding="utf-8")  # shabi-security: ignore SEC-UNPINNED-RUNNER-CODE reason=test-fixture-data-not-an-executed-command owner=platform-security expires=2027-06-30
    res = ss.scan_path(tmp_path)
    assert any(f["ruleId"].startswith("SEC-UNPINNED-") for f in res["findings"]), name


def test_runner_rule_in_code_ignores_prose_like_text(tmp_path):
    (tmp_path / "a.py").write_text('"""Use npx tools sparingly."""\n# we like npx a lot\n', encoding="utf-8")
    res = ss.scan_path(tmp_path)
    assert [f for f in res["findings"] if f["ruleId"].startswith("SEC-UNPINNED")] == []


def test_repository_stays_at_zero_findings():
    root = Path(__file__).resolve().parents[1]
    res = ss.scan_path(root)
    assert res["findingCount"] == 0, res["findings"][:5]
