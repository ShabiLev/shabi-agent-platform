# Harness vendor documentation check (Claude Code, Codex)

Companion to `docs/HARNESS_SUPPORT.md` (generated; not edited by hand). This page records what the CURRENT official vendor documentation said
when it was fetched, and what remains NOT_VERIFIED. It does not claim native verification: no live Claude Code or Codex session was run.

Retrieval date: 2026-11-29 (read-only fetches of public pages).

## Claude Code

- Sources: https://code.claude.com/docs/en/cli-reference and https://code.claude.com/docs/en/setup (retrieved 2026-11-29).
- Non-interactive flags confirmed present: `--print`/`-p`, `--output-format` (`text`, `json`, `stream-json`), `--permission-mode`
  (`default`, `acceptEdits`, `plan`, `auto`, `dontAsk`, `bypassPermissions`, alias `manual`), `--allowedTools`/`--allowed-tools`,
  `--dangerously-skip-permissions` (equals `bypassPermissions`; never used by this platform).
- Obsolete-flag findings: `--enable-auto-mode` was REMOVED in v2.1.111 (use `--permission-mode auto`); `--remote` is a deprecated alias of `--cloud`.
  The platform adapters generate neither flag (checked by `tests/test_harness_vendor_docs.py`).
- Installed version probed locally: see the generated `HARNESS_SUPPORT.md` (a config-surface probe only).

### Git Bash on Windows (Claude Code)

Per the setup page: Git for Windows is optional on native Windows. With it, Claude Code uses Git Bash for the Bash tool; without it, it uses the
PowerShell tool. If Claude Code cannot find Git Bash, set the path in `settings.json` (never commit a machine-specific path to a shared project file):

```json
{ "env": { "CLAUDE_CODE_GIT_BASH_PATH": "C:\\Program Files\\Git\\bin\\bash.exe" } }
```

Platform guidance: run `shabi` commands from Git Bash with POSIX syntax (forward slashes, `$VAR`) or from PowerShell with PowerShell syntax; do not
mix them. Hook commands and scripts shipped by this platform are invoked as argv lists, not shell strings, so they behave the same in either shell.
Sandboxing is not supported on native Windows (WSL 2 supports it) per the same page.

## Codex

- Sources: https://developers.openai.com/codex/cli/reference (redirects to https://learn.chatgpt.com/docs/developer-commands?surface=cli) and
  https://developers.openai.com/codex/windows (redirects to https://learn.chatgpt.com/docs/windows/windows-sandbox), retrieved 2026-11-29.
- `codex exec` flags confirmed: `--sandbox`/`-s` (`read-only`, `workspace-write`, `danger-full-access`), `--json`, `--output-last-message`/`-o`,
  `-c key=value`, `--dangerously-bypass-approvals-and-sandbox` (alias `--yolo`; never used by this platform).
- Obsolete-flag findings: none marked deprecated or removed in the `exec` section. The fetched page was truncated (146712 characters, first 100000 read),
  so the remainder is NOT_VERIFIED.
- Windows: native PowerShell with a Windows sandbox (`mxc`, `elevated`, `unelevated` modes under `[windows]` in `config.toml`) or WSL. The page does not
  mention Git Bash, so Git Bash support for Codex is NOT_VERIFIED.

## Not verified

- Behaviour of either harness in a live session (opt-in, paid usage). Fetched documentation can change; re-fetch before a release.
