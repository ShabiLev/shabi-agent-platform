# Tool Governance (v0.4.0)

Every tool in `tools/registry.yaml` carries a `governance` block (schema: `schemas/tool.schema.json`). Validation fails loudly if it is missing.

## Trust tiers
| Tier | Meaning | Corporate default | Private default |
|---|---|---|---|
| CORE | Accepted platform primitive (pytest, python, github, ...) | allowed | allowed |
| VERIFIED | Independently verified, pinned, fingerprinted | allowed | allowed |
| PILOT | Opt-in only (`tools.<id>: true`) | denied | allowed |
| EXPERIMENTAL | Lab only; all current external candidates | denied | allowed if verified facts known |
| BLOCKED | Never selected (e.g. GitNexus: noncommercial license) | denied | denied |

## Current status (honest)
The twelve external candidates (codebase-memory, serena, graft, repomix, headroom, tokview, litellm, omniroute, agency-agents, gitnexus, claude-mem, openmontage) plus mcp-inspector are registered as **EXPERIMENTAL/BLOCKED with every security fact `unknown` and `verification_status: NOT_VERIFIED`**. They have not been installed or benchmarked in this release; the broker therefore DENIES them. `shabi intake <id>` lists exactly which facts are missing.

## Tool Broker
`shabi broker "<task>"` explains, per tool, `ALLOW / ALLOW_READ_ONLY / DEFER / DENY / NOT_ELIGIBLE` with reasons. Rules are generic (tier, license, version pinning, prohibited versions, unknown values, data egress vs. project classification, write capability vs. `tool_policy.allow_write`, drift). One provider per capability is selected; alternatives are DEFERRED; at most `max_immediate_tools` (default 5) are exposed. `shabi plan` includes `tool_decisions`, `deferred_tools`, `denied_tools`.

## Known limits (see docs/release/v0.4.0/REVIEW_DISPOSITIONS.md)
- The 19 pre-existing CORE tools are grandfathered: tier CORE with `verification_status: NOT_VERIFIED`. That is a platform-primitive classification, not a verification claim. CORE tools are exempt from the pinned-version rule but NOT from the read-only probe policy.
- `shabi plan` and `shabi broker` obtain the real `installed_version` through `version_resolver` (`tool_runtime.resolve_installed_version`, which runs the tool's declared `version.command` through the same execution gate as every other probe). A governed (non-CORE) tool, or any tool with `prohibited_versions`, whose installed version cannot be determined is DENIED (fail closed); the reason is recorded per tool.
- The project manifest is schema-validated at plan time (`routing.build_plan`, before routing or tool probing); an invalid manifest refuses planning. Run `shabi validate` for the full registry checks.
- `ALLOW_READ_ONLY` decisions appear in `tool_decisions` and, with their withheld write capabilities, in `plan.tools_read_only` / `plan.tool_permissions`; they are NOT silently merged into `plan.tools`, so presence in `tools` never implies write power.
- `model_policy_decision`, `compression_decision` and `resolve_claims` are called in production through `context_policy.plan_context_policy`, which `shabi plan` embeds as `plan.context_policy`. This is PLAN-TIME enforcement only: no model gateway or compression layer exists here (`gateway: NOT_CONNECTED`, `actual_model_verified: false`).
- Pinned means a CONCRETE exact version: `version_policy: pinned` with `tested_version` of `latest`, a range (`^1.2`, `~1`, `>=1`), a wildcard (`*`, `x`, `1.x`) or an empty value is DENIED for every non-CORE tier. Accepted: digits/dots with optional prerelease/`+build`, or a sha256 digest.
- Probes (detect/version/health/smoke/verify) of EVERY tier, including CORE and ungoverned tools, must be read-only. Round 8: a denylist cannot make an arbitrary command read-only, so `probe_policy` in `config/governance.yaml` is an ALLOWLIST of exact argv shapes: `argv[1:]` must be exactly one of `--version`, `-V`, `-v`, `version`, `--help`, `-h`, `help`, or an exact per-tool shape declared in the tool YAML (`probe: {version: [...], health: [...], smoke: [...]}`, for example sqlcmd's `-?`) that itself passes a stricter check (no path-like, `=`, glued short-flag-value or `%`/`$` arguments, no script or executable file arguments, no config/install/download/run or mutating verbs, no output or inline-code flags). Round 9: the `probe:` map may only use the keys `version|health|smoke|detect` (`probe_policy.declared_probe_keys`) and EVERY token of a declared argv must be on the positive allowlist `probe_policy.declared_allowed_tokens` (`--version`, `-V`, `-v`, `version`, `--help`, `-h`, `help`, `-?`, `/?`, `doctor`, `status`, `--check`, `ping`, `list`, `ls`, `info`), so `clean`, `reset`, `gc`, `deploy`, `--force`, `--yes`, `-m http.server`, `-`, `--exec-path` and `--server` are refused at definition time and at run time. Any other argv is BLOCKED / NOT_VERIFIED and never executed. Probes run in a fresh empty temporary directory with an allowlisted environment that does NOT include `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA` or `XDG_*` (they point at an empty temporary home), and a probe that creates files in either directory fails (defence in depth). This is a static argv policy plus a post-run check, not a sandbox: an allowlisted binary can still have side effects.
- Scanner rules are heuristics and miss some variants; they are not proof of absence. Unpinned package-runner execution is detected for `npx`/`bunx`/`pnpm dlx`/`yarn dlx` without an EXACT `@X.Y.Z` pin (a range, tag, `@1` or `@1.2` is unpinned; a variable package such as `npx $PKG` is always flagged), `uvx`/`uv tool run`/`pipx run` without `==X.Y.Z`/`@X.Y.Z`, `deno run` of an unpinned remote URL; the same runner patterns are checked in `.py/.js/.ts` (only quoted command strings and argv lists) and `.bat/.cmd/Makefile/*.mk` (command positions). Every rule is regex-linear (bounded gaps, no nested quantifiers) and `tests/test_round8_scanner.py` runs EVERY rule over adversarial 1 MB inputs with a 2 s budget;  and the MCP JSON `args` forms (`"command": "npx", "args": ["-y", ...]`, including multi-line); other launchers are not covered.

## Drift
`tool_fingerprint()` hashes version, source, digest, advertised tool names, capabilities, network/egress/telemetry/storage, license, tier, prohibited versions, task tags, permissions, installation and every executable command (detect/health/smoke). A VERIFIED tool whose fingerprint no longer matches is STALE: denied by the broker and reported by `shabi audit`.

## Promote a tool (the only path)
1. Install the exact pinned version in an isolated environment. 2. Fill in the verified facts in `tools/<id>.yaml`. 3. Run conformance/benchmarks. 4. Independent review. 5. Set `tested_version`, `version_policy: pinned`, `verification_status: VERIFIED`, `fingerprint: <value computed by the platform>`, tier VERIFIED/PILOT.

## Corporate vs personal enablement
The tier table above is the difference: a corporate project (`data.classification` CONFIDENTIAL or stricter, or the corporate profile in `config/governance.yaml`) allows only CORE and VERIFIED tools; a private/personal project may additionally opt in to PILOT tools (`tools.<id>: true`) and EXPERIMENTAL tools whose facts are known. BLOCKED is denied everywhere. `shabi broker "<task>"` shows the effect per project.

## Running benchmarks
`shabi benchmark` (deterministic offline suite), `shabi benchmark-baseline` (whole-file vs progressive loading estimate) and `shabi benchmark-ab` (evaluates A/B records against the adoption criteria) never call a live model; their output is labelled estimate or NOT VERIFIED where live data is absent. A tool is not promoted on benchmark output alone (see Promote a tool).

## Inspecting trust
`shabi tools-status` and `shabi tool inspect|doctor|verify <id>` show the verified runtime state per tool; `shabi intake <id>` lists the intake answers and what is NOT_VERIFIED; `shabi audit` reports STALE fingerprints (drift). Repository trust is a separate, operator-only decision: `shabi trust` (never automatic).

## Revoke a tool
Add the id to `tool_policy.denied_tools` in `.shabi/project.yaml` (takes effect at the next `shabi plan`/`shabi broker`), or set the tier to BLOCKED in `tools/<id>.yaml`. Confirm with `shabi broker "<task>"` (expect DENY) and `shabi audit`.

## Recover from a bad integration
1. Stop using the tool: revoke it as above. 2. Uninstall it per its own documentation (no platform state depends on a third-party tool). 3. Inspect what it could have touched: `shabi tool evidence <id>` and the execution records outside the repository. 4. Rotate any credential it could read. 5. Re-run `shabi audit`; the tool returns only through the promotion path.

## Revoke / recover
Add the id to `tool_policy.denied_tools`, or set tier BLOCKED. Uninstall per the tool's own documentation; no platform state depends on a third-party tool.

## Project policy (schemaVersion 3)
`tool_policy`, `context.compression`, `model_routing`, `data.classification` (PUBLIC, PRIVATE_PERSONAL, INTERNAL, CONFIDENTIAL, PRODUCTION_SENSITIVE, SECRET) and `data.external_egress`. `shabi migrate` upgrades v1/v2 adapters deterministically (dry-run by default, backup on apply, conservative corporate defaults).

## Capability verbs (the thirteen) -> command / module / test
Each verb of the governed capability layer maps to a command or module and a test (`tests/test_w4_closure_governance.py::test_thirteen_capability_verbs_map_to_existing_modules` checks that every module and symbol named here exists). Gaps are listed, not hidden.

| Verb | Command | Module (symbol) | Test |
|---|---|---|---|
| discover | `shabi radar scan` | `shabi_platform.radar.discovery` (`schedule_plan`) | tests/test_radar.py |
| classify | `shabi intake <id>` | `shabi_platform.governance` (`verification_status`) | tests/test_governance.py |
| validate | `shabi validate` | `shabi_platform.validation` (`validate_bundle`) | tests/test_governance.py |
| permission-control | `shabi broker` | `shabi_platform.governance` (`evaluate_tool`) | tests/test_governance.py |
| pin | `shabi plan` | `shabi_platform.governance` (`is_exact_version`) | tests/test_governance.py |
| eligibility | `shabi broker` | `shabi_platform.governance` (`broker_select`) | tests/test_w4_closure_governance.py |
| selective loading | `shabi context-budget` | `shabi_platform.observability.context_loading` (`build_context_loading`) | tests/test_w4b_budget_bench.py |
| cost measurement | `shabi token-report` | `shabi_platform.observability.tokens` (`aggregate`) | tests/test_w4b_tokens.py |
| benchmarking | `shabi benchmark-ab` | `shabi_platform.benchmark_ab` (`evaluate_adoption`) | tests/test_w4b_budget_bench.py |
| source verification | `shabi graph-verify` | `shabi_platform.context_policy` (`verify_graph_edge`) | tests/test_graph_edge_verification.py |
| memory non-authority | (library) | `shabi_platform.context_policy` (`resolve_claims`) | tests/test_w4_closure_governance.py |
| provider/data policy | `shabi route-check` | `shabi_platform.context_policy` (`model_policy_decision`) | tests/test_w4b_budget_bench.py |
| safe onboarding | `shabi quickstart` | `shabi_platform.onboarding` (`quickstart`) | tests/test_w3_onboarding.py |

Source verification IS a mandatory gate for high-risk plans (P2-4.5-01 / P1-I-04), enforced at three points, all through
`context_policy.gate_graph_edges`: (1) `plan_context_policy` adds `source_verification` (high/critical or unknown risk requires it;
unverified graph/index/memory claims give status BLOCKED with the recorded reasons, and `routing.build_plan` adds the
`source-verification:blocked` gate); (2) `plan_lifecycle.validate_plan` refuses a high/critical-risk task whose `index_claims` edges
are not TRUSTED against the real source text under the plan root, so the plan cannot start or be consumed (`run_plan`,
`execute_plan`); (3) `transition_task` refuses to move such a task to `review-needed` or `verified`, so it cannot be approved.
Tests: `tests/test_round11_closure_a.py`. Honest limits: the gate checks only the claims a plan DECLARES (`index_claims`); a plan
that relies on an index without declaring the claim is not caught, and `NOT_APPLICABLE` means no claim was declared, not that none
was used. Lower-risk tasks label unverified claims but are not blocked.

## Core design invariants (spec 4.1-4.7)

Each invariant states what enforces it and where it is tested. `tests/test_governance.py::test_core_invariants_have_headings_and_existing_references`
asserts a heading per invariant here and that every file named below exists.

### 4.1 Measure Before Optimize
No third-party token-saving figure is claimed. `shabi benchmark`, `shabi benchmark-ab` and `shabi benchmark-baseline` compare BEFORE and AFTER
on the same task, repository state and evidence requirements (`src/shabi_platform/benchmark.py`, `src/shabi_platform/benchmark_ab.py`;
`tests/test_benchmark.py`). Live token use is UNAVAILABLE until a harness supplies it.

### 4.2 One Canonical Memory
Shabi's own checkpoint/resume/context/learn/promotion store is the only memory; external memory tools are evidence providers, never authoritative
(`src/shabi_platform/context_policy.py` `resolve_claims`, `policies/context-precedence.md`; `tests/test_runtime_state.py`).

### 4.3 Least Capability
The broker selects one provider per capability and grants the least power that serves the task (`src/shabi_platform/governance.py`
`evaluate_tool`/`broker_select`; `tests/test_governance.py`).

### 4.4 Read-Only by Default
Planning is read-only: tools whose write powers were withheld are listed under `tools_read_only`, execution defaults to PLAN_ONLY, and write
paths must be declared (`src/shabi_platform/execution/boundary.py`; `tests/test_execution_boundary.py`).

### 4.5 Source Verification
A claimed source is verified before it is trusted: intake dispositions and the skill hub record provenance and label anything unverified
(`src/shabi_platform/intake.py`, `src/shabi_platform/skillhub.py`; `tests/test_intake.py`, `tests/test_skillhub.py`). Enforced for high-risk plans by the
mandatory source-verification gate described above (`src/shabi_platform/context_policy.py` `source_verification_gate`,
`src/shabi_platform/plan_lifecycle.py` `index_claim_problems`; `tests/test_round11_closure_a.py`).

### 4.6 Corporate Data Boundary
Data classification sets a profile floor and blocks egress of sensitive classes to external tools and models (`config/execution-profiles.yaml`,
`policies/data-safety.md`, `src/shabi_platform/context_policy.py` `model_policy_decision`; `tests/test_round9_egress.py`,
`tests/test_round7_model_policy.py`).

### 4.7 No Unpinned Execution
A governed tool needs an exact pinned version (or digest) and is denied on a prohibited version; CORE tools may carry unpinned facts only under a
dated, expiring `accepted_risk` record (`src/shabi_platform/governance.py` `is_exact_version`, `core_accepted_risk_errors`; `tests/test_governance.py`).

## Policy topics (spec section 24)

The nine policy topics each map to registered policies in `policies/registry.yaml` and to an enforcement point.
`tests/test_governance.py::test_policy_topics_map_to_registered_policies_and_enforcement` asserts the ids, files and enforcement modules exist.

| Topic | Policy ids | Enforcement point |
|---|---|---|
| Tool governance | `tool-trust` | `src/shabi_platform/governance.py` |
| MCP security | `mcp-security` | `src/shabi_platform/security_scan.py` |
| Permission boundaries | `destructive-operations`, `hook-enforcement` | `src/shabi_platform/engineering/hook_dispatcher.py` |
| Provenance and supply chain | `external-capability-intake`, `dependency-management` | `src/shabi_platform/intake.py` |
| Precedence | `context-precedence` | `src/shabi_platform/context_policy.py` |
| Compression | `context-precedence` | `src/shabi_platform/context_policy.py` |
| Model routing | `model-routing` | `src/shabi_platform/context_policy.py` |
| Data egress | `data-safety` | `src/shabi_platform/governance.py` |
| Capability intake | `external-capability-intake` | `src/shabi_platform/intake.py` |

## Approvals and provider switches (round 11)

* Production approval paths (plan approve, factory promote, radar approve/activate, skill hub approve) go through
  `ApprovalAuthority.verify_approval`: the reviewer token AND a platform-signed reviewer-run record bound to the plan, task content,
  evidence and reviewer (`shabi approval-run` mints it). `require_run` is the default; the explicit opt-out
  `ApprovalAuthority.token_only_for_tests` exists for tests only. Honest limit: the run record uses the same-OS-user platform key, so
  it is tamper evidence, not separation of duty; signing from a separate account or host is external work (B5).
* A provider switch (`fallback_provider_changed`) needs the project flag `allow_cross_provider_fallback` AND a signed
  `provider_switch_approval` record naming the exact from -> to pair (`context_policy.provider_switch_approval`); otherwise the
  decision is DENY (`tests/test_round11_closure_a.py`). No gateway exists, so the check applies to the plan-time decision only.
* Delegated briefs carry `evidence_refs` (id + sha256, re-resolved by `validate_brief`) and a budget capped by the parent budget;
  `engineering/runtime_budget.RuntimeBudget` denies and records over-budget charges, and `Dispatcher(runtime_budget=...)` charges every
  brief (`tests/test_round11_dispatch_budget_refs.py`). Counting is by what callers report; no gateway measures tokens or time.
