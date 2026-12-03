# Runtime State Safety Policy

Mutable runtime data belongs in the user-local Shabi state root, never in canonical Git
registries. Records must be versioned, bounded, schema-validated, written atomically, locked
where concurrent updates are possible, and recoverable from a previous valid snapshot.
Checkpoint resume must compare current Git identity and mark prior evidence stale after code
divergence. Retention is report/archive-first; destructive cleanup requires explicit scope.
