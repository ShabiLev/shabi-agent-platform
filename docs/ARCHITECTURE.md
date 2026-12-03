# Architecture

This document describes the code as it exists in `src/shabi_platform/`. The module map in the last section is checked
against the source tree by `tests/test_docs_consistency.py` (every module and package must be listed here, and every
path named here must exist). Claims about maturity use the vocabulary `IMPLEMENTED_AND_VERIFIED`,
`IMPLEMENTED_NOT_VERIFIED`, `PARTIAL`, `BLOCKED_EXTERNAL`; the current status of each requirement is in
[`release/v0.4.0/TRACEABILITY.md`](release/v0.4.0/TRACEABILITY.md).

## Central platform and project adapter

`shabi-agent-platform` is the single source of truth for agents, skills, tools, workflows, policies, schemas and
runtime code. A consumer project holds only `.shabi/project.yaml` (plus optional `conventions.yaml`, `risks.yaml`,
`overrides.yaml`), pinned to a platform version. Project facts (stack, enabled capabilities, data classification,
tool policy, quality and release gates) come from the adapter; capabilities stay central. See
[`PROJECT_PROFILES.md`](PROJECT_PROFILES.md) for the schema.

## Registries are the runtime

Capabilities are data. `registry.py` loads `agents/`, `skills/`, `tools/`, `workflows/`, `policies/`, `commands/`,
`packs/`, `adapters/` and `conductor/*.yaml`; `schemas.py` and `validation.py` validate them against `schemas/*.json`
and cross-references; `graph.py` builds the capability graph. Adding a capability means editing YAML/Markdown and
registering it ([`CONTRIBUTING_CAPABILITIES.md`](CONTRIBUTING_CAPABILITIES.md)); invalid configuration fails loudly in
`shabi audit` / `shabi validate`. `core.py` is a backward-compatible facade over this loader.

## Runtime pipeline

```text
Task text + .shabi/project.yaml
        |
        v
Conductor: classify.py (task + risk, driven by conductor/task-taxonomy.yaml and risk-rules.yaml)
        |  routing.py (conductor/routing-rules.yaml) -> agents, skills, workflow, gates
        v
Tool broker: governance.py  (trust tier, license, egress, pinning, drift fingerprint;
        |                   ALLOW / ALLOW_READ_ONLY / DEFER / DENY / NOT_ELIGIBLE, fail closed)
        v
Execution profile: profiles.py  (FAST / STANDARD / DEEP / CRITICAL; unknown risk is never FAST;
        |                        a lower requested profile cannot weaken gates)
        v
Plan lifecycle: plan_lifecycle.py  (persisted plan, content-hashed approvals, revision-checked saves,
        |                           reviewer-signed ApprovalAuthority)
        v
Execution runtime: execution/  (runner.py -> provider.py; boundary.py enforces every action;
        |                       sandbox.py clones the committed HEAD; trust.py = operator trust;
        |                       isolation.py = optional container backend)
        v
Evidence: execution/evidence.py (derived only from the boundary's action ledger, content-addressed, HMAC-bound),
          tdd_evidence.py (RED/GREEN cycle validation), verification/ (trusted argv checks)
        v
Status: EXECUTED_VERIFIED | EXECUTED_UNISOLATED | EXECUTED_ISOLATED_SELF_REPORTED | REVIEW_NEEDED | FAILED |
        CANCELLED | NOT_CONNECTED | NOT_VERIFIED | PLAN_ONLY | INVALID | BLOCKED_BY_POLICY | INCOMPLETE
```

Key properties, each enforced in code and covered by tests:

* **Evidence before claims.** A provider's own statement of success produces no evidence. `EXECUTED_VERIFIED` requires an
  operator-trusted clean tree (HMAC-signed trust record bound to the repository identity and HEAD tree hash). Isolation
  is extra containment, not what makes a result verified. Details: [`EXECUTION_RUNTIME.md`](EXECUTION_RUNTIME.md).
* **No provider, no run.** With no connected provider `shabi run` reports `PLAN_ONLY`/`NOT_CONNECTED`; nothing is executed or
  persisted. The only real provider is `local_command` (deterministic, runs argv the plan declares and the command
  policy allows). Harness providers (`claude_code`, `codex`) are disabled by default and `NOT_VERIFIED`.
* **Least capability.** Tools are governed data (`tools/*.yaml` governance block); selection is capability-driven and
  fail-closed ([`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md), [`CAPABILITY_MODEL.md`](CAPABILITY_MODEL.md)).
* **Humans decide promotion.** Learned records, factory drafts, imported skills and radar candidates are inert data. Moving
  any of them into the registries needs a reviewer-signed approval from someone other than the author.

## Surrounding subsystems

| Subsystem | Code | Document |
|---|---|---|
| Adaptive runtime (checkpoints, hooks engine, learning, evals, security scan, harness sync) | `runtime/`, `hooks.py`, `learning/`, `evals/`, `security_scan.py`, `adapters/` | [`ADAPTIVE_RUNTIME.md`](ADAPTIVE_RUNTIME.md) |
| Engineering layer (TDD runner, debugging, dispatch, review roles, worktrees, hook dispatcher) | `engineering/`, `review_roles.py`, `tdd_evidence.py` | [`ENGINEERING_LAYER.md`](ENGINEERING_LAYER.md) |
| Skill hub | `skillhub.py`, `skillhub_store.py`, `skillhub_cli.py` | [`SKILL_HUB.md`](SKILL_HUB.md) |
| Agent factory and editorial checker | `agent_factory.py`, `factory_cli.py`, `editorial.py` | [`CONTRIBUTING_CAPABILITIES.md`](CONTRIBUTING_CAPABILITIES.md) |
| Artifact engine and browser checks | `artifacts/`, `browser/`, `artifacts_cli.py` | [`ARTIFACT_ENGINE.md`](ARTIFACT_ENGINE.md), [`BROWSER_INTELLIGENCE.md`](BROWSER_INTELLIGENCE.md) |
| Mission Control | `mission_control/`, `mission_control_cli.py` | [`MISSION_CONTROL.md`](MISSION_CONTROL.md) |
| Capability radar | `radar/`, `radar_cli.py`, `capability_scout.py` | [`CAPABILITY_RADAR.md`](CAPABILITY_RADAR.md) |
| Supply chain | `sbom.py`, `sbom_cli.py` | [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) |

## Separation from FlowProof

The platform plans and executes work. FlowProof is an independent verifier/release gate when `flowproof.enabled` is
true in the project adapter; the platform never simulates, trusts or overrides its verdict.

## Version pinning

A project adapter pins `platform.version`; `shabi validate` reports a mismatch with the local `VERSION`. See
[`VERSIONING.md`](VERSIONING.md).

## Module map

Verified against `src/shabi_platform/` by `tests/test_docs_consistency.py`. Packages end with `/`.

| Module | Role |
|---|---|
| `src/shabi_platform/cli.py` | argparse entry point (`shabi`); registers the per-feature `*_cli.py` modules |
| `src/shabi_platform/core.py` | Backward-compatible facade over registry loading, manifests, plans |
| `src/shabi_platform/registry.py` | Generic YAML registry loading; `platform_root()` (checkout or installed data) |
| `src/shabi_platform/schemas.py`, `validation.py` | JSON-schema and cross-reference validation |
| `src/shabi_platform/graph.py` | Capability graph |
| `src/shabi_platform/classify.py`, `routing.py` | Task/risk classification and routing |
| `src/shabi_platform/profiles.py` | Execution profiles and the profile-derived investigate/edit phase list |
| `src/shabi_platform/phases.py` | `split_phases`: read-only investigation tasks before edit tasks (plan_lifecycle-agnostic) |
| `src/shabi_platform/plan_lifecycle.py` | Persisted plans, approvals, `ApprovalAuthority` |
| `src/shabi_platform/governance.py` | Tool broker, trust tiers, drift fingerprint |
| `src/shabi_platform/context_policy.py` | Memory precedence, compression and model-routing policy |
| `src/shabi_platform/model_gateway.py` | Provider-neutral gateway adapter contract (no vendor code; NOT_CONNECTED default) |
| `src/shabi_platform/gateway_client.py` | Operational gateway client (stdlib HTTP, endpoint allowlist, env-var credentials, local fail-closed budgets); only ever run against a fake server |
| `src/shabi_platform/mcp_introspect.py` | Read-only MCP stdio handshake + tools/list fingerprint; never calls a tool; host launch only with explicit consent |
| `src/shabi_platform/native_live.py` | Native live-session records: execution-bound, signed, independently authorized before anything counts as VERIFIED |
| `src/shabi_platform/tool_runtime.py` | Verified tool runtime (status, smoke, evidence declarations) |
| `src/shabi_platform/intake.py`, `capability_scout.py` | External-tool intake reports; capability gap scouting |
| `src/shabi_platform/commands.py`, `command_artifacts.py` | Slash-command resolution; generated command docs/adapters |
| `src/shabi_platform/packs.py`, `pack_exercise.py` | Domain pack loading, validation, dry-run; deterministic offline functional exercise of each pack's workflow |
| `src/shabi_platform/agent_factory.py`, `factory_cli.py`, `editorial.py` | Agent factory (DRAFT bundles), editorial fidelity checker |
| `src/shabi_platform/adversarial_evidence.py` | Per-case executed-test evidence for the adversarial matrix (`evidence/adversarial-cases.json`) |
| `src/shabi_platform/skillhub.py`, `skillhub_store.py`, `skillhub_cli.py` | Skill hub |
| `src/shabi_platform/skillhub_convert.py`, `skillhub_signing.py` | Versioned Agent Skills / upstream skill / plugin converters and portable export (static, never executes); detached Ed25519 signature verification against pinned signers |
| `src/shabi_platform/hooks.py` | Lifecycle hook rule evaluation |
| `src/shabi_platform/tdd_evidence.py`, `review_roles.py` | Red-Green-Refactor and review-chain validators |
| `src/shabi_platform/engineering_cli.py` | `shabi engineering ...` wiring |
| `src/shabi_platform/initdetect.py`, `onboarding.py`, `migration.py` | `init` detection, `quickstart`, schema migration |
| `src/shabi_platform/doctor_report.py`, `native_verify.py`, `readiness.py` | Doctor report, harness config-surface probes, harness matrix and public-readiness audit |
| `src/shabi_platform/benchmark.py`, `benchmark_ab.py` | Deterministic offline benchmark; A/B record validation |
| `src/shabi_platform/backlog.py`, `backlog_report.py` | Requirement backlog and generated traceability matrix |
| `src/shabi_platform/behavior_eval.py`, `platform_ops_cli.py` | Behavioral evaluation suite (`shabi behavior-eval`) and the `cost-ledger` / `evidence` CLI wiring |
| `src/shabi_platform/evidence_refs.py` | Content-addressed, versioned shared evidence references |
| `src/shabi_platform/fsutil.py` | `replace_retry`: atomic `os.replace` that tolerates a transient Windows sharing violation (a reader holding the destination open) |
| `src/shabi_platform/redaction.py` | ONE shared linear-time secret redactor (`redact_text`, `redact_value`, `looks_secret`, `decode_text`, `md_escape`) used by evidence refs, Mission Control, browser evidence and token-ledger ids |
| `src/shabi_platform/sbom.py`, `sbom_cli.py` | CycloneDX SBOM and license inventory |
| `src/shabi_platform/branch_protection.py` | Read-only verification of SERVER-SIDE branch protection (`shabi branch-protection`, `gh api` through a pluggable provider; PROTECTED / PARTIAL / UNPROTECTED / NOT_VERIFIED); the release gate requires PROTECTED. The hook push gate is advisory only; this is the real control. |
| `src/shabi_platform/release_gate.py`, `final_report.py`, `evidence_summary.py`, `evidence_recorder.py`, `phase0.py`, `release_gate_cli.py` | Preliminary release-readiness assessment (never a GO; reads the independent gate record), section 49 final report (+ generated QA report), suite-wide test-count evidence (`shabi evidence-summary`, explicit only), per-command run evidence records (`python -m shabi_platform.evidence_recorder -- <argv>` or `--key-commands`; the Phase-0 baseline record is regenerated by `python -m shabi_platform.phase0 --write`; command, environment, SHA, pass/fail/skip with reason), and `shabi release-gate` / `shabi final-report` / `shabi qa-report` wiring |
| `src/shabi_platform/tokview_adapter.py` | Validator for the EXPERIMENTAL, disabled TokView adapter config (`config/tokview-adapter.yaml`): loopback only, no prompt/response capture, bounded retention, no telemetry; failure isolation helper |
| `src/shabi_platform/docs_gen.py` | Generated CLI reference and README overview |
| `src/shabi_platform/security_scan.py` | Deterministic read-only security scanner |
| `src/shabi_platform/artifacts_cli.py`, `mission_control_cli.py`, `radar_cli.py`, `observability_cli.py` | CLI wiring for the packages below |
| `src/shabi_platform/execution/` | Execution runtime: runner, boundary, sandbox, trust, keys, evidence, isolation, providers |
| `src/shabi_platform/engineering/` | Worktrees, parallel scheduling, dispatch, TDD runner, debugging, checkpoint, hook dispatcher |
| `src/shabi_platform/runtime/` | Durable project-isolated runtime state |
| `src/shabi_platform/adapters/` | Managed, reversible harness adapter generation (`shabi sync`) |
| `src/shabi_platform/learning/`, `evals/`, `verification/` | Governed learning records, evaluation primitives, trusted verification |
| `src/shabi_platform/artifacts/`, `browser/` | Artifact engine and browser intelligence |
| `src/shabi_platform/mission_control/` | Event log, read model, localhost server and static UI |
| `src/shabi_platform/radar/` | Capability radar (including the auto-disable rule that flips a quality-worsening candidate to CANDIDATE_DISABLED) |
| `src/shabi_platform/observability/` | Offline observability library (token usage records, ledger, estimator, ingest adapters); a separate workstream documents it |

Data directories at the repository root (`agents/`, `skills/`, `tools/`, `workflows/`, `policies/`, `commands/`,
`packs/`, `conductor/`, `config/`, `schemas/`, `adapters/`, `hooks/`, `integrations/`, `templates/`, `examples/`,
`benchmarks/`, `evals/`, `verification/`, `learning/`, `runtime/`, `security/`, `scripts/`, `local-home-template/`) are
copied into the wheel as `shabi_platform/_data` by `setup.py`; `tests/`, `docs/` and native-verification evidence are not.

## Architecture invariants and where each is tested

The eight principles the platform preserves. `tests/test_docs_consistency.py::test_architecture_invariants_table_names_existing_tests` asserts that
every test file named here exists. A waiver would be written in this table; there are none.

| # | Invariant | Tests |
|---|---|---|
| 1 | Registries are the runtime | `tests/test_config_driven.py`, `tests/test_registry.py` |
| 2 | Project-specific behavior belongs in `.shabi/project.yaml` | `tests/test_project_profiles.py`, `tests/test_core.py` |
| 3 | Capabilities remain central (consumer projects hold only the adapter) | `tests/test_core.py`, `tests/test_packaging_hygiene.py` |
| 4 | Evidence is mandatory for completion claims | `tests/test_plan_lifecycle.py`, `tests/test_evidence_refs.py` |
| 5 | Runtime observations never become executable definitions automatically | `tests/test_learning.py`, `tests/test_runtime_state.py` |
| 6 | FlowProof remains an independent release gate | `tests/test_release_gate.py`, `tests/test_final_report.py` |
| 7 | Implementation and independent approval remain separate | `tests/test_plan_approvals.py`, `tests/test_review_roles.py` |
| 8 | No vendor-specific routing logic in Python | `tests/test_config_driven.py`, `tests/test_governance.py` |
