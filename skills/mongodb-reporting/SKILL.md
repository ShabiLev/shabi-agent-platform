# mongodb-reporting

## Purpose

This skill exists to build correct, performant MongoDB queries and aggregation pipelines against dynamic, multi-tenant, schema-less collections — where the shape of a document can vary between tenants and even between records, and where a single missed filter can pollute an entire export with test data. It covers aggregation-stage design ($match/$project/$set/$group/$unwind/$lookup/$facet/$filter/$map/$reduce/$regex), correct handling of BSON types (ObjectId, Date, UUID/BinData), dynamic schema inspection, and multi-tenant provenance tracking (tenantCode/tenantName/sourceDatabase). Its most important structural rule: **config-driven exclusion rules (e.g., case-insensitive startsWith "TEST"/"SHABI+" filters) must be applied before schema discovery and before export**, so filtered-out records never influence what schema is discovered or what data ships in a report.

## When to use

- Writing or modifying a MongoDB aggregation pipeline for an export, report, or dashboard feed.
- Working with multi-tenant collections where tenant identity (tenantCode/tenantName/sourceDatabase) must be tracked through every stage and preserved in the output for provenance.
- Investigating an export that appears to contain test/internal data (accounts, tenants, or records that shouldn't be in a customer-facing report).
- Doing schema discovery against a collection with no fixed schema (dynamic fields, varying document shapes across tenants or over time) before building a pipeline against it.

## When not to use

- Do not use this for T-SQL/SQL Server report construction — that's `sql-server-reporting`.
- Do not use this for the broader export/CSV/Excel validation workflow across tenants/orders/receipts as an end-to-end process — see `mongo-data-pipeline` for the pipeline/orchestration layer this skill's queries feed into.
- Do not use this for reviewing schema-change safety/rollback on a relational database — that's `database-change-review` (this skill's "dynamic schema" concept is about *discovering* varying document shape, not migrating a fixed schema).
- Do not use this for BI-dashboard-layer question building — that's `metabase-reporting`, if the BI tool sits on top of a MongoDB-backed data source.

## Triggers

Keywords and situations: "aggregation pipeline", "$lookup", "$unwind", "$facet", "MongoDB export", "tenant export", "ObjectId", "BSON date", "dynamic schema", "schema discovery", "TEST tenant showing up in export", "multi-tenant report", "sourceDatabase", "tenantCode", "explain plan", "slow aggregation", "regex filter on field name".

## Required context

- The collection(s) involved and, if multi-tenant, the field(s) identifying tenant (tenantCode/tenantName/sourceDatabase) and how those fields are actually populated (are they always present, ever null, ever inconsistent in casing?).
- The project's config-driven exclusion rules for test/internal data (e.g., case-insensitive startsWith patterns like "TEST" or "SHABI+" on tenant code/name) and where that config lives, since these must be sourced from config, not hard-coded ad hoc inside a one-off script.
- A sample of actual documents from the collection(s) in scope, since MongoDB's dynamic schema means the "shape" cannot be assumed from a data dictionary alone — it must be observed.
- The expected grain/shape of the report output (one document per what, after any `$unwind`/`$lookup`), stated explicitly before building stages.

## Procedure

1. **Apply exclusion filters first, before schema discovery and before any export logic.** Build the tenant/test-data exclusion as an early `$match` stage (or a pre-filter on the tenant list before querying at all) using the project's config-driven rules (e.g., case-insensitive `$regexMatch`/`$expr` startsWith check against tenantCode/tenantName for patterns like "TEST"/"SHABI+"). This ordering is critical: if schema discovery or export logic runs before exclusion, filtered-out test/internal records can still shape the discovered schema (e.g., a TEST tenant's unusual field naming gets treated as "the schema") or leak into output before the filter catches them.
2. **Do dynamic schema discovery only on the already-filtered set.** Sample real documents (e.g., `$sample` or a bounded `find` with a representative limit) from the post-exclusion collection to observe actual field names, types, and nesting — do not assume a schema from documentation or from one tenant's shape, since MongoDB permits different documents in the same collection to differ structurally.
3. **State the expected output grain before writing `$lookup`/`$unwind` stages**, exactly as with SQL joins — a `$lookup` produces an array field per matched document, and an `$unwind` on a one-to-many relationship will fan out the grain unless intentionally followed by a `$group` back to the desired level.
4. **Build the pipeline stage by stage, filtering as early as possible.** Put `$match` stages before expensive stages (`$lookup`, `$unwind`, `$group`) wherever the filter doesn't depend on a later stage's output, since early filtering reduces the working set for every subsequent stage and is the single biggest performance lever in most pipelines.
5. **Handle BSON types explicitly.** `ObjectId` fields need `$toString`/`$oid` handling if used for text comparison or export to CSV; `Date` fields need explicit timezone-aware formatting (`$dateToString` with a stated timezone) since a naive date extraction can shift a record to the wrong day/tenant-locale; UUID/BinData fields need explicit subtype awareness (legacy UUID subtype vs. standard) since a mismatched subtype comparison silently returns no matches instead of erroring.
6. **Use `$project`/`$set` to shape output deliberately**, including explicit tenant provenance fields (tenantCode, tenantName, sourceDatabase) on every output row, so a downstream export/report can always be traced back to its source tenant/database — this is essential for multi-tenant debugging and for re-validating an export against its source later.
7. **Use `$facet` when multiple independent aggregations (e.g., a data page plus a total count) are needed from the same filtered input**, instead of running the pipeline twice, to keep the two results consistent with each other by construction.
8. **Use `$filter`/`$map`/`$reduce` for array-internal logic** (filtering array elements without unwinding, deriving a computed field from array contents) when a full `$unwind` would unnecessarily change the document grain just to compute something that doesn't need it.
9. **Use `$regex` deliberately and case-insensitively where the exclusion/matching rule requires it** (e.g., tenant code prefix matching), and be aware that unanchored/unindexed regex on large collections can be slow — anchor patterns (`^TEST`) where possible and check whether a covering index supports the pattern.
10. **Check `.explain()` for any pipeline running against a non-trivial collection size**, confirming early `$match` stages actually use an index (`IXSCAN` rather than `COLLSCAN`) rather than assuming they do because a similar-looking field is indexed elsewhere.
11. **Validate the output** (see Validation) before treating the export/report as ready to ship.

## Decision rules

- If the pipeline includes both an exclusion filter and a schema-discovery or export step, then the exclusion filter must be the earliest applicable stage — never discover schema or emit export rows before exclusion has run, even for "just checking" exploratory queries, since exploratory results have a way of becoming the shipped result.
- If a tenant/test exclusion rule is defined in project config, then the pipeline must read that config rather than hard-coding a one-off pattern inline — a hard-coded pattern drifts out of sync with the config's true, evolving exclusion list.
- If a `$lookup` is followed by `$unwind` on a one-to-many relationship, then the output grain has changed to "one row per matched child," and this must be either intentional and stated, or corrected with a subsequent `$group` back to the original grain.
- If a date field is used in a report, then its timezone handling must be stated explicitly (which timezone the report should reflect) rather than left to the driver's/server's default, since silent UTC-vs-local shifts are a common source of an event appearing on the wrong day.
- If the collection's real document size is large (beyond a small dev sample), then `.explain()` must be checked before treating the pipeline as production-ready — a pipeline that's fast on 50 sampled documents can be a full collection scan at 5 million.
- If tenant provenance fields (tenantCode/tenantName/sourceDatabase) are not already present on the output documents, then they must be added via `$set`/`$project` before export, so every output row is traceable to its source.

## Validation

- Confirm the exclusion filter actually removes known test/internal tenants by running it against a sample known to include at least one such tenant and checking it disappears from the output — do not just trust that the filter "looks right."
- Confirm schema discovery was performed *after* exclusion by checking the discovery step's input stage order in the pipeline, not just its presence.
- Run an independent count of the pre-`$lookup` input versus the post-pipeline output to catch unintended fan-out from `$unwind`/`$lookup`.
- Run `.explain("executionStats")` (or the driver equivalent) on any pipeline touching a real production-sized collection and confirm early stages use an index scan, not a collection scan.
- Spot-check a handful of output rows against their source documents directly (by ObjectId) to confirm field mapping, date/timezone conversion, and tenant provenance are all correct end to end.

## Failure modes and recovery

- **Exclusion filter applied after schema discovery**, so a TEST tenant's oddly-shaped documents get treated as representative schema, and the pipeline built against that schema breaks or misbehaves on real tenant data. Recovery: reorder the pipeline so exclusion runs first, then re-run discovery against the corrected input.
- **Exclusion filter hard-coded ad hoc instead of reading project config**, so it misses a newly added test-tenant naming pattern that the config was updated to catch elsewhere. Recovery: replace the hard-coded pattern with a reference to the actual config-driven rule set.
- **`$unwind` silently changes report grain**, inflating a count or total because a one-to-many array was unwound without a subsequent re-aggregation. Recovery: state the intended grain explicitly, add a `$group` stage to restore it, and re-check totals against an independent count.
- **Regex exclusion pattern case-sensitive by default**, missing lowercase or mixed-case variants of "test"/"shabi+" tenant codes. Recovery: use a case-insensitive match (`$regexMatch` with `options: "i"` or a normalized `$toLower` comparison) rather than a bare literal-case regex.
- **Pipeline fast in dev, slow/timed-out in production** because an early `$match` field wasn't actually indexed at production scale. Recovery: check `.explain()` against a production-representative collection (or production itself, read-only) before considering the pipeline done.

## Evidence Requirements

Never accept "the export looks right" or "I filtered out the test tenants" as sufficient. Required evidence: (1) confirmation the exclusion stage is the first applicable stage in the pipeline (shown by the actual stage order), (2) a before/after count showing known test/internal tenants are absent post-filter, (3) an independent row-count cross-check across any `$lookup`/`$unwind` stage to catch fan-out, (4) `.explain()` output showing index usage for any pipeline run against non-trivial data volume, (5) tenant provenance fields present and spot-checked on output rows.

## Outputs

- The complete aggregation pipeline (all stages), with the exclusion `$match` stage clearly first and commented as such.
- A validation summary: exclusion confirmed, grain confirmed, row-count cross-check result, explain-plan index usage result.
- Sample output rows (a handful) with tenant provenance fields visible, for spot-check confirmation.
- Notes on any BSON type handling applied (date timezone, ObjectId string conversion, UUID subtype) and why.

## Anti-patterns

- Running schema discovery or export logic before the tenant/test exclusion filter, letting filtered-out records shape the discovered schema or leak into shipped output.
- Hard-coding an exclusion pattern inline instead of reading the project's config-driven exclusion rules, causing silent drift when the config's rule set changes.
- Using `$unwind` on a one-to-many relationship without a subsequent `$group` to restore the intended grain, silently inflating counts/totals.
- Applying a case-sensitive regex for tenant/test-pattern matching, missing lowercase or mixed-case variants the config intends to catch.
- Treating a pipeline as production-ready because it's fast against a small dev sample, without checking `.explain()` against realistic data volume.

## Examples

**Example 1 — TEST tenant polluting a customer export.** An orders export pipeline runs schema discovery and builds `$project` stages before applying the tenant exclusion filter, and a "TEST_DEMO" tenant's differently-shaped `orderLines` field (an object instead of the standard array) gets treated as part of the discovered schema, causing the final `$unwind` to fail or behave oddly for real tenants once the exclusion filter is finally applied downstream. Fix: move the config-driven exclusion `$match` (case-insensitive startsWith check on tenantCode against the configured "TEST"/"SHABI+" patterns) to the very first stage, re-run schema discovery against the now-clean input, and rebuild the pipeline from there.

**Example 2 — inflated order count from an unfiltered $lookup fan-out.** A report is meant to show one row per order with a total item count, but the pipeline does `$lookup` to `orderItems` followed by `$unwind` and then reports order count via a naive `$group` on `orderId` with `$sum: 1` per unwound row, inflating the order count to the item count instead. Fix: restructure to `$group` by `orderId` first (summing item quantities within the group) before any further stage that would count "rows" as if they were orders, add a duplicate/grain check comparing the pipeline's order count against an independent `distinct("orderId")` count on the source collection, and confirm they match.
