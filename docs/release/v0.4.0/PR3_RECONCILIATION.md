# PR #3 reconciliation against PR #4 (canonical)

- PR #3: `origin/feat/v0.4.0-context-intelligence-tool-governance`, head `5966edb` (content commit `5178351`, fix `5966edb`).
- PR #4: `feat/v0.4.0-verified-agent-runtime-governance` (canonical), reviewed at head `3264304` plus the uncommitted files listed below.
- Common baseline (merge-base): `9f4a61b` ("Update AGENTS.md with expanded guidelines").
- Method: `git diff 9f4a61b origin/<pr3>` (46 paths) read against the actual PR #4 content; PR #3 fail-closed claims probed adversarially against PR #4 code (`evaluate_tool`, `compression_decision`, `model_policy_decision`, scanner, project schema). Path overlap was never treated as equivalence.

## Summary

PR #3 is a ~1,100-line, single-slice implementation of the same v0.4.0 scope. PR #4 implements a strictly larger and more hardened version (per-tool `governance` block + `tool.schema.json`, 82 governance tests, three independent review rounds, plan integration, migration, intake, benchmark scenarios). PR #3 contributes no architecture PR #4 lacks. It does contain a handful of small checks, two data files, two helper modules and some doc text worth keeping.

### Disposition counts (46 PR #3 paths, one primary disposition each)

| Disposition | Count | Rows |
|---|---|---|
| SUPERSEDED | 26 | 6, 9-12, 14-16, 18-26, 28-31, 33, 37-39, 44 |
| CONFLICTING | 8 | 1-5, 17, 32, 40 |
| DOC_OR_TEST_WORTH_PRESERVING | 8 | 7, 8, 13, 27, 41, 42, 43, 45 |
| MISSING_USEFUL_CAPABILITY | 3 | 34, 35, 36 |
| EQUIVALENT | 1 | 46 |
| SECURITY_REGRESSION | 0 | none at file level |
| **Total** | **46** | |

SECURITY_REGRESSION is 0 because no individual PR #3 file weakens the baseline. However, merging PR #3 over PR #4 would regress PR #4's hardening (allowlist normalisation, malformed-shape DENY, string-flag strictness, plan integration), which is why the structurally overlapping files are CONFLICTING/SUPERSEDED and must not be merged.

### Things PR #3 does that PR #4 lacks (adversarial probe results)

Probed by constructing a fully declared EXPERIMENTAL private-profile tool and mutating one field at a time (`evaluate_tool`). Reproduced in `tests/test_pr3_reconciliation.py` as strict-xfail tests.

| # | PR #3 behaviour | PR #4 result | Verdict |
|---|---|---|---|
| G1 | `permissions.filesystem` in {unknown, unbounded, missing} -> DENY `unsafe-filesystem-scope` | ALLOW (never inspected; the `permissions` block is only fingerprinted) | REAL GAP -> handoff H1 |
| G2 | `execution.locality` unknown/missing -> DENY | ALLOW for non-CORE (locality is only fingerprinted) | REAL GAP -> H2 |
| G3 | risk high/critical + tool not CORE + not currently VERIFIED -> DENY | ALLOW (EXPERIMENTAL private opt-in, no risk input in broker context; routing passes only tags/write_required) | REAL GAP (partly mitigated: PR #4 denies every unverified tool by default via other unknown fields, and corporate allows only CORE/VERIFIED) -> H3 |
| G4 | Per-tool `data.allowed_classifications` ceiling (a local, no-egress tool never sees SECRET) | no equivalent; PR #4 gates by egress vs project classification only | DESIGN DIFFERENCE, not a regression (local no-egress tools do not move data off-host); optional -> H6 |
| G5 | `SEC-WILDCARD-CORS` matches `cors: '*'` / `allow_origin: ['*']` | PR #4 rule misses both (only `cors_origins`/`allow_origins`/`access-control-allow-origin`) | REAL GAP -> H4 |
| G6 | `SEC-PUBLIC-BIND` matches `host: '::'` | PR #4 matches only `0.0.0.0` (IPv6 wildcard missed; PR #4's own review notes list this as still-missed) | REAL GAP -> H5 |
| G7 | `compression_decision` BYPASS for risk high/critical | PR #4 has no risk parameter; but it is allowlist-only (only repetitive_log/json_list/search_result/duplicate_output/historical_tool_output), so high-risk exact data cannot be compressed anyway | NOT A GAP in practice; optional -> H7 |
| G8 | `token-report` CLI (`shabi token-report events.json`) | `benchmark.token_report` exists (stronger: native vs estimate separation, disjoint token classes) but no CLI command | MISSING small capability -> H8 |
| G9 | `shabi tool-audit` / `tool-explain` | PR #4 has `shabi audit` (fingerprint drift), `shabi broker`, `shabi intake` | EQUIVALENT/superseded |

Probed and found PR #4 **at least as strict**: unknown egress/telemetry/network/storage; project_content egress on confidential/secret/unparseable data; `external_egress:false` veto; PILOT/EXPERIMENTAL opt-in; BLOCKED; noncommercial license; unknown license restriction; prohibited versions (with v/suffix tolerance, PR #3 is exact-string only); unpinned versions; web-cookie/unknown provider kinds; unknown risk treated as high for model routing; cross-provider fallback; unknown tier; exact-class compression bypass (PR #4 is allowlist-based, so unlisted classes are never compressed); malformed shapes (PR #4 returns DENY; PR #3 has no such guard). Observed PR #3 defects that PR #4 already avoids (verified by reading code): `compare` returns MEASURED without a BASELINE and indexes non-mapping records unguarded; `capability_gap` lets a duplicate result precede nothing but is overridden only by an unknown license (no empty-capability handling); policy flags are read with `.get(..., False)` (truthiness, not `is True`); and PR #3's `tool_policy.profile` vocabulary (`personal`) is incompatible with PR #4's (`private`).

## Matrix (all 46 PR #3 paths)

Legend: S=SUPERSEDED, E=EQUIVALENT, D=DOC_OR_TEST_WORTH_PRESERVING, M=MISSING_USEFUL_CAPABILITY, C=CONFLICTING. "Done" = integrated in this reconciliation as a new file; "Handoff" = see section below; "None" = no action.

| # | PR #3 path | Disp. | Justification (content-based) | Action |
|---|---|---|---|---|
| 1 | `CHANGELOG.md` | C | Adds a finished `[0.4.0] - 2026-09-10` release entry claiming `tool-audit`, `tool-explain`, `token-report` and "twelve integrations". PR #4 keeps an `[Unreleased]` section with accurate slices; adopting PR #3's would assert a release that has not happened. | None (do not adopt) |
| 2 | `README.md` | C | Bumps the displayed version to 0.4.0 and documents `tool-audit/tool-explain/token-report` commands that do not exist in PR #4 under those names. | None |
| 3 | `VERSION` | C | `0.3.0` -> `0.4.0`. Premature: PR #4 has not completed the release quality gate/FlowProof/CI evidence. | Do NOT adopt |
| 4 | `pyproject.toml` | C | Same premature `0.4.0` bump. | Do NOT adopt |
| 5 | `config/platform.yaml` | C | `version: "0.4.0"` bump; same reason. | Do NOT adopt |
| 6 | `agents/agent-system-architect/agent.yaml` | S | Adds 12 third-party ids as `optional` tools and three policies (`tool-governance`, `context-authority`, `provider-data-boundary`). PR #4 deliberately keeps these tools out of agent tool lists (broker/task_tags select them; registering them as agent optionals would bypass the broker's tag gating) and has `tool-trust`, `context-precedence`, `model-routing` policies. | None |
| 7 | `benchmarks/v0.4.0/README.md` | D | Describes the live A/B record contract (BASELINE/CBM/SERENA/ROUTED/GRAFT). PR #4's `benchmarks/v0.4.0` has only the offline scenario harness; this doc is not duplicated. | Done: `benchmarks/v0.4.0/codebase-intelligence/README.md` |
| 8 | `benchmarks/v0.4.0/manifest.yaml` | D | Workload matrix (4 shapes x 5 tasks), measurements, adoption rules, `results: NOT_VERIFIED`. No equivalent in PR #4; does not collide with the loader (reads only `projects/` and `scenarios/`). | Done: `benchmarks/v0.4.0/codebase-intelligence/manifest.yaml` |
| 9 | `docs/ADAPTIVE_RUNTIME.md` | S | Adds 4 lines on Shabi as canonical memory; PR #4 `docs/CONTEXT_INTELLIGENCE.md` + `policies/context-precedence.md` say the same, with enforcement. | None |
| 10 | `docs/ARCHITECTURE.md` | S | "Governed capability layer" paragraph on the broker; PR #4 documents the broker in `docs/TOOL_GOVERNANCE.md` and its CHANGELOG slice with more precise behaviour (ALLOW_READ_ONLY, DEFER, NOT_ELIGIBLE). | None |
| 11 | `docs/CAPABILITY_MODEL.md` | S | 5 lines adding codebase-intelligence/token/compression/gateway/scout capability names; PR #4 registers these as task tags + `governance.capability` values. | None |
| 12 | `docs/CONTEXT_INTELLIGENCE.md` | S | PR #4 already has this file (differs); content (authority order, no default external egress, v1/v2 accepted) is covered, and PR #3's precedence list uses different identifiers than `config/governance.yaml`. | None |
| 13 | `docs/MODEL_GATEWAY.md` | D | No PR #4 file of that name; policy is in `policies/model-routing.md`. Short, accurate gateway overview plus MCP-intake checklist. | Done: `docs/MODEL_GATEWAY.md` (provenance header) |
| 14 | `docs/PROJECT_PROFILES.md` | S | Describes schema v3 `tool_policy/context/model_routing`; PR #4's schema v3 differs (`private` profile, `allowed_trust_tiers`, `allow_*` keys) and is documented in CHANGELOG/TOOL_GOVERNANCE. | None |
| 15 | `docs/TOKEN_EFFICIENCY.md` | S | PR #4 has the file; PR #4's version is more careful ("No token-saving claim is made"). The benchmark-contract paragraph is preserved under row 7. | None |
| 16 | `docs/TOOL_GOVERNANCE.md` | S | PR #4's file covers the lifecycle, fingerprinting, revoke/recover, intake. The MCP intake checklist sentence is preserved under row 13. | None |
| 17 | `examples/agent-platform-self/.shabi/project.yaml` | C | Moves to schemaVersion 3 with `profile: personal`, `external_code_egress`, `tool_write_access`, `canonical_memory`, `approved_providers`, `tiers` keys. These keys are rejected by PR #4's v3 schema (`additionalProperties:false`; enum is `corporate|private`). Verified by validating PR #3's block against PR #4's schema: fails. | None (do not adopt) |
| 18 | `examples/ai-academy/.shabi/project.yaml` | S | Only `platform.version` 0.4.0 bump (+blank line). Premature. | None |
| 19 | `examples/android-message-reader/.shabi/project.yaml` | S | Version bump only. | None |
| 20 | `examples/api-batch-runner/.shabi/project.yaml` | S | Version bump only. | None |
| 21 | `examples/flowproof/.shabi/project.yaml` | S | Version bump only. | None |
| 22 | `examples/golden-data-drift/.shabi/project.yaml` | S | Version bump only. | None |
| 23 | `examples/mobile-automation/.shabi/project.yaml` | S | Version bump only. | None |
| 24 | `examples/mongo-reporting/.shabi/project.yaml` | S | Version bump only. | None |
| 25 | `examples/sql-metabase-reporting/.shabi/project.yaml` | S | Version bump only. | None |
| 26 | `examples/web-automation/.shabi/project.yaml` | S | Version bump only. | None |
| 27 | `integrations/v0.4.0-tool-intake.yaml` | D | Twelve-tool intake claims (source URLs, licenses, prohibited litellm versions, gitnexus PolyForm-Noncommercial). PR #4 `tools/*.yaml` hold the same decisions but with `source_repository: null`/`NOASSERTION`. The URLs are unverified claims, useful as an intake worklist only. | Done: `integrations/v0.4.0-pr3-intake-claims.yaml` (claims-only header); fill-in is H9 |
| 28 | `policies/context-authority.md` | S | Authority order + compression bypass list; PR #4 `policies/context-precedence.md` + `config/governance.yaml` (enforced, machine-readable). The "never write steering files" sentence preserved under row 13. | None |
| 29 | `policies/provider-data-boundary.md` | S | PR #4 `policies/model-routing.md` + `model_policy_decision` enforce the same (and more: kind allowlist, ceiling, tier rank). | None |
| 30 | `policies/registry.yaml` | S | Registers the three PR #3 policies; PR #4 registers its own equivalents. Registering PR #3's would add 3 duplicate policies and break `test_registered_counts`. | None |
| 31 | `policies/tool-governance.md` | S | PR #4 `policies/tool-trust.md` + `external-capability-intake.md` + `mcp-security.md` cover trust tiers, pinning, floating/remote-install prohibitions. | None |
| 32 | `schemas/project.schema.json` | C | Incompatible v3 vocabulary (`personal`, `external_code_egress`, `tool_write_access`, `context.canonical_memory` const, `model_routing.approved_providers`). PR #4's v3 is richer and enforced by the broker. Adopting would invalidate PR #4 manifests and its migration tests. | None |
| 33 | `schemas/tool-definition.schema.json` | S | Flat-field tool definition (`trust_tier`, `data.egress`, `verification.fingerprint`). PR #4's `tool.schema.json` (466 lines) validates the `governance` block with the allowlisted enums actually enforced at runtime. Different shape; not mergeable. | None |
| 34 | `security/registry.yaml` | M | Four supply-chain/network rules. PR #4 has four functional equivalents (`SEC-CURL-PIPE-SH`, `SEC-FLOATING-IMAGE`, `SEC-PUBLIC-BIND`, `SEC-WILDCARD-CORS`), broader in some respects (env/path shells, `$(curl)`), but PR #3's CORS and IPv6 bind regexes catch cases PR #4 misses. | Handoff H4, H5 |
| 35 | `src/shabi_platform/benchmark.py` | M | `validate_records`/`compare` (live A/B adoption rule). PR #4's `benchmark.py` is a different, offline routing harness plus `token_report`; the A/B comparer is absent. | Done: new `src/shabi_platform/benchmark_ab.py` (hardened) |
| 36 | `src/shabi_platform/cli.py` | M | Adds `tool-explain`, `tool-audit`, `token-report`. PR #4 has `broker`, `audit`, `intake`; `token-report` CLI is absent. PR #3's CLI edits conflict textually with PR #4's cli.py anyway. | Handoff H8 |
| 37 | `src/shabi_platform/governance.py` | S | Different, weaker API (`broker_tools`, flat definitions). PR #4's governance is a superset except G1-G3 above. `capability_gap` (scout) is absent in PR #4. | Done: `src/shabi_platform/capability_scout.py` (hardened); H1-H3 |
| 38 | `src/shabi_platform/security_scan.py` | S | Skips `pattern:` lines in `security/registry.yaml` so rules do not self-report. PR #4's scanner already scans clean (verified: 0 findings) so the skip is unnecessary. | None |
| 39 | `src/shabi_platform/validation.py` | S | Validates flat tool definitions against `tool-definition.schema.json` (+pinned/egress/BLOCKED consistency). PR #4's `validate_bundle` enforces equivalent rules on the `governance` block (missing governance, drift, noncommercial non-BLOCKED). | None |
| 40 | `templates/project.yaml` | C | Switches the template to schemaVersion 3 with PR #3's rejected keys. PR #4 `shabi init` emits the correct v3 manifest. | None |
| 41 | `tests/test_benchmark.py` | D | `compare` tests; adapted and extended for the hardened module. | Done: `tests/test_pr3_reconciliation.py` |
| 42 | `tests/test_governance.py` | D | Ten tests of `broker_tools` and policy helpers. All behaviours re-expressed against PR #4 API; gap tests added as strict xfail. | Done: `tests/test_pr3_reconciliation.py` |
| 43 | `tests/test_project_schema_v3.py` | D | Legacy v1/v2 valid, v3 rejects unknown policy field / noncanonical memory. Re-expressed against PR #4 schema. | Done: `tests/test_pr3_reconciliation.py` |
| 44 | `tests/test_registry.py` | S | Changes counts to 31 tools/18 policies for PR #3's registry; PR #4 has its own counts. | None |
| 45 | `tests/test_security_scan.py` | D | Four scanner cases; the three PR #4 detects are ported, CORS/IPv6 added as strict xfail until fixed. | Done: `tests/test_pr3_reconciliation.py` |
| 46 | `tools/registry.yaml` | E | 13 third-party tool definitions (mcp-inspector, codebase-memory, serena, graft, repomix, tokview, headroom, litellm, omniroute, agency-agents, external-memory, gitnexus, openmontage). PR #4 has all 13 as `tools/<id>.yaml` (`external-memory` is `claude-mem`) with the same posture: gitnexus BLOCKED, litellm prohibits 1.82.7/1.82.8, everything else non-routable. PR #4 is more conservative (codebase-memory/serena/repomix/headroom are EXPERIMENTAL, PR #3 says PILOT). Verified by test: every id exists and is DENY by default even with project opt-in. | None |

## Integrated into PR #4 (all new files, nothing existing edited, nothing committed)

| New file | From | Notes |
|---|---|---|
| `src/shabi_platform/benchmark_ab.py` | PR #3 `benchmark.py` @ 5178351 | Hardened: non-mapping records, bool/negative numbers, missing BASELINE and non-comparable task counts are INVALID / not adopted |
| `src/shabi_platform/capability_scout.py` | PR #3 `governance.capability_gap` @ 5178351 | Hardened: unknown license wins, empty capabilities -> NEEDS_REVIEW, malformed input fails closed; always CANDIDATE_ONLY |
| `benchmarks/v0.4.0/codebase-intelligence/manifest.yaml`, `README.md` | PR #3 `benchmarks/v0.4.0/*` @ 5178351 | Provenance headers; results NOT_VERIFIED |
| `integrations/v0.4.0-pr3-intake-claims.yaml` | PR #3 `integrations/v0.4.0-tool-intake.yaml` @ 5178351 | Claims-only header; not evidence |
| `docs/MODEL_GATEWAY.md` | PR #3 `docs/MODEL_GATEWAY.md` + paragraphs of `TOOL_GOVERNANCE.md`, `context-authority.md` | Provenance header |
| `tests/test_pr3_reconciliation.py` | PR #3 `tests/*` adapted | 27 passing parity/new-module tests + 7 strict xfail gap tests |
| `docs/release/v0.4.0/PR3_RECONCILIATION.md` | this document | |

## Handoff items (cannot be done without editing off-limits or existing files)

| ID | File | Change | Test that will flip |
|---|---|---|---|
| H1 | `src/shabi_platform/governance.py::_evaluate` | For non-CORE tools: DENY when `permissions.filesystem` is missing, `unknown` or `unbounded` (allowlist of known scopes, e.g. none/scoped/project-read/project-write/user-config). | `test_gap_unsafe_filesystem_scope_denied` (remove xfail) |
| H2 | `governance.py::_evaluate` | For non-CORE tools: DENY when `governance.locality` not in {local, remote, hybrid, none} (CORE may keep `unknown`, consistent with the existing network/telemetry grandfathering). | `test_gap_unknown_locality_denied` |
| H3 | `governance.py` + `routing.py` | Pass `risk` (already computed in `build_plan`) into the broker context; in `_evaluate` DENY non-CORE tools lacking current VERIFIED status when risk is high/critical. Also ensure unknown risk counts as high (as `model_policy_decision` does). | `test_gap_high_risk_context_requires_current_verification` |
| H4 | `security/registry.yaml` `SEC-WILDCARD-CORS` | Extend regex to bare `cors` / `allow_origin` keys, e.g. add alternation `cors|allow[_-]?origin` with a wildcard value (`['"]\*['"]` or `\[\s*\*\s*\]`). Existing rule id set unchanged so `test_rules_are_unique_and_compile` stays valid. | `test_gap_scanner_catches_bare_cors_wildcard` |
| H5 | `security/registry.yaml` `SEC-PUBLIC-BIND` | Add IPv6 wildcard `::` (`\[?::\]?`) next to `0.0.0.0`. | `test_gap_scanner_catches_ipv6_public_bind` |
| H6 | (optional) `governance.py` | Optional per-tool `allowed_classifications` ceiling for local no-egress tools. Design choice, not required. | none |
| H7 | (optional) `context_policy.py::compression_decision` | Optional `risk` argument forcing bypass at high/critical. Low value: allowlist already prevents compression of exact classes. | none |
| H8 | `src/shabi_platform/cli.py` | Add `shabi token-report <events.json>` calling `benchmark.token_report` (JSON array of records; non-array -> error). Optionally `shabi benchmark-ab <records.json>` calling `benchmark_ab.compare`, and `shabi scout` calling `capability_scout.capability_gap`. | none (add CLI tests) |
| H9 | `tools/*.yaml` (twelve files) | When an intake is actually performed, fill `source_repository`/license/exact version from `integrations/v0.4.0-pr3-intake-claims.yaml` after verifying them; refresh fingerprints via `shabi audit`. Do not copy unverified claims blindly (changing them alters fingerprints and the licence claims are unverified). | existing governance tests |
| H10 | `tests/test_pr3_reconciliation.py` | After H1-H5 land, remove the `xfail` markers (strict xfail will fail the suite otherwise, which is the intended signal). | |
| H11 | `CHANGELOG.md` (Unreleased) | Add one line: reconciliation with PR #3 (new modules `benchmark_ab`, `capability_scout`, data files, tests). Version/date untouched. | |
| H12 | `docs/release/v0.4.0/TRACEABILITY.md` | Optionally link this document. | |

## What must happen before PR #3 can be closed as superseded

1. Review and keep the new files above (they carry the only PR #3 content worth preserving); commit them on the PR #4 branch.
2. Land H1-H5 (the only places PR #3 is stricter than PR #4) or explicitly accept them as known gaps recorded in `REVIEW_DISPOSITIONS.md`. H1-H3 are the substantive ones; H4/H5 are scanner heuristics.
3. H8 (token-report CLI) is a nice-to-have; PR #3 exposed that name publicly, so either add it or record that the equivalent library function is `benchmark.token_report`.
4. Confirm no one depends on PR #3's `0.4.0` version bump (it must not be adopted until the release gate passes).
5. Nothing else from PR #3 is needed; do not merge or cherry-pick any PR #3 commit (the files overlap but diverge structurally, so a merge would need conflict resolution in `governance.py`, `cli.py`, `validation.py`, `project.schema.json`, `tools/registry.yaml`, `policies/registry.yaml` and would lose PR #4 hardening).

If item 2 is accepted as "gaps recorded" the PR can be closed now; if the gaps are to be fixed first, close after H1-H5 are merged.

## Ready-to-post closing comment

> Closing this as superseded by #4 (`feat/v0.4.0-verified-agent-runtime-governance`), which is the canonical v0.4.0 branch.
>
> I diffed all 46 changed paths against the merge-base (`9f4a61b`) and against #4's head and read the content rather than relying on path overlap. Result: #4 implements the same scope with a stricter, registry-driven design (per-tool `governance` block validated by `tool.schema.json`, allowlist-checked fail-closed broker, drift fingerprints, plan integration, migration, intake reports, 35 offline benchmark scenarios, three independent review rounds). #3's flat tool-definition schema, `broker_tools` API, schema v3 vocabulary (`personal`, `external_code_egress`, ...) and the 0.4.0 version/CHANGELOG bump are incompatible with or premature relative to #4 and are intentionally not adopted.
>
> What was kept from this PR (ported as new files with provenance to `5178351`): the live A/B benchmark comparer (`benchmark_ab.py`, hardened), the capability-gap scout (`capability_scout.py`, hardened), the codebase-intelligence benchmark manifest/README, the twelve-tool intake claims (as an unverified worklist), `docs/MODEL_GATEWAY.md`, and adapted tests (`tests/test_pr3_reconciliation.py`). Adversarial probes also found three places this PR was stricter than #4 (unknown filesystem scope, unknown locality, high-risk requires current verification) and two scanner gaps (bare `cors: '*'`, IPv6 `::` bind); these are tracked as strict-xfail tests and handoff items H1-H5 in `docs/release/v0.4.0/PR3_RECONCILIATION.md`.
>
> Thanks for the work here; the useful parts are preserved in #4.
