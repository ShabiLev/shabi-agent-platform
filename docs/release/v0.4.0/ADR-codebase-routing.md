# ADR: codebase-intelligence routing tags (spec section 9)

Status: accepted for v0.4.0. Scope: `conductor/task-taxonomy.yaml`, governed tool `task_tags`.

## Context

Section 9 lists five potential task tags and says: "Do not add redundant tags merely for naming." Four already existed
(`codebase-investigation`, `impact-analysis`, `symbol-navigation`, `repository-orientation`). A verification review found
`cross-layer-trace` missing.

## Decision per tag

| Tag | Decision | Justification |
|---|---|---|
| `codebase-investigation` | kept (existing) | Exact call chains / locating an implementation. Routes to a symbol-level provider. |
| `impact-analysis` | kept (existing) | Blast radius / dependents. A different question from locating a symbol, so it prefers the graph-style provider. |
| `symbol-navigation` | kept (existing) | Exact symbol, references, implementation. Prefers the symbol-level provider. |
| `repository-orientation` | kept (existing) | Orientation and one-shot handoff overview. Also matches a packing tool. |
| `cross-layer-trace` | **added** | The question "how does a request/flow travel across UI, API, service and data layers" is not expressible with the others: `codebase-investigation` keywords describe one call chain, `impact-analysis` asks what depends on X, `repository-orientation` asks for a map. Section 9 routes "cross-layer flow" to the graph-style provider (Codebase Memory); a distinct tag lets the broker prefer it (`prefer_when_tags`) without widening the keywords of `codebase-investigation`. |

Keywords for `cross-layer-trace` deliberately avoid the bare phrase "end-to-end" (it belongs to the `autonomous` tag) and
generic words like "flow" alone, to keep false positives low.

## Routing behavior (unchanged principles)

- Candidates come from `governed_candidates` (tool `governance.task_tags`); the Tool Broker still decides and fails closed.
- One provider per `capability` is selected; alternatives are DEFERRED. Codebase Memory, Serena and Graft are therefore never
  loaded together automatically. Graft is `BLOCKED` (see `docs/release/v0.4.0/intake/dispositions.yaml`).
- Nothing here verifies any external tool; every candidate is `EXPERIMENTAL`/`BLOCKED` and `NOT_VERIFIED`.

## Tests

`tests/test_codebase_routing.py` (classification of each tag, true negatives, provider preference, no co-loading, this ADR).
