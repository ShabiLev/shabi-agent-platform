# Secrets Handling Policy

## Rules
- Never place credentials, API keys, tokens, or connection strings in source code, git history, examples, logs, or committed configuration files.
- Use environment variables or a secret manager for any credential; never hard-code one, even temporarily "to test".
- `.env.example` (and equivalent sample files) may contain only placeholder values -- never a real secret, even an expired or low-privilege one.
- Any secret that was ever exposed (committed, logged, pasted, shared) must be rotated -- removing it from the latest commit is not sufficient.

## Rationale
Once a secret reaches git history, a log file, or a shared channel, it must be treated as compromised -- deleting the visible copy does not remove it from history, backups, or caches.

## Exceptions
- No exception permits committing a real secret, including in a private repo, a draft PR, or a "temporary" commit meant to be squashed later.
- If a secret is found already committed, the required response is rotation plus history remediation guidance -- not silent deletion of the file alone.
