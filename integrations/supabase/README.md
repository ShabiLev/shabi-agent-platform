# Supabase Integration

Purpose: schema inspection, SQL read queries, logs, migration inspection, type generation, Edge Function inspection, and project metadata -- via the Supabase CLI/MCP.

## Default posture: read-only

Supabase is registered as a **high-risk** tool (`tools/supabase.yaml`, `risk.level: high`). Per the [tool-trust policy](../../policies/tool-trust.md), it is BLOCKED until a project's `.shabi/project.yaml` explicitly enables `tools.supabase`, and even then only read operations are in scope for automatic use.

Any write operation (schema change, data mutation, Edge Function deployment) requires explicit, separate authorization and a preview/backup/rollback plan per the [data-safety](../../policies/data-safety.md) and [destructive-operations](../../policies/destructive-operations.md) policies. No automatic production write path exists in this platform.

## Configuration

- `SUPABASE_PROJECT_REF` -- required for the configuration check to pass.
- `SUPABASE_ACCESS_TOKEN` -- required for the authentication check to pass.

Neither value is ever logged, checkpointed, or written into evidence artifacts; see `runtime/registry.yaml`'s secret redaction for the shared mechanism.
