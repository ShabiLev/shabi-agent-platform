# mongo-data-pipeline

## Purpose

Build and maintain the multi-tenant Mongo-to-Excel/CSV export pipeline pattern: discover databases and
collections, apply config-driven tenant inclusion/exclusion rules before any schema is inferred, flatten
dynamic/irregular documents into canonical rows, stamp tenant provenance onto every row, write the result via
atomic snapshot replacement, and produce a run summary whose row-count accounting reconciles exactly. This
skill exists because these exports feed business decisions (billing, receipts, customer reporting) across
many tenant databases with inconsistent schemas, so silent data loss or schema pollution from test tenants is
a correctness incident, not a cosmetic bug.

## When to use

- Building a new export job that reads one or more MongoDB databases/collections and writes CSV/Excel output
  per tenant or as a combined snapshot.
- Adding a new tenant-exclusion rule (e.g. excluding TEST/SHABI-prefixed databases) or changing how tenants are
  discovered.
- Debugging a mismatch between "rows in Mongo" and "rows in the exported file."
- Changing the schema-flattening/canonicalization logic that turns nested/variable Mongo documents into flat
  rows.
- Adding retry/resume, progress reporting, or run-summary output to an existing export script.

## When not to use

- A one-off, single-collection read-only query for a quick answer -- use `mongodb-reporting` instead; this
  skill is for the export-pipeline pattern (multi-tenant discovery, canonicalization, atomic replace,
  reconciliation), not ad-hoc querying.
- The target output is a golden-data snapshot for drift detection rather than a business-facing export -- use
  `golden-data-drift`, which has its own directory structure and comparison rules.
- The task is purely about SQL Server data -- use `sql-server-reporting` or `metabase-reporting`.
- General Python coding conventions unrelated to the Mongo export shape (e.g. a CLI unrelated to Mongo) --
  use `python-data-engineering` directly.

## Triggers

- Mentions of "Mongo export", "tenant export", "multi-database export", "CSV/Excel export from Mongo",
  "schema discovery", or "collection discovery".
- A request to add or change an include/exclude rule for tenant databases (e.g. "exclude anything starting
  with TEST or SHABI").
- A bug report where exported row counts don't match what's in Mongo, or a tenant appears/disappears
  unexpectedly from an export.
- A request to make an export "resumable," "safe to re-run," or "atomic" so a partial failure doesn't corrupt
  the previous good output.

## Required context

- The full list of MongoDB databases/collections in scope, and which naming patterns are excluded (e.g.
  case-insensitive `startswith` rules like `TEST`, `SHABI`) -- confirm these live in a config file, not hardcoded
  in the script.
- The canonical row shape expected downstream (which fields are mandatory, which are dynamic/optional) and
  whether the export is per-tenant files, one combined file, or both.
- Where tenant provenance fields (tenantCode, tenantName, sourceDatabase) come from -- typically the database
  name itself plus a lookup/config mapping, not inferred from document content.
- The current reconciliation expectation: `mongoRead - filtered = eligible = exportedRows` (or the project's
  equivalent identity) and where that accounting is currently logged, if at all.
- Any existing atomic-write/staging convention already used elsewhere in the codebase (temp file + rename)
  that this pipeline should match rather than reinvent.

## Procedure

1. **Discover databases**, then immediately apply the config-driven inclusion/exclusion rules (case-insensitive
   `startswith`/prefix matching against a maintained list, e.g. excluding `TEST*`/`SHABI*`) BEFORE listing
   collections or sampling documents from any excluded database -- exclusion must happen at the earliest
   possible stage so excluded records never influence schema discovery.
2. **Discover collections** within each remaining (included) database, again applying any collection-level
   include/exclude rules from config before sampling documents.
3. **Sample and discover schema** only from the already-filtered set of databases/collections, building the
   union of fields seen across sampled documents (dynamic/flexible schema) -- never sample from an excluded
   source, even "just to check," since that pollutes the discovered field superset used for canonical columns.
4. **Construct canonical rows**: for each document, flatten nested structures into flat key paths (e.g.
   `address.city` -> `address_city`), normalize BSON types (ObjectId -> string, Decimal128 -> decimal/string,
   dates -> ISO 8601 strings, arrays -> a documented flattening or join convention), and stamp tenant
   provenance fields (`tenantCode`, `tenantName`, `sourceDatabase`) derived from config/database name, not from
   document content.
5. **Track counts per stage** as the pipeline runs: raw documents read from Mongo (`mongoRead`), documents
   removed by exclusion rules (`filtered`), documents that remain eligible for export (`eligible`), and rows
   actually written (`exportedRows`). These must reconcile: `mongoRead - filtered = eligible`, and
   `eligible = exportedRows` unless there is an explicit, logged reason for further exclusion at write time.
6. **Write atomically**: build the full output (CSV/Excel/combined snapshot) in a temp file or temp directory,
   validate it (row count, non-empty, expected columns present), then replace the previous good output via a
   rename/move -- never write directly on top of the live output file incrementally.
7. **Support resume/retry**: on transient Mongo connection errors, retry with backoff at the read layer; on a
   full pipeline failure, ensure the previous good snapshot is untouched (because of the atomic replace in
   step 6) and log enough state (last completed database/collection, or a checkpoint file) to resume rather
   than reprocessing everything blindly.
8. **Emit progress/heartbeat**: log periodic progress (e.g. every N documents or every collection) so a
   long-running export is observably alive, not just silent until it finishes or hangs.
9. **Emit a run summary** at the end containing per-database/per-collection counts, the reconciliation
   identity from step 5, elapsed time, and any warnings (skipped documents, schema anomalies, retries
   consumed).

## Decision rules

- If a database/collection name matches an exclusion rule, it is excluded before schema discovery, full stop --
  there is no "peek first, decide later" path, because peeking already risks leaking excluded field shapes or
  values into the canonical schema.
- If a document is missing a field that the canonical schema expects, write it as empty/null in that column
  rather than dropping the row -- dropping rows to "clean up" data breaks the reconciliation identity and hides
  real data-quality issues that the business needs visibility into.
- If the export must choose between "one combined file" and "one file per tenant," follow whatever the existing
  config/callers already expect; if building new, prefer per-tenant files plus one combined file so both
  granular and aggregate consumers are served without a second run.
- If row counts don't reconcile (`mongoRead - filtered != eligible` or `eligible != exportedRows`), the
  pipeline must fail loudly (non-zero exit, clear log message with the discrepancy) rather than emit a
  best-effort export silently missing rows.
- Prefer config (YAML/JSON/env) for exclusion patterns and tenant metadata over hardcoding them in the script,
  so adding a new excluded prefix doesn't require a code change.

## Validation

- Run the pipeline against a known test database set and confirm the reconciliation identity holds exactly
  (`mongoRead - filtered = eligible = exportedRows`), not approximately.
- Confirm at least one intentionally-excluded database (matching a TEST/SHABI-style prefix) produces zero
  discovered fields/schema contribution and zero exported rows, with the exclusion visible in the run summary.
- Confirm re-running the pipeline twice in a row (with no underlying data change) produces byte-identical or
  functionally identical output, proving the atomic-replace path is deterministic and idempotent.
- Kill the pipeline mid-run (simulated failure) and confirm the previous good output file is untouched and the
  next run either resumes correctly or performs a clean full re-run without corrupting output.
- Spot-check a handful of exported rows against the raw Mongo documents by hand, especially fields with BSON
  types (ObjectId, Decimal128, dates, nested arrays) to confirm normalization is correct.

## Failure modes and recovery

- **Exported row count silently lower than Mongo count with no explanation**: the reconciliation accounting
  was never wired in, or exclusion is happening after schema discovery instead of before; add the
  `mongoRead/filtered/eligible/exportedRows` counters at each stage and fail loudly if they don't reconcile.
- **Excluded tenant's fields still show up as columns in the export**: schema discovery sampled documents
  before exclusion rules were applied; move the exclusion filter earlier in the pipeline, before any sampling.
- **Partial/corrupted output file after a crash mid-export**: the pipeline wrote directly to the live output
  path instead of a temp file; switch to temp-file-then-rename (atomic replace) so a crash never leaves a
  half-written file where consumers expect a good one.
- **Pipeline silently drops documents with unexpected shapes**: a flattening step likely raises/skips instead
  of defaulting missing fields to null; make canonicalization tolerant of missing fields (default to
  null/empty) while still counting every read document toward `eligible`.
- **Long-running export appears hung with no output**: no progress/heartbeat logging; add periodic progress
  logs and a way to distinguish "still working" from "stuck".

## Evidence Requirements

- The full run summary showing per-database/per-collection counts and the final reconciliation identity
  (`mongoRead - filtered = eligible = exportedRows`).
- Confirmation (log lines or config diff) of which exclusion rules were active for the run and which
  databases/collections they matched.
- A before/after row-count comparison against the previous snapshot when validating a change to this
  pipeline, plus proof the atomic replace only occurred after the new output validated successfully.
- Spot-checked sample rows (raw Mongo document alongside its canonical exported row) for at least one document
  with nested/dynamic fields.

## Outputs

- The exported CSV/Excel file(s) (per-tenant and/or combined), each including tenant provenance columns
  (tenantCode, tenantName, sourceDatabase).
- A machine- and human-readable run summary (counts, reconciliation identity, warnings, elapsed time).
- Any updated config file capturing new/changed inclusion-exclusion rules, with a note on why the rule was
  added.

## Anti-patterns

- Sampling documents for schema discovery before applying exclusion rules, "just to see what's there" --
  this leaks excluded tenants' field shapes into the canonical schema even if their rows are later dropped.
- Silently dropping rows that don't fit the canonical schema instead of writing nulls/empties and counting
  them, which breaks the mandatory reconciliation accounting and hides data-quality problems.
- Writing the export incrementally to the final output path so a mid-run crash leaves a truncated or
  half-written file in place of the last good snapshot.
- Hardcoding exclusion prefixes (`if name.startswith("TEST")`) directly in code instead of reading them from
  config, making it impossible to add a new excluded prefix without a code deployment.
- Treating a reconciliation mismatch as a warning to log and move past, rather than a hard failure that stops
  the run before publishing a bad export.

## Examples

Reconciliation log line at the end of a run:

```
[run-summary] mongoRead=48213 filtered=1206 (TEST*: 980, SHABI*: 226) eligible=47007 exportedRows=47007
[run-summary] reconciliation OK: mongoRead - filtered == eligible == exportedRows
```

Exclusion check applied before collection/schema discovery (pseudocode):

```python
def is_excluded(db_name: str, excluded_prefixes: list[str]) -> bool:
    lowered = db_name.lower()
    return any(lowered.startswith(p.lower()) for p in excluded_prefixes)

included_dbs = [
    db for db in discovered_databases
    if not is_excluded(db, config["excluded_db_prefixes"])
]
# Only now do we list collections / sample documents / infer schema on included_dbs.
```

