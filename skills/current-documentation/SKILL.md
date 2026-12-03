# current-documentation

## Purpose
Current-documentation exists to counter a specific, well-known failure mode of LLM-driven coding: relying on stale training-data memory of a library, SDK, or API's behavior when the real, currently-installed version has since changed its signature, defaults, deprecated an option, or renamed a field. This skill's job is to retrieve and use the actual current documentation for the dependency in question — via an up-to-date documentation source (e.g., Context7 or the library's own official docs/changelog) — before writing code against it or asserting how it behaves, and to explicitly reconcile any conflict between what the model "remembers" and what current docs say.

## When to use
- Before writing new code against any external library, SDK, framework, or API whose behavior you are not 100% certain is unchanged since training (which, practically, is most of them for anything version-sensitive).
- When a bug looks like it might be caused by a version mismatch between what the code assumes an API does and what it actually does now (e.g., a parameter renamed, a default changed, a method deprecated/removed).
- When the user names a specific version of a library/framework, or the repo's lockfile/manifest shows a version that could plausibly differ in behavior from what you recall.
- When integrating a new dependency for the first time in this codebase.
- Before recommending an upgrade path, migration, or "best practice" for a tool whose ecosystem moves quickly (JS frameworks, cloud SDKs, ORMs, testing frameworks).

## When not to use
- For stable, rarely-changing language fundamentals (core syntax of a mature language) where version drift risk is negligible — don't burn a lookup on `for` loop syntax.
- For internal, first-party code in this repo — that's just reading the code, not external documentation retrieval.
- When the task is to decide whether a dependency *should* be upgraded (versions, changelogs, compatibility trade-offs across a bump) — that broader decision belongs to dependency-upgrade; this skill is about confirming current behavior of what's already there or about to be added.
- When you already have current, verified documentation open/read in this same task and nothing about the target has changed since — don't re-fetch redundantly.

## Triggers
"how does X library work", "what's the current API for", "check the docs for", "is this still the correct method signature", "which version are we on", naming a specific package/SDK/framework version, unexpected runtime error suggesting an API mismatch (`TypeError: unexpected keyword argument`, `method not found`, `deprecated`), integrating a new package for the first time, "Context7", any request explicitly naming a library, framework, or vendor API by name.

## Required context
- The exact package/library/API name and, if available, the exact version in use in this project (check the manifest: package.json/requirements.txt/pyproject.toml/pom.xml/build.gradle/Gemfile, or the lockfile for a pinned resolved version).
- The specific behavior or signature in question — don't fetch "all of React docs," fetch the specific hook/API/config surface relevant to the task.
- Any existing code in the repo already using this library, to check whether the codebase's own usage pattern is itself outdated or was already written against the current version.
- Whether the project pins exact versions or floats a range, since floating ranges mean "current" must be checked against what's actually resolved/installed, not just the declared range.

## Procedure
1. Determine the exact library/framework/API and version actually in use in this project — read the manifest and lockfile rather than assuming the "latest" or "most commonly known" version is what's installed.
2. Identify precisely which behavior, method, config option, or pattern needs verifying — scope the lookup to that surface, not the whole library.
3. Retrieve current documentation for that exact surface via an available up-to-date source (e.g., Context7, the library's official docs site, its GitHub changelog/release notes) rather than answering from memory.
4. Compare what current docs say against what you recall / against what existing code in the repo does. Explicitly note any divergence: renamed parameter, changed default, added required field, deprecated method, breaking change between the version you recall and the version installed.
5. If a divergence is found, determine whether it affects the task at hand — a deprecation warning that doesn't block current behavior may not need action now, but a removed method or changed default that the code currently relies on is a live bug risk and must be flagged/fixed.
6. Prefer official/canonical sources (vendor docs, changelog, source code comments/type defs) over blog posts, Stack Overflow, or forum answers, which may themselves be stale.
7. When documentation is ambiguous, contradictory, or unavailable for the exact version, say so explicitly rather than filling the gap with training-data assumption — recommend a small verification script/test as the tie-breaker if feasible.
8. Write code against the confirmed-current API, and add a brief inline comment or note only where the current behavior is non-obvious or recently changed, so future readers aren't tripped by the same drift.
9. If the current docs reveal the codebase's existing usage elsewhere is already outdated (using a deprecated pattern), flag it as a separate, explicitly out-of-scope observation rather than silently fixing unrelated code.

## Decision rules
- If the installed version cannot be determined from the manifest/lockfile, treat the most conservative behavior (the older, more restrictive one) as the working assumption until confirmed, and say so.
- If current docs and model memory agree, proceed without extra caveats — no need to over-hedge when there's no actual conflict.
- If current docs and model memory disagree, current docs win; never proceed on memory once a conflict is found.
- If no authoritative current source is reachable at all, explicitly tell the user documentation could not be verified and flag the risk rather than silently proceeding as if verified.
- If the divergence found is a security-relevant behavior change (e.g., a default that used to be secure now defaults to insecure, or vice versa), treat it as high priority regardless of whether it was the original ask — mention it even if out of scope.

## Validation
- The specific version checked against matches (or is the closest available match to) the version actually declared/resolved in this project's manifest/lockfile.
- The retrieved documentation is dated/versioned clearly enough to confirm it's not describing a different major version.
- Any behavior claim used in written code or advice can be traced back to a specific doc passage or changelog entry, not to unstated recollection.
- Where a conflict with memory was found, the writeup states both what was assumed and what is actually current, not just the final answer.

## Failure modes and recovery
- **Fetching docs for "latest" when the project pins an older version**: leads to using APIs that don't exist yet in the installed version. Recovery: always check the manifest/lockfile version first, and fetch docs scoped to that version when the source supports version-specific docs.
- **Treating a blog post or forum answer as current documentation**: these calcify at the time they were written and may already be stale themselves. Recovery: prefer official docs/changelog; if using a secondary source, cross-check the officially documented current signature before relying on it.
- **No current-documentation lookup performed at all despite an unfamiliar/versioned API being used**: silently reproduces training-data-era code that breaks at runtime. Recovery: if a runtime error surfaces after the fact (e.g., "unexpected argument"), treat it as a signal to retroactively check current docs before patching further.
- **Overcorrecting — re-verifying extremely stable, low-drift APIs every time**: wastes effort and time. Recovery: reserve verification for genuinely version-sensitive or unfamiliar surfaces, not language basics.
- **Documentation ambiguous but proceeding anyway as if resolved**: silently guesses and states it as fact. Recovery: state the ambiguity explicitly and propose a quick empirical check (small test script) as the tie-breaker.

## Evidence Requirements
- The exact library/package name and version checked, sourced from the project's manifest/lockfile.
- A citation of what the current documentation actually states for the relevant surface (quote or precisely paraphrase the passage), not a general impression.
- An explicit statement of whether this matched or diverged from default model assumption, so reviewers know verification actually happened rather than being asserted.
- If documentation could not be retrieved, an explicit statement of that fact plus the resulting risk, never a silent fallback to memory presented as verified.

## Outputs
- Confirmed current API signature/behavior for the specific surface needed, with source.
- Code written against the confirmed-current behavior.
- A short note of any divergence found between memory and current docs, and how it was handled.
- A flag (not a fix, unless asked) if unrelated existing code in the repo is using an already-deprecated pattern.

## Anti-patterns
- Writing library-integration code purely from memory when a current, authoritative source was available and unused — the single most common cause of silently broken integrations.
- Fetching documentation for the newest major version of a library when the project is pinned two majors behind — produces code that won't run against what's actually installed.
- Treating one blog post as ground truth over the library's own official docs or changelog — secondary sources go stale too.
- Silently "fixing" unrelated deprecated usage elsewhere in the codebase while doing an unrelated task — scope creep dressed up as thoroughness.
- Asserting "this is the current API" without being able to point to where that was confirmed — indistinguishable from a guess to anyone reviewing later.

## Examples
**Example 1 — Adding a new API route using a Node.js web framework already in the repo.** The repo's package.json pins the framework at a specific major version. Before writing the new route with a body-parsing middleware pattern recalled from training data, check current docs/changelog for that pinned major version specifically — many frameworks changed built-in body parsing behavior across majors (e.g., a bundled parser becoming default versus requiring explicit middleware). Confirm which is true for the pinned version, then write the route accordingly, noting in the response which behavior was confirmed and against which version.

**Example 2 — Debugging a Python script that suddenly raises `TypeError: got an unexpected keyword argument` calling a third-party client library method.** Rather than guessing the correct parameter name from memory, check requirements.txt/lockfile for the exact installed version, retrieve current docs/changelog for that library at that version, and confirm whether the parameter was renamed or removed in a recent release. Fix the call against the confirmed-current signature, and note in the fix that the prior code was written against an older signature that no longer matches the installed version.
