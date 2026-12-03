# Community package review policy

A "community package" is anything contributed from outside the maintainers that adds capability: a skill, plugin, agent, workflow, domain pack,
command set or tool definition. This policy applies to contributions and to imports through `shabi hub`. No public package listing exists
and none may be created without the owner's explicit permission. Policy for tools: [`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md); capability
standards: [`AGENT_STANDARD.md`](AGENT_STANDARD.md), [`SKILL_STANDARD.md`](SKILL_STANDARD.md), [`WORKFLOW_STANDARD.md`](WORKFLOW_STANDARD.md).

## Principles

1. **Nothing is trusted by default.** A submitted package is inert data until reviewed and promoted.
2. **Nothing is executed during review.** Static inspection only (`shabi skill inspect`, `shabi hub import`); no network, no install scripts.
3. **Promotion needs a second person.** The approver must differ from the author/importer, using the platform approval mechanism
   (`plan_lifecycle.ApprovalAuthority`); self-approval is refused.
4. **Everything is recorded.** Source, commit SHA (or an explicit "unknown"), license, checksum and reviewer are stored in the append-only hub ledger.

## Review checklist

| Check | Requirement |
|---|---|
| Provenance | Source URL, exact commit SHA or release, author, retrieval date recorded |
| License | SPDX identifier known and compatible; unknown (`NOASSERTION`) is not acceptable for promotion; noncommercial, AGPL/GPL and similar are flagged for an owner decision and block by default |
| Static inspection | `shabi skill inspect` returns `ACCEPT_FOR_REVIEW`; `QUARANTINE` findings are remediated or adjudicated in writing; `REJECT` is final |
| Safety content | No secrets, personal paths, customer data or company-specific names; no instructions to bypass approvals, disable checks or hide actions; no hidden or obfuscated content |
| Capability fit | Does not duplicate an existing specialist without reason; one Conductor remains the only router (no competing bootstrap or "always invoke me" injection) |
| Permissions | Declares the minimum tools; no write or egress capability without a stated need; data classification respected |
| Pinning | Exact versions; no floating `latest`; checksum recorded and re-verified on each use |
| Tests | A fixture or evaluation shows the capability works and a negative case shows it refuses what it should |
| Documentation | Purpose, limits and known gaps stated; no unsupported claims |

## Lifecycle

`discover` (local curated catalog only) → `import` (quarantine, copy, never follow links) → `evaluate` → `approval-request` → reviewer `approve` → `enable` (writes only the
project's `.shabi/skills.enabled.yaml`) → `update` / `rollback` / `disable` / `remove`. Registry changes for a promoted package are made in a normal pull request that
passes `shabi audit`, `shabi security-scan .` and the test suite.

## Rejection and revocation

A package that fails the checklist, changes license, loses its upstream or shows drift is quarantined or disabled; the reason is recorded. Revocation does not require a platform
release.

## Limits (stated plainly)

Detection of malicious or manipulative instructions is heuristic and will miss things; signature and provenance verification are not implemented (provenance is declared by the importer);
there is no behavioural sandbox for skills. Human review remains the control that matters.

Vulnerabilities in a community package are reported privately as described in [`../SECURITY.md`](../SECURITY.md).
