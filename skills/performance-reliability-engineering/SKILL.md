# performance-reliability-engineering

## Purpose
Provide the deeper engineering-design discipline for latency, throughput, and resource-usage analysis, and for designing systems that stay reliable under real load rather than only under ideal conditions. This covers timeout selection, retry design (and avoiding retry storms), rate limiting, backpressure, graceful degradation, and catching performance regressions before release. This skill is distinct from performance-smoke, which is the lightweight, fast release-gate check that answers "did this obviously get slower"; this skill is the design and analysis work that decides timeout values, retry policies, and degradation behavior in the first place, and investigates performance/reliability problems in depth when the lightweight check isn't enough.

## When to use
- Designing or reviewing timeout values, retry policies, rate limits, or backpressure mechanisms for a service, client, or integration.
- Investigating a latency, throughput, or resource-usage (CPU, memory, connections, disk) problem that isn't a quick smoke-test-level check.
- Assessing whether a system will hold up under an expected load increase, traffic spike, or a dependent service slowing down or failing.
- Designing graceful degradation behavior for when a dependency is slow, unavailable, or rate-limiting the system.
- A performance-smoke check flagged a regression and it needs root-cause depth beyond "it got slower."

## When not to use
- The lightweight, pre-release "did anything obviously regress" check with no deep investigation needed — that's performance-smoke.
- Functional correctness bugs with no performance/load/reliability dimension — use root-cause-analysis or test-design instead.
- Pure logging/tracing instrumentation design with no latency/throughput/reliability-under-load question attached — that's observability-engineering (the two are frequently used together, but this skill is about the design decisions, not the instrumentation that reports on them).

## Triggers
- Prompts containing "timeout", "retry", "rate limit", "backpressure", "throttl", "graceful degradation", "load test", "latency", "throughput", "p95"/"p99", "under load", "retry storm", or "cascading failure."
- A request to size a connection pool, thread pool, queue, or worker count.
- A dependent service or third-party API known to be flaky or rate-limited, needing resilient integration design.
- A pre-release request to catch performance regressions with more rigor than the standard smoke check.

## Required context
- The expected load profile: typical and peak request/message rates, expected growth, and any known bursty patterns (e.g., end-of-day batch jobs).
- The current timeout, retry, and rate-limit configuration for every external dependency involved, read from actual code/config, not assumed defaults.
- What happens today when a dependency is slow or unavailable — does the system degrade gracefully, queue up, or fail hard? This must be established before proposing changes.
- Any existing performance baseline (latency percentiles, throughput numbers, resource usage under known load) to compare against.
- Resource limits of the actual deployment environment (connection pool size, memory limits, CPU allocation, downstream rate limits) since abstract analysis without these is unreliable.

## Procedure
1. Establish the current baseline: measure or gather existing latency (p50/p95/p99), throughput, and resource usage under representative load before proposing any change.
2. Map every timeout, retry policy, and rate limit currently in place along the request/operation path, including defaults inherited from libraries that might not be visibly configured.
3. Identify failure-amplification risks specifically: a retry policy with no backoff/jitter that can create a retry storm when a dependency degrades; a timeout longer than the caller's own timeout, causing resource pileup; missing circuit breaking that lets a slow dependency exhaust the caller's thread/connection pool.
4. Design or adjust timeouts so each layer's timeout is shorter than its caller's, preventing resource exhaustion from waiting on a downstream timeout that never had a chance to fire in time.
5. Design retry policy with exponential backoff and jitter, a maximum retry cap, and — for any operation with side effects — idempotency considerations, so retries don't amplify load on an already-struggling dependency.
6. Add or verify rate limiting/backpressure on inbound load (queue depth limits, request shedding, or client-side throttling) so the system degrades predictably rather than falling over entirely under a spike.
7. Define graceful degradation behavior explicitly: what the system does when a dependency is unavailable (serve cached/stale data, return a reduced feature set, fail fast with a clear error) rather than leaving the behavior as an emergent accident.
8. Re-measure after changes under the same representative load used for the baseline, and compare directly — a change intended to improve reliability that regresses latency/throughput needs to be reconciled, not shipped blind.

## Decision rules
- Every retry policy must include backoff and jitter and a hard cap; a bare "retry immediately, forever" policy is never acceptable regardless of how rare the triggering failure seems.
- Timeouts must be strictly shorter moving outward through a call chain's inner layers than the caller's own timeout/deadline, so failures surface before resources pile up waiting.
- If a dependency has a known rate limit, the client must respect it proactively (its own throttling) rather than relying solely on receiving and reacting to 429/rate-limit responses.
- When a choice exists between failing fast with a clear error and hanging indefinitely, always prefer failing fast — a bounded, understood failure beats an unbounded, silent one.
- A performance change is not considered validated by intuition alone; if there's an existing baseline or reasonable way to measure, measure it before and after.

## Validation
- Before/after measurements under comparable load conditions are directly compared, with any regression explained and reconciled before shipping.
- Every retry path has a demonstrable maximum retry count and backoff, confirmed by reading the actual policy configuration, not assumed from the library's marketing defaults.
- Timeout values across a call chain are checked end to end and confirmed to decrease (or at minimum, not increase) moving inward, not just set independently per layer.
- Graceful degradation behavior is exercised at least once (via a simulated dependency failure, feature flag, or fault-injection test) rather than left as a design intent never actually triggered.
- Resource usage (connections, threads, memory, queue depth) is checked under the intended peak load, not just typical load, before calling the design validated.

## Failure modes and recovery
- A retry storm occurs when a dependency degrades and every caller retries aggressively, amplifying the outage: fix by adding/tightening backoff, jitter, and a retry cap, and consider a circuit breaker to stop retrying entirely once failures cross a threshold.
- A timeout misconfiguration causes resource exhaustion (threads/connections pile up waiting on a downstream call that times out later than the caller does): reorder timeouts so inner calls time out first, and add a hard upper bound at the outermost layer regardless.
- A performance regression is caught by performance-smoke but this skill's deeper analysis can't immediately explain it: profile the specific operation under controlled load rather than guessing, and treat the smoke-test finding as the entry point for investigation, not the whole investigation.
- Backpressure/rate limiting is added but silently drops legitimate traffic under moderate load because thresholds were set arbitrarily: recalibrate thresholds against the actual measured load profile rather than a guessed number.
- Graceful degradation was designed but never tested, and it doesn't actually engage correctly during a real dependency outage: add a fault-injection or manual failure-simulation test to close that gap, then re-verify.

## Evidence Requirements
- Before/after latency (p50/p95/p99), throughput, and resource-usage numbers under a stated, comparable load condition — not a vague "it feels faster."
- The actual timeout and retry configuration values reviewed or changed, cited by file/config location, across every layer of the relevant call chain.
- A demonstrated (not just described) exercise of the graceful-degradation path — logs, a test run, or a fault-injection result showing the system actually degraded as designed when a dependency was made unavailable.
- The load profile assumptions used for any capacity/throughput conclusion, stated explicitly (e.g., "assumed 200 req/s peak based on existing traffic logs").

## Outputs
- Timeout, retry, rate-limit, and backpressure configuration changes, with before/after measurements attached.
- A written description of the system's graceful-degradation behavior for each significant dependency, confirmed by test or fault injection.
- A performance/reliability findings summary distinguishing what was measured from what was inferred, for anything beyond a routine smoke check.
- Where relevant, updated observability hooks (metrics/logs) so future regressions in this area are visible without repeating the full manual investigation — cross-reference observability-engineering.

## Anti-patterns
- A retry loop with no backoff, jitter, or cap, "because the failure is rare" — rare failures still amplify catastrophically at scale during an actual outage.
- Setting an outer-layer timeout shorter than an inner dependency's timeout, guaranteeing wasted waits and resource pileup on every slow call.
- Declaring a performance change "faster" based on a single unmeasured local run with no comparable baseline.
- Designing graceful degradation on paper but never actually triggering it in any test, leaving its real behavior unknown until a live incident.
- Reaching for infinite/unbounded queues or thread pools as a way to "handle any load," which converts a controlled failure (rejected request) into an uncontrolled one (memory exhaustion, cascading failure).

## Examples
- A service calls a third-party API with a 30-second timeout while its own inbound requests have a 10-second client timeout; this mismatch is identified as a resource-pileup risk (client gives up but the server thread keeps waiting) and the outbound timeout is reduced to well under the inbound one, with the change validated under simulated slow-dependency load.
- A client currently retries a failed call to a rate-limited API immediately and indefinitely; this is redesigned with exponential backoff, jitter, and a maximum of 3 attempts, plus proactive client-side throttling to stay under the documented rate limit, preventing a retry storm the next time the API degrades.
- A dashboard service has no defined behavior when its caching layer is unavailable; graceful degradation is designed and implemented to serve slightly stale cached data with a visible staleness indicator rather than failing the whole page, and this path is validated by simulating the cache being down.
