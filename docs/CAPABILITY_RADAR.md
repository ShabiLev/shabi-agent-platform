# Continuous Capability Radar (W9)

The radar watches public upstream sources (agent frameworks, skills, plugins, MCP, standards, observability, evaluation,
context, model routing, artifacts), compares what it sees with the platform registries and produces **reviewable,
candidate-only records and reports**. It extends the existing `external-capability-scout` (`capability_scout.py`), the
intake policy (`policies/external-capability-intake.md`) and the candidate/approval primitives (`plan_lifecycle.ApprovalAuthority`).
It is not tied to any chat product: it consumes plain candidate records (JSONL) that any reviewed process can produce.

## Guarantees

- **No automatic installation, no automatic promotion.** A record carries `activation: NONE`. `recommended_status` is advice:
  `PROPOSE_INTAKE`, `WATCH`, `REJECT`, `DEPRECATED`, `BLOCKED`.
- **Discovery never grants execution permission.** The `radar` package does not import `subprocess`, the execution runner or the
  engineering layer (enforced by static and import-time tests).
- **No credentials.** Only unauthenticated public APIs are used; the package reads no environment, token, `gh` login, netrc or key
  file (enforced by a static test). Query strings carry public identifiers only (owner/name, package name), never project data.
  If a source would need authentication it is skipped, not worked around. The user agent is generic.
- **Offline by default.** `--online` must be given explicitly. Offline data is labelled `OFFLINE_SNAPSHOT` and `STALE` (with age)
  once older than `stale_after_days`. Unverified facts are shown as `NOT_VERIFIED`.
- **Scheduling is never installed.** `shabi radar schedule --print` prints a cron / Task Scheduler / GitHub Actions snippet for a
  human to review (action SHAs are left as `<PIN_TO_COMMIT_SHA>` placeholders).
- **Benchmark and independent approval before activation.** `INTAKE_APPROVED` only admits a candidate to intake.
  `approval.activation_gate(state, adoption, variant)` is a pure check that refuses unless the record is `INTAKE_APPROVED` and
  `benchmark_ab.evaluate_adoption` returned a certifiable `ADOPT_ELIGIBLE` verdict; it grants nothing.
- **Workflow and source effects.** The scan is registered as the `external-capability-scout` workflow (`workflows/`). The
  registry-side effect of every upstream source disposition is recorded in `intake/dispositions.yaml` (`registry_effects`, all `none`),
  and `schemas/source-disposition.schema.json` validates `upstream-sources.yaml`.

## Commands

| Command | Purpose |
|---|---|
| `shabi radar scan [--online] [--only ID] [--no-store]` | Observe allowlisted sources, build candidate records, append them (deduplicated) to the store |
| `shabi radar drift [--fail-on-high]` | Version bumps, licence changes (especially to restrictive), renames/redirects, archived/deprecated, advisory mentions vs the recorded dispositions |
| `shabi radar gaps` | Machine-readable capability gap report (`schemas/radar-gap-report.schema.json`) |
| `shabi radar report [--format md\|json] [--out F]` | Review report with patch proposals (text only), source-coverage audit, NOT_VERIFIED list |
| `shabi radar stage ID --proposer P` | PROPOSE_INTAKE record -> PROPOSED |
| `shabi radar approval-payload ID` | What a reviewer signs (`ApprovalAuthority.sign`) |
| `shabi radar approve ID --reviewer R --token T` | PROPOSED -> INTAKE_APPROVED; verified token, reviewer must differ from proposer |
| `shabi radar reject ID --actor A --reason TEXT` | Reject with a reason |
| `shabi radar schedule --print [--cadence daily\|weekly]` | Print a schedule snippet (nothing is installed) |
| `shabi radar status` | Snapshot age, store chain integrity, record states |

State lives in `~/.shabi/radar/` (`--home`, `--store` to override): `records.jsonl` (hash-chained), `cache/`, `last-scan.json`.
Reviewer keys come from `SHABI_REVIEWER_KEY_<IDENTITY>` and are never stored.

## Components (`src/shabi_platform/radar/`)

- `sources.py` + `config/radar-sources.yaml`: allowlist of GitHub repos (owner/name), PyPI/npm packages and doc URLs; allowed hosts
  (https only), request budget per run, per-host minimum interval, cache TTL, size cap, timeout, redirect cap, per-source licence/trust
  notes. Invalid configuration fails loudly; credential-like keys are rejected.
- `discovery.py`: `Fetcher` interface; `OfflineSnapshotFetcher` (integrity-hashed snapshot, age/STALE marking) and `HttpFetcher`
  (stdlib `urllib`, https only, host allowlist, no redirects off the allowlist, timeouts, size caps, no proxies, no file/ftp handlers,
  TTL cache, budget, deduplication; a rename redirect is reported as drift and is never silently the same project);
  `scan` and `schedule_plan`.
- `records.py` + `schemas/radar-record.schema.json`: candidate record (source, ref, date, version, commit SHA, licence, maturity, overlap,
  new gaps, security/permissions, evidence quality, projected benefit, test/benchmark plan, alternatives, compatibility, recommended
  status) and a hash-chained JSONL store; dedup by (source, version, content hash); tampering, deletion and reordering are detected and
  appends to a broken chain are refused.
- `drift.py`: baselines from `docs/release/v0.4.0/intake/{upstream-sources,dispositions}.yaml` (or the snapshot's embedded baselines
  when `docs/` is absent), drift detection, the Part I section N source audit, and the snapshot builder.
- `gaps.py`: registry index (agents, skills, tools, packs, adapters) and the gap report. Matching is heuristic keyword matching of
  configured capability areas and must be reviewed by a human; it is deterministic (same input, same `report_sha256`).
- `report.py`: Markdown and JSON reports with the guarantee text and patch proposals (`applied: false`).
- `approval.py`: staging and approval; reviewer != proposer (identity normalised), token verified by `ApprovalAuthority` and bound to the
  record content hash.

## Recommendation rules (advice, in priority order)

1. Upstream not found -> `BLOCKED` (never silently replaced by a different project). Archived/deprecated -> `DEPRECATED`.
2. Restrictive licence (noncommercial, AGPL, SSPL, BUSL, ... see config), recorded `blocked` disposition, or unknown licence -> `BLOCKED`.
3. Per-item licence, unrecorded rename, already registered as a candidate tool, or all areas covered -> `WATCH` (or `REJECT` for an
   unknown duplicate).
4. Uncovered area but STALE evidence or no pinned commit SHA -> `WATCH`. Otherwise `PROPOSE_INTAKE` (licence known, pinned ref recorded).

## The seeded offline snapshot

`config/radar-snapshots/upstream-intake-v0.4.0.json` is built **only from facts already recorded** in
`docs/release/v0.4.0/intake/*` (retrieved 2026-11-28); no network was used. It covers the 31 upstream sources; PyPI/npm/doc sources have
no recorded facts and are reported as `SKIPPED_NO_SNAPSHOT` rather than invented. Rebuild it with `drift.build_snapshot` after the
intake files change (the hash is verified on load, so hand edits are refused).

## Limitations

- Live online discovery was exercised once against the real public GitHub API for a single source (unauthenticated, read-only;
  `docs/release/v0.4.0/evidence/radar-online-scan.json`: 3 requests, then a second run served entirely from the cache). A full scan
  of every source, PyPI and npm was not run (unauthenticated GitHub limits are about 60 requests/hour, so a full scan needs several
  runs; the cache and budget make this safe).
- The store has a single local writer (no inter-process lock).
- Gap matching is keyword-based; `PARTIAL`/`GAP` are signals for review, not proof of absence.
- The radar does not fetch or inspect upstream code, so security review, benefit and compatibility are always `NOT_VERIFIED`.
- Advisory detection only notices that release notes mention an advisory/CVE; it does not identify or assess it.
