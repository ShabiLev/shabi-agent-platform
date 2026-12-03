# knowledge-ingestion-graph

## Purpose
Turn unstructured knowledge — documents, code, git history, decisions, issues, chat threads — into a structured, retrievable, second-brain-style representation rather than a pile of undifferentiated notes. This skill covers classification and tagging, entity and relationship extraction, source provenance, confidence scoring, staleness tracking, cross-linking, and packaging retrieval-ready "context packs" so future work (a new task, a new agent session, a new team member) can quickly load exactly the relevant, trustworthy context instead of re-discovering it from scratch.

## When to use
- Ingesting a batch of documents, design docs, PRDs, or meeting notes into a structured knowledge base.
- Extracting decisions, rationale, and open questions from git history, commit messages, PR descriptions, or issue threads.
- Building a "context pack" to hand off a task, onboard a new contributor, or brief an agent on a specific subsystem.
- Reviewing an existing knowledge base for staleness (facts that may no longer be true) or for missing cross-links between related entities.
- Consolidating scattered knowledge about a specific entity (a feature, a service, a decision, a person's area of ownership) into one retrievable unit.

## When not to use
- One-off, throwaway lookups where no persistent structured representation is needed — a direct search/answer is faster and this skill's overhead is not justified.
- Real-time monitoring/alerting data (that belongs in observability-engineering, not a knowledge graph).
- Purely generative content creation (writing a new PRD from scratch) — use prd-spec or documentation workflows; this skill is about ingesting and structuring existing knowledge, not authoring new content.

## Triggers
- "Turn these docs into a knowledge base", "extract the decisions from this git history", "build a context pack for X", "what do we know about Y and where did it come from", "is this documentation stale", "cross-link these related issues/decisions".

## Required context
- The source material to ingest (documents, repository paths, git log range, issue tracker export, chat/meeting transcript) and its time range or version, since provenance and staleness both depend on knowing exactly what was ingested and when.
- The target structure or schema already in use, if one exists (entity types, tag taxonomy, existing context-pack format), so new ingestion is consistent with what is already there rather than starting a parallel, incompatible structure.
- The intended consumer of the resulting context pack (a specific task, a new team member, a future agent session) since that shapes what level of detail and which entities are worth extracting versus what can be safely summarized or dropped.
- Any known-authoritative sources that should override conflicting older material (e.g., "the latest ADR supersedes the original design doc") so confidence scoring can reflect that hierarchy.

## Procedure
1. Classify each source document/artifact by type (decision record, design doc, bug report, meeting note, code comment, commit) and by domain/topic tags, using existing taxonomy if one is defined rather than inventing a parallel one.
2. Extract entities (features, services, people/roles, decisions, components) and the relationships between them (depends-on, supersedes, owned-by, caused-by, related-to) as explicit structured records, not just prose summaries — the relationships are what make the result a graph rather than a document pile.
3. Attach source provenance to every extracted fact: the originating document/commit/issue, its date, and (where relevant) its author, so any consumer can trace a claim back to where it came from.
4. Assign a confidence score to each extracted fact based on source reliability and directness: a fact stated explicitly in an approved decision record is high confidence; a fact inferred from an offhand chat comment or an old draft is lower confidence; conflicting facts from different sources must both be recorded with their respective confidence rather than silently resolved in favor of one.
5. Assign a staleness signal to time-sensitive facts: record the "as-of" date and, where determinable, whether a newer source has since superseded it; flag facts older than a reasonable freshness threshold for the domain (this threshold should be set per-domain, since a security-related fact stales faster than a foundational architecture decision).
6. Cross-link related entities and facts explicitly (e.g., link a bug report to the design decision it contradicts, link a decision record to the code it governs) so retrieval surfaces the full relevant neighborhood, not just the single matching document.
7. Package the ingested material into retrievable "context packs" scoped to a specific entity or task: a context pack should contain the entity's key facts, their provenance and confidence, relevant cross-links, and known staleness/open-question flags, sized so a future consumer can load it without wading through the full raw source set.
8. Record what was NOT captured (out-of-scope sources, ambiguous facts that could not be confidently classified) so future ingestion passes know what remains to be processed rather than assuming completeness.

## Decision rules
- If a fact cannot be traced to a source, do not include it in the structured representation as if it were established knowledge — either trace it or explicitly mark it as unsourced/low-confidence.
- If two sources conflict, record both with their provenance and confidence rather than silently picking one; only collapse to a single answer when there is an explicit authority hierarchy (e.g., a newer approved decision record explicitly supersedes an older draft).
- If a fact is time-sensitive (staffing, current status, in-progress state) and its source is older than the domain's freshness threshold, mark it stale rather than presenting it as current.
- If an existing taxonomy or context-pack schema already exists in the target knowledge base, extend it rather than introducing a second, incompatible classification scheme.
- If the intended consumer and use case for a context pack is unclear, default to including provenance and confidence for every fact rather than omitting it for brevity — a context pack without traceability is not trustworthy enough to build decisions on.

## Validation
- Every extracted fact has a traceable source (document/commit/issue + date), or is explicitly marked unsourced.
- Every extracted fact has an assigned confidence level, with the reasoning for low-confidence assignments stated.
- Time-sensitive facts have an "as-of" date and a staleness flag where the source is older than the domain-appropriate threshold.
- Entities relevant to the ingested material are cross-linked to related entities/decisions, not left as isolated records.
- Any resulting context pack is scoped to a specific entity/task and does not silently omit conflicting or stale information to appear cleaner.

## Failure modes and recovery
- A context pack presents conflicting historical facts as if they were a single settled answer: identify the conflict, restore both versions with provenance, and only collapse them if an explicit authority hierarchy justifies it.
- Extracted "facts" turn out to be unsourced summarization drift (a claim that sounds plausible but does not trace back to any actual source document): remove or explicitly mark as unverified; do not let confident-sounding phrasing substitute for traceability.
- A knowledge base grows stale silently because no staleness tracking was applied at ingestion time: retrofit an "as-of" date pass over existing entries and flag anything past the domain's freshness threshold before it is used to make a decision.
- Cross-linking was skipped, so retrieval for one entity misses directly relevant, contradicting, or superseding information recorded elsewhere: run a cross-link pass keyed on shared entities/topics to catch missed connections.
- A new ingestion pass invents a parallel tag taxonomy or context-pack format instead of reusing the existing one, fragmenting the knowledge base: reconcile the new material into the existing schema rather than maintaining two.

## Evidence Requirements
- Full source list (documents/commits/issues, with dates) that was actually ingested for a given pass.
- Per-fact provenance links and confidence assignments in the structured output.
- Explicit staleness flags with the threshold/logic used to set them.
- A list of what was excluded or left ambiguous during ingestion, so scope is auditable.
- For any conflict-resolution decision, the authority rule used to justify it.

## Outputs
- A structured knowledge representation (entities, relationships, tags) reflecting the ingested source material, consistent with any existing schema.
- One or more retrieval-ready context packs scoped to specific entities/tasks, each with facts, provenance, confidence, cross-links, and staleness flags.
- A gap/exclusion list noting what was not captured or remains ambiguous.
- A staleness report flagging time-sensitive facts that have aged past their domain-appropriate freshness threshold.

## Anti-patterns
- Producing a clean-looking summary that silently drops source attribution, making every fact look equally authoritative regardless of where it actually came from.
- Resolving conflicting historical information by simply picking whichever source was read most recently, without an explicit authority rule.
- Treating all facts as permanently valid with no staleness tracking, so outdated status/ownership/architecture information keeps getting surfaced as current.
- Building entities and facts without relationships between them, producing a document pile with extra tags rather than an actual knowledge graph.
- Inventing a new tagging/context-pack schema for each ingestion pass instead of extending the one already in use, fragmenting retrieval across incompatible structures.

## Examples
- Ingesting a repository's git history surfaces two commits with contradictory rationale for the same config value (one commit message says "set to 30s for load testing", a later one says "set to 5s per incident postmortem"); both are recorded with their commit hashes and dates, and the later, incident-linked commit is marked higher confidence and current, while the load-testing rationale is marked superseded.
- A context pack built for "the notification permission flow" links the current implementation to the specific ADR that changed it in response to an Android API 33 permission change, so a future contributor sees both what the behavior is and why, rather than just the current code.
- An older design doc claims a service "will be migrated to a new queue by Q2"; ingestion marks this fact as stale because no later source confirms the migration occurred, and flags it for a status check rather than presenting it as settled fact.
