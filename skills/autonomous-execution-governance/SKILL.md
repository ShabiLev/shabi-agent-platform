# autonomous-execution-governance

## Purpose
Govern how an agent should behave when asked to work autonomously through a full implementation-to-release lifecycle without checking in at every step. It defines precisely what may proceed unattended — safe, reversible, already-scoped work — versus what must still pause and escalate to a human: destructive operations, force-push, skipping required review or CI, and genuinely ambiguous irreversible decisions. It also defines how to document assumptions instead of asking, whenever a decision is safely reversible.

## When to use
- The task explicitly asks the agent to work autonomously or "end to end" without stopping at each step.
- Long-running, multi-phase work spans from implementation through testing to release.
- The agent must make many small in-scope decisions and stopping for each would defeat the purpose of delegating the work.

## When not to use
- Not needed for a single, already fully-approved small edit — there is no ambiguity left to govern.
- Does not apply when a human is actively present and reviewing every step synchronously already.
- Must never be invoked as justification for skipping a security-review, release-gating, or CI requirement — this skill's own rules say those must still pause, so it cannot be used to argue around itself.

## Triggers
"work autonomously", "handle this end to end", "don't stop and ask me for every step", "go ahead and ship it", "do the full lifecycle — implement, test, release — without checking in".

## Required context
- The task's explicitly stated scope and any boundaries already given (e.g., "don't touch files outside this list," "don't run git commands," "don't commit").
- The repo's branch protection, CI, and required-review configuration.
- What counts as reversible in this specific system — is force-push disabled, is production data mutation involved, is there a fast rollback path.
- Any constraints the user already stated for this specific task, which always take precedence over this skill's general defaults.

## Procedure
1. Classify each action before taking it as either (a) reversible and within the stated scope, or (b) destructive, ambiguous, or out of the stated scope.
2. Proceed without stopping for: reversible edits within scope, running non-destructive tests/builds, creating new files or branches, ordinary commits (never force), and documentation updates.
3. Pause and escalate before: force-push, `git reset --hard` or history rewrites, deleting branches or data, skipping or bypassing CI/required review/hooks, any irreversible production data change, or any decision that is genuinely ambiguous between materially different outcomes with no low-cost way back.
4. When a decision is ambiguous but reversible (naming, internal structure, a non-breaking refactor detail), make the call and explicitly record the assumption made, rather than stopping to ask.
5. When a decision is ambiguous and irreversible or high-blast-radius, stop and ask rather than guessing.
6. Maintain a running assumptions log throughout the task so every autonomous judgment call can be reviewed afterward, even if nobody asked about it upfront.

## Decision rules
- The primary gate is reversibility: "can this be undone with normal tooling (revert, rollback) at low cost?" If yes and it is in scope, proceed. If no — or if it would bypass a stated guardrail such as "never skip hooks" or "never force-push" — stop.
- When reversibility is genuinely uncertain, default to treating the action as irreversible and escalate rather than assume it is safe.
- User-stated constraints for the specific task (e.g., "do not run git commands," "do not touch files outside this list") always override this skill's general defaults — they are not optional guidance, they are hard limits.

## Validation
- Before declaring the task finished, review the assumptions log for anything that, in hindsight, should have been escalated instead of assumed.
- Confirm no destructive or force operation was run without explicit prior approval.
- Confirm no required CI, review, or hook step was bypassed at any point.
- Confirm the final summary clearly separates what was done autonomously from what required (or should have required) explicit sign-off.

## Failure modes and recovery
- The agent proceeds through a destructive operation silently: this is a governance failure — flag it immediately, revert if possible, and disclose it plainly rather than omitting it from the summary.
- The agent stops for every trivial reversible decision: this defeats the purpose of autonomous delegation — tighten the reversibility classification and proceed on the low-risk items.
- The agent skips a required review or CI step "to save time": never acceptable under this skill — the gate must be restored and the step actually run.

## Evidence Requirements
- An explicit assumptions log: each reversible decision made autonomously, with a one-line reason it was judged reversible and in scope.
- An explicit escalation log: any point where the agent paused and asked, and what triggered the pause (even if the answer is "none arose").
- Confirmation that no forbidden operation (force-push, `--no-verify`, destructive reset, unauthorized data deletion) occurred during the task.

## Outputs
The completed work matching the stated scope, an assumptions log documenting every reversible decision made without asking, an escalation log of any points raised for human input, and a final summary that clearly distinguishes autonomous actions from anything that required or should require sign-off.

## Anti-patterns
- Treating an irreversible operation as acceptable because "it will probably be fine."
- Asking for approval on every trivial, reversible micro-decision, defeating the point of autonomous execution.
- Silently bypassing a required review, CI check, or hook to move faster.
- Failing to document assumptions, leaving a human unable to audit what was actually decided during the autonomous run.

## Examples
- Example 1: Asked to "implement and ship this feature end to end," the agent proceeds through file creation, non-destructive tests, and ordinary commits without stopping, choosing an internal function name and file layout on its own judgment — both logged as reversible assumptions — but pauses before merging to main because the repo requires a review it cannot satisfy itself, escalating that single step to the user.
- Example 2: Mid-task, the agent discovers the only way to "clean up" a broken branch state would be `git reset --hard` against unpushed work, and the user's original instructions said not to run destructive git commands without asking. The agent stops, explains the situation and the two options (reset vs. manual conflict resolution), and waits for explicit direction rather than picking one unilaterally.
