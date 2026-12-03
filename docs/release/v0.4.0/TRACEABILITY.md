# v0.4.0 Requirement Traceability Matrix (generated)

> **Release gate verdict: CANNOT CONFIRM.** No independent Release Quality Gate has run against the current tree, so
> no GO exists and nothing here may be read as one. The last recorded gate verdict (at an earlier head) was also
> CANNOT CONFIRM; a new gate must run after the remaining work, and only its recorded result can change this line.
> `IMPLEMENTED_NOT_VERIFIED` means code and tests exist but no independent review/evidence run has verified it.
> Requirements that need something outside the repository (container engine, paid live sessions, a third harness,
> owner decisions) are listed in [`BLOCKED_EXTERNAL.md`](BLOCKED_EXTERNAL.md).
>
> This file is GENERATED: `shabi backlog report --markdown > docs/release/v0.4.0/TRACEABILITY.md`.
> Edit `backlog.yaml` (through `shabi_platform.backlog.mark`), never this file. Review history: [`REVIEW_DISPOSITIONS.md`](REVIEW_DISPOSITIONS.md).

Backlog: `docs/release/v0.4.0/backlog.yaml` (schema 1, baseline head `3264304`). Specification: `prompts/Shabi_Agent_Platform_v0.4.0_MASTER_PROMPT.md`. Requirements: 334.

## Status totals

| Status | Count |
|---|---|
| IMPLEMENTED_AND_VERIFIED | 247 |
| IMPLEMENTED_NOT_VERIFIED | 0 |
| PARTIAL | 4 |
| NOT_STARTED | 1 |
| BLOCKED | 0 |
| BLOCKED_EXTERNAL | 79 |
| CANDIDATE_DISABLED | 3 |
| NOT_APPLICABLE | 0 |

## Per-workstream summary

Implemented = `IMPLEMENTED_AND_VERIFIED` + `IMPLEMENTED_NOT_VERIFIED`; Verified = `IMPLEMENTED_AND_VERIFIED` only (needs evidence + an independent review round); External-blocked = `BLOCKED_EXTERNAL` + `BLOCKED`.

| Workstream | Name | Total | Implemented | Verified | Partial | Not started | External-blocked | Candidate disabled / N/A |
|---|---|---|---|---|---|---|---|---|
| W0 | Reconciliation and security closure | 62 | 56 | 56 | 0 | 0 | 6 | 0 |
| W1 | Real execution runtime | 6 | 5 | 5 | 0 | 0 | 1 | 0 |
| W2 | Superpowers engineering layer (TDD/debug/subagents/review/worktrees/hooks) | 32 | 28 | 28 | 0 | 0 | 4 | 0 |
| W3 | Init/doctor/run, harness interoperability, clean install | 20 | 15 | 15 | 0 | 0 | 5 | 0 |
| W4 | Context intelligence, token efficiency, pilots and benchmarks of external tools | 64 | 37 | 37 | 1 | 0 | 24 | 2 |
| W5 | Skill/plugin hub | 13 | 11 | 11 | 0 | 0 | 2 | 0 |
| W6 | Agent factory, domain packs, editorial skill | 25 | 11 | 11 | 1 | 0 | 13 | 0 |
| W7 | Artifact engine and browser | 15 | 9 | 9 | 0 | 0 | 5 | 1 |
| W8 | Mission Control | 12 | 11 | 11 | 0 | 0 | 1 | 0 |
| W9 | Capability radar and upstream source dispositions | 30 | 30 | 30 | 0 | 0 | 0 | 0 |
| W10 | Benchmarks framework, public readiness, docs/packaging | 31 | 23 | 23 | 1 | 1 | 6 | 0 |
| W11 | Independent release verification and release | 24 | 11 | 11 | 1 | 0 | 12 | 0 |
| **All** | | 334 | 247 | 247 | 4 | 1 | 79 | 3 |

Dependency states: complete=250, blocked=79, ready=3, waiting=2, pending=0.

## Blocked requirements

| Id | Status | Title | Blocker |
|---|---|---|---|
| P1-A-01 | BLOCKED_EXTERNAL | Value from first task without hand-configuring dozens of tools; core useful offline and wi | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: independent review of the CI evidence artifacts and committing/linking the CI-prod |
| P1-C-03 | BLOCKED_EXTERNAL | Preserve existing CLI and user data; existing tests stay green | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: independent diff review that no test was weakened, and review of the now-logged sk |
| P1-D1-08 | BLOCKED_EXTERNAL | `shabi run` performs real harness-aware execution; reports PLAN_ONLY/NOT_CONNECTED when no | [B2] Live harness sessions (paid model usage): explicit operator authorization for a bounded live Claude Code / Codex session has not been given. |
| P1-D3-01 | BLOCKED_EXTERNAL | Root-cause skill strengthened: reproduce/trace, hypothesis/falsification, layer evidence,  | [B2] Live agent harness session needed to run the root-cause pressure prompts against a real agent; offline fixture records exist and are labelled as fixtures. |
| P1-D4-05 | BLOCKED_EXTERNAL | Cross-platform worktree tests: Windows Git Bash and Linux, spaces, symlinks/junctions, con | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: read the named-test step of the next CI run, then independent review. AI-assisted  |
| P1-D5-03 | BLOCKED_EXTERNAL | Native hook dispatch for supported Claude/Codex versions (session/turn start, pre/post too | [B2] Live harness sessions (paid model usage): explicit operator authorization for a bounded live Claude Code / Codex session has not been given. |
| P1-D5-08 | BLOCKED_EXTERNAL | Native-session and negative hook tests (unsupported events, duplicates, invalid payloads,  | [B2] Live harness sessions (paid model usage): explicit operator authorization for a bounded live Claude Code / Codex session has not been given. |
| P1-E-02 | BLOCKED_EXTERNAL | Support Agent Skills spec, upstream skill folders and plugin manifests via versioned conve | [B1] The external agentskills reference validator (`skills-ref`) is not installed and installing third-party tooling is an owner decision; the local conformance |
| P1-E-04 | BLOCKED_EXTERNAL | Static inspection AND sandboxed testing before activation | [B1] Isolation backend (container engine or WSL2): no Docker, Podman or WSL on the validation host. |
| P1-G-03 | BLOCKED_EXTERNAL | Domain pack 01: Software Engineering | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-04 | BLOCKED_EXTERNAL | Domain pack 02: Quality Engineering | Domain pack requires qualified expert review (B5); functional exercise independently verified (round 12). |
| P1-G-05 | BLOCKED_EXTERNAL | Domain pack 03: Data & BI | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-06 | BLOCKED_EXTERNAL | Domain pack 04: DevOps & Security | Domain pack requires qualified expert review (B5); functional exercise independently verified (round 12). |
| P1-G-07 | BLOCKED_EXTERNAL | Domain pack 05: Product Management | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-08 | BLOCKED_EXTERNAL | Domain pack 06: Marketing & Growth | Domain pack requires qualified expert review (B5); functional exercise independently verified (round 12). |
| P1-G-09 | BLOCKED_EXTERNAL | Domain pack 07: Documents & Research | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-10 | BLOCKED_EXTERNAL | Domain pack 08: Design & Creative | Domain pack requires qualified expert review (B5); functional exercise independently verified (round 12). |
| P1-G-11 | BLOCKED_EXTERNAL | Domain pack 09: Business & Finance | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-12 | BLOCKED_EXTERNAL | Domain pack 10: Customer Success | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-13 | BLOCKED_EXTERNAL | Domain pack 11: Operations | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-14 | BLOCKED_EXTERNAL | Domain pack 12: AI & Learning | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-G-16 | BLOCKED_EXTERNAL | Communication & Editorial Quality cross-domain skill: clarity/audience while preserving fa | Domain pack requires qualified expert review (B5); functional offline evidence exists, review cannot be simulated. |
| P1-H-04 | BLOCKED_EXTERNAL | DOCX/PPTX validation: rendering/layout, missing text, page/slide dimensions, citations | DOCX/PPTX page/slide rendering cannot be verified without an operator-approved pinned renderer; structural/text/citation checks are implemented and tested. |
| P1-H-08 | BLOCKED_EXTERNAL | Independent checks of generated fixtures; no external service receives confidential input  | Independent review of the generated artifact fixtures and egress checks has not run. |
| P1-H-09 | BLOCKED_EXTERNAL | Expand existing Playwright capability; compare playwright-mcp, Playwright CLI/skills, dire | playwright-mcp comparison needs installing and running a pinned third-party MCP server; blocked until isolation exists (direct Playwright fallback is done). |
| P1-H-10 | BLOCKED_EXTERNAL | Browser evidence: screenshots, console/network error checks, multi-browser, responsive sce | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: independent review of the browser evidence artifacts. AI-assisted CI-evidence veri |
| P1-H-13 | BLOCKED_EXTERNAL | Benchmark CLI vs MCP on identical tasks for correctness, tokens, tool calls, time | CLI vs MCP browser benchmark needs the playwright-mcp pilot (B1) and live model runs; not authorized. |
| P1-I-08 | BLOCKED_EXTERNAL | Re-check official sources/licenses/versions before adoption; pilot only after intake + rea | Pilot only after intake plus a real compatibility test; the compatibility tests need the pilots (B1). Dated intake reports already exist. |
| P1-K-02 | BLOCKED_EXTERNAL | Verified native Claude Code integration (skills, commands, hooks, tool policy, delegation, | Native Claude Code PASS evidence needs a real live session (paid usage); only config-surface evidence (PARTIAL) exists. |
| P1-K-03 | BLOCKED_EXTERNAL | Verified native OpenAI Codex integration | Native Codex PASS evidence needs a real live session (paid usage); only config-surface evidence (PARTIAL) exists. |
| P1-K-04 | BLOCKED_EXTERNAL | At least one other harness natively verified for public launch | Third native harness cannot be verified: no supported third harness is installed/authorized. |
| P1-L-11 | BLOCKED_EXTERNAL | Real browser tests of Mission Control | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: independent review of the browser evidence. AI-assisted CI-evidence verification ( |
| P1-O-04 | BLOCKED_EXTERNAL | Owner licence decision for public release | Requires explicit owner legal decision; must not be selected unilaterally. |
| P1-O-06 | BLOCKED_EXTERNAL | Reproducible packaging; clean install/uninstall on isolated Windows and Linux; `shabi doct | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: independent review of both evidence artifacts and linking them at the candidate SH |
| P1-O-09 | BLOCKED_EXTERNAL | Public launch acceptance: independent privacy/security/license review, reproducible quicks | Public launch acceptance needs an independent privacy/security/licence review and three verified harnesses; neither exists. |
| P1-O-10 | BLOCKED_EXTERNAL | No publication, public package listing, branding use, visibility change without explicit p | Public publication/visibility change needs separate explicit authorization. |
| P1-Q-03 | BLOCKED_EXTERNAL | Bounded live A/B (>=3 repeats per selected workload/variant) with same base/task/evidence/ | Bounded live A/B (>=3 repeats) needs live model sessions that consume paid quota; not authorized. |
| P1-Q-05 | BLOCKED_EXTERNAL | Measure product targets: quickstart <=5 min, install >=95%, task success >=95%, >=20% toke | Live-measured product targets (task success, token reduction, 3 harnesses) need live runs; not authorized. |
| P1-R-05 | BLOCKED_EXTERNAL | Full-diff review for unrelated/sensitive changes; focused PR; push authorized branch only; | Full-diff review of the release-candidate SHA by a reviewer other than the implementer has not happened. |
| P1-R-06 | BLOCKED_EXTERNAL | Independent code review, security review and QA by separate real reviewers of the release- | Candidate-SHA code, security and QA reviews by three distinct real reviewers have not run (slice reviews only). |
| P1-R-07 | BLOCKED_EXTERNAL | Merge only if authorized and all mandatory checks green | Mandatory scope unmet; requires explicit merge authorization. |
| P1-R-08 | BLOCKED_EXTERNAL | Immutable tag/release for actual version; verify post-merge commit, artifacts, clean insta | Depends on merge; tag/release needs explicit authorization. |
| P1-R-10 | BLOCKED_EXTERNAL | Public visibility/package publishing only with separate permission | Separate explicit permission required for public visibility/package publishing. |
| P2-4.7-02 | BLOCKED_EXTERNAL | Where available verify checksum/signature/provenance/SBOM/release source/licence; no commi | [B1] No pinned tool carries a recorded digest/signature verification result: verification needs the real artifacts (installer/pilot) which require infrastructur |
| P2-7-01 | BLOCKED_EXTERNAL | MCP intake workflow evaluating provenance, version, transport, tools, schemas, collisions, | [B1] MCP introspection of a real server requires installing/starting third-party MCP servers (owner-approved isolated pilot). |
| P2-7-03 | BLOCKED_EXTERNAL | Conformance evidence attached to intake reports | A real MCP server conformance run needs executing the pinned official Inspector and a local MCP server; blocked until isolation exists. |
| P2-8.1-01 | BLOCKED_EXTERNAL | Codebase Memory MCP: PILOT, local, exact pinned version, read-only from Shabi view, no con | Codebase Memory exact-pin pilot install and installer inspection needs running third-party code; blocked until isolation exists. |
| P2-8.1-02 | BLOCKED_EXTERNAL | Health/version command and uninstall/rollback documentation | Verified uninstall and real health/version output need a pinned live install (B1); the docs and the doctor-parser test on a SAMPLE fixture (not a live capture)  |
| P2-8.1-03 | BLOCKED_EXTERNAL | Windows validation mandatory; C#, TypeScript and Python validation mandatory | Index+query on C#, TypeScript and Python fixtures on Windows needs the Codebase Memory pilot (B1). |
| P2-8.2-01 | BLOCKED_EXTERNAL | Serena PILOT with read_only=true default | Serena pilot with read_only=true needs running third-party code and a forbidden-edit attempt; blocked until isolation exists. |
| P2-8.2-02 | BLOCKED_EXTERNAL | Windows C# pilot: current recommended C# backend, short SERENA_HOME workaround if still ap | Windows C# startup and repeat-session indexing needs the Serena pilot (B1) and current Serena docs at pilot time. |
| P2-8.4-01 | BLOCKED_EXTERNAL | Repomix as utility/pilot for one-shot packaging; output not persistent truth; security sca | Repomix packaging run needs executing third-party code; blocked until isolation exists. |
| P2-11-03 | BLOCKED_EXTERNAL | Compare BASELINE, CBM, SERENA, ROUTED and optional GRAFT variants | All variants (BASELINE, CBM, SERENA, ROUTED) executed on identical tasks needs the CBM and Serena pilots (B1). |
| P2-12.1-01 | BLOCKED_EXTERNAL | Headroom pilot pre-checks: supported version, advisories incl. CCR exposure patched, pin,  | Headroom pre-checks include installing a pinned build; blocked until isolation exists. |
| P2-12.1-02 | BLOCKED_EXTERNAL | Headroom configured: loopback only, telemetry/beacon off, learning off, no writes to AGENT | Headroom configured pilot requires running it; blocked until isolation exists. |
| P2-13-02 | BLOCKED_EXTERNAL | Measure actual token reduction; reject compressor for data class that loses correctness | Measured per-class token reduction/correctness needs the Headroom pilot (P2-12.1-02, B1); offline built-in compressors are covered under P2-13-01. |
| P2-17-01 | BLOCKED_EXTERNAL | LiteLLM EXPERIMENTAL/PILOT, not mandatory; versions 1.82.7/1.82.8 prohibited; advisories r | [B3] A real LiteLLM digest pin plus signature verification needs a pilot with gateway credentials/spend decisions; versions 1.82.7/1.82.8 stay prohibited. |
| P2-17-02 | BLOCKED_EXTERNAL | LiteLLM default pilot isolated: local, non-sensitive, approved provider, no public proxy,  | LiteLLM isolated pilot needs isolation, an approved provider and spend authorization. |
| P2-29-02 | BLOCKED_EXTERNAL | Fingerprint from real tool introspection (tool schema/names at runtime), not only definiti | A live tools/list hash needs a real MCP server run (P2-7-03, B1). |
| P2-32-01 | BLOCKED_EXTERNAL | Windows first-class validation: PowerShell, quoting with spaces, Unicode/Hebrew console, s | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: read that step in the next CI run, then independent review. AI-assisted CI-evidenc |
| P2-32-02 | BLOCKED_EXTERNAL | Windows validation of Serena C# startup and Codebase Memory install/query | Windows validation of Serena C# startup and Codebase Memory install/query needs both pilots (B1). |
| P2-33-01 | BLOCKED_EXTERNAL | Codebase Memory pilot test: install, version, index, reindex, query, watch/update, shutdow | Codebase Memory pilot requires installing and running a third-party binary; blocked until isolation exists. |
| P2-34-01 | BLOCKED_EXTERNAL | Serena pilot test: install, activation, read_only, symbol search, references, implementati | Serena pilot requires installing and running third-party code with a language server; blocked until isolation exists. |
| P2-35-01 | BLOCKED_EXTERNAL | Headroom pilot test: loopback, telemetry off, learning off, memory behaviour, lossless, CC | Headroom pilot requires running third-party code with a default-on telemetry beacon; blocked until isolation exists. |
| P2-36-01 | BLOCKED_EXTERNAL | Model gateway pilot test (synthetic data): requested vs actual model, fallback, timeout, r | Model gateway pilot needs credentials, spend authorization and isolation. |
| P2-38-01 | BLOCKED_EXTERNAL | Test layers (schema, registry integrity, negatives, routing matrix, migration, broker, tru | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: independent review of TEST_LAYERS.md against the CI run. AI-assisted CI-evidence v |
| P2-39-02 | BLOCKED_EXTERNAL | Independent Senior QA executes adversarial pass on release candidate | An independent Senior QA adversarial pass on the release candidate has not been run. |
| P2-40-01 | BLOCKED_EXTERNAL | Performance evaluation: index time, query latency, memory/disk footprint, startup cost, to | Index time, latency, footprint and background cost need the pilot tools running; blocked until isolation exists. |
| P2-44-01 | BLOCKED_EXTERNAL | CI keeps Ubuntu+Windows, adds deterministic suites, no floating external packages; live th | Exact-head CI cannot run on hosted runners until Actions billing is restored (see docs/release/v0.4.0/BLOCKED_EXTERNAL.md B6). |
| P2-44-02 | BLOCKED_EXTERNAL | Final pilot approval requires an actual live compatibility run against the pinned tool | Final pilot approval requires an actual live compatibility run against the pinned tool; blocked until isolation exists. |
| P2-45-01 | BLOCKED_EXTERNAL | Independent Application Security review checklist (16 items: secrets, installer, auto-acce | Independent Application Security review of the candidate SHA (16-item checklist) has not run (slice reviews only). |
| P2-46-01 | BLOCKED_EXTERNAL | Independent Senior Code Review of generic-vs-vendor design, duplication, config-driven, sc | Independent Senior Code Review of the candidate SHA has not run (slice reviews only). |
| P2-47-01 | BLOCKED_EXTERNAL | Independent Release Quality Gate issues exactly one verdict (GO/GO WITH MONITORING/FIX BEF | The independent Release Quality Gate has not run against the candidate SHA; the last verdict (at 8c89627) was CANNOT CONFIRM. |
| P2-48-01 | BLOCKED_EXTERNAL | Release after gates: merge via PR, verify merge SHA, immutable tag v0.4.0, GitHub Release, | Depends on gates and explicit merge/tag authorization; PR merge alone is not release success. |
| P2-50-01 | BLOCKED_EXTERNAL | Definition of Done: all 20 conditions met (governed tools, explicit trust, policy eligibil | Definition of Done needs the independent gate and owner sign-off over all 20 conditions; terminal item. |
| W0-R1-C9 | BLOCKED_EXTERNAL | Round1 code#9: no real VERIFIED tool in registry; positive select-through-build_plan path  | A real tool must reach VERIFIED through a live pilot (P2-33/34), which needs isolation. |
| W0-R3-S1 | BLOCKED_EXTERNAL | Round3 S1: skill-hub detection heuristic, English-weighted, per-line; multi-line/encoded p | [B1] Isolation backend (container engine or WSL2): no Docker, Podman or WSL on the validation host. |
| W0-R3-Q | BLOCKED_EXTERNAL | Round3 Q2-Q4, Q10-Q11 (OPEN): unkilled defence-in-depth guards, Windows symlink tests skip | [B5] Hosted CI now runs (the earlier billing blocker is resolved). Remaining: read the named step in the next CI run; independent acceptance of the survivor jus |
| W0-RE-REVIEW | BLOCKED_EXTERNAL | Re-review of all fixes from rounds 1-3 (none re-reviewed by a reviewer) | A distinct reviewer has not re-run bypass attempts against the W0 governance/plan fixes (rounds 4 and 5/5b re-reviewed only W1/W5 execution, skill hub, hooks an |

## Phase exit proofs

Phase graph from the specification (section C). A recorded exit proof is evidence that exists; it is NOT a verdict: a phase is complete only when its open requirements reach `IMPLEMENTED_AND_VERIFIED`.

| Phase | Mandatory outcome | Exit proof | Workstreams | Open requirements | Evidence paths |
|---|---|---|---|---|---|
| 0 | Repository reality, threat model, baseline, traceability, safe branch | Baseline captured | W0 | 6 | `docs/release/v0.4.0/PHASE0_BASELINE.md`, `docs/release/v0.4.0/evidence/baseline-pre-change.json`, `docs/release/v0.4.0/PR3_RECONCILIATION.md` |
| 1 | Core contracts, portable skill/plugin intake, policies, project adapter, onboarding | Schema, backward compatibility and fail-closed tests | W5 | 2 | `tests/test_schema.py`, `tests/test_skillhub.py`, `tests/test_skillhub_store.py`, `tests/test_w3_onboarding.py` |
| 2 | Engineering execution: TDD, plan execution, hooks, worktrees, review, recovery | Adversarial gate tests and native harness pilot | W1, W2 | 5 | `tests/test_engineering_hooks.py`, `tests/test_execution_e2e.py`, `tests/native/claude/evidence.yaml` |
| 3 | Tool broker, codebase intelligence, model gateway, context/token optimization | Pinned intake, measured A/B, negative tests | W4 | 27 | `tests/test_governance.py`, `tests/test_benchmark.py`, `docs/release/v0.4.0/evidence/benchmark-baseline.json` |
| 4 | Factory, Domain Packs, Artifact Engine, browser and business capabilities | Validated packages and end-to-end examples | W6, W7 | 20 | `tests/test_packs.py`, `tests/test_agent_factory.py`, `tests/test_artifacts_engine.py` |
| 5 | Runtime observability, Mission Control, Capability Radar | Real event ingestion, privacy and cross-project isolation | W8, W9 | 1 | `tests/test_mission_control.py`, `tests/test_radar.py`, `docs/release/v0.4.0/evidence/mission-control-browser.json` |
| 6 | Public-product readiness, packaging, docs, cross-harness compatibility | Clean install, usability, security/license checks | W3, W10 | 13 | `tests/test_clean_install.py`, `docs/release/v0.4.0/evidence/clean-install-windows.json`, `tests/test_readiness.py` |
| 7 | Integrated regression, independent review, QA, exact-head CI, release | Evidence-bound GO and post-release verification | W11 | 13 | `tests/test_release_gate.py`, `tests/test_final_report.py`, `docs/release/v0.4.0/RELEASE_RECORD.md` |

## Requirements by workstream

### W0 Reconciliation and security closure

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-A-03 | P1:A | No hard-coded vendor routing, no parallel orchestrator/memory/registry | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 6 |
| P1-A-04 | P1:A | Precedence order honoured and requirement traceability matrix maintained for every Part I and Part II section | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-A-06 | P1:A | Optional candidates are honestly disclosed and cannot be routed by default | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P1-A1-01 | P1:A1 | Continuous execution loop without routine confirmation pauses (backlog-driven) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-B-01 | P1:B | Phase 0: fetch remote, verify identity/default branch/SHA/version/branches/PRs/tags/CI/dirty state/harness ver | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 2 |
| P1-B-02 | P1:B | Reconcile with newer main / PR #3 overlapping v0.4.0 work; choose compatible version; never move a tag | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-B-03 | P1:B | Capture baseline validation, test counts, CI, known failures separately | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 1 |
| P1-B-05 | P1:B | Scoped branch, ADR on architecture and current gap matrix | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-B-06 | P1:B | Machine-readable release plan (stable IDs, dependencies, risk, owner, reviewer, acceptance, evidence, status), | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-B-07 | P1:B | Runtime/private state user-local and ignored; scoped commits; resumable state using existing mechanisms | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 3 |
| P1-C-01 | P1:C | Phase graph 0-7 executed in dependency order with recorded exit proof per phase | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-C-03 | P1:C | Preserve existing CLI and user data; existing tests stay green | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_1 | 2 |
| P1-D1-07 | P1:D1 | Plan actors authenticated and evidence refs verified (not caller-asserted) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 5 |
| P1-I-01 | P1:I | Implement all Part II requirements once, linked to Part I IDs | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_15 | 1 |
| P2-0-01 | P2:0 | Fetch/inspect target repo state: remote, branch, tree, VERSION/pyproject, PRs, tags, CI, registries, validatio | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_15 | 1 |
| P2-0-02 | P2:0 | Determine whether newer work already implements part of the spec; no duplicated functionality | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P2-1-01 | P2:1 | Use the central platform itself (conductor, classification, evidence) while building it | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P2-1-02 | P2:1 | Preserve architecture invariants (registries are runtime, project adapter, central capabilities, evidence, run | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-1-03 | P2:1 | Adding/removing a third-party tool needs only registry/config changes, no vendor if/elif in Python | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 6 |
| P2-2-01 | P2:2 | Expert execution graph involves the listed roles at minimum (Product..FlowProof) using minimum competent team | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P2-4-01 | P2:4 | Implement and document the invariants 4.1-4.7 | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 3 |
| P2-4.2-01 | P2:4.2 | Formal precedence contract (8 levels) with conflicts surfaced not merged | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 3 |
| P2-4.2-02 | P2:4.2 | Third-party memories (Serena, claude-mem, Headroom learning) never override source/adapter/registries/checkpoi | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P2-4.3-01 | P2:4.3 | Least capability: smallest relevant set (~3-5 immediate) by task, risk, project policy, data class, action, tr | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P2-4.6-01 | P2:4.6 | Six-level data classification with unknown-provider fail-closed | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 3 |
| P2-4.7-01 | P2:4.7 | No unpinned execution (floating-latest tags, unpinned-npx-exec, unpinned pip, floating docker, unverified inst | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P2-5-01 | P2:5 | Schema-validated Tool Definition with governance fields (id..verification_commands) extending tools/registry.y | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 4 |
| P2-5-02 | P2:5 | Unknown security-critical values mean DENY (fail closed) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P2-6-01 | P2:6 | Trust tiers CORE/VERIFIED/PILOT/EXPERIMENTAL/BLOCKED enforced; PILOT only on opt-in; BLOCKED never selected | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P2-6-02 | P2:6 | Trust not permanent: version change invalidates verification; registry listing != trust | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P2-16-01 | P2:16 | Corporate defaults: external free models, cookie providers, unknown provider, external code egress, auto cross | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 3 |
| P2-21-01 | P2:21 | claude-mem/Grok Mem documented as external-memory default disabled, canonical=false, project-isolated, import  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P2-23-01 | P2:23 | GitNexus not a default corporate capability: license_restriction and commercial_use_not_approved recorded; wor | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P2-24-01 | P2:24 | Policies cover tool governance, MCP security, permission boundaries, provenance/supply chain, precedence, comp | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P2-26-01 | P2:26 | Generic Tool Broker: receives candidates, reads project policy and trust, rejects disallowed, splits immediate | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 2 |
| P2-26-02 | P2:26 | Broker honours per-tool permissions for CORE tools and carries ALLOW_READ_ONLY across the plan boundary | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P2-27-01 | P2:27 | Tool discovery/deferred loading: available/eligible/selected/deferred/denied per tool; explain command shows w | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 3 |
| P2-28-01 | P2:28 | Security scanner detects floating versions, floating-latest tags, unpinned-npx-exec, unverified install URLs,  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-28-02 | P2:28 | Where regex cannot enforce, use schema/runtime validation or mark NOT_VERIFIED (no regex theater) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-29-01 | P2:29 | Tool fingerprint (version, digest, schema, names, permissions, source...) and STALE verification on drift | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P2-38-01 | P2:38 | Test layers (schema, registry integrity, negatives, routing matrix, migration, broker, trust, permission, data | BLOCKED_EXTERNAL | NONE | 10 |
| P2-38-02 | P2:38 | Existing tests remain green and none deleted/weakened | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P2-39-01 | P2:39 | Adversarial QA suite (22 cases: malicious MCP description, shadowing, schema change, unpinned, fake checksum,  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 6 |
| W0-R1-S6 | W0:REVIEW | Round1 sec#6: CORE tools grandfathered NOT_VERIFIED (19 pre-existing tools) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| W0-R1-S9 | W0:REVIEW | Round1 sec#9 / code#4 / Round2 #12: installed_version not supplied at plan time (prohibited-version check only | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| W0-R1-S12 | W0:REVIEW | Round1 sec#12: ALLOW_READ_ONLY lost at plan boundary (only in tool_decisions) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| W0-R1-S14 | W0:REVIEW | Round1 sec#14: scanner misses download-and-pipe-to-interpreter, PowerShell iex of a remote download, Dockerfil | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| W0-R1-PLAN | W0:REVIEW | Round1: `shabi plan` does not run schema validation on tool manifests | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| W0-R1-C9 | W0:REVIEW | Round1 code#9: no real VERIFIED tool in registry; positive select-through-build_plan path uses synthetic tools | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_1 | 0 |
| W0-R2-3 | W0:REVIEW | Round2 #3: CORE tools still accept `unknown` values and skip pinned-version rule | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| W0-R2-4 | W0:REVIEW | Round2 #4 (OPEN): broker ignores `permissions` block for 19 CORE tools; allow_write is project-wide not per-to | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| W0-R2-8 | W0:REVIEW | Round2 #8: policy functions (resolve_claims, compression_decision, model_policy_decision) have no production c | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| W0-R2-9 | W0:REVIEW | Round2 #9 (OPEN): `context7` vendor branch in routing.py | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| W0-R2-11 | W0:REVIEW | Round2 #11: migrate temp-file cleanup on failure OPEN | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| W0-R3-S1 | W0:REVIEW | Round3 S1: skill-hub detection heuristic, English-weighted, per-line; multi-line/encoded payloads evade | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 2 |
| W0-R3-S2 | W0:REVIEW | Round3 S2: FAST confusables defence partial; non-English keyword lists limited | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| W0-R3-S4 | W0:REVIEW | Round3 S4: plan actors are caller-asserted; evidence `ref` not verified | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 6 |
| W0-R3-S5 | W0:REVIEW | Round3 S5-S7: lexical path check, git in untrusted repo, os.link->os.replace fallback TOCTOU (OPEN) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| W0-R3-Q | W0:REVIEW | Round3 Q2-Q4, Q10-Q11 (OPEN): unkilled defence-in-depth guards, Windows symlink tests skip, brittle CLI test p | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 4 |
| W0-R3-Q13 | W0:REVIEW | Round3 Q13 (OPEN): harness ids hardcoded in readiness.py | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| W0-RE-REVIEW | W0:REVIEW | Re-review of all fixes from rounds 1-3 (none re-reviewed by a reviewer) | BLOCKED_EXTERNAL | NONE | 0 |
| W0-REC-01 | W0:REVIEW | Reconcile PR #3 overlapping v0.4.0 work with this branch (gate blocker) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |

### W1 Real execution runtime

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-A1-03 | P1:A1 | Failed check triggers diagnosis, bounded retry; after two failures escalate or change approach | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 3 |
| P1-D1-04 | P1:D1 | Persist structured per-task plan (deps, acceptance, allowed paths/resources, test refs, expected evidence, own | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-D1-05 | P1:D1 | Validate plan against scope, capability availability, budgets and project policy before executing | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 4 |
| P1-D1-06 | P1:D1 | Resumable atomic state transitions with cancellation, bounded retries, interrupted-run recovery and stale-revi | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D1-08 | P1:D1 | `shabi run` performs real harness-aware execution; reports PLAN_ONLY/NOT_CONNECTED when no provider; never sim | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 14 |
| P1-D1-09 | P1:D1 | Read-only investigation separated from edit phase in plans | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 7 |

### W2 Superpowers engineering layer (TDD/debug/subagents/review/worktrees/hooks)

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-A1-02 | P1:A1 | Parallel work only when independent, affordable and isolated; default max 2 implementers | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-A1-04 | P1:A1 | Respect sandbox/credential/approval/network/branch policies; no force push, destructive reset, public publicat | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 9 |
| P1-A1-05 | P1:A1 | Never claim independent review unless a distinct reviewer actually executed it | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-D-01 | P1:D | Evaluate all 15 obra/superpowers skills; adopt/extend/replace/reject with provenance | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-D-02 | P1:D | No second conductor, no auto-injected conflicting prompts, no upstream destructive rules adopted | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P1-D1-01 | P1:D1 | Registry-driven FAST/STANDARD/DEEP/CRITICAL profiles from risk, complexity and project constraints | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-D1-02 | P1:D1 | CRITICAL protects payments/billing/security/production/sensitive/migrations; unknown risk fails safe; explicit | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-D1-03 | P1:D1 | Documented override rules; ambiguous and adversarial classification tests; no universal brainstorming gate for | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-D2-01 | P1:D2 | Configurable RED-GREEN-REFACTOR evidence contract schema bound to test identity, base/target SHA, command, exi | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D2-02 | P1:D2 | Producer that runs the test against pre-fix code and proves it fails for the intended reason (not missing depe | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 8 |
| P1-D2-03 | P1:D2 | Reject fabricated RED, unrelated failures, weakened/removed assertions, skipped-as-pass, post-fix-only evidenc | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P1-D2-04 | P1:D2 | Characterization/contract path for legacy untestable areas and reasoned approved exceptions; bypass tests; no  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 4 |
| P1-D3-01 | P1:D3 | Root-cause skill strengthened: reproduce/trace, hypothesis/falsification, layer evidence, impact scope, regres | BLOCKED_EXTERNAL | NONE | 4 |
| P1-D3-02 | P1:D3 | Scoped worker briefs (acceptance, sources, permitted paths, required evidence); native delegation with truthfu | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-D3-03 | P1:D3 | Separate spec reviewer, then code-quality reviewer, then independent QA; role consolidation only per policy; n | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D3-04 | P1:D3 | Review feedback triaged (resolved/rejected with rationale); changes invalidate affected proofs; bounded re-rev | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D3-05 | P1:D3 | Final integrator reviews cross-task interactions | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-D3-06 | P1:D3 | Task decomposition and planning extended (not duplicated) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D4-01 | P1:D4 | Worktree manager: unique branch/worktree IDs, verify base SHA and clean state, ownership/path/task manifest, b | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-D4-02 | P1:D4 | Detect overlapping edits, shared build artifacts, ports, databases; serialize conflicting changes | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-D4-03 | P1:D4 | Protect user worktrees/untracked/ignored paths; remove only tool-owned clean worktrees, never recursive arbitr | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-D4-04 | P1:D4 | Cancellation/crash recovery from manifests; unmerged work retained | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-D4-05 | P1:D4 | Cross-platform worktree tests: Windows Git Bash and Linux, spaces, symlinks/junctions, concurrent starts, stal | BLOCKED_EXTERNAL | NONE | 1 |
| P1-D4-06 | P1:D4 | Prefer harness-native worktree mechanism via adapter when safe | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 5 |
| P1-D5-01 | P1:D5 | Confirm current dispatcher behaviour of adapter registry (mappings vs real dispatcher) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D5-02 | P1:D5 | Generic signed/validated local event intake | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P1-D5-03 | P1:D5 | Native hook dispatch for supported Claude/Codex versions (session/turn start, pre/post tool, failure, compacti | BLOCKED_EXTERNAL | NONE | 4 |
| P1-D5-04 | P1:D5 | Hooks minimal, bounded, deterministic, idempotent, project-scoped, redact secrets, no unsafe shell interpolati | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-D5-05 | P1:D5 | Preserve user settings; owned artifacts only; preview/apply/uninstall, backups, rollback, conflict detection | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-D5-06 | P1:D5 | Distinguish ENFORCED/INSTRUCTION_BACKED/PARTIAL/UNSUPPORTED/NOT_CONNECTED; no false blocking guarantee | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-D5-07 | P1:D5 | Critical mandatory gates fail closed when evidence is absent | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 12 |
| P1-D5-08 | P1:D5 | Native-session and negative hook tests (unsupported events, duplicates, invalid payloads, untrusted projects,  | BLOCKED_EXTERNAL | NONE | 3 |

### W3 Init/doctor/run, harness interoperability, clean install

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-A-01 | P1:A | Value from first task without hand-configuring dozens of tools; core useful offline and without paid services | BLOCKED_EXTERNAL | NONE | 2 |
| P1-A-02 | P1:A | Single canonical platform; consumer repos hold only a small project adapter | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-J-01 | P1:J | `shabi init` detects stack/languages/manifests/test+CI tooling/DBs/harnesses/layout without exposing credentia | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-J-02 | P1:J | Generate minimal versioned `.shabi/project.yaml` with detected facts, conservative defaults, risk/privacy prof | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-J-03 | P1:J | Existing users migrate without loss; backup/recovery and schema migration tested | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-J-04 | P1:J | `shabi doctor` and single-task `shabi run` entry (verify existing commands first) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-J-05 | P1:J | Quickstart works in fresh toy repo and existing repo; guided non-coder path; manual CLI for advanced | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P1-J-06 | P1:J | English-first README/help with Hebrew-compatible input/output (RTL where UI) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 1 |
| P1-K-01 | P1:K | Capability matrix for Claude Code, Codex, Copilot, Cursor, Gemini CLI, OpenCode, Windsurf, Generic export | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 6 |
| P1-K-02 | P1:K | Verified native Claude Code integration (skills, commands, hooks, tool policy, delegation, state, resume) | BLOCKED_EXTERNAL | NONE | 8 |
| P1-K-03 | P1:K | Verified native OpenAI Codex integration | BLOCKED_EXTERNAL | NONE | 8 |
| P1-K-04 | P1:K | At least one other harness natively verified for public launch | BLOCKED_EXTERNAL | NONE | 3 |
| P1-K-05 | P1:K | Adapter contracts and generated owned artifacts; no vendor-specific routing in core; contract fixtures for all | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P1-K-06 | P1:K | Idempotent sync, conflicts, unsupported-feature messages, uninstall, host trust, preservation of user-managed  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P1-K-07 | P1:K | No native claim based only on Markdown export; fallback PLAN_ONLY/export/manual | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-K-08 | P1:K | Recheck current Codex and Claude docs; avoid obsolete flags; Git Bash instructions on Windows | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 2 |
| P2-25-01 | P2:25 | Project adapter schema v3 with tool_policy/context/model_routing/data fields; v1/v2 validate or migrate determ | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_2 | 3 |
| P2-30-01 | P2:30 | `shabi doctor` reports INSTALLED/NOT INSTALLED/NOT REQUIRED/DISABLED BY PROJECT/BLOCKED BY POLICY/VERSION MISM | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-31-01 | P2:31 | Commands for tool intake/audit, codebase benchmark, token report, tool explanation, capability scout reuse com | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-32-01 | P2:32 | Windows first-class validation: PowerShell, quoting with spaces, Unicode/Hebrew console, short/long paths, pro | BLOCKED_EXTERNAL | NONE | 2 |

### W4 Context intelligence, token efficiency, pilots and benchmarks of external tools

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-A-05 | P1:A | Do not confuse an adapter interface with a verified external integration | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-I-02 | P1:I | Progressive disclosure and shared versioned evidence references instead of copying repos/diffs/logs per agent | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 3 |
| P1-I-03 | P1:I | Enforce task-level scope and token/time/cost budgets across tools and delegated agents | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 2 |
| P1-I-04 | P1:I | Critical evidence uncompressed and verifiable; third-party memory never canonical; external graph results sour | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 3 |
| P1-I-05 | P1:I | Tool introspection never executes arbitrary tools; untrusted data never grants permissions | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 7 |
| P1-I-06 | P1:I | Metrics distinguish provider-reported input, cached input, output/reasoning (no double count), tool cost, esti | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-I-07 | P1:I | No silent purchases or provider switching; offline core works; providers pluggable | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 1 |
| P1-I-08 | P1:I | Re-check official sources/licenses/versions before adoption; pilot only after intake + real compatibility test | BLOCKED_EXTERNAL | NONE | 0 |
| P2-3-01 | P2:3 | Governed capability layer: discover, classify, validate, permission-control, pin, eligibility, selective loadi | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 4 |
| P2-3-02 | P2:3 | External tools are evidence providers, never automatically authoritative | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P2-4.1-01 | P2:4.1 | Measure before optimize: no vendor token-saving claims; local before/after on same task, repo state, acceptanc | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-4.3-02 | P2:4.3 | Deferred/discoverable capability selection where practical | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P2-4.4-01 | P2:4.4 | Code intelligence read-only by default; write only for implementation tasks where project policy permits | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P2-4.5-01 | P2:4.5 | Source verification of graph/index/memory claims before consequential conclusions; mandatory for high-risk | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 1 |
| P2-4.7-02 | P2:4.7 | Where available verify checksum/signature/provenance/SBOM/release source/licence; no committed credentials | BLOCKED_EXTERNAL | NONE | 2 |
| P2-7-01 | P2:7 | MCP intake workflow evaluating provenance, version, transport, tools, schemas, collisions, shadowing, FS, netw | BLOCKED_EXTERNAL | NONE | 3 |
| P2-7-02 | P2:7 | Official MCP Inspector (or approved equivalent) integrated as governed capability; exact pinned version; no un | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P2-7-03 | P2:7 | Conformance evidence attached to intake reports | BLOCKED_EXTERNAL | NONE | 0 |
| P2-7-04 | P2:7 | Detect/document protocol compatibility; re-check current MCP spec (research baseline 2026-07-28) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P2-8-01 | P2:8 | Provider-neutral `codebase-intelligence` capability with provider adapters; conductor chooses by task | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P2-8.1-01 | P2:8.1 | Codebase Memory MCP: PILOT, local, exact pinned version, read-only from Shabi view, no config mutation, integr | BLOCKED_EXTERNAL | NONE | 0 |
| P2-8.1-02 | P2:8.1 | Health/version command and uninstall/rollback documentation | BLOCKED_EXTERNAL | NONE | 3 |
| P2-8.1-03 | P2:8.1 | Windows validation mandatory; C#, TypeScript and Python validation mandatory | BLOCKED_EXTERNAL | NONE | 0 |
| P2-8.1-04 | P2:8.1 | Graph relationships source-verified for release-impacting conclusions | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P2-8.2-01 | P2:8.2 | Serena PILOT with read_only=true default | BLOCKED_EXTERNAL | NONE | 0 |
| P2-8.2-02 | P2:8.2 | Windows C# pilot: current recommended C# backend, short SERENA_HOME workaround if still applicable, startup an | BLOCKED_EXTERNAL | NONE | 0 |
| P2-8.2-03 | P2:8.2 | Serena memory NON-CANONICAL: disabled, isolated or ranked below Shabi context | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P2-8.3-01 | P2:8.3 | Graft EXPERIMENTAL, outside normal routing; structural/local mode benchmarked first | CANDIDATE_DISABLED | INDEPENDENT_ROUND_2 | 2 |
| P2-8.3-02 | P2:8.3 | Graft deep/provider-assisted mode forbidden for confidential repos unless provider allowed; MCP conformance re | CANDIDATE_DISABLED | NONE | 2 |
| P2-8.4-01 | P2:8.4 | Repomix as utility/pilot for one-shot packaging; output not persistent truth; security scan enabled | BLOCKED_EXTERNAL | NONE | 0 |
| P2-9-01 | P2:9 | Task tags (codebase-investigation, impact-analysis, symbol-navigation, repository-orientation, cross-layer-tra | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P2-9-02 | P2:9 | Routing: orientation/broad impact -> graph provider, exact symbol -> symbol provider, semantic edit -> symbol  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 1 |
| P2-9-03 | P2:9 | Never auto-load Codebase Memory + Serena + Graft together | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P2-10-01 | P2:10 | Provider-neutral `token-observability`: input, output, cache read/write, reasoning, per-tool context cost, rep | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P2-10-02 | P2:10 | No fabricated numbers; estimates labelled | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 7 |
| P2-10.1-01 | P2:10.1 | TokView EXPERIMENTAL adapter: localhost only, no prompt/response capture, local DB, bounded retention, no tele | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 3 |
| P2-11-01 | P2:11 | Benchmark codebase shapes: legacy C#/.NET, React/TypeScript, Python API, Shabi platform itself; sanitized fixt | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P2-11-02 | P2:11 | Eight task categories: locate feature, caller/callee, UI->service->DAL, change impact, root cause, symbol look | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 6 |
| P2-11-03 | P2:11 | Compare BASELINE, CBM, SERENA, ROUTED and optional GRAFT variants | BLOCKED_EXTERNAL | NONE | 4 |
| P2-11-04 | P2:11 | Record correctness, source files, symbols, call chain, unsupported claims, false edges, tool calls, files read | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-11-05 | P2:11 | Adoption criteria without gaming: no correctness regression, zero unsupported high-risk claims, no accepted fa | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P2-12-01 | P2:12 | Provider-neutral `context-compression` never silently altering authoritative evidence; explicit compression_po | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P2-12-02 | P2:12 | Bypass list: user instructions, policies, code under review, security/release evidence, financial/SQL/Mongo re | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P2-12.1-01 | P2:12.1 | Headroom pilot pre-checks: supported version, advisories incl. CCR exposure patched, pin, local security check | BLOCKED_EXTERNAL | NONE | 0 |
| P2-12.1-02 | P2:12.1 | Headroom configured: loopback only, telemetry/beacon off, learning off, no writes to AGENTS.md/CLAUDE.md, memo | BLOCKED_EXTERNAL | NONE | 0 |
| P2-13-01 | P2:13 | Exactness probes (11 classes: error code, SQL row count, SHA, path:line, failing test, HTTP status, duplicate  | PARTIAL | INDEPENDENT_ROUND_2 | 7 |
| P2-13-02 | P2:13 | Measure actual token reduction; reject compressor for data class that loses correctness | BLOCKED_EXTERNAL | NONE | 0 |
| P2-14-01 | P2:14 | Provider-neutral `model-gateway`: Shabi owns policy, classification, provider allowlist, model class, audit, a | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P2-14-02 | P2:14 | Model tiers economy/standard/high-reasoning/specialist selected by capability/risk/data; no model hard-coded t | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P2-15-01 | P2:15 | Policy evaluates project, task, risk, data class, provider, model, region, retention, training policy, tool ca | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P2-15-02 | P2:15 | High-risk tasks never silently fall back to weaker model; actual model/provider/fallback chain recorded or NOT | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P2-17-01 | P2:17 | LiteLLM EXPERIMENTAL/PILOT, not mandatory; versions 1.82.7/1.82.8 prohibited; advisories re-checked; immutable | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_2 | 4 |
| P2-17-02 | P2:17 | LiteLLM default pilot isolated: local, non-sensitive, approved provider, no public proxy, strong auth, minimal | BLOCKED_EXTERNAL | NONE | 1 |
| P2-18-01 | P2:18 | OmniRoute EXPERIMENTAL private/lab only; denies cookie providers, unknown-retention free providers, auto-routi | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P2-29-02 | P2:29 | Fingerprint from real tool introspection (tool schema/names at runtime), not only definition file | BLOCKED_EXTERNAL | NONE | 1 |
| P2-32-02 | P2:32 | Windows validation of Serena C# startup and Codebase Memory install/query | BLOCKED_EXTERNAL | NONE | 0 |
| P2-33-01 | P2:33 | Codebase Memory pilot test: install, version, index, reindex, query, watch/update, shutdown, cleanup, C#/TS/Py | BLOCKED_EXTERNAL | NONE | 0 |
| P2-34-01 | P2:34 | Serena pilot test: install, activation, read_only, symbol search, references, implementations, diagnostics, C# | BLOCKED_EXTERNAL | NONE | 0 |
| P2-35-01 | P2:35 | Headroom pilot test: loopback, telemetry off, learning off, memory behaviour, lossless, CCR if evaluated, retr | BLOCKED_EXTERNAL | NONE | 0 |
| P2-36-01 | P2:36 | Model gateway pilot test (synthetic data): requested vs actual model, fallback, timeout, rate limit, provider  | BLOCKED_EXTERNAL | NONE | 1 |
| P2-37-01 | P2:37 | External tool intake report standard artifact answering the 21 questions (what/why/overlap/source/licence/vers | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-37-02 | P2:37 | Intake reports for all 12 tools with live-verified facts (source, licence, version, integrity, advisories) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 13 |
| P2-40-01 | P2:40 | Performance evaluation: index time, query latency, memory/disk footprint, startup cost, token savings, tool-ca | BLOCKED_EXTERNAL | NONE | 0 |
| P2-44-02 | P2:44 | Final pilot approval requires an actual live compatibility run against the pinned tool | BLOCKED_EXTERNAL | NONE | 0 |

### W5 Skill/plugin hub

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-E-01 | P1:E | Governed skill/plugin lifecycle with persisted state: discover/import/preview/catalog/install/enable/disable/u | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-E-02 | P1:E | Support Agent Skills spec, upstream skill folders and plugin manifests via versioned converters; portable expo | BLOCKED_EXTERNAL | NONE | 5 |
| P1-E-03 | P1:E | Provenance record: repo/ref/SHA, checksum, SPDX license, author, harnesses, capabilities, risk, permissions, e | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-E-04 | P1:E | Static inspection AND sandboxed testing before activation | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 5 |
| P1-E-05 | P1:E | Quarantine of malformed, unknown-license, conflicting, traversal, symlink/zip-slip, prompt-injection, tool-sha | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-E-06 | P1:E | Discovery via curated sources/local imports with no remote code execution; no private data to upstream search; | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-E-07 | P1:E | Version pinning, diffs and impact display, revalidation on change, rollback | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-E-08 | P1:E | Deduplicate by semantic capability and content hash; namespaces/aliases/collision rules | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-E-09 | P1:E | Progressive disclosure: metadata first, body/references on demand; token cost measured | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-E-10 | P1:E | No automatic promotion; community signing/provenance verified when available, else labelled unsigned/unverifie | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P1-E-11 | P1:E | Local catalog CLI: catalog search, skill inspect/import/enable/disable/update, plugin inspect, intake, sync, a | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-E-12 | P1:E | Mission Control catalog view | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-E-13 | P1:E | Export portable manifests and evidence | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |

### W6 Agent factory, domain packs, editorial skill

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-F-01 | P1:F | NL requirement to validated draft agent/team/workflow bundle using existing specialists first; deterministic t | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-F-02 | P1:F | Requirement analysis covers purpose, IO, deps, risk, role separation, tools/permissions, budgets, skills, gate | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-F-03 | P1:F | Generate minimal agents; preview/diff, conflict and missing-capability reports | PARTIAL | NONE | 6 |
| P1-F-04 | P1:F | Sandbox dry run, eval harness, revision history, governed promotion; drafts non-executable until approval | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-F-05 | P1:F | Model-generated commands/code untrusted and never auto-executed; optional model-assisted mode explicitly label | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-F-06 | P1:F | Export/import agent teams, workflows and test scenarios | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-F-07 | P1:F | Three examples pass schema, deterministic dry run and tests: QA release team, business analyst team, research  | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 8 |
| P1-F-08 | P1:F | Generation is not live orchestration; live runs need real harness and explicit permission | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-G-01 | P1:G | Composable pack manifests with dependencies, optional tools, profile defaults, triggers, references, examples, | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-G-02 | P1:G | Packs individually discoverable, loadable, removable without breaking others | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-G-03 | P1:G | Domain pack 01: Software Engineering | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-04 | P1:G | Domain pack 02: Quality Engineering | BLOCKED_EXTERNAL | NONE | 2 |
| P1-G-05 | P1:G | Domain pack 03: Data & BI | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-06 | P1:G | Domain pack 04: DevOps & Security | BLOCKED_EXTERNAL | NONE | 2 |
| P1-G-07 | P1:G | Domain pack 05: Product Management | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-08 | P1:G | Domain pack 06: Marketing & Growth | BLOCKED_EXTERNAL | NONE | 2 |
| P1-G-09 | P1:G | Domain pack 07: Documents & Research | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-10 | P1:G | Domain pack 08: Design & Creative | BLOCKED_EXTERNAL | NONE | 2 |
| P1-G-11 | P1:G | Domain pack 09: Business & Finance | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-12 | P1:G | Domain pack 10: Customer Success | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-13 | P1:G | Domain pack 11: Operations | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-14 | P1:G | Domain pack 12: AI & Learning | BLOCKED_EXTERNAL | NONE | 3 |
| P1-G-15 | P1:G | One implementation per underlying skill; no superficial templates marketed as expertise | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P1-G-16 | P1:G | Communication & Editorial Quality cross-domain skill: clarity/audience while preserving facts, numbers, quotes | BLOCKED_EXTERNAL | NONE | 5 |
| P1-G-17 | P1:G | Editorial fidelity tests in English and Hebrew, optional styles, safe fallback | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |

### W7 Artifact engine and browser

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-H-01 | P1:H | Provider-neutral typed artifact lifecycle producing real DOCX, PDF, XLSX, PPTX, Markdown, HTML, diagrams, QA/a | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 10 |
| P1-H-02 | P1:H | Template discovery, validated metadata, safe path handling, provenance, checksums, versions, open/parse valida | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-H-03 | P1:H | XLSX validation: formulas, data types, totals, duplicate rows, rounding | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-H-04 | P1:H | DOCX/PPTX validation: rendering/layout, missing text, page/slide dimensions, citations | BLOCKED_EXTERNAL | NONE | 3 |
| P1-H-05 | P1:H | PDF validation: page count, readability, structural validity | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-H-06 | P1:H | HTML reports sanitized, unsafe execution prohibited | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-H-07 | P1:H | No invented images/video or false rendering claims; optional media workflow per Part II | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-H-08 | P1:H | Independent checks of generated fixtures; no external service receives confidential input without policy | BLOCKED_EXTERNAL | NONE | 6 |
| P1-H-09 | P1:H | Expand existing Playwright capability; compare playwright-mcp, Playwright CLI/skills, direct Playwright fallba | BLOCKED_EXTERNAL | NONE | 3 |
| P1-H-10 | P1:H | Browser evidence: screenshots, console/network error checks, multi-browser, responsive scenarios, deterministi | BLOCKED_EXTERNAL | NONE | 8 |
| P1-H-11 | P1:H | Accessibility (axe) and visual regression with reviewed baselines; never auto-update baselines on failure | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 7 |
| P1-H-12 | P1:H | Isolated browser profiles/contexts; no cookie/session/token leakage, arbitrary CDP escalation, external naviga | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-H-13 | P1:H | Benchmark CLI vs MCP on identical tasks for correctness, tokens, tool calls, time | BLOCKED_EXTERNAL | NONE | 2 |
| P1-H-14 | P1:H | Real-browser acceptance for changed functional UI; missing browser checks marked explicitly | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 3 |
| P2-22-01 | P2:22 | OpenMontage optional `media-production` tool/workflow def, disabled in corporate coding profiles, no release d | CANDIDATE_DISABLED | INDEPENDENT_ROUND_2 | 2 |

### W8 Mission Control

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-L-01 | P1:L | ADR choosing smallest maintainable Mission Control architecture (local web/API + static frontend) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 1 |
| P1-L-02 | P1:L | Real event ingestion from supported adapters into a read model derived from the runtime store | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 5 |
| P1-L-03 | P1:L | Dashboard/query API fields: project/session/task IDs, states, dependency graph, agents, profile, current actio | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-L-04 | P1:L | Offline/unsupported/stale shown honestly; fixtures/demo visibly separate from live | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-L-05 | P1:L | Filter, search, trace inspection, evidence drill-down, redacted export; progress = verified/planned tasks with | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-L-06 | P1:L | Read-only by default; actions via existing permission flow; no arbitrary shell endpoint | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-L-07 | P1:L | Security: localhost binding, no remote default, CSRF/XSS protection, safe paths, project isolation, minimal re | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-L-08 | P1:L | OpenTelemetry GenAI semantic-convention mapping pinned/versioned; no full prompt/tool payload by default | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-L-10 | P1:L | Dashboard states loading/empty/error/offline; accessibility, keyboard, responsive, Hebrew/English direction, d | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 7 |
| P1-L-11 | P1:L | Real browser tests of Mission Control | BLOCKED_EXTERNAL | NONE | 8 |
| P1-L-12 | P1:L | Verify multi-project separation, concurrent events, stale states, crash recovery, corrupted data, bounded quer | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-L-13 | P1:L | CLI query counterpart for Mission Control | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |

### W9 Capability radar and upstream source dispositions

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-L-09 | P1:L | Evaluate Claude-Code-Agent-Monitor, agent-flow, agent-monitor, semantic-conventions-genai as references/candid | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 1 |
| P1-M-01 | P1:M | Manual (and optional, unscheduled-by-default) discovery workflow extending external-capability-scout, learning | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P1-M-02 | P1:M | Record per finding: source/ref/date/version/license, maturity, overlap, gaps, security, evidence quality, bene | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-M-03 | P1:M | Detect drift and deprecations | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-M-04 | P1:M | Human-readable plus machine-readable reports; never auto-install or promote | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-M-05 | P1:M | Offline fixtures/snapshots with stale marking; source allowlist, rate bounds, cache, dedupe, no credential col | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-M-06 | P1:M | Consume reviewed candidate records from existing Agent Platform Radar; no ChatGPT-specific automation dependen | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 5 |
| P1-M-07 | P1:M | Benchmark and independent approval before activation of any radar candidate | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 4 |
| P1-N-00 | P1:N | Source intake rules: verify URL/content/version/license/security, exact pinned ref, disposition; no silent sub | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-N-01 | P1:N | Upstream disposition: obra/superpowers: all 15 skills and runtime patterns | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-N-02 | P1:N | Upstream disposition: anthropics/skills and agentskills.io skill standard | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-03 | P1:N | Upstream disposition: anthropics/claude-plugins-official plugin catalog patterns | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-04 | P1:N | Upstream disposition: anthropics/launch-your-agent factory lifecycle and evaluation patterns | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-05 | P1:N | Upstream disposition: anthropics/knowledge-work-plugins domain pack workflows | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-06 | P1:N | Upstream disposition: anthropics/claude-code-playground and claude-quickstarts templates/onboarding | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-07 | P1:N | Upstream disposition: anthropics/prompt-eng-interactive-tutorial for AI & Learning pack | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-08 | P1:N | Upstream disposition: microsoft/playwright-mcp and Playwright CLI | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-09 | P1:N | Upstream disposition: blader/humanizer and coreyhaines31/marketingskills | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-10 | P1:N | Upstream disposition: DeusData/codebase-memory-mcp and oraios/serena | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-N-11 | P1:N | Upstream disposition: trailhq/Graft and Repomix | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 9 |
| P1-N-12 | P1:N | Upstream disposition: headroomlabs-ai/headroom and tokview | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-N-13 | P1:N | Upstream disposition: BerriAI/litellm and diegosouzapw/OmniRoute | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 9 |
| P1-N-14 | P1:N | Upstream disposition: Agency Agents (intelligence only, no bulk import) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-N-15 | P1:N | Upstream disposition: claude-mem, Grok Mem, GitNexus (noncanonical/blocked) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-N-16 | P1:N | Upstream disposition: OpenMontage optional media workflow | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P1-N-17 | P1:N | Upstream disposition: Agent monitoring repos and OTel GenAI conventions | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-N-18 | P1:N | Upstream disposition: Official MCP Inspector and current MCP spec | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P2-19-01 | P2:19 | external-capability-scout workflow: discover, safe fetch, license check, classify, compare to registry, duplic | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P2-19-02 | P2:19 | Never bulk-copy Agency Agents or auto-promote; preserve attribution; prefer improving existing agent; new agen | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P2-20-01 | P2:20 | Machine-readable capability gap report with upstream_source/item/license/detected/matches/overlap_score/novel/ | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |

### W10 Benchmarks framework, public readiness, docs/packaging

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-B-04 | P1:B | Sanitized fixtures for Python, TypeScript/React, legacy C#/.NET, mobile, SQL, Mongo, business/artifact tasks | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 1 |
| P1-J-07 | P1:J | No user-specific path, company name, account, customer data or secrets in distributable core; personal prefere | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 6 |
| P1-O-01 | P1:O | Public-readiness audit of source, full Git history, tags, assets, examples, fixtures, docs, build artifacts, c | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 4 |
| P1-O-02 | P1:O | Private readiness report, remediation/rotation guidance, safe export/repository-separation strategy; no histor | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 2 |
| P1-O-03 | P1:O | License selection guidance (no unilateral licence choice) | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-O-04 | P1:O | Owner licence decision for public release | BLOCKED_EXTERNAL | NONE | 0 |
| P1-O-05 | P1:O | Third-party licence/provenance inventory, SBOM, SECURITY policy, disclosure, CONTRIBUTING, code of conduct, is | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 3 |
| P1-O-06 | P1:O | Reproducible packaging; clean install/uninstall on isolated Windows and Linux; `shabi doctor`; first successfu | BLOCKED_EXTERNAL | NONE | 2 |
| P1-O-07 | P1:O | Local catalog and starter templates | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 2 |
| P1-O-08 | P1:O | Public docs English-first: limits, supported systems, use cases, quickstart, architecture, examples, security/ | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 7 |
| P1-O-09 | P1:O | Public launch acceptance: independent privacy/security/license review, reproducible quickstart, three harnesse | BLOCKED_EXTERNAL | NONE | 0 |
| P1-O-10 | P1:O | No publication, public package listing, branding use, visibility change without explicit permission | BLOCKED_EXTERNAL | NONE | 0 |
| P1-P-01 | P1:P | Record model/speed/context/quota/credits/approved spend or UNKNOWN before heavy work; never read auth secrets | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P1-P-02 | P1:P | Default max 2 parallel implementers; targeted independent review; incremental repo reading | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-P-03 | P1:P | Checkpoint content: repo, branch/base/current SHA, dirty paths+ownership, plan version/req IDs, tasks, decisio | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 5 |
| P1-P-04 | P1:P | Atomic persistence after each verified task, before long calls/compaction/risky integration/quota stop; redact | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 3 |
| P1-P-05 | P1:P | Resume verifies repo identity, branch, SHA, dirty state; revalidates stale evidence; continues first unfinishe | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-P-06 | P1:P | Tests: interruption, compaction, duplicate resume, mismatched revision, dirty tree, provider handoff | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 1 |
| P1-P-07 | P1:P | Cost ledger: native vs estimated, cached/uncached/output, wall clock, model, retries; recalculated after phase | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 4 |
| P1-P-08 | P1:P | Budget pressure behaviour: reduce parallelism/context, never mandatory tests/reviews; no purchase or bypass; n | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 3 |
| P1-Q-01 | P1:Q | Freeze baseline at exact pre-change SHA | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P1-Q-02 | P1:Q | Deterministic regression set of >=20 representative scenarios across coding, debugging, review, SQL/Mongo, bro | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 4 |
| P1-Q-03 | P1:Q | Bounded live A/B (>=3 repeats per selected workload/variant) with same base/task/evidence/model; metrics recor | BLOCKED_EXTERNAL | NONE | 0 |
| P1-Q-04 | P1:Q | First-party metrics only; disclose denominators/failures/confidence limits; NOT VERIFIED where live data missi | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 2 |
| P1-Q-05 | P1:Q | Measure product targets: quickstart <=5 min, install >=95%, task success >=95%, >=20% token reduction w/o regr | BLOCKED_EXTERNAL | NONE | 0 |
| P1-Q-06 | P1:Q | Behavioural skill tests: pressure prompts, conflicting instructions, malicious skills, skipped verification, s | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P1-Q-07 | P1:Q | Safe positive paths confirmed; a candidate that worsens quality is disabled and reported | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_12 | 4 |
| P1-R-04 | P1:R | Update version metadata, changelog, migration/rollback docs, architecture, API/CLI docs, support matrix, licen | PARTIAL | NONE | 8 |
| P2-41-01 | P2:41 | Update README, CHANGELOG, ARCHITECTURE, CAPABILITY_MODEL, PROJECT_PROFILES, ADAPTIVE_RUNTIME, THREAT MODEL, CO | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 15 |
| P2-41-02 | P2:41 | TOOL_GOVERNANCE.md, CONTEXT_INTELLIGENCE.md, TOKEN_EFFICIENCY.md document CORE/PILOT/EXPERIMENTAL/BLOCKED, cor | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_11 | 5 |
| P2-42-01 | P2:42 | Version 0.4.0 bump synchronized (VERSION, pyproject, README, generated artifacts, example pins, CHANGELOG, rel | NOT_STARTED | NONE | 0 |

### W11 Independent release verification and release

| Id | Section | Requirement | Status | Review | Evidence files |
|---|---|---|---|---|---|
| P1-A1-06 | P1:A1 | No release claim without exact-SHA evidence, gates and release verification; no public release without separat | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 4 |
| P1-C-02 | P1:C | Mandatory outcomes work for GO; optional candidates disclosed, not routed by default; unverifiable live integr | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P1-R-01 | P1:R | Test layers: static/schema/type/lint, unit, integration, contract, E2E/browser, accessibility, migration, conc | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 1 |
| P1-R-02 | P1:R | Record commands, environment, versions, exact SHAs, pass/fail/skip with reasons | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_15 | 1 |
| P1-R-03 | P1:R | CI separates optional network/pilot jobs from deterministic gates without hiding unmet acceptance | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 2 |
| P1-R-05 | P1:R | Full-diff review for unrelated/sensitive changes; focused PR; push authorized branch only; never direct-push m | BLOCKED_EXTERNAL | NONE | 0 |
| P1-R-06 | P1:R | Independent code review, security review and QA by separate real reviewers of the release-candidate SHA | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 0 |
| P1-R-07 | P1:R | Merge only if authorized and all mandatory checks green | BLOCKED_EXTERNAL | NONE | 0 |
| P1-R-08 | P1:R | Immutable tag/release for actual version; verify post-merge commit, artifacts, clean install, smoke, routing | BLOCKED_EXTERNAL | NONE | 0 |
| P1-R-09 | P1:R | FlowProof remains external independent gate; never synthesized or overridden | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 2 |
| P1-R-10 | P1:R | Public visibility/package publishing only with separate permission | BLOCKED_EXTERNAL | NONE | 0 |
| P1-S-01 | P1:S | Final report includes links to traceability matrix, ADR, capability inventory, quickstart, support matrix, pac | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 5 |
| P1-S-02 | P1:S | Report states base/branch/implementation/PR/merge/tag/release SHAs/URLs, tests/counts/env, blockers, assumptio | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 7 |
| P1-S-03 | P1:S | Status vocabulary honoured; never GO with unverified mandatory requirement or unexecuted gate; list every unme | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_10 | 6 |
| P2-2-02 | P2:2 | Primary implementer never issues the final independent GO | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_7 | 3 |
| P2-39-02 | P2:39 | Independent Senior QA executes adversarial pass on release candidate | BLOCKED_EXTERNAL | NONE | 0 |
| P2-43-01 | P2:43 | Git workflow: feature branch from main, conventional commits, rebase if main moved, full validation, secret sc | PARTIAL | NONE | 1 |
| P2-44-01 | P2:44 | CI keeps Ubuntu+Windows, adds deterministic suites, no floating external packages; live third-party tests sepa | BLOCKED_EXTERNAL | NONE | 2 |
| P2-45-01 | P2:45 | Independent Application Security review checklist (16 items: secrets, installer, auto-accept, shell chaining,  | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 0 |
| P2-46-01 | P2:46 | Independent Senior Code Review of generic-vs-vendor design, duplication, config-driven, schema evolution, comp | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 0 |
| P2-47-01 | P2:47 | Independent Release Quality Gate issues exactly one verdict (GO/GO WITH MONITORING/FIX BEFORE RELEASE/CANNOT C | BLOCKED_EXTERNAL | INDEPENDENT_ROUND_3 | 1 |
| P2-48-01 | P2:48 | Release after gates: merge via PR, verify merge SHA, immutable tag v0.4.0, GitHub Release, verify artifacts/ma | BLOCKED_EXTERNAL | NONE | 0 |
| P2-49-01 | P2:49 | Required final deliverable contents (repo/branch/SHAs/PR/tag/release, changes by area, 12 tool decisions, benc | IMPLEMENTED_AND_VERIFIED | INDEPENDENT_ROUND_14 | 4 |
| P2-50-01 | P2:50 | Definition of Done: all 20 conditions met (governed tools, explicit trust, policy eligibility, no silent egres | BLOCKED_EXTERNAL | NONE | 0 |
