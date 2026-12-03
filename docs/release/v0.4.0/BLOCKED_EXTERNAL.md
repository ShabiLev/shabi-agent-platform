# v0.4.0 — Consolidated operator-action checklist (BLOCKED_EXTERNAL)

These requirements cannot be completed by further implementation work. Each has a confirmed missing
external prerequisite. They are tracked in `backlog.yaml` with status `BLOCKED_EXTERNAL` and a structured
`external` record (prerequisite, security impact, operator action, verification command, resume procedure).
No evidence has been fabricated, nothing was installed, no repository was trusted automatically, and no
isolation was bypassed. Do not re-investigate these on the validation host until the prerequisite changes.

## B1. Isolation backend (container engine or WSL2)

- **Missing prerequisite:** no Docker, Podman or WSL on the validation host (`docker`/`podman` not on PATH; `wsl --status` reports WSL not installed).
- **Affected requirements:** P2-33-01 (Codebase Memory pilot), P2-34-01 (Serena pilot), P2-35-01 and P2-12.1-01/02 (Headroom), and everything that depends on them (benchmark requirements P2-11-*, P2-40-01 token/perf acceptance).
  Strong verification of the execution runtime for untrusted repositories is also limited to `EXECUTED_UNISOLATED` /
  operator-trusted runs until a backend exists (the container backend is contract-tested against a fake engine only).
- **Security impact:** third-party tools and untrusted repositories must not run unisolated. Same-user target code can forge test evidence and write outside the sandbox.
- **Operator action:** install and start Docker Desktop or Podman (or enable WSL2 with a Linux distribution). Do not trust any repository automatically; use `shabi trust add <repo>` only for repositories you have reviewed.
- **Verification command:** `shabi doctor --json` (expect isolation backend `CONNECTED`).
- **Resume procedure:** Once an engine is installed: (1) wire the container backend (src/shabi_platform/execution/isolation.py, currently contract-tested against a fake engine only and not exposed by the CLI) into `shabi run` and add an integration test against the real engine; (2) run each pilot on synthetic data inside it; (3) record evidence under docs/release/v0.4.0/evidence/ and update the backlog with shabi_platform.backlog.mark. Re-check the pinned version, license and advisories (intake/dispositions.yaml) immediately before installing.

## B2. Live harness sessions (paid model usage) and a third harness

- **Missing prerequisite:** explicit operator authorization for a bounded live Claude Code / Codex session (consumes quota); no supported third harness installed with an adapter (Cursor is installed but has no adapter; Copilot, Gemini CLI, OpenCode, Windsurf are not installed).
- **Affected requirements:** P1-K-04 (third native harness for public launch); the live-session parts of P1-K-02/03, P1-D5 hook enforcement (`ENFORCED` is never claimed without a recorded live verification).
- **Security impact:** only the installed CLI's configuration surface is verified (`PARTIAL_CONFIG_ONLY`); enforcement and delegation are unproven.
- **Operator action:** authorize one bounded live session per harness and set the provider opt-in for that run; choose and install a third supported client.
- **Verification command:** `shabi native-verify --live` followed by `shabi harness-matrix`.
- **Resume procedure:** record signed live-verification evidence (`tests/native/<harness>/evidence.yaml`, `result: PASS`) and re-run `shabi harness-matrix`; public launch still requires 3 verified harnesses.

## B3. Model gateway pilot (credentials, spend, isolation)

- **Missing prerequisite:** an approved provider credential, authorized spend and an isolation backend.
- **Affected requirements:** P2-36-01 (gateway pilot test), P2-17-02 (LiteLLM isolated pilot), downstream TokView/token-observability live data.
- **Security impact:** gateway software (LiteLLM versions 1.82.7/1.82.8 prohibited; OmniRoute blocked pending advisory review) must not run unisolated or with real data; credentials never go in the repository.
- **Operator action:** provide the provider key via an environment variable, authorize bounded spend, and provide B1.
- **Verification command:** `shabi doctor --json` (isolation and provider `CONNECTED`).
- **Resume procedure:** run the synthetic-data gateway pilot in isolation (requested vs actual model, fallback, timeout) and record evidence.

## B5. Operator/independent review required (domain-expert review of the domain packs)

- **Missing prerequisite:** an independent domain expert (never the pack author or the implementer) has not reviewed the domain packs. Each pack records `expert_review.status: PENDING_EXPERT_REVIEW` and the reviewer qualification required. No review has been claimed or fabricated; functional evidence (`shabi packs exercise <pack>`) only shows that a deterministic synthetic fixture exercise passes.
- **Affected requirements:** P1-G-03 (software-engineering), P1-G-05 (data-bi), P1-G-07 (product-management), P1-G-09 (documents-research; visual rendering of DOCX also stays NOT_VERIFIED), P1-G-11 (business-finance), P1-G-12 (customer-success), P1-G-13 (operations), P1-G-14 (ai-learning), P1-G-16 (editorial-quality; also needs a fluent English/Hebrew editor).
- **Security impact:** none introduced; packs stay DRAFT, read-only/propose-only, never auto-send or auto-publish, and are not presented as expert-validated.
- **Operator action:** commission one independent reviewer per pack with the qualification in the pack's `expert_review.required_reviewer_qualification`; give them the pack manifest, its representative workflow and `docs/release/v0.4.0/evidence/packs/<pack>.json`; record the reviewer identity, date and verdict as an `evidence` entry (kind `independent-review`) before any pack is promoted from DRAFT to TESTED.
- **Verification command:** `shabi packs exercise <pack-id>` (functional evidence) and `shabi packs validate` (a TESTED pack without an `independent-review` evidence entry is rejected).
- **Resume procedure:** after the review is recorded, re-run the two commands, remove the pack's `expert_review` PENDING block, set `maturity: TESTED` only if its `gaps` are empty, and mark the requirement through `shabi_platform.backlog.mark`.

### B5 addendum: manual accessibility pass and artifact visual rendering (cannot be done by an agent; stays NOT_VERIFIED)

- **Mission Control screen-reader pass (P1-L-11 accessibility acceptance).** The automated axe-core suite (`tests/browser/`) covers a subset of WCAG; it is not a screen-reader audit.
  Owner steps: (1) `shabi mission-control serve --demo` (or `serve` on a registered sample project) and open the printed URL; (2) with NVDA (Windows) or VoiceOver (macOS), in English and in Hebrew
  (RTL), walk the board, the task detail with the dependency graph, the catalog panel and demo mode using only the keyboard and the screen reader;
  (3) confirm every control has a meaningful name, the focus order follows the visual order, status changes are announced, and nothing is conveyed by colour alone;
  (4) record reviewer identity, date, assistive technology and versions, and each defect as an `evidence` entry (kind `independent-review`) and mark through `shabi_platform.backlog.mark`.
  Until then Mission Control accessibility is reported as automated-axe-only and the manual pass NOT_VERIFIED.
- **DOCX/PPTX/XLSX/PDF visual rendering (P1-H-04, P1-G-09).** No renderer is installed and none is approved, so page count, pagination, overflow and appearance are never claimed
  (`docs/ARTIFACT_ENGINE.md`, sidecar `visual_validation: NOT_VERIFIED`). Owner steps: approve one renderer with an exact version and checksum (B4), add a pinned CI job that
  renders the committed fixtures, and have a reviewer inspect the output. Guarded by `tests/test_doc_claim_guards.py`.

## B6. Hosted CI execution (GitHub Actions billing / spending limit)

- **Missing prerequisite:** GitHub Actions does not start jobs for this repository. Runs 46232056754 and 46232060355 (commit `ba846d0`) had every job fail in about 3 seconds with no steps and the annotation "The job was not started because recent account payments have failed or your spending limit needs to be increased." Earlier runs (for example commit `903ecb7`) executed normally and were green.
- **Affected requirements:** P2-44-01 (exact-head CI), P2-32-01 (Linux validation), P1-L-11 and P1-H-10 (Firefox/WebKit CI matrix), plus the exact-head CI criterion of the release gate and the Linux clean-install evidence.
- **Security impact:** none introduced; it removes hosted-runner verification (Linux, Ubuntu/Windows matrix, Firefox/WebKit) for the release candidate. Local Windows results (full suite, browser on 3 engines, clean-install) exist but are not a substitute for exact-head CI.
- **Operator action:** as the repository owner, open GitHub Settings > Billing & plans, resolve the failed payment or raise/restore the Actions spending limit (or wait for the included minutes to reset). The assistant does not purchase credits or change billing.
- **Verification command:** `gh run list --repo ShabiLev/shabi-agent-platform --branch feat/v0.4.0-verified-agent-runtime-governance --limit 3 --json status,conclusion,headSha` (a fresh push must show jobs that run steps, not 3-second failures).
- **Resume procedure:** after billing is fixed, push or `gh run rerun <id> --failed`, read per-job logs, fix real failures, then re-record evidence at the exact head SHA.

## B4. Owner authorizations (not implementation work)

- License decision (the repository `LICENSE` is unchanged and its status is AMBIGUOUS; no license was chosen).
- Public visibility / package publishing (repository stays private).
- Merge of PR #4, tag and release (only after an independent Release Quality Gate returns GO and repository policy allows).
- Linux clean-install evidence is produced by the CI `clean-install` job; it is not verified until that job runs green at the release-candidate SHA.

## Not blocked (continue locally)

Artifact Engine, remaining domain packs, Capability Radar, token observability library and benchmark tooling (offline), harness interoperability work that needs no live session, public-readiness remediation, packaging and documentation.
