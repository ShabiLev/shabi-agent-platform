# Architecture overview (PUBLIC PREVIEW, v0.4.0-preview.1 / 0.4.0rc1)

Short version of `docs/ARCHITECTURE.md`; the module names below exist in `src/shabi_platform/` at the time of writing (checked 2026-12-01). Describes design and implemented behaviour, not live verification: no AI harness has been verified in a live session.

## Two parts
1. **Central platform** (this repository): registries of agents, skills, tools, workflows, policies, domain packs and slash-command definitions, plus the Python runtime (`src/shabi_platform/`). It is the single source of truth; do not copy it into your project.
2. **Project adapter**: one file, `.shabi/project.yaml` (plus optional `conventions.yaml`, `risks.yaml`, `overrides.yaml`), holding project facts: stack, data classification, tool policy, quality and release gates, pinned platform version.

## Registries are the runtime
Capabilities are data. `registry.py` loads the YAML/Markdown definitions, `validation.py` checks them against `schemas/*.json` and cross-references, and `graph.py` builds the capability graph. Adding a capability means adding a definition and registering it, then running `shabi audit`. Invalid configuration fails loudly.

## Pipeline
```mermaid
flowchart LR
  R[Request + project.yaml] --> C[classify.py: task type and risk]
  C --> T[routing.py: agents, skills, workflow, gates]
  T --> B[governance.py: tool broker]
  B --> P[profiles.py: FAST / STANDARD / DEEP / CRITICAL]
  P --> L[plan_lifecycle.py: persisted plan, approvals]
  L --> X[execution/: runner, boundary, sandbox, evidence]
  X --> S[status + evidence]
  L -.-> M[mission_control/: read-only dashboard]
  S -.-> M
```

| Stage | Module and rule files | Behaviour |
|---|---|---|
| Classify | `classify.py`, `conductor/task-taxonomy.yaml`, `risk-rules.yaml` | task type and risk from rules, not hard-coded branches |
| Route | `routing.py`, `conductor/routing-rules.yaml` | selects agents, skills, a workflow and gates |
| Broker | `governance.py` | tools are allowed, deferred, denied or not eligible from trust tier, licence, egress and pinning facts; unknown facts fail closed |
| Profile | `profiles.py` | FAST, STANDARD, DEEP or CRITICAL; unknown risk is never FAST; a lower requested profile cannot weaken gates |
| Plan | `plan_lifecycle.py` | persisted plan with tasks, allowed paths and required evidence; content-hashed approvals |
| Execute | `execution/runner.py`, `boundary.py`, `sandbox.py`, `isolation.py` | only with a connected provider; works in a sandbox clone; the boundary authorises every action; container isolation is optional and not live-verified |
| Evidence | `execution/evidence.py` | derived from the boundary's action ledger and content-hashed; a provider's own claim of success is not evidence |
| Observe | `mission_control/` | local, read-only dashboard and reports over plans, evidence and events |

## Statuses you will see
`PLAN_ONLY` (no provider; nothing executed), `NOT_CONNECTED`, `EXECUTED_VERIFIED`, `EXECUTED_UNISOLATED`, `EXECUTED_ISOLATED_SELF_REPORTED`, `REVIEW_NEEDED`, `FAILED`, `INCOMPLETE`, `BLOCKED_BY_POLICY`, `NOT_VERIFIED`. `EXECUTED_VERIFIED` requires an operator-trusted clean repository state; agent-provider results are otherwise self-reported. Details: `docs/EXECUTION_RUNTIME.md`.

## What runs where
- Offline and local: registries, `audit`, `validate`, `plan`, `profile`, `broker`, `quickstart`, `init`, Mission Control.
- Needs something you provide and is disabled by default: AI harness providers (Claude Code, Codex, Gemini CLI), container isolation (docker or podman), the model gateway, third-party tools.

## Honest boundaries
The plan states gates; the platform does not enforce them inside an AI harness in this preview (`enforcement=PLAN_TIME_ONLY` in `shabi plan` output). Signed records use a same-user key, which is tamper evidence, not separation of duty. See `docs/THREAT_MODEL.md` for residual risks, which no independent reviewer has accepted yet.
