# Token Efficiency (v0.4.0)

**No token-saving claim is made for any tool, and none is made for the platform in live use.** Savings must be measured locally with identical tasks, repository state and acceptance criteria (baseline vs candidate), recording correctness first, then tool calls, tokens, latency and failures. Vendor benchmark figures are not evidence. A cheaper wrong answer counts as a regression.

## What is measured, estimated and unavailable

| Quantity | Status | Where |
|---|---|---|
| Provider-reported input (uncached), cached input, cache writes, output | **native** only when a provider/harness reported it; ingest reads numbers only from local Claude Code and Codex logs (`shabi token-ingest`), format `OBSERVED_LOCAL_FORMAT`, **NOT_VERIFIED** against vendor docs | `observability/tokens.py` |
| Reasoning tokens | native, a **subset of output**, never added again | same |
| Tool cost (`tool_tokens`) | field exists; **UNAVAILABLE** unless a harness reports it | same |
| Local `chars/4` counts (plan context, baseline) | **estimate**, always labelled, kept in a separate report section | `estimate_tokens` |
| Anything nobody reported | **UNAVAILABLE**, never zero | `shabi token-report` |
| A usage record with **no `source` field** | **UNAVAILABLE** (counts discarded, `source_note` explains), never assumed native; the cost ledger reports such rows as `unknown`, not native or estimate | `observability/tokens.py`, `observability/ledger_cost.py` |
| Live A/B (tokens, correctness, latency, cost) | **NOT_VERIFIED**: not run | `shabi benchmark-ab` evaluates records you supply |

`shabi token-report` reads the hash-chained ledger (numbers and hashed/short ids only; no prompts) or a records file. Mission Control receives the same records through its public ingest (`tokens_input` there means uncached input only).

Ledger/ingest hardening (round 6): identifiers that look like secrets (`ghp_...`, `sk-ant-...`, JWTs, ...) are hashed by `_safe_id` (shared `redaction.looks_secret`); Infinity/NaN/negative numbers are rejected for every numeric field including `cost_usd`; transcript and ledger lines are read with a bounded `readline(limit)` (a 60 MB line is never buffered; over-long lines are skipped or counted as corrupt); deeply nested JSON (`[` x 200000) is treated as a corrupt line; `token-ingest` refuses credential-looking file names AND parent directory names (`.ssh`, `.aws`, `secrets`, `credentials`, ...) and any path through a symlink or junction.

## Offline baseline (estimate, not agent behaviour)

`shabi benchmark-baseline --write docs/release/v0.4.0/evidence/benchmark-baseline.json` took the eight spec categories over this repository (`src/shabi_platform`, `tests`; 262 Python files at corpus hash `4eca7ca6f7f1...`, HEAD `b649d56898d3` with 92 modified tracked files) and counted what a reader COULD load under (a) whole-file reading of every file that mentions the target and (b) grep-window plus defining-function reading. Over the eight categories: about 305,011 estimated tokens (a) versus about 19,404 (b), a ratio of 0.0636, from per-category ratios between 0.005 and 0.123. Against the AST ground truth (below) the file selection had micro-precision 0.8596 and micro-recall 1.0 in that run. The exact figures are in the evidence file; this paragraph claims nothing beyond it.

Known-answer check (P2-11-02): `benchmarks/v0.4.0/baseline-truth.yaml` records, per category, the expected file set computed independently with `ast` (definitions and real references; docstrings, comments and string literals do not count). The baseline reports precision and recall of the progressive-loading FILE selection against it, labelled `offline-estimate`: recall is expected to be 1.0 and precision below 1.0 because substring matching also selects files that only mention the name in text. Regenerate the truth with `python -m shabi_platform.observability.baseline --write-truth` when source files change; this measures retrieval selection, not whether an agent answers correctly.

Limits: chars/4 estimates; one workload shape (Shabi itself; the C#/.NET, React/TypeScript and Python API shapes are not covered); it models access patterns, not an agent, so it does not show that any agent reads this way, that progressive reading finds the right answer, or that any tool (Codebase Memory, Serena, Headroom) saves anything. Correctness, latency and cost are not measured.

## Deferred loading and budgets (plan time)

`shabi context-budget <task>` and the `context_loading` plan section show which skills/tools are loaded now (skill metadata only; selected tool definitions), which are deferred, and cumulative estimated tokens for progressive versus naive loading. A per-task budget (`budgets` in the project manifest, else `config/governance.yaml`) is checked at plan time: violations are warnings, or a `budget:blocked-needs-approval` gate when `on_violation: block`. **Nothing enforces a budget while an agent runs**, and the wall-clock limit is declared only.

## Compression

Only lossless-safe transforms exist (`shabi compress`): exact run-length of repeated lines with counts, trailing-space/blank-line normalization and reproducible JSON minification, each verified by an automatic round trip, SHA-256 and exactness probes. Compression is OFF unless the project opts in and the class is allowlisted; exact-evidence classes and exact-evidence signals bypass it. Lossy modes are **NOT_CONNECTED**; the Headroom pilot is **BLOCKED_EXTERNAL**. No reduction figure is claimed for real payloads.

Probe corpus: `tests/fixtures/compression/` holds failing-test output, duplicate ids and counts, security-finding lines, stack traces, commands and hashes; `tests/test_compression_probe_corpus.py` asserts each class survives byte-exact (bypassed under its exact-evidence class, and round-trip exact with every exactness probe present even under a wrong permissive label).

Probe corpus v3 (`PROBE_CORPUS_VERSION`, `observability/compression.py`; v3 adds symbolic error codes, bare severity words, Go/Jest/gtest verdicts, sign and token-boundary guards in `exactness_probe`): the 11 classes of spec section 13 (`SPEC_PROBE_CLASSES`) plus seven added after independent verification (unittest `ok`/`FAIL` lines, prose severity/confidence words, prose pass/fail counts, exception class names, bare file names, endpoint paths, identifier tokens that contain digits). `tests/fixtures/compression/probe_corpus_v2.json` pins one plausible-but-different edit per class. **Scope limit:** probes catch the enumerated classes, not every possible semantic edit; a failed probe REJECTS the compression and returns the original text unchanged, and the lossless path is additionally guarded by a byte-exact round trip. The result carries `probe_corpus_version` and `probes_truncated`.

## A/B adoption evaluation

`shabi benchmark-ab FILE` applies the section 11 criteria: identical task set, no correctness regression, zero unsupported high-risk claims, no accepted false graph edge, token reduction only when both arms have provider-reported counts, improvement claims only with raw evidence, and n<30 reported as descriptive with no significance claim. Fixture/mock/external records can never be certified live (`--require-live` refuses them).

How to run a candidate when installed: pin it, record its facts in `tools/<id>.yaml`, run the same task set with and without it, and attach raw results to its intake report.

## Cost ledger and budget pressure

`shabi cost-ledger add|show|recalc|pressure` (`observability/ledger_cost.py`) records what the harness or operator
declares about model, speed, context limit, quota, reset and credits (anything undeclared is the literal `UNKNOWN`; auth
files and account endpoints are never read), plus usage rows that keep native counts and estimates apart and split
uncached input, cached input and output, wall clock, model and retries. `recalc` projects remaining tokens from the
observed usage per completed work unit and answers `UNKNOWN` when nothing was observed. `pressure` returns advisory
actions (reduce parallelism or context, advise an operator-approved cheaper tier on the same provider); mandatory tests,
reviews, gates and evidence are always reported `KEPT`, requests to reduce them are refused, and purchases or provider
switches are never proposed.

## Operating notes
Enablement per environment (corporate vs personal) follows [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md#corporate-vs-personal-enablement); running benchmarks: `shabi benchmark-baseline` and `shabi benchmark-ab`; inspecting trust: `shabi tools-status`; revoking a compression or gateway tool and recovering from a bad integration: [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md#revoke-a-tool) and [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md#recover-from-a-bad-integration).

## Shared evidence references

`shabi evidence put|get|verify|list` (`evidence_refs.py`) stores bytes content-addressed (`sha256:<hex>`, optional
`name@version`) with size, kind, redacted summary, creation time and source commit, so agents pass a reference instead
of copying repositories, diffs or logs. Secret-looking content is redacted (shared `shabi_platform/redaction.py`: PEM blocks, JSON-quoted and `key=value` secrets, Authorization/Cookie headers, URL userinfo for any scheme, query-string tokens, provider tokens, high-entropy strings; all linear-time) after decoding UTF-8/UTF-16 text; binary content is hash-only or refused. `exists()` proves a hash-matching blob exists in the store, NOT that the claim it is attached to is true. Redacted before storage (or refused with
`--on-secret refuse`), `verify` re-hashes, `exists()` lets the store back `plan_lifecycle.verify_evidence_refs`, the
execution `EvidenceStore` is read only as a fallback (`resolve`), and `to_mission_control_event` maps a record onto
Mission Control's existing `evidence` event fields.
