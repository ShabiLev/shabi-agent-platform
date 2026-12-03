# agent-skill-authoring

## Purpose
Define how to author a new Agent, Skill, Tool, or Workflow definition for the Shabi Agent Platform (or a similarly structured platform), so new capabilities are added consistently, discoverably, and without duplicating what already exists. The core deliverable is a well-formed prompt contract — mission, triggers, responsibilities, evidence requirements, and definition-of-done — plus the registration steps that make the platform actually route to it.

## When to use
- A real capability gap has been identified: no existing skill in the registry covers the request, even approximately.
- An existing skill has grown overloaded and needs to be split into two more focused ones.
- The platform is being extended for a new domain (e.g., a new reporting surface, a new QA discipline).

## When not to use
- Not for a one-off, task-specific instruction that will never be reused — that belongs in the task itself, not as a new registry entry.
- Not when an existing skill already covers most of the need; extend that skill's procedure instead of creating a near-duplicate.
- Not as a way to route around required governance — a new skill must still respect autonomous-execution-governance's pause/escalate rules, it cannot be authored to bypass them.

## Triggers
"add a new skill", "create an agent for X", "we need a capability for Y", "register a new tool", "this request doesn't fit any existing skill", "split this skill into two".

## Required context
- The full current contents of the relevant `registry.yaml`, including every existing id and its one-line purpose, to check for overlap.
- Existing SKILL.md files as style reference for heading structure and depth.
- Any orchestrator/router configuration that maps requests to skills or agents.
- The specific real-world request or gap that motivated authoring a new capability, not a hypothetical one.

## Procedure
1. Search the existing registry for overlap: if a current skill already covers roughly 70% or more of the intended scope, extend it instead of creating a new one.
2. Draft the prompt contract: a mission statement, concrete trigger phrases, explicit responsibilities, the evidence types the skill must produce, and a definition-of-done checklist.
3. Write the SKILL.md file following the platform's mandatory heading format, with real, specific content in every section — not filler.
4. Register the new id and path in the relevant registry.yaml.
5. Add or update a routing trigger (keyword/phrase mapping) so the orchestrator or router can actually dispatch requests to the new skill.
6. Validate that the registry file still parses correctly and that the SKILL.md file exists at the declared path.
7. Run integrity tests if a test suite exists for the registry (schema validation, id uniqueness, path existence).
8. Run a routing test: simulate at least one representative user request and confirm it dispatches to the new skill or agent rather than an existing, similar one.
9. Update any human-facing index or docs that list available skills so the new capability is discoverable outside the registry file itself.

## Decision rules
- If the capability can be achieved through prompt and registry changes alone, that is the default and expected path; a Python or platform runtime code change should be treated as unusual and must be explicitly justified, not assumed necessary.
- If two candidate skills would overlap heavily, merge them into one skill with a broader, well-scoped purpose rather than maintaining two near-duplicates.
- Create a new Agent (rather than just a Skill) only when it needs genuinely distinct tool-access permissions or is invoked as a distinct persona; otherwise, a skill playbook attached to an existing agent is sufficient.

## Validation
- Confirm the registry.yaml entry's path matches an actual file on disk.
- Confirm there is no duplicate or near-duplicate id already covering the same ground.
- Confirm the new SKILL.md complies with the mandatory heading format used across the platform.
- Confirm at least one regression-style example request correctly routes to the new skill in a routing test, and that a similar request for an existing skill does not get misrouted to the new one.
- Confirm any doc index listing skills has been updated.

## Failure modes and recovery
- Forgetting to register the new id: the skill is unreachable even though the file exists — add the missing registry entry.
- Creating an overlapping skill: merge or retire the duplicate rather than leaving two competing definitions.
- A routing trigger too narrow or too broad: adjust the trigger keywords/phrases and re-run the routing test until it discriminates correctly.
- Skipping regression-style examples: add at least two before considering the skill complete — one that should trigger it and one adjacent case that should not.

## Evidence Requirements
- A diff or listing showing the new registry.yaml entry.
- The full SKILL.md content as written.
- A routing test transcript or log showing the correct dispatch decision for at least one representative request.
- Confirmation that no id collision exists in the registry.

## Outputs
A new SKILL.md file at the registered path, a verified registry.yaml entry, an updated routing configuration, an updated skill-catalog doc if one exists, and a routing-test result summary.

## Anti-patterns
- Creating a skill file but never registering it in the registry.
- Two skills with near-identical purpose and overlapping triggers.
- A vague prompt contract with no evidence requirements or definition-of-done.
- Skipping the overlap check and duplicating existing capability.
- Assuming a Python/runtime code change is required when the same outcome is achievable through registry and prompt changes alone.

## Examples
- Example 1: A request comes in for "review whether our CI/CD scripts still match what's deployed." The registry is checked; ci-cd-pipeline-engineering exists but is about building pipelines, not verifying doc/behavior drift — so documentation-accuracy-review is confirmed as the closer fit, and no new skill is created; the request is routed there instead.
- Example 2: A genuinely new need appears — "govern what an agent can do unattended across a full release lifecycle" — no existing skill covers this. A new skill, autonomous-execution-governance, is authored: prompt contract drafted, SKILL.md written, registry entry added, routing trigger added for phrases like "work autonomously" and "handle this end to end", and a routing test confirms it does not get confused with release-gating or change-management.
