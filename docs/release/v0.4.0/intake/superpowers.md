# obra/superpowers intake: per-skill dispositions (spec D, P1-D-01)

Retrieved 2026-11-28 from https://github.com/obra/superpowers via read-only public GitHub API (no clone, no execution).
Commit `22f0b463e7a5e579904dd6211a520321035526f7` (main (v7.0.2 per upstream-sources.yaml)). License: **MIT**, Jesse Vincent (Copyright 2025).

Machine-readable source of truth: `superpowers-dispositions.yaml` (validated by `tests/test_superpowers_dispositions.py`).

## Constraints applied to every decision

- No competing conductor: the Shabi Conductor remains the only router.
- No conflicting prompt injection (mandatory skill-invocation bootstrap is not adopted).
- No destructive upstream rules (force-delete of branches/worktrees, discard without Shabi approval gates).
- License: Copying any upstream text requires retaining the MIT copyright notice and permission text. This intake copies none; Shabi capabilities are independently authored and only the ideas are adopted. No trademark or endorsement claim.

Decision vocabulary: **adopt-concept** = idea adopted, implemented independently in Shabi's own words/mechanisms; no upstream text copied.; **extend** = Shabi already has the capability; the upstream idea strengthens or complements it.; **replace** = Shabi has a stronger, mechanism-backed implementation; the upstream prose-only behaviour is superseded.; **reject** = not adopted.

## Summary

| Upstream skill | Purpose | Decision | Shabi mapping |
| --- | --- | --- | --- |
| `brainstorming` | Mandatory design exploration before any creative work (features, components, behaviour changes). | adopt-concept | agents: product; skills: requirements-elicitation, prd-authoring; workflows: feature, requirements-to-tdd |
| `diagnosing-superpowers` | Post-mortem of a Superpowers session from transcripts on disk, optionally preparing an upstream bug report or GitHub issue. | reject | none |
| `dispatching-parallel-agents` | Dispatch one agent per independent problem domain when 2+ tasks share no state or sequential dependency. | replace | agents: autonomous-project-executor; skills: task-decomposition; workflows: autonomous-project-execution; code: src/shabi_platform/engineering/parallel.py, src/shabi_platform/engineering/dispatch.py |
| `executing-plans` | Execute a written implementation plan inline in the current session with review checkpoints. | extend | agents: autonomous-project-executor; skills: autonomous-execution-governance, task-decomposition; workflows: autonomous-project-execution; code: src/shabi_platform/plan_lifecycle.py, src/shabi_platform/engineering/checkpoint.py |
| `finishing-a-development-branch` | After tests pass, present integration options (merge, PR, keep, discard) and clean up the worktree. | adopt-concept | agents: release-manager; skills: release-gating, change-management; workflows: release; code: src/shabi_platform/engineering/worktrees.py |
| `receiving-code-review` | Evaluate review feedback technically before implementing; no performative agreement or blind implementation. | extend | agents: senior-qa; skills: code-review-practice; workflows: feature, bug-fix |
| `requesting-code-review` | Dispatch a reviewer subagent against a diff to verify work meets requirements before merge. | replace | agents: senior-qa, release-manager; skills: code-review-practice; workflows: feature, release; code: src/shabi_platform/engineering/dispatch.py |
| `subagent-driven-development` | Execute a plan task by task with a fresh implementer subagent and two-stage (spec then quality) review per task. | extend | agents: autonomous-project-executor, senior-qa; skills: task-decomposition, code-review-practice; workflows: autonomous-project-execution; code: src/shabi_platform/engineering/dispatch.py, src/shabi_platform/engineering/parallel.py |
| `systematic-debugging` | Find root cause before proposing fixes; includes root-cause tracing, defence in depth and condition-based waiting. | extend | agents: incident-root-cause-investigator; skills: root-cause-analysis, flaky-test-investigation; workflows: bug-fix, incident; code: src/shabi_platform/engineering/debugging.py |
| `test-driven-development` | Write the failing test first, watch it fail, implement minimally, refactor. | replace | agents: senior-qa; skills: test-driven-development, test-design, test-evidence-collection; workflows: requirements-to-tdd, feature, bug-fix; code: src/shabi_platform/engineering/tdd_runner.py |
| `using-git-worktrees` | Ensure an isolated workspace via native tools or git worktree fallback before feature work. | replace | agents: autonomous-project-executor; skills: safe-refactoring; workflows: autonomous-project-execution; code: src/shabi_platform/engineering/worktrees.py |
| `using-superpowers` | Session bootstrap forcing skill invocation before any response (a 1 percent chance a skill applies means it must be used). | reject | agents: shabi-conductor |
| `verification-before-completion` | No completion or success claim without running the verifying command and reading its output (evidence before assertions). | extend | agents: senior-qa, release-manager; skills: test-evidence-collection, release-gating; workflows: release, deployment-verification |
| `writing-plans` | Turn a spec into a multi-step implementation plan with bite-sized tasks before touching code. | adopt-concept | agents: solution-architect; skills: task-decomposition, requirements-elicitation; workflows: requirements-to-tdd, autonomous-project-execution; code: src/shabi_platform/plan_lifecycle.py |
| `writing-skills` | Create, edit and verify skills before deployment (TDD applied to skill authoring). | extend | agents: agent-system-architect; skills: agent-skill-authoring, eval-authoring; workflows: agent-system-change; code: src/shabi_platform/skillhub.py |

## Per-skill detail

### brainstorming (adopt-concept)

- Upstream files: SKILL.md, builder-check-prompt.md, scripts, visual-companion.md
- Rationale: Shabi already elicits requirements before implementation; the "design before code" idea is kept as an explicit workflow step. The visual companion and scripts are not adopted. The upstream "MUST use before any work" wording would act as a competing trigger, so Shabi routes via the Conductor instead.
- License/notice: None needed (concept only, no text copied).
- Gaps: No interactive design-dialogue helper; acceptable.

### diagnosing-superpowers (reject)

- Upstream files: SKILL.md, prompts, references, templates
- Rationale: Specific to diagnosing Superpowers itself and to filing issues with its maintainers; Shabi does not run Superpowers. Reading harness transcripts and drafting external issues raises privacy and external-side-effect concerns that Shabi policy gates behind explicit approval.
- License/notice: None (not adopted).
- Gaps: No generic session-transcript diagnosis capability exists in Shabi. Not requested for v0.4.0; no backlog item created.

### dispatching-parallel-agents (replace)

- Upstream files: SKILL.md
- Rationale: Shabi implements collision-free wave scheduling with per-task worktrees, bounded concurrency and honest NATIVE_DELEGATION/SEQUENTIAL_FALLBACK/NOT_CONNECTED labelling; the upstream guidance is prose only. Independence is checked on declared paths/artifacts, not asserted.
- License/notice: None needed (no text copied).
- Gaps: Live native subagent delegation is not verified; labelled accordingly in docs/ENGINEERING_LAYER.md.

### executing-plans (extend)

- Upstream files: SKILL.md, scripts
- Rationale: Shabi has a plan lifecycle and resumable checkpoints with evidence revalidation. The upstream idea of "stop and ask when blocked rather than guess" is consistent and is kept as part of execution governance.
- License/notice: None needed (concept only).
- Gaps: None identified beyond live-harness verification.

### finishing-a-development-branch (adopt-concept)

- Upstream files: SKILL.md
- Rationale: Green-tests-before-menu and explicit user choice are adopted. Rejected part: the upstream discard path force-deletes the branch and worktree; Shabi worktree removal never uses --force or recursive delete and refuses unmerged or dirty work unless the caller explicitly discards. No merge to a user branch happens without approval.
- License/notice: None needed (concept only).
- Gaps: No interactive four-option integration menu command; Shabi leaves the decision to the release workflow gates.

### receiving-code-review (extend)

- Upstream files: SKILL.md
- Rationale: Shabi review practice and review dispositions (docs/release/v0.4.0/REVIEW_DISPOSITIONS.md) already record accept/reject-with-reason per finding. The "verify the claim against the code before acting" principle is added as guidance.
- License/notice: None needed (concept only).
- Gaps: None identified.

### requesting-code-review (replace)

- Upstream files: SKILL.md, code-reviewer.md
- Rationale: Shabi assigns reviews to distinct eligible identities with exact head SHA and diff hash, refuses self-review, reports INDEPENDENCE_UNAVAILABLE and invalidates proofs on a new head. The upstream prompt template is not copied.
- License/notice: None needed (no text copied).
- Gaps: Independence of live reviewers is only as real as the identities supplied.

### subagent-driven-development (extend)

- Upstream files: SKILL.md, implementer-prompt.md, re-review-prompt.md, references, scripts, task-reviewer-prompt.md
- Rationale: Bounded worker briefs (hash-protected), review-chain assignment and per-task sandboxes cover the mechanism. The per-task spec-then-quality review ordering is adopted as a review-chain convention. Upstream prompts are not copied.
- License/notice: None needed (concept only).
- Gaps: Native subagent execution is not verified live.

### systematic-debugging (extend)

- Upstream files: SKILL.md, condition-based-waiting-example.ts, condition-based-waiting.md, defense-in-depth.md, find-polluter.sh, root-cause-tracing.md
- Rationale: Shabi has a structured debugging record plus validator. Upstream techniques (root-cause tracing, condition-based waiting instead of sleeps) enrich guidance only. find-polluter.sh and example code are not executed or copied; any future inclusion needs MIT notice retention.
- License/notice: Concept only now; a future copy of upstream scripts or markdown requires the MIT notice.
- Gaps: No test-pollution bisect tool in Shabi; flaky-test-investigation covers the process only.

### test-driven-development (replace)

- Upstream files: SKILL.md, writing-good-tests.md
- Rationale: Shabi runs RED/GREEN/REFACTOR through the execution runner with stored, hash-verified evidence and rejects fabricated records; upstream is behavioural prose. Shabi's own skill is already registered.
- License/notice: None needed (no text copied).
- Gaps: None identified beyond independent review.

### using-git-worktrees (replace)

- Upstream files: SKILL.md
- Rationale: Shabi owns a real worktree lifecycle (manifests as ownership markers, base SHA verification, overlap detection, no --force or recursive delete, foreign worktrees never touched) under a tool-owned state directory.
- License/notice: None needed (no text copied).
- Gaps: No dedicated Shabi skill file for worktrees; the mechanism lives in code and docs/ENGINEERING_LAYER.md.

### using-superpowers (reject)

- Upstream files: SKILL.md, references
- Rationale: It is a competing conductor and an aggressive prompt-injection pattern (mandatory skill use before even clarifying questions). The registry-driven Shabi Conductor is the sole router; adopting this would conflict with it.
- License/notice: None (not adopted).
- Gaps: None; this is a deliberate non-adoption.

### verification-before-completion (extend)

- Upstream files: SKILL.md
- Rationale: Core rule 5 of AGENTS.md already makes evidence mandatory; the upstream checklist of claim-to-required-proof and "verify agent success via the diff" is added as guidance and matches the mandatory completion gate in config/hook-dispatch.yaml.
- License/notice: None needed (concept only).
- Gaps: Completion-gate enforcement by a live harness hook is not verified.

### writing-plans (adopt-concept)

- Upstream files: SKILL.md
- Rationale: Shabi has task decomposition and a plan lifecycle with approval; the bite-sized, verifiable-task granularity idea is kept. Upstream plan template text is not copied.
- License/notice: None needed (concept only).
- Gaps: None identified.

### writing-skills (extend)

- Upstream files: SKILL.md, references, render-graphs.js
- Rationale: Shabi has skill authoring standards (docs/SKILL_STANDARD.md), registry validation and a skill hub with static inspection. The idea of testing a skill against a pressure scenario before release complements eval-authoring. render-graphs.js is not adopted.
- License/notice: None needed (concept only).
- Gaps: No automated skill pressure-test harness.

## Honest limits

- Descriptions come from upstream frontmatter and targeted line checks, not a full line-by-line read of every file.
- Every Shabi mapping is IMPLEMENTED_NOT_VERIFIED: see `docs/ENGINEERING_LAYER.md`. P1-D-01 stays open until an independent review of these decisions is recorded.
