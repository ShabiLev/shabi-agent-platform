# Adaptive Runtime and Learning (v0.3.0)

## Scope and authority

The adaptive runtime extends the existing capability graph; it does not replace the
Conductor or create a second capability system. Canonical definitions remain in Git
registries. Events, checkpoints, observations, eval runs, and evidence are mutable local
state and never become active capabilities by being stored.

The unreleased slash-command commit and this runtime ship as one combined v0.3.0. The
155-command registry remains canonical and is also the source for harness artifacts.

## Storage and isolation

The default state root is `~/.shabi/state`; use `--state-root` to select an isolated test
location. Each repository namespace is derived from its canonical Git remote (or resolved
root when no remote exists), hashed, and stored under a separate directory. Records are
bounded, redacted, atomic, previous-good recoverable, and protected by a cross-platform
lock. State must not be committed into consumer repositories.

Raw transcripts and executable learned fields are not accepted. Secret-like values are
redacted or rejected before persistence.

## Lifecycle CLI

```powershell
shabi checkpoint --session task-42 --label before-refactor `
  --context '{"next":"run focused tests","evidence":["issue-42"]}'
shabi resume <checkpoint-id>
shabi resume <checkpoint-id> --allow-stale
shabi context <checkpoint-id>
shabi history --session task-42
```

`--allow-stale` acknowledges divergence; it does not make old test evidence current.
Retention is explicit and archive-first in the runtime service. `shabi prune` is report-only
unless `--archive` is supplied and never deletes protected learning lineage.

## Learning lifecycle and trust

```text
Observation -> Instinct -> CandidateCapability -> staged promotion proposal
                                                       |
                                               never active automatically
```

```powershell
shabi learn "Use bounded evidence bundles" --source qa-review --trust MEDIUM `
  --source-session review-1 --evidence test-report-123
shabi evolve
shabi instincts
shabi evolve --instinct-id <id> --capability-type skill `
  --content '{"name":"bounded-evidence"}'
shabi promote <candidate-id> --expected-hash <sha256> `
  --gates-file gates.json --reviews-file reviews.json
shabi prune
```

Repository, model, MCP, web, and imported content is `LOW` trust. Replays from the same
source/session do not count as independent corroboration. Global candidates are blocked
until authenticated cross-project provenance receipts exist. `promote` requires schema, conflict, eval, regression,
security and registry-audit gates plus code, security and independent-QA approvals bound
to the exact content hash. Success means `STAGED`, with `active: false`; activation is a
separate reviewed registry change.
The approval is authenticated with Ed25519 over that exact hash, gate object, and review
object. The verifier public key is enrolled through a reviewed registry change; callers
can provide a signature but cannot replace the authority key at execution time.

A global candidate requires, for every project namespace it cites: (1) that namespace
listed in `learning/registry.yaml`'s `promotion.federated_projects` allow-list (empty by
default - a caller-supplied `--project-evidence` namespace is otherwise never even read),
and (2) an existing project-scope `promotion-staging` receipt in that namespace whose
content hash matches and whose authority signature verifies against this project's
configured `approval_public_key`. Both checks are enforced before any state is read from
the cited namespace, closing the cross-project read/leakage gap a namespace-guessing
caller could otherwise exploit.

## Evals and reliability metrics

Ten versioned deterministic evaluation definitions cover structured output, routing,
checkpoint staleness, idempotency, project isolation, promotion, missing verification
tools, scanner detection, and adapter rollback.

```powershell
shabi eval --list
shabi eval --definition security-secret-detection --execute --attempts 3 -k 2
shabi eval --definition promotion-governance --outputs .\eval-outputs.json -k 3
```

`--execute` invokes only a built-in allow-listed behavioral runner. Registry content
cannot provide code, shell, or arbitrary `argv`. `--smoke` is a synthetic grader
diagnostic and is never release evidence.

- `pass@1` is the first-attempt result.
- `pass@k = 1 - C(n-c,k)/C(n,k)` estimates at least one success from `k` samples.
- `pass^k = (c/n)^k` estimates all `k` independent attempts succeeding.
- When `n < k`, reliability is `NOT_VERIFIED`; the runner never substitutes a smaller `k`.

Model graders are intentionally unsupported in the core release. A future provider must
define privacy, cost, provenance, and non-self-certifying governance before it can grade.

## Project-aware verification

Projects select trusted central check IDs; they cannot inject commands:

```yaml
verification:
  enabledChecks: [python-compile, python-unit-tests]
```

```powershell
shabi verify --manifest examples/agent-platform-self/.shabi/project.yaml --repo .
```

The resolver combines adapter technologies, tools, quality gates, and repository markers.
Commands are fixed argv arrays, run with `shell=False`, bounded output, timeout, and exact
Git branch/SHA/dirty evidence. Missing tools, missing configuration, or no resolved checks
produce `NOT_VERIFIED`, never `PASS`.

## Security scanner

```powershell
shabi security-scan .
```

The scanner is deterministic and read-only. It covers source, registries, prompts, hooks,
scripts, adapters, MCP/project configuration, and generated text while skipping binary,
oversized, virtual-environment, build, and symlink targets. Findings include severity,
rule, file, line and remediation. Scanner success does not replace independent AppSec,
CodeQL, secret scanning, or authorized dynamic testing.

## Harness adapters

Current official Claude Code and Codex documentation both describe lifecycle hooks, but
event inventories and trust behavior are not identical. The registry reports each feature
instead of claiming parity. Codex project hooks depend on installed version and trust.
Sources reviewed on 2026-08-16: [Claude Code hooks](https://code.claude.com/docs/en/hooks),
[Codex hooks](https://developers.openai.com/codex/hooks/), and
[Codex skills](https://developers.openai.com/codex/skills/).

`hooks` is `PARTIAL` for Claude and Codex: the registry's `event_mappings` are a validated
contract (checked against `runtime/registry.yaml` event types) and
`shabi_platform.runtime.events.record_event` is a real, safe way to persist a mapped event.
Since v0.4.0 a hook dispatcher and an opt-in, project-scoped installer exist
(`engineering/hook_dispatcher.py`, `engineering/hook_install.py`; see
[ENGINEERING_LAYER.md](ENGINEERING_LAYER.md)), but live harness enforcement is NOT verified:
nothing is claimed as `ENFORCED` until a native-session verification record exists, and
`shabi sync` itself still never writes a harness settings file or a Codex hook script.
`checkpoints` is `INSTRUCTION_BACKED` for every adapter, the same as
`learning`: it is a harness-agnostic core-runtime feature (`shabi checkpoint`/`shabi resume`)
invoked manually, not an artifact sync generates.

```powershell
shabi adapters
shabi adapters codex
shabi sync claude C:\path\to\consumer       # deterministic dry-run
shabi sync claude C:\path\to\consumer --apply
shabi sync claude C:\path\to\consumer --rollback
```

Sync writes only a managed skill subtree generated from the canonical command registry.
It refuses unowned collisions and link/reparse targets, writes atomically, records hashes,
and retains backups for managed updates. It never overwrites settings, permissions, hooks,
MCP servers, or other user configuration. Generic hooks are `UNSUPPORTED`.

## Migration from v0.2.0

1. Upgrade the central platform checkout; do not copy capabilities into consumer repos.
2. Change the consumer platform pin to `0.3.0` only after compatibility review.
3. Optionally add `verification.enabledChecks` from `verification/registry.yaml`.
4. Run `shabi validate`, `shabi audit`, and `shabi verify`.
5. Harness sync is opt-in and dry-run by default; existing config is not overwritten.

Project adapter schema versions 1 and 2 remain supported. Existing v0.2 commands remain;
slash commands from the unreleased precursor are part of this combined v0.3.0 release.

## Failure and recovery

- Corrupt JSON: restore the previous valid backup when present.
- Lock timeout: no write occurs; identify the writer before retrying.
- Stale checkpoint: inspect reasons, re-run checks, or recover context with `--allow-stale`.
- Adapter collision: preserve the unowned file or select another target; do not bypass.
- Verification `NOT_VERIFIED`: install the tool or fix trusted check selection.
- Promotion `BLOCKED`: supply exact hash-bound gate/review evidence; there is no force flag.

See `docs/ADAPTIVE_RUNTIME_THREAT_MODEL.md`, `docs/ECC_CAPABILITY_AUDIT.md`, and the
learning, runtime-state, and promotion governance policies.
