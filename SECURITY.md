# Security Policy

## Reporting a vulnerability

Please report suspected vulnerabilities privately. Do not open a public issue
containing exploit details, credentials, or personal data.

Use the repository's private vulnerability reporting (Security tab, "Report a vulnerability"):
https://github.com/ShabiLev/shabi-agent-platform/security/advisories/new
Include the affected version, reproduction steps, and the impact you observed.

## What to expect

- Acknowledgement of your report as soon as maintainers are able.
- An assessment and, where confirmed, a fix or mitigation plan.
- Credit for the report if you want it, after a fix is available.

No response-time guarantee is made at this stage of the project.

## Scope

In scope: the platform code, registries, adapters, hooks, and scripts in this
repository. Out of scope: third-party tools and services the platform can
integrate with; report those to their own maintainers.

## Handling secrets

Never commit credentials, tokens, or customer data. If you find a secret in
this repository or its history, report it privately so it can be rotated.
Security testing must only target systems you are authorized to test.

## Scanner limits (`shabi security-scan`)

The scanner is a heuristic safety net, not a guarantee. Exit codes: 0 complete and clean, 1 findings, 2 incomplete (some files could not be scanned; zero findings is then NOT a pass), 3 error.
What it does not do:
- It skips directories named `.git`, `.venv`, `node_modules`, `dist`, `build`, `htmlcov`, `__pycache__` and `.coverage` without reporting them, so tracked source kept under such a directory name is not scanned. It does not read `.gitignore`.
- Text containing NUL bytes is scanned with the NULs removed (this covers UTF-16 and UTF-32 of ASCII text without a BOM). Non-ASCII text in an unknown encoding is reported as incomplete, not clean.
- Declared binary fixtures (images, video, archives in reviewed locations) are searched only for private-key headers and AWS access key ids, as raw bytes and with NULs removed, over the whole file. Other secret classes (for example GitHub or OpenAI tokens, `password = "..."`), and secrets that are base64-, hex- or compression-encoded, inside such binaries are NOT detected.
- Markdown prose is exempt from the command and supply-chain rules (only fenced code is scanned for those), but secret rules (private keys, AWS key ids, hard-coded secrets) apply to the whole file. The hard-coded-secret rule runs only on source, config and script suffixes (`.py .js .ts .tsx .json .yaml .yml .env .toml .ini .cfg .properties .sh .ps1 .txt .md .markdown`, and files named `.env*`) and only for a quoted value of 16 or more plain characters after a `key`/`secret`/`token`/`password` name (quoted JSON keys included; a `token_measurement` label is ignored). It does not cover unquoted values, values containing punctuation such as `! @ # $`, values split over lines, backtick strings, or other suffixes (`.xml .go .tf .npmrc`). The private-key and AWS-key rules run on every text file; AWS temporary key ids (`ASIA...`) have no rule, and the AWS rule is word-boundary anchored in text files (it is boundary-free only inside declared binary fixtures).
- The hard-coded-secret rule matches only quoted values (16+ characters from `A-Za-z0-9_./+=-`) after a key containing api key, secret, token or password; unquoted YAML/.env values, values with other characters, and keys such as `private_key` are not found. A long placeholder literal in Markdown prose can be a false positive (use the line-level suppression comment). The rule's leading unbounded-prefix was removed after a review showed quadratic time on one very long line; a regression test covers it.
- There is no per-file time cap: a pathological 1 MB single line can take several seconds, and an allowlisted multi-gigabyte binary is read in full. A text file wearing a binary suffix is reported incomplete (exit 2), not scanned. Symlinks and reparse points are skipped and reported incomplete.
- It cannot find a secret that matches no rule. A clean scan is evidence about the rules, not proof that no secret exists.
