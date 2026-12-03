# Context & Memory Precedence Policy

## Rules
- The Shabi Platform is the single canonical memory. Order of authority (config/governance.yaml `memory_precedence`): user instruction, repository source, project adapter, canonical registries, approved runtime knowledge, external code index, external memory, unverified observation.
- Conflicts are surfaced (`resolve_claims`), never silently merged. A lower-ranked source never overrides a higher one; equal-rank disagreement is UNRESOLVED.
- External memory (claude-mem, Serena memories, compression-tool learning) is non-canonical (`canonical_memory: false`), disabled by default, and may enter Shabi knowledge only through the reviewed candidate workflow.
- Derived indexes (call graphs, symbol indexes) are evidence providers: consequential conclusions must be verified against repository source, mandatory for high-risk changes.

## Rationale
A stale or poisoned index must not outrank the code in front of the agent.

## Exceptions
None. A tool wishing to write to AGENTS.md or CLAUDE.md is denied.
