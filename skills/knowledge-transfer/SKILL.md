# knowledge-transfer

## Purpose
Produce a knowledge-transfer (KT) document that lets a new engineer, a new agent, or a receiving team take over a project without a live handoff session. The document is assembled from project files, git history, architecture docs, prior decisions, issue/backlog records, release history, and open risks. Its defining requirement is not just completeness but honesty about certainty: every claim in the document must be traceable to a specific category of confidence, and those categories must never be merged into one another.

## When to use
- A maintainer is leaving the project, going on extended leave, or handing off to another team.
- A new team member or agent needs to become productive on a codebase they did not build.
- A project phase or milestone is closing and tribal knowledge scattered across chats, commits, and heads needs to be consolidated into one durable artifact.
- Someone explicitly asks "what does a new person need to know to take this over" or "write a handoff doc."

## When not to use
- Not for routine status updates or release notes — that belongs to change-management.
- Not for the pre-implementation design trade-off record — solution-architecture-design owns documenting why an architecture was chosen before code exists.
- Not during an active production incident — incident-response's postmortem is the correct document there, not a general KT doc.
- Do not run this skill first if the project's existing docs are already suspected of being stale; run documentation-accuracy-review first, otherwise the KT doc will silently launder wrong documentation into "verified" facts.

## Triggers
"write a knowledge transfer doc", "handoff document for this repo", "I'm leaving the project", "new dev is joining, brief them", "brain dump this project before I go", "what does someone need to know to take this over".

## Required context
- Read access to the actual source tree, not just summaries of it.
- Git history (log, blame, tags/releases) to reconstruct historical decisions and timeline.
- Existing README, architecture docs, and any ADRs.
- Issue tracker or backlog export, and prior incident postmortems, if they exist.
- If any of these sources are unavailable, that gap must be recorded, not silently dropped from the output.

## Procedure
1. Inventory which of the required sources actually exist in this environment; explicitly note any that are missing rather than proceeding as if they don't matter.
2. Extract **verified facts**: only things you can directly confirm right now by reading the current code, config, manifest/lockfile versions, or running a safe check.
3. Extract **historical facts**: things established from git log, changelogs, commit messages, or closed issues — true of the past, not necessarily still true today, and labeled as such.
4. Extract **assumptions**: reasonable inferences that could not be directly confirmed (e.g., "this queue is probably used for retries based on its name" without confirming code behavior).
5. Write **recommendations**: forward-looking, clearly-opinionated suggestions for the next owner — never phrased as if they were current fact.
6. Write **unknowns**: an explicit list of real open questions nobody could answer from the available material. A nontrivial project with an empty unknowns section is itself suspicious and should be double-checked.
7. Cross-check every verified fact against the current code one more time before finalizing, to catch anything that was actually copied from stale documentation.
8. Assemble the final document with the five categories as clearly separate, labeled sections — never interleaved sentence by sentence.

## Decision rules
- If a fact cannot be tied to a specific file path/line, command output, or git SHA, it is not "verified" — downgrade it to assumption or historical.
- When unsure whether something is still current or only historical, default to historical and flag it for the reader to re-verify.
- Code and current configuration outrank documentation as the source of truth for "verified"; when they conflict, note the doc as stale rather than trusting it.
- A recommendation must never be phrased in a way that could be mistaken for a fact ("X should be refactored" is a recommendation; "X is refactored" would need evidence to be a fact).

## Validation
- Re-read the produced document section by section: every entry under Verified Facts must carry a concrete evidence pointer.
- Confirm no sentence mixes categories (e.g., a fact sentence that quietly contains an unverified assumption).
- Confirm the Unknowns section is non-empty for any project of real size, or justify why it is genuinely empty.
- Confirm every source gap noted in step 1 of the procedure is reflected somewhere in the document (e.g., "issue tracker was not accessible; backlog history is incomplete").

## Failure modes and recovery
- Assumption written as verified fact: re-audit the section and move the sentence to Assumptions with a note on why it wasn't confirmable.
- Unknowns section skipped because it feels like an admission of incompleteness: it is mandatory even if short — a single honest unknown is more useful than false completeness.
- Relying only on comments/README instead of checking actual code: re-verify against the running code or config before finalizing.
- Git history unavailable: state this explicitly in Required Context / gaps rather than silently omitting the Historical Facts section.

## Evidence Requirements
- Every verified fact needs a pointer: file path and line, command and output, or git SHA.
- Every historical fact needs a commit hash, tag, or changelog entry reference.
- Assumptions and recommendations must be labeled as such and must not claim evidence they do not have.

## Outputs
A single knowledge-transfer markdown document containing, at minimum, separately labeled sections: Verified Facts, Historical Facts, Assumptions, Recommendations, and Unknowns/Open Questions, organized around supporting content such as architecture overview, key decisions, known issues, release history, and open risks.

## Anti-patterns
- A single merged "Background" section blending facts, assumptions, and opinions.
- Presenting assumptions or recommendations as settled fact.
- Skipping direct code inspection and trusting only comments or older docs.
- Producing a document with no unknowns for a project that clearly has open questions.

## Examples
- Example 1: A developer is leaving in two weeks. The KT doc is built from git log (historical facts: "auth was rewritten in commit abc123 six months ago"), current code (verified fact: "the API currently authenticates via JWT in `auth/middleware.py:42`"), and an explicit unknown ("no one could confirm why the legacy `/v0` routes are still mounted — nobody who wrote them is available").
- Example 2: The team asks for a KT doc but the README describes a deployment process that documentation-accuracy-review previously flagged as broken. The KT doc must not present the README's deployment steps as verified fact; it must cite the accuracy review finding and list the correct, currently-working deployment steps as verified, with the stale README noted as a known documentation gap.
