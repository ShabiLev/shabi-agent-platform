"""P1-K-08: the vendor-docs record cites URLs + a retrieval date, carries Git Bash instructions, and the adapters emit no obsolete flag."""
import re

from shabi_platform.registry import platform_root

ROOT = platform_root()
DOC = (ROOT / "docs" / "HARNESS_VENDOR_DOCS.md").read_text(encoding="utf-8")
OBSOLETE = ("--enable-auto-mode", "--remote ")


def test_doc_cites_official_urls_and_a_retrieval_date():
    assert re.search(r"Retrieval date: 20\d\d-\d\d-\d\d", DOC)
    assert "https://code.claude.com/docs/en/" in DOC and "developers.openai.com/codex" in DOC
    assert "NOT_VERIFIED" in DOC and "--enable-auto-mode" in DOC


def test_doc_has_git_bash_instructions():
    assert "CLAUDE_CODE_GIT_BASH_PATH" in DOC and "Git Bash" in DOC


def test_adapters_and_generated_assets_emit_no_obsolete_claude_flag():
    offenders = []
    for base in ("adapters", "src/shabi_platform/adapters", "commands", "hooks"):
        d = ROOT / base
        for p in d.rglob("*") if d.is_dir() else []:
            if p.is_file() and p.suffix in {".py", ".yaml", ".yml", ".json", ".sh", ".md", ".toml"}:
                text = p.read_text(encoding="utf-8", errors="replace")
                if "claude" in text.lower() and any(o in text for o in OBSOLETE):
                    offenders.append(str(p.relative_to(ROOT)))
    assert not offenders, offenders
