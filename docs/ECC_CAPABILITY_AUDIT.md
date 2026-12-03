# ECC Capability Audit for Shabi v0.3.0

## Audit metadata

| Field | Verified value |
|---|---|
| Source | `https://github.com/affaan-m/ECC` |
| Exact upstream revision | `dcbf95bf63dc67701564198df9c3451940a2ca83` |
| Commit time | `2026-08-16T02:12:41Z` |
| Audit date | `2026-08-16` |
| ECC version | `2.2.0` |
| License | MIT, Copyright (c) 2026 Affaan Mustafa |
| Method | Fresh read-only clone plus `git ls-remote`; source and selected tests inspected |

The exact audited tree is
<https://github.com/affaan-m/ECC/tree/dcbf95bf63dc67701564198df9c3451940a2ca83> and its
[license](https://github.com/affaan-m/ECC/blob/dcbf95bf63dc67701564198df9c3451940a2ca83/LICENSE)
is the authoritative license evidence.

## Authority boundary

ECC is a reference implementation, not a runtime dependency or authority. Shabi's
Conductor, registries, project adapters, evidence policies, independent review chain,
release governance, and FlowProof boundary remain authoritative. No ECC agent, skill,
command catalog, configuration, secret, telemetry, or user data was copied.

Inventory counts (68 agents, 285 `SKILL.md` files, 94 commands, and 256 JavaScript/Python
test files) describe the inspected tree; they are not quality evidence.

## Decision legend

- **A** Shabi is already better; keep Shabi.
- **B** Duplicate; do not import.
- **C** Useful concept; implement clean-room in Shabi terms.
- **D** Useful low-level pattern; adapt only with provenance and license compliance.
- **E** Not relevant.
- **F** Unsafe or incompatible; reject.
- **G** Future consideration.

## Capability decision matrix

| Capability | ECC evidence | Decision | Shabi integration / security delta |
|---|---|---|---|
| Session lifecycle | `hooks/hooks.json`, `scripts/hooks/session-start.js`, `session-end.js`, `scripts/lib/session-adapters/` | C/D | Vendor-neutral registered events and thin mappings; no harness event names in core. |
| Runtime hooks | `hooks/README.md`, `scripts/lib/harness-adapter-compliance.js` | C/D/F | Registered handler IDs only; reject inline shell, tmux blockers, and arbitrary execution. |
| Checkpointing | `commands/checkpoint.md`, `scripts/harness-audit.js` | C/F | Typed atomic state; never auto-stash, commit, or trust a Markdown checklist. |
| Context persistence | `schemas/memory.schema.json`, `memory-vault-format.js`, `memory-vault.js` | C/D | Bounded, secret-rejecting, project-scoped records; no raw transcript. |
| Resume | `commands/resume-session.md`, `session-start.js` | C/F | Compare repository, branch, SHA, dirty state and evidence freshness; stale by default on divergence. |
| Continuous learning | `skills/continuous-learning-v2/`, `hooks/observe.sh` | C/F | Minimum structured data; reject raw prompt/tool capture and background auto-learning. |
| Instincts | `instinct-cli.py` | C/F | Deterministic confidence from independent evidence; no stored/model confidence default. |
| Skill evolution | `skill-evolution/`, `commands/evolve.md` | C/F | Generate inert candidates only; no executable artifact creation. |
| Promotion | `commands/promote.md`, `instinct-cli.py` | A/C/F | Hash-bound staged proposal, blocking gates and review; reject `--force` and direct global writes. |
| Pruning | `commands/prune.md` | C/F | Report/archive-first and lineage protection; no default deletion. |
| Capability evals | `skills/eval-harness/SKILL.md` | C | First-class schemas, deterministic graders, versioned runs and evidence. |
| Regression evals | `scripts/lib/skill-improvement/evaluate.js` | C/F | Explicit blocking baseline comparison; reject delta-only promotion. |
| `pass@k` / `pass^k` | prose in `skills/eval-harness/SKILL.md` | C | Native repeated-run math; never report reliability from one run. |
| Verification loop | `skills/verification-loop/SKILL.md` | A/C/F | Project-aware registered checks; reject hard-coded npm/TS/Python commands and 80% target. |
| Runtime security scanning | `skills/security-scan/SKILL.md` | C/D | Deterministic read-only Shabi scanner; external AgentShield is not bundled or authoritative. |
| Agent/hook/MCP scanning | `mcp-configs/mcp-servers.json`, `scripts/lib/mcp-inventory/` | C/D/F | Structured findings; reject auto-fix, unpinned `npx`, broad filesystem, plaintext secrets. |
| Multi-harness distribution | `harness-capabilities.js`, `install-targets/` | D | Canonical source, explicit capability matrix, dry-run, managed paths, backup and rollback. |
| Claude adapter | `.claude-plugin/plugin.json`, hook and installer code | D/F | Add-only managed skill subtree; no overwrite of settings or importing its hook graph. |
| Codex adapter | `.codex-plugin/plugin.json`, `hooks/codex-hooks.json`, `.codex/AGENTS.md` | D/F | Detect/report partial support; reject `approval_policy=never` and broad default MCP config. |
| Generic adapter | harness compliance docs | D/G | Deterministic reference export; hooks remain explicitly unsupported. |

Exact evidence paths are relative to the audited SHA. The most relevant upstream groups are
[memory](https://github.com/affaan-m/ECC/tree/dcbf95bf63dc67701564198df9c3451940a2ca83/scripts/lib),
[learning](https://github.com/affaan-m/ECC/tree/dcbf95bf63dc67701564198df9c3451940a2ca83/skills/continuous-learning-v2),
[hooks](https://github.com/affaan-m/ECC/tree/dcbf95bf63dc67701564198df9c3451940a2ca83/hooks), and
[MCP configurations](https://github.com/affaan-m/ECC/tree/dcbf95bf63dc67701564198df9c3451940a2ca83/mcp-configs).

## Provenance and license policy

This release uses clean-room implementations informed by concepts and documentation. It
does not contain copied ECC source. If later work substantially adapts or copies a pattern,
the change must record repository, exact SHA, exact path, reuse mode, security delta, and
the MIT notice in `THIRD_PARTY_NOTICES.md` before merge.

## Explicit rejections and deferrals

Rejected: forced/automatic promotion, direct learned-skill writes, raw transcript learning,
hard-coded verification and coverage policy, arbitrary executable hooks, tmux enforcement,
unreviewed auto-fix, broad or unpinned MCP installation, permissive/yolo approval profiles,
and self-evaluation as release authority.

Deferred: portable memory MCP, richer live harness discovery, telemetry dashboards, and
optional pinned AgentShield/EvalView interoperability.

## Audit limitation

ECC source and tests were inspected. A targeted upstream test attempt stopped before test
execution because the fresh clone did not have dependencies installed (`Cannot find module
'ajv'` from `tests/lib/memory-schema.test.js`). This audit therefore makes no claim that ECC's
tests pass.
