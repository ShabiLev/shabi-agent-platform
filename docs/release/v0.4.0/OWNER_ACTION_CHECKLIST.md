# v0.4.0 owner action checklist (external blockers B1-B6)

This file consolidates what only the repository owner or an independent party can do. Nothing here was done by the implementer and no item is
removed or downgraded: every blocker in [`BLOCKED_EXTERNAL.md`](BLOCKED_EXTERNAL.md) (details, affected requirements, security impact, resume procedure) stays
mandatory for the scope it belongs to. The per-requirement view is [`BLOCKED_EXTERNAL_INDEX.md`](BLOCKED_EXTERNAL_INDEX.md). Tick an item only after its
verification command shows the stated result at the exact candidate SHA; a ticked box without that output is not evidence.

Release readiness is not public launch readiness. Part A gates the private technical release (merge, tag and release of v0.4.0 inside the private repository).
Part B is needed in addition before any public visibility change or package publication.

## Part A. Private technical release prerequisites

- [ ] **B6 Hosted CI runs again.** Resolve the failed payment or raise the Actions spending limit (GitHub Settings > Billing & plans). Verify:
  `gh run list --repo ShabiLev/shabi-agent-platform --branch feat/v0.4.0-verified-agent-runtime-governance --limit 3 --json status,conclusion,headSha`
  (jobs must run steps and be green at the candidate head SHA, Ubuntu and Windows, plus the Firefox/WebKit matrix and the Linux clean-install job). Then `shabi release-gate`.
- [ ] **B1 Isolation backend.** Install and start Docker Desktop or Podman (or enable WSL2 with a distribution). Never trust a repository automatically. Verify: `shabi doctor --json`
  (isolation backend `CONNECTED`); then the pilot steps in `BLOCKED_EXTERNAL.md` B1.
- [ ] **B2 Bounded live sessions for the two adapted harnesses (Claude Code, Codex).** Authorize one bounded live session per harness and the provider opt-in for that run.
  Verify: `shabi native-verify --live`, then `shabi harness-matrix` (signed evidence in `tests/native/<harness>/evidence.yaml`, `result: PASS`). `ENFORCED` is never claimed without it.
- [ ] **B3 Model gateway pilot.** Provide a provider key through an environment variable only (never in the repository), authorize bounded spend, and provide B1.
  Verify: `shabi doctor --json` (isolation and provider `CONNECTED`), then the synthetic-data pilot recorded as evidence.
- [ ] **B5 Independent reviews at the frozen candidate SHA** by reviewers who are not the implementer: code review, security review, QA adversarial pass, application-security checklist,
  full-diff review of PR #4, domain-pack expert review (one reviewer per pack, qualification recorded in each pack), re-review of the round-10 fixes (egress scanner in `aa1e74b`
  and the round-10 closure changes), and the manual Mission Control screen-reader pass (steps in the `BLOCKED_EXTERNAL.md` B5 addendum).
  Verify: `shabi backlog report` shows `INDEPENDENT_ROUND_n` for each affected requirement; `shabi packs validate`; reviewer records committed with identity and SHA.
- [ ] **Owner / independent-security acceptance of residual risks (round 14).** The residual risks in `docs/THREAT_MODEL.md` section 12 are disclosed by the implementer and are
  `PROPOSED_RESIDUAL`, not accepted: an implementer-authored list is not owner or independent security approval (see section 12a for the control classes). The owner, or an independent
  security reviewer the owner names, records for each item: accept, mitigate or reject, with identity, date and the exact SHA reviewed. Verify: the committed acceptance record names a
  reviewer who is not the implementer; `shabi release-gate` treats unaccepted residuals as open.
- [ ] **Independent Release Quality Gate.** A gatekeeper who is not the implementer writes `docs/release/v0.4.0/gate/verdict.yaml` for the exact head SHA. Verify:
  `shabi release-gate` and `shabi final-report` (a GO is shown only if that record carries it). Regenerate `shabi evidence-summary --run` at the final head first so test counts are CURRENT.
- [ ] **B4 Merge, tag, release (private).** With explicit owner authorization and only after a GO and green exact-head CI: merge PR #4, create the immutable tag `v0.4.0`, bump VERSION,
  `pyproject.toml`, README and CHANGELOG together (P2-42-01), regenerate the SBOM (`shabi sbom`), then record `merge_sha`, `tag` and `release` in `release-record.yaml`.
  Verify: `git ls-remote --tags origin v0.4.0`, `shabi final-report` (PR, Merge SHA, Tag, Release populated) and `shabi sbom --validate docs/release/v0.4.0/sbom/shabi-agent-platform.cdx.json`.
- [ ] **Renderer for DOCX/PPTX/PDF visuals (optional hardening of P1-H-04/P1-G-09).** Approve one renderer with an exact version and checksum plus a pinned CI job. Until then visual
  rendering stays NOT_VERIFIED by design (`docs/ARTIFACT_ENGINE.md`).

- [ ] **Owner decisions on heuristic acceptance scope (no external infrastructure needed).** Three requirements are open-ended heuristics that independent verification kept
  finding new gaps in; each is PARTIAL with the measured gaps in its backlog `next_action`. Decide for each: accept the stated scope, or extend it. (1) **P1-F-03** agent-factory
  duplicate detection: accept preview/diff plus explicit confirmation as the control, or supply a curated role taxonomy. (2) **P2-13-01** exactness probes: accept the enumerated
  probe classes, or extend the class list (prose severity words, unittest ok/FAIL, exception class names, endpoints, id suffixes). (3) **P1-I-01** Part II to Part I map: reconcile
  `known_status_conflicts` in `PART2_PART1_XREF.yaml` by verifying the linked items. Verify: `shabi backlog report` after each decision.
- [x] **Owner decision on the adversarial-closure test: APPROVED and implemented (round 14).** The test was renamed to
  `test_task_whose_tool_vanishes_mid_plan_exhausts_retries_blocks_dependants_and_is_never_verified` and asserts the exact contract (task A verified; B blocked after its retry budget with a valid
  escalation record preserving the original failure reason; C blocked and its executor never invoked; run status INCOMPLETE, never ALL_VERIFIED). Verify: `python -m pytest tests/test_adversarial_closure.py -q`.

### GitHub push credential note (no secrets)

Pushing requires a credential that belongs to the owner and stays on the owner's machine (the OS credential manager or the `gh` login), never in the repository, an agent file, an
environment dump or a chat. Check without printing any token: `gh auth status` and `git ls-remote --heads origin`. If a credential was ever pasted anywhere, treat it as exposed:
revoke it in GitHub Settings and create a new one. The platform does not push, merge, tag or change repository settings; branch protection is verified read-only with
`shabi branch-protection` (needs an admin-scoped login).

## Part B. Public-launch-only prerequisites (in addition to Part A)

- [ ] **B2 Third verified harness.** Public launch needs 3 harnesses with real native evidence; today 0 of 8. Choose and install a third supported client, add or confirm its adapter and
  run its live verification. Verify: `shabi harness-matrix` (3 harnesses `native_verified`).
- [ ] **B4 Licence decision.** The owner chooses the licence (the current `LICENSE` is a placeholder, status AMBIGUOUS; none is chosen on the owner's behalf). Verify: `shabi readiness`
  (license state no longer AMBIGUOUS) and an independent licence review.
- [ ] **B4 History and personal data.** Decide the strategy for personal author metadata in old commits (keep private, fresh export, or rewrite after backup and authorization).
  Verify: `shabi readiness` (history counts) and a full-history secret scan.
- [ ] **B5 Independent privacy, security and licence review** for public launch, plus reproducible packaging on isolated Windows and Linux. Verify: reviewer records and the clean-install
  evidence for both OSes at the candidate SHA.
- [ ] **B4 Visibility change or package publication.** Only with separate explicit written authorization. Verify: the visibility and package state you authorized, recorded in `release-record.yaml`.
- [ ] **Public readiness at the candidate SHA.** `python -m shabi_platform.readiness --sync-summary` followed by `shabi readiness` reports no personal path, email or secret finding outside `tests/`.

## After resolving anything above

Re-run, in this order: `shabi audit`, `shabi security-scan .`, `python -m shabi_platform.docs_gen --check`, `shabi qa-report --write`, `shabi final-report`, `shabi release-gate`.
The final report lists every requirement that is still not verified; none is omitted.
