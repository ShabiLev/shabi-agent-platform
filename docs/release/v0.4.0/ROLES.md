# v0.4.0 expert roles (P2-2-01)

The release specification requires an expert execution graph with a minimum set of roles, using the minimum competent team. This
table records each required role, the registered agent that covers it (`agents/registry.yaml`), and, where no distinct registered
agent exists, the consolidation rationale. The conductor plan for the release is stored in
[`evidence/conductor-plan.json`](evidence/conductor-plan.json). `tests/test_w0_closure.py::test_release_roles_are_recorded_and_registered`
asserts that every role is listed and that every agent named here is registered.

| # | Required role | Registered agent | Consolidation rationale |
|---|---|---|---|
| 1 | Product / Requirements | `product` | |
| 2 | Agent System Architect | `agent-system-architect` | |
| 3 | Solution Architect | `solution-architect` | |
| 4 | Security Reviewer | `security` | |
| 5 | Platform / DevOps Engineer | `devops` | |
| 6 | Implementation | `backend` | Implementation was done by the workstream implementers (W0-W11); no separate registered "implementer" role exists. |
| 7 | Senior Code Reviewer | `none` | Performed as the `code_quality_reviewer` review role (`config/review-roles.yaml`), not as a registered agent; review chains require a distinct reviewer identity. |
| 8 | Senior Kick-Ass QA | `senior-qa` | |
| 9 | Performance / Reliability Engineer | `performance-observability` | |
| 10 | Release Manager | `release-manager` | |
| 11 | Independent Release Quality Gatekeeper | `none` | An independent reviewer outside the implementing workstreams (see `verification-round-7/`); the implementer never issues the final GO, and `shabi release-gate` reads a recorded verdict rather than computing one. |
| 12 | FlowProof (if enabled) | `none` | Not enabled for this repository (the platform's own project profile, `examples/agent-platform-self/.shabi/project.yaml`, sets `flowproof.enabled: false`). When a project enables it, FlowProof stays an independent gate and is only read, never simulated. |

## Coverage in the stored conductor plan (P2-2-01)

`evidence/conductor-plan.json` is what the registry-driven Conductor selected for the release task (classification `agent-system` +
`release`, workflow `release`). The Conductor picks the minimum competent team; it did not select every agent behind the table above.
For each agent that is named in the table but absent from that stored plan, the omission is recorded here with its rationale (it is
not silently dropped). A test (`tests/test_w0_closure.py::test_release_plan_roles_are_in_the_plan_or_have_a_recorded_rationale`)
fails when a role's agent is neither in the stored plan nor listed below.

| Agent | In stored plan | Recorded rationale for omission |
|---|---|---|
| `agent-system-architect` | yes | |
| `security` | yes | |
| `senior-qa` | yes | |
| `release-manager` | yes | |
| `product` | no | The requirements are the frozen master specification and `backlog.yaml`; the release task introduces no new product decision, so the Conductor did not route to a product agent. |
| `solution-architect` | no | Architecture decisions were made per workstream by the implementers and checked by `agent-system-architect`; the release task is verification and gating, not a new solution design. |
| `devops` | no | Packaging, CI and clean-install work is owned by the packaging workstream; the release plan only consumes its evidence (`shabi release-gate`, clean-install tests). |
| `performance-observability` | no | Performance evidence comes from the benchmark and token-view workstreams (`benchmarks/`, `docs/release/v0.4.0/`); no performance-sensitive change is in the release task itself. |
| `backend` | no | Implementation was performed by workstream implementers outside the Conductor's plan (see role 6 above); the plan covers release verification, not implementation routing. |
