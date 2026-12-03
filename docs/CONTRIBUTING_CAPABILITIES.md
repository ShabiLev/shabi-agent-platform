# Adding a New Capability

The platform's core promise: **adding a capability means editing YAML/Markdown and
registering it -- never patching `src/shabi_platform/*.py`.**
`tests/test_config_driven.py` proves this generically with a synthetic fixture.

## Process

1. **Define** the resource:
   - Agent: `agents/<id>/agent.yaml` + `agents/<id>/README.md` (see `docs/AGENT_STANDARD.md`)
   - Skill: `skills/<id>/SKILL.md` (see `docs/SKILL_STANDARD.md`)
   - Workflow: `workflows/<id>.yaml` (see `docs/WORKFLOW_STANDARD.md`)
   - Tool: an entry under `tools/registry.yaml`
   - Policy: `policies/<file>.md` + an entry in `policies/registry.yaml`
2. **Register** it in the relevant `registry.yaml` (or `tools/registry.yaml` /
   `policies/registry.yaml` inline).
3. **Add a routing trigger** in `conductor/routing-rules.yaml` if it should be selected
   automatically for certain task tags (add a new tag to
   `conductor/task-taxonomy.yaml` first if none of the existing tags fit).
4. **Validate**: `shabi validate` (project adapters) and `shabi audit` (full registry +
   cross-reference validation -- catches unknown references, duplicate ids, skeleton
   content, bad versions).
5. **Run integrity tests**: `pytest tests/test_registry.py tests/test_validation_negative.py`.
6. **Run a routing test**: add or extend a case in `tests/test_routing_matrix.py` proving
   the new capability is selected for a representative task.
7. **Update documentation** if the capability introduces a new class of work (e.g. a new
   entry in `docs/PROJECT_PROFILES.md`).

Adaptive-runtime definitions follow the same rule: event/hook definitions, evals,
verification checks, scanner rules, and harness adapters belong in their YAML registries
and must pass `shabi audit`. Mutable observations/candidates never belong in Git registries.
Promotion produces an inactive staged proposal; activation follows this normal contribution
process with independent review and tests.

## Constraints

- Skill/tool/policy ids referenced by an Agent, Workflow, or routing rule must already
  exist in their registry -- `shabi audit` fails otherwise, with the exact broken reference.
- No duplicate ids or routing-rule ids.
- SKILL.md files must hit the structural bar in `docs/SKILL_STANDARD.md` -- skeleton
  content is rejected, not silently accepted.
- Do not duplicate an existing capability under a new id; check `shabi agents` /
  `shabi skills` first, and prefer expanding an existing Agent/Skill's scope when it is
  genuinely the same practitioner/procedure (see the merge rationale in
  `docs/PROJECT_PROFILES.md`).
