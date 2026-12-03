# Destructive Operations Policy

## Rules
- Operations that are hard to reverse or affect shared state -- force-push, `reset --hard`, dropping tables, deleting branches, bypassing hooks, overwriting uncommitted work -- require explicit user authorization for that specific action.
- Investigate before deleting or overwriting anything unfamiliar; do not assume unused or safe-to-remove without checking.
- Prefer a reversible alternative (stash, rename, soft-delete, backup-then-modify) over an irreversible one whenever the goal can still be achieved.

## Rationale
Irreversible actions leave no path back if the assumption behind them was wrong. Requiring explicit authorization forces a deliberate decision at the one point where a mistake is still cheap to avoid.

## Exceptions
- "The user asked me to fix something" does not imply authorization for a specific destructive method -- if a non-destructive path exists, use it or ask first.
- Authorization must be specific to the action (e.g., "force-push branch X") -- a general "go ahead" on the task does not cover an unstated destructive step.
