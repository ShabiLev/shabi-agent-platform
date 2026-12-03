# Data Safety Policy

## Rules
- Any destructive data operation (`DELETE`, `UPDATE`, `TRUNCATE`, `DROP`, bulk overwrite) requires a backup or rollback plan before it runs.
- Run a `SELECT` preview of the exact rows/scope affected before executing any `DELETE`, `UPDATE`, `TRUNCATE`, or `DROP`.
- Validate grain, duplicate-key behavior, and NULL semantics both before and after a data change -- row counts must reconcile.
- Never silently drop or lose rows in an export, migration, or reconciliation pipeline; missing/skipped records must be logged and reported, not swallowed.

## Rationale
Data operations are frequently irreversible once committed. A preview step and a reconciliation check are cheap insurance against the expensive kind of mistake -- corrupted or lost production data.

## Exceptions
- Read-only queries and operations on ephemeral/scratch data do not require a backup plan, but grain and NULL-semantics checks still apply if the output feeds a report or downstream system.
- If a backup cannot be taken (e.g., no environment access), stop and flag this before proceeding -- do not run the destructive operation anyway.
