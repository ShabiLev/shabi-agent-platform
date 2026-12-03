# Capability Model

## Registries

| Registry | File | Resource shape |
|---|---|---|
| Agents | `agents/registry.yaml` | `agents/<id>/{agent.yaml, README.md}` |
| Skills | `skills/registry.yaml` | `skills/<id>/SKILL.md` |
| Tools | `tools/registry.yaml` | inline `{type, purpose, detect}` per tool |
| Workflows | `workflows/registry.yaml` | `workflows/<id>.yaml` |
| Policies | `policies/registry.yaml` | `policies/<file>.md` |
| Commands | `commands/registry.yaml` | `commands/categories/*.yaml` |
| Runtime events/hooks | `runtime/registry.yaml` | event types, allow-listed handlers, hook bindings |
| Learning policy | `learning/registry.yaml` | trust, confidence and promotion gates |
| Evals/baselines | `evals/registry.yaml` | versioned deterministic definitions and evidence runs |
| Verification | `verification/registry.yaml` | trusted argv checks selected by project adapters |
| Security rules | `security/registry.yaml` | deterministic read-only scanner rules |
| Harness adapters | `adapters/registry.yaml` | support matrix and event mappings |
| Routing rules | `conductor/routing-rules.yaml` | `{defaults, rules[]}` |
| Task taxonomy | `conductor/task-taxonomy.yaml` | `{tags, technology_hints}` |
| Risk rules | `conductor/risk-rules.yaml` | `{default_level, rules[]}` |
| Platform config | `config/platform.yaml` | platform-wide defaults |

`src/shabi_platform/registry.py::load_bundle(root)` loads every registry and the
resources it references into a `RegistryBundle`. It is the single generic entry point --
no other module re-implements loading.

Registries contain trusted definitions. Mutable events, checkpoints, observations,
candidates, eval runs and verification evidence are local records and are deliberately not
nodes in the active capability graph. A staged candidate cannot route work until a separate
reviewed change adds it to the canonical capability registries.

## Pipeline

```text
RegistryBundle (registry.py)
  → schema validation (schemas.py)
  → cross-reference validation (validation.py) → shabi audit / shabi validate
  → CapabilityGraph (graph.py) → shabi graph / shabi inspect
  → classify_task + classify_risk (classify.py) → tags + risk level
  → build_plan (routing.py) → agents + skills + tools + workflow + gates
```

## Capability Graph relationships

```text
Agent
├── skills          (agent.yaml: skills[])
├── tools           (agent.yaml: tools.required[] / tools.optional[])
├── policies        (agent.yaml: policies[])
└── handoff_rules   (free text referencing other agent ids)

Skill
└── used_by agents  (derived: which agents declare this skill)

Workflow
├── agents          (workflow.yaml: agents[])
├── skills          (workflow.yaml: skills[])
├── tools           (workflow.yaml: tools[])
└── gates           (workflow.yaml: gates[])

Routing rule
├── when_any        (task/risk tags that trigger it)
├── add_agents / add_skills / add_tools / add_tools_if_enabled
├── set_workflow + workflow_priority (highest priority wins)
└── require_gates
```

## Inspecting the graph

```powershell
shabi graph                       # full agent -> skills/tools map
shabi inspect agent senior-qa
shabi inspect skill mongo-data-pipeline
shabi inspect workflow release
shabi inspect tool playwright
shabi audit                       # validation + orphan report
```

`shabi audit` also reports orphaned skills/tools (registered but not used by any agent),
which is a signal to either wire them up or remove them.

## Governance layer (v0.4.0)

Beyond routing, three more layers decide what a capability may do. Each is data, not Python branches.

| Layer | Data | Code | Question it answers |
|---|---|---|---|
| Tool governance | `tools/<id>.yaml` `governance` block, `config/governance.yaml` | `governance.py` | May this external tool be used for this project and task? (`shabi broker`) |
| Execution profile | `config/execution-profiles.yaml` | `profiles.py` | Which gates apply: FAST, STANDARD, DEEP or CRITICAL? (`shabi profile`) |
| Domain pack | `packs/*.yaml` | `packs.py` | Which agents/skills/workflows/tools compose a domain, and what gaps remain? (`shabi packs`) |

### Trust tiers

`CORE` (platform primitive), `VERIFIED` (independently verified, pinned, fingerprinted), `PILOT` (opt-in),
`EXPERIMENTAL` (lab only; all current external candidates) and `BLOCKED` (never selected). Corporate projects deny
PILOT and EXPERIMENTAL by default; private projects may allow them once facts are verified. Details and the promotion and
revocation procedures: [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md). The 19 pre-existing CORE tools are grandfathered with
`verification_status: NOT_VERIFIED`; that is a classification, not a verification claim.

### Maturity of capability definitions

| State | Meaning | Where |
|---|---|---|
| Registered | In a canonical registry; can be routed | `agents/`, `skills/`, `tools/`, `workflows/`, `packs/` |
| DRAFT | Generated or proposed; inert; not routable | factory drafts, pack manifests with `maturity: DRAFT`, skill-hub quarantine |
| Candidate | Observed upstream; never active | radar records (`activation: NONE`), `tools/*.yaml` with `verification_status: NOT_VERIFIED` |
| Approved | Reviewer-signed promotion by someone other than the author | `plan_lifecycle.ApprovalAuthority` |

Moving a capability from DRAFT or candidate to registered is a separate, reviewed registry change: no discovery, learning or
import path writes to the canonical registries.

### Task flow through the model

`classify.py` tags the task and its risk; `routing.py` applies `conductor/routing-rules.yaml` to add agents, skills,
tools, a workflow and required gates; the broker filters the tools; the profile sets the gates; the plan lifecycle persists
the result. The end-to-end picture is in [`ARCHITECTURE.md`](ARCHITECTURE.md).
