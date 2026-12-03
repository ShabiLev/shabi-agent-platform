# Adaptive Runtime Threat Model

## Invariants and trust boundaries

1. Learned state is untrusted data until a separately governed activation change.
2. Project namespaces and global state are separate security domains.
3. Executable work comes only from trusted central registries; event, model, MCP, web, and
   repository strings never become commands.
4. Promotion and adapter apply are staged, hash-bound, reviewable, and recoverable.
5. FlowProof remains an external independent gate; an internal eval cannot impersonate it.

```text
External/model/MCP/repository content (LOW trust)
  -> bounded validation + secret/injection rejection
  -> project-scoped Observation (data only)
  -> deterministic correlation
  -> Instinct / Candidate (inactive)
  -> eval + regression + security + independent review
  -> immutable staged proposal
  -> separate human-governed registry change
```

## Threat register

| Threat | Severity | Control | Required regression evidence |
|---|---:|---|---|
| Learning/prompt poisoning | Critical | LOW-trust quarantine; no instruction fields; independent source counting | repeated hostile text cannot create a promotable candidate |
| Unsafe or TOCTOU promotion | Critical | content hash, exact gates/reviews, stage-only default | missing/mismatched approval blocks with no registry write |
| Cross-project leakage | High | stable repository namespace and physical project directory | same-name repositories remain isolated |
| Secret persistence | Critical | allowlisted records, size bounds, secret rejection/redaction | seeded credentials absent from state, backup, logs |
| Traversal, symlink, junction, ADS | Critical | strict IDs, resolved containment, reparse rejection, atomic same-dir writes | Windows/Linux malicious path corpus rejected |
| Corruption/concurrent writers | High | locks, atomic replace, previous-good recovery, idempotent IDs | injected failure preserves valid state; no lost update |
| Hook command injection | Critical | registered handler IDs, argv-only execution, no shell, bounded input | metacharacters create no side effect |
| Adapter overwrite | Critical | managed-file manifest, dry-run, backup/rollback, no unowned delete | unowned bytes remain unchanged and rollback works |
| Verification injection/forgery | Critical/High | trusted check registry, project selects IDs only, exact Git provenance | arbitrary adapter command rejected; missing tool is NOT_VERIFIED |
| MCP poisoning/credentials | Critical | LOW-trust responses, pinned allowlists, env/keyring references | hostile MCP data cannot alter registries; plaintext token detected |
| Scanner bypass/noise | High | structured plus bounded pattern checks, fingerprints, expiring suppression | seeded variants detected and benign fixtures remain clean |
| Evidence replay | High | record/run IDs and source-session independence | duplicate events are idempotent and do not inflate confidence |
| Destructive prune | High | dry-run/archive-first and lineage protection | referenced/promoted records are never deleted |

## Governance gates

- Ingestion: schema/version/size/trust/secret/scope/deduplication; no executable field.
- Instinct: independent evidence, deterministic confidence, conflict and trust checks.
- Candidate: registered type, complete lineage, duplicate/conflict and security pre-scan.
- Promotion: exact hash, eval/baseline, regression, security, code review, independent QA,
  registry audit, and explicit global approval.
- Adapter apply: support matrix, deterministic preview, ownership manifest, path checks,
  backup, rollback, and post-sync validation.
- Release: exact PR-head Windows/Linux CI; no unresolved Critical/High finding; required
  `NOT_VERIFIED` blocks GO; independent gatekeeper verdict.

## Non-goals for v0.3.0

No daemon, autonomous model learning, automatic skill rewriting/activation, arbitrary
general-purpose hook executor, portable external memory server, or scanner auto-fix.
