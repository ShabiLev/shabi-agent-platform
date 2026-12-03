# Global Agent Operating Contract - This project consumes Shabi's central agent platform:

https://github.com/ShabiLev/shabi-agent-platform

This repository (`shabi-agent-platform`, https://github.com/ShabiLev/shabi-agent-platform.git)
is the single central source of truth for Shabi's agent capabilities. Do not fork or
duplicate this platform into another repository or path; consumer projects hold only a
small `.shabi/project.yaml` (and optional `conventions.yaml`/`risks.yaml`/`overrides.yaml`).

Before substantial work:
1. Inspect the current project/repository state.
2. Load the latest central platform definitions.
3. Invoke Conductor first.
4. Dynamically resolve the required Agents/Skills/Tools/Workflows.
5. Follow platform policies and independent review/release gates.
6. Never claim platform execution or validation that was not actually run.

Project-specific configuration:
.shabi/project.yaml

## Core rules

1. The Conductor classifies substantial tasks before execution, using the registry-driven
   capability graph -- not hard-coded routing logic.
2. Agents are capability compositions (skills + tools + policies), not giant isolated prompts.
3. Project-specific behavior comes from `.shabi/project.yaml`; capabilities stay central.
4. Tool selection is capability-driven and reads `tools/registry.yaml` plus the project
   adapter's enabled-tools map.
5. Evidence is mandatory for completion claims -- "looks good"/"should work" is never evidence.
6. External dependencies should be checked against current documentation when practical
   (see the `current-documentation` skill).
7. Functional UI changes require real-browser verification when enabled by the project.
8. Release work includes implementation, relevant automated/manual tests, independent
   QA/review, version management, changelog/release notes, Git workflow, push/PR/CI
   validation and post-release verification.
9. Security testing must be scoped to authorized targets only.
10. FlowProof remains an independent release gate when enabled -- the platform never
    simulates, trusts, or overrides its verdict.
11. **Registries are the runtime.** Adding an Agent/Skill/Tool/Workflow/Policy means
    editing YAML/Markdown and registering it -- never patching Python routing logic. See
    `docs/CONTRIBUTING_CAPABILITIES.md`.
12. Invalid configuration must fail loudly and specifically (`shabi audit` / `shabi validate`)
    -- never be silently ignored.

See `docs/ARCHITECTURE.md` for the runtime pipeline, `docs/AGENT_STANDARD.md` /
`docs/SKILL_STANDARD.md` / `docs/WORKFLOW_STANDARD.md` for the definition standards, and
`docs/CAPABILITY_MODEL.md` for the full capability graph model.
