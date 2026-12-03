# observability-engineering

## Purpose
Design and review structured logging, metrics, tracing, correlation/run identifiers, progress heartbeats, and operational/failure summaries so that an on-call engineer can diagnose a production issue entirely from logs and dashboards, without needing to reproduce it live or read source code under pressure. Observability is treated as a first-class design concern, not an afterthought bolted on after an incident — every non-trivial operation should leave behind enough of a trail that its outcome, timing, and failure cause are reconstructable after the fact.

## When to use
- Designing or reviewing logging for a new service, job, agent, or long-running process.
- Adding metrics or dashboards intended to answer "is this healthy" or "what changed" at a glance.
- Introducing correlation IDs, run IDs, or trace propagation across service or process boundaries.
- A recent incident's postmortem noted "we couldn't tell what happened from the logs" — this skill is the fix for that class of gap.
- Reviewing whether a background job, batch process, or long-running agent surfaces enough progress/heartbeat signal to detect it's stuck versus merely slow.

## When not to use
- Diagnosing one specific already-occurring incident using existing observability tooling — that is incident-response or root-cause-analysis; this skill is about building/improving the tooling itself, not using it for a single investigation.
- Pure performance tuning with no logging/metrics/tracing component — that's performance-reliability-engineering.
- Trivial, short-lived scripts with no operational lifetime (a one-off local data transform) where production diagnosability isn't a real concern.

## Triggers
- Prompts containing "logging", "structured logs", "metrics", "tracing", "correlation ID", "run ID", "dashboard", "alerting signal", "heartbeat", "on-call", or "can't tell what happened."
- A new integration or long-running process being added with no mention yet of how its health/progress will be observed.
- A postmortem action item calling for better logs, metrics, or alerting.
- A request to add Datadog (or equivalent) monitors/dashboards for a service that doesn't yet emit the metrics those would need.

## Required context
- The existing logging framework/convention already in use (log format, log levels, structured vs. free-text) so new instrumentation is consistent rather than a one-off style.
- Whether correlation/run IDs already exist anywhere in the system and, if so, how they're generated and propagated (HTTP headers, message metadata, thread-local context) — reuse the existing mechanism rather than inventing a second one.
- What downstream system consumes the logs/metrics today (Datadog, CloudWatch, plain files, stdout only) since instrumentation must actually reach and be usable in that system.
- The operation's realistic failure modes: what can go wrong, and what an on-call engineer would need to know first to triage it (timing, input identifiers, retry count, external dependency involved).
- Any sensitive data the operation touches, so logging design routes around configuration-secrets-management concerns from the start rather than needing redaction bolted on later.

## Procedure
1. Identify every operation boundary that matters for diagnosis (request received, external call made, retry attempted, job started/finished, error caught) and decide what should be logged at each boundary before writing any code.
2. Establish or reuse a correlation/run ID generated at the entry point of the operation and propagated through every downstream log line, external call, and (if applicable) queued message, so all related log lines can be pulled together by that one identifier.
3. Use structured logging (key-value fields, not free-text interpolation) for anything that might need to be filtered, aggregated, or alerted on later — status codes, durations, entity IDs, retry counts, error types.
4. For long-running or batch operations, add periodic progress/heartbeat signals (e.g., "processed 500/10,000 records" or a timestamped liveness log) so a stall is distinguishable from expected long runtime.
5. On failure, log enough context to diagnose without reproduction: what was being attempted, the correlation ID, the specific error, relevant input identifiers (never raw secrets/PII), and whether a retry will occur.
6. On success/completion of significant operations, log an operational summary (duration, record counts, outcome) even when nothing went wrong — the absence of a completion log is itself a diagnostic signal when things go missing.
7. Define metrics/dashboard panels tied to the actual failure modes identified in step 1 (error rate, latency percentiles, queue depth, retry rate) rather than generic vanity metrics.
8. Verify sensitive data never appears in any new log line, cross-referencing configuration-secrets-management before considering the instrumentation complete.

## Decision rules
- Every operation that crosses a service, process, or async boundary gets a correlation/run ID; if one already exists upstream, propagate it rather than generating a new, disconnected one.
- Log at a level matching operational significance: routine progress at info/debug, genuine failures at error/warn, and reserve the noisiest levels for things a human would actually want surfaced by default.
- If an on-call engineer reading only the logs/dashboard couldn't tell what happened, why, and roughly when, the instrumentation is incomplete — this is the concrete bar to design against.
- Prefer structured fields over prose messages whenever the value might need to be filtered, counted, or alerted on later.
- Never log a value that configuration-secrets-management would classify as a secret or PII, even at debug level, even temporarily.

## Validation
- A simulated or real failure of the operation produces a log trail sufficient to explain what happened without reading source code or reproducing it live — validate this concretely by reading only the logs and describing the failure from them.
- Correlation/run IDs actually appear on every log line related to a single logical operation, confirmed by grepping one ID's worth of output end to end.
- Long-running operations emit heartbeats/progress at a sensible interval — confirmed by checking that a stalled run would be visibly distinguishable from a slow-but-healthy one within a reasonable window.
- No secret, token, password, or raw PII appears in any newly added log line, checked explicitly, not assumed.
- Metrics/dashboards tie back to real, previously identified failure modes rather than being added speculatively with no tie to an actual diagnostic need.

## Failure modes and recovery
- Logs exist but lack a correlation ID, so related lines can't be reassembled during an incident: retrofit a correlation ID at the operation's entry point and propagate it, prioritizing the highest-traffic or highest-incident-risk operations first.
- Heartbeats/progress logging is missing on a long batch job, so a stuck job looks identical to a slow one from the outside: add periodic progress logging keyed to a natural unit of work (records processed, time elapsed) rather than leaving it silent until completion or timeout.
- A postmortem reveals "we had to reproduce it locally to understand what happened": treat this as a concrete gap — add the specific missing log lines/fields that would have made reproduction unnecessary, don't just note it as a lesson learned.
- Sensitive data is discovered in existing logs: treat this like any other secret exposure per configuration-secrets-management — assess rotation need, redact going forward, and fix the logging call site.
- Alert/dashboard fatigue from noisy, low-signal metrics: prune metrics that don't map to a real failure mode rather than adding more on top of an already-noisy dashboard.

## Evidence Requirements
- A concrete example log trail (real or simulated) for both a success and a failure path, cited as the evidence that a human could diagnose the failure from logs alone.
- Confirmation that a single correlation/run ID can be used to retrieve every log line belonging to one operation, demonstrated rather than asserted.
- Confirmation that no sensitive value appears in the new log output, checked line by line against what configuration-secrets-management defines as secret/PII.
- For heartbeats: the chosen interval/unit and the reasoning for why it distinguishes "slow" from "stuck" for this specific operation.

## Outputs
- Instrumented code emitting structured logs, a propagated correlation/run ID, and (for long-running work) periodic heartbeats.
- Metrics/dashboard definitions mapped explicitly to identified failure modes.
- A short note describing the operation's key failure modes and what signal each produces, useful as an on-call reference.
- Confirmation that sensitive data handling was checked and passes, referencing configuration-secrets-management.

## Anti-patterns
- Free-text log messages with interpolated values that can't be filtered or aggregated ("something went wrong with the thing").
- A long-running batch job that logs only "started" and "finished," with no way to tell if it's stuck somewhere in between.
- Generating a new correlation ID at every layer instead of propagating the one created at the entry point, fragmenting the trail.
- Logging full request/response bodies "just in case," including any secrets or PII they contain.
- Adding dashboards/metrics that look impressive but don't correspond to any real failure mode anyone would act on.

## Examples
- A background sync job processing 50,000 records previously logged only start/end; it's updated to emit a heartbeat every 5,000 records processed (or every 30 seconds, whichever comes first) plus a final summary with counts and duration, so a stalled run is visible well before a timeout would otherwise be the only signal.
- A multi-service request flow (API to worker) had no way to correlate a failed job back to the originating request; a run ID is generated at the API boundary, passed through the queued message metadata, and included in every subsequent log line so the whole path is traceable from one ID.
- A postmortem notes the on-call engineer had to SSH into a box and reproduce a race condition locally because logs only said "operation failed"; the fix adds structured fields for the specific state (retry count, lock holder, timing) that would have identified the race directly from the log line.
