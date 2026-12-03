# Git Policy

## Rules
- Work on an intentional, named branch -- never commit directly to main/master without explicit instruction.
- Keep commits scoped and meaningful: one logical change per commit, with a message describing why, not just what.
- Never force-push, `reset --hard`, or rewrite shared history without explicit authorization for that specific action.
- Never skip commit hooks (`--no-verify`) or bypass signing (`--no-gpg-sign`) unless explicitly requested.
- Validate changes through a Pull Request and CI before merge whenever that workflow is available.
- Never silently overwrite remote history or another contributor's uncommitted work.

## Rationale
Git history is shared, auditable state. Small, well-scoped commits and PR/CI checks make changes reviewable and reversible; force operations and skipped hooks remove that safety net for everyone downstream.

## Exceptions
- Emergency hotfixes still require a scoped commit and a clear message; they do not justify skipping hooks or force-pushing without asking first.
- If a destructive git operation appears to be the only option, stop and explain the risk before acting -- do not proceed unilaterally.
