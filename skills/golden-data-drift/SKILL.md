# golden-data-drift

## Purpose

Maintain a trustworthy "golden data" baseline workflow: take reproducible snapshots of database/collection
content, store them under a fixed directory convention, and detect structural, field, type, and value drift
between the current data and the golden baseline over time. This exists because export and reporting
pipelines silently break when an upstream schema changes shape (a field renamed, a type widened, a new nested
structure introduced) -- golden-data snapshots turn that into a detectable, evidenced diff instead of a
surprise in production output.

## When to use

- Establishing a first baseline snapshot for a database/collection that feeds an export, report, or pipeline.
- Investigating whether an upstream schema or data-shape change has occurred since the last known-good state.
- Before/after a migration, tenant onboarding, or schema change, to prove nothing unexpected shifted.
- Running a controlled mutation test to confirm the drift-detection logic itself actually catches a known,
  deliberately introduced change.
- Restoring a known-good snapshot after confirming a regression, or refreshing the golden baseline after a
  reviewed, intentional change.

## When not to use

- You need a one-off business export for a stakeholder -- use `mongo-data-pipeline` (Mongo) or
  `sql-server-reporting`/`metabase-reporting` (SQL Server); golden-data snapshots are for drift detection, not
  end-user reporting.
- You are validating application behavior/UI, not data shape -- use `data-integrity-testing`,
  `regression-analysis`, or `test-design` instead.
- The comparison target is a live third-party API contract rather than your own database/collection content --
  use `contract-testing`.
- No baseline exists yet and there is no intent to ever re-compare (a true one-time snapshot with no future
  drift check) -- a plain export is sufficient and the golden-data ceremony is overhead.

## Triggers

- Mentions of "golden data", "baseline snapshot", "drift detection", "schema drift", or "comparison-rules".
- A request to detect whether a database/collection has changed shape or values since a known point in time.
- A request to set up or refresh a snapshot under a `golden-data/<database>/<collection>/GOLDEN/` style path.
- A bug where downstream output changed unexpectedly and the suspected cause is an upstream data-shape change
  rather than a code change.

## Required context

- Which database(s)/collection(s) are in scope for baselining, and the discovery method used to enumerate
  them (must match whatever inclusion/exclusion convention the source pipeline already uses, so the baseline
  reflects the same scope as production exports).
- The canonicalization rules to apply before snapshotting (field ordering, type normalization, BSON->native
  conversions) so that two snapshots of logically identical data hash identically.
- Which fields are expected to be dynamic/volatile by design (timestamps, auto-incrementing IDs, last-modified
  fields) and must be excluded from strict comparison -- these belong in an "ignored dynamic fields" list, not
  silently skipped in code.
- Any already-known, expected/approved upcoming changes (e.g. a planned migration) that should be captured as
  an explicit "expected-change rule" rather than flagged as unexpected drift.
- The location and format conventions already in use for this project's golden-data directories, if a first
  baseline already exists elsewhere in the repo, so new baselines stay consistent.

## Procedure

1. **Discover** the target database(s)/collection(s) using the same discovery and inclusion/exclusion logic
   as the source pipeline (see `mongo-data-pipeline` for the Mongo case), so the golden baseline's scope
   matches what production actually processes.
2. **Canonicalize** each document/row: normalize field ordering, BSON/SQL types to stable native
   representations, and flatten nested structures deterministically, so the same logical data always produces
   byte-identical canonical output regardless of insertion order or driver quirks.
3. **Snapshot into SQLite**: load the canonicalized rows into a SQLite database file as the baseline storage
   format (queryable, portable, diffable), stored at
   `golden-data/<database>/<collection>/GOLDEN/<collection>.sqlite` (or the project's established equivalent
   path).
4. **Write `metadata.json`** alongside the snapshot recording: snapshot timestamp, source database/collection
   name, row/document count, canonicalization version/ruleset used, and the tool/version that produced it.
5. **Write `comparison-rules.yaml`** capturing: ignored dynamic fields (excluded from comparison), expected-change
   rules (known, approved future differences with a reason and optional expiry), and any field-specific
   comparison tolerances (e.g. floating-point epsilon, case-insensitivity for a specific field).
6. **Write `SHA256SUMS.txt`** with a SHA-256 hash of every file in the GOLDEN directory, so tampering or silent
   corruption of the baseline itself is detectable before it is ever used as a comparison target.
7. **Run comparison** by re-discovering and re-canonicalizing current live data with the same rules, diffing
   against the SQLite baseline at four levels: structural (collections/tables present/missing), field
   (fields added/removed per document type), type (a field's value type changed), and value (a field's actual
   value changed beyond any configured tolerance) -- applying `comparison-rules.yaml` to suppress
   ignored/expected differences.
8. **Run a controlled mutation test** periodically: deliberately introduce a known change into a scratch copy
   of the data (rename a field, change a type, alter a value) and confirm the comparison correctly flags it at
   the expected level (structural/field/type/value) -- this proves the detector itself works, not just that
   "no alarms fired."
9. **Restore** from the golden snapshot when needed (e.g. resetting a test environment to a known state) by
   reversing the canonicalization/load path, and re-verify `SHA256SUMS.txt` before trusting the restored data.
10. **Refresh the baseline** deliberately (never automatically) after a reviewed, intentional upstream change,
    regenerating all four artifacts (SQLite snapshot, metadata.json, comparison-rules.yaml, SHA256SUMS.txt)
    together as one atomic set.

## Decision rules

- If a detected difference matches an entry in `comparison-rules.yaml`'s expected-change or ignored-dynamic-
  fields list, it is suppressed from the drift report but still counted/logged as "expected" -- never silently
  omitted with no trace.
- If a difference does not match any rule, it is reported as unexpected drift, categorized at the most severe
  applicable level (structural > field > type > value), never downgraded without an explicit rule.
- If the baseline itself fails its own `SHA256SUMS.txt` check, treat the baseline as untrustworthy and refuse
  to use it as a comparison target until re-verified or regenerated -- never compare against a baseline known
  to be corrupted.
- Refreshing the golden baseline is a deliberate, reviewed action tied to a known upstream change; it must
  never happen automatically as a side effect of running the comparison tool.
- Prefer marking a genuinely volatile field (timestamps, auto IDs) as an ignored dynamic field over writing
  ad-hoc code-level exceptions, so the exclusion is visible and auditable in `comparison-rules.yaml`.

## Validation

- Confirm a freshly generated baseline, when immediately compared against itself (no changes), reports zero
  drift at all four levels.
- Confirm the controlled mutation test (step 8) is caught at the correct level: a renamed field surfaces as a
  field-level (or structural) diff, a type change surfaces as a type-level diff, a value change surfaces as a
  value-level diff.
- Confirm an entry in `comparison-rules.yaml` for an ignored field actually suppresses that field's differences
  in the report, and removing the entry causes it to reappear.
- Recompute `SHA256SUMS.txt` independently and confirm it matches what's stored, both right after generation
  and after a restore.
- Confirm `metadata.json` accurately reflects the row/document count and timestamp of the snapshot it
  accompanies.

## Failure modes and recovery

- **Comparison reports drift on every run even with no real change**: canonicalization is not deterministic
  (e.g. field ordering or floating-point formatting varies between runs); fix canonicalization to produce
  stable output, or add a tolerance/ignore rule if the variance is genuinely expected.
- **A known, approved change still triggers an "unexpected drift" alarm**: the expected-change rule wasn't
  added to `comparison-rules.yaml`, or it was scoped too narrowly (wrong field path/collection); add or widen
  the rule and re-run.
- **Mutation test doesn't get caught**: the comparison logic has a blind spot at that level (e.g. checks
  structure and fields but not values); this is a real gap in the detector, not the data -- fix the comparison
  logic before trusting the baseline for that dimension again.
- **Baseline restore produces data that doesn't match the original**: canonicalization is lossy in one
  direction (e.g. a normalization step can't be reversed); either make restore round-trip-safe or clearly
  document that this baseline is comparison-only and not restore-safe.
- **SHA256SUMS.txt mismatch discovered**: treat this as a potential tampering or corruption incident; do not
  patch the checksum file to match -- regenerate the entire GOLDEN directory from a trusted source and
  investigate how the mismatch occurred.

## Evidence Requirements

- The four GOLDEN-directory artifacts (SQLite snapshot, metadata.json, comparison-rules.yaml, SHA256SUMS.txt)
  for every baseline created or refreshed.
- The full drift report from the most recent comparison run, broken down by structural/field/type/value level,
  with expected/ignored differences clearly separated from unexpected ones.
- Evidence from the most recent controlled mutation test showing the introduced change was detected at the
  correct level.
- A note explaining any newly added `comparison-rules.yaml` entry (ignored field or expected-change rule) and
  why it is legitimate rather than a way to hide real drift.

## Outputs

- The `golden-data/<database>/<collection>/GOLDEN/` directory containing the SQLite snapshot, metadata.json,
  comparison-rules.yaml, and SHA256SUMS.txt.
- A drift report (structural/field/type/value findings) from each comparison run.
- A restore or refresh log entry recording what was restored/refreshed, when, and why.

## Anti-patterns

- Adding a broad ignore rule (e.g. ignoring an entire collection or a wildcard field pattern) to make an
  alarm go away without confirming the underlying difference is actually benign.
- Refreshing the golden baseline automatically whenever the comparison finds drift, which permanently erases
  the ability to detect that the drift ever happened.
- Skipping the controlled mutation test because "the comparison logic obviously works," leaving an untested
  detector that may have blind spots at exactly the level that matters.
- Treating `SHA256SUMS.txt` as decorative and not actually verifying it before trusting a baseline as a
  comparison target.
- Canonicalizing current data differently from how the baseline was canonicalized (e.g. a code change to
  flattening logic without regenerating the baseline), which produces false drift that has nothing to do with
  the actual source data.

## Examples

Minimal `comparison-rules.yaml` shape:

```yaml
ignored_dynamic_fields:
  - path: "_meta.lastSyncedAt"
    reason: "Updated on every sync; not meaningful for drift comparison."
  - path: "*.updatedAt"
    reason: "Mutable timestamp on every document type."

expected_changes:
  - path: "orders.status"
    change: "enum value 'pending_review' added"
    approved_by: "shabi"
    approved_date: "2026-07-01"
    reason: "New workflow state introduced intentionally in release v0.2.0."
```

Reconciliation-style drift summary line:

```
[drift-report] structural=0 field=1(expected) type=0 value=2(unexpected) -> FAIL (2 unexpected value diffs)
```
