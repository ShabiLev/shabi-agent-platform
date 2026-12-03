# performance-smoke

## Purpose
Performance smoke testing exists as a fast, release-gate-level check that catches obvious latency regressions or structural red flags — a page/query/endpoint that got dramatically slower, an N+1 query introduced by a change, a response payload that ballooned in size — before release. It is explicitly not full load, stress, or capacity testing; it is a narrow, quick sanity gate, with deeper performance analysis owned by performance-reliability-engineering.

## When to use
Use this as a quick gate immediately before release for changes that touch a hot path, a frequently-run query or report, or a page load, and whenever a change plausibly affects response time — a new join, a new synchronous call in a request path, added blocking work. It is a fast sanity check, not a comprehensive audit, and is not warranted for every trivial change.

## When not to use
Do not use this for load testing, stress testing, capacity planning, or concurrency/scaling analysis — those belong to performance-reliability-engineering and require dedicated tooling and time. Do not use this for functional correctness — a fast-but-wrong query is still wrong, and functional verification belongs to other skills in this pack. Do not use this for long-running production trend monitoring (observability-engineering).

## Triggers
"quick performance check before release", "did this make anything slower", "smoke test the performance", a change to a query/report/hot API path, or a release-gating step for a change flagged as performance-plausible-risk by change-management or risk-analysis.

## Required context
A baseline timing or metric from before the change (previous release, main branch, or a recorded prior measurement), a representative dataset size — not an empty dev database, though not necessarily full production scale either — and the specific hot-path operation(s) flagged as at risk.

## Procedure
1. Identify the specific hot-path operation(s) at risk from the change and scope narrowly rather than attempting to benchmark everything.
2. Establish or retrieve a baseline measurement for the same operation before the change, on comparable data volume.
3. Run the operation post-change under comparable conditions (same dataset size, same environment class) and record actual timing, including query execution time/plan when a database query is involved.
4. Compare before and after directly, flagging any regression beyond a sane, agreed threshold rather than eyeballing "feels okay."
5. For DB-involved changes, check the query execution plan for an obvious new full table scan, missing index usage, or N+1 pattern — a structural smoke-level check, not full query tuning.
6. For API/page changes, compare response time and payload size before and after; a substantially grown payload is itself a smoke-level red flag even if timing looks acceptable in a low-latency test environment.
7. If a clear red flag surfaces, stop and escalate rather than trying to fully diagnose or fix it inside the smoke check — this skill's job is to catch and flag, not to perform full performance engineering.

## Decision rules
If post-change timing is meaningfully worse than baseline on comparable data, treat it as a release blocker pending investigation, not a note for later. If a DB query's execution plan shows a new full scan on a large table where an index scan existed before, treat it as a red flag even if the absolute timing still looks acceptable on the current test dataset, since it will worsen at scale. If no baseline measurement exists, do not fabricate a comparison — state explicitly that this is a first-time absolute measurement only and recommend recording it as the new baseline. If the smoke check surfaces something ambiguous or borderline, escalate to performance-reliability-engineering for deeper load analysis rather than guessing pass/fail.

## Validation
Produce actual before/after timing numbers on comparable data, actual query plan output for DB-involved changes, and an actual payload-size comparison for API/page changes — never a subjective "feels fast enough."

## Failure modes and recovery
Running the smoke test against an empty or tiny local dev database where an N+1 or missing-index issue is invisible because there's nothing to scale badly, giving false confidence — recover by always using a representative, non-trivial dataset size, and noting explicitly if only a small dataset was available. Reporting "smoke test passed" without an actual baseline comparison because no prior measurement existed — recover by clearly distinguishing "no regression found" (comparison made) from "measured once, no comparison possible" (baseline missing) in the report.

## Evidence Requirements
Never accept "it feels fast" or the absence of visible lag while manually clicking as sufficient — report actual measured numbers. Never accept "the query returned results quickly in my empty dev DB" as proof of acceptable production performance — dataset scale must be stated. Never accept "no errors" as evidence of performance — a slow-but-successful response is still a defect for this check's purpose.

## Outputs
A before/after timing comparison table for the identified hot-path operation(s), a query plan snapshot with plan-shape comparison for any DB-involved change, a payload-size comparison for API/page changes, and an explicit pass/flag/escalate verdict with the dataset scale used stated as a caveat.

## Anti-patterns
Running the "performance smoke" as full load/concurrency testing, which is the wrong tool for a fast release gate — escalate to performance-reliability-engineering instead if real load testing is needed. Testing against a trivially small dataset and generalizing to production scale. Treating "no comparison baseline available" the same as "no regression" — they are different findings. Skipping the query-plan check and relying on wall-clock time alone for DB-heavy changes, missing a structural regression that hasn't yet been punished by data volume. Trying to fully root-cause and fix a discovered slowdown within the smoke check instead of flagging and escalating.

## Examples
A change adds a new join to a KPI report stored procedure. Performance-smoke runs the SP before and after against a representative dataset, finds execution time went from 1.2s to 1.3s (acceptable noise), but the execution plan comparison shows the new join introduced a table scan on a 2-million-row table that still executes quickly at this data volume; flagged as a scaling red flag and escalated for an index review even though the smoke-level timing itself "passed." In a second case, an API endpoint's response payload grows from an average 4KB to 340KB after a change starts including a full nested object instead of a summary reference; timing barely changes in the low-latency test environment, but the payload-size smoke check flags it as a red flag for real-world mobile/slow-network conditions, and it is escalated before release.
