# Changelog

## [0.4.0rc1] - public preview candidate v0.4.0-preview.1 (date set when the tag is created) -Verified Agent Runtime, Governance & Self-Improving Platform

Delivered as staged vertical slices on `feat/v0.4.0-verified-agent-runtime-governance`;
this section grows with each slice and the version/date are finalized at release.

### Fixed - Independent re-review round 8b (round 9 remediation)
- Hook push gate: documented honestly as an ADVISORY speed bump, NOT a security boundary (command-text filtering of arbitrary shell cannot be
  sound; `git pu{s..s}h`, `make push`, `gh pr merge`, ... are the documented limits). Cheap hardening: unrecognised git subcommands, shell
  metacharacters in git commands, literal `gh` write verbs are push-class; HEAD is resolved from the Bash `cwd`, outside the project root denies.
- New `shabi branch-protection [--repo] [--branch] [--json]` (read-only `gh api` through a provider): PROTECTED / PARTIAL / UNPROTECTED /
  NOT_VERIFIED; `shabi release-gate` requires PROTECTED on the default branch (blocks `CANDIDATE_FOR_GATE` with the operator action).
- Security scanner: linear, bounded suppression grammar (2000-char line cap, owner `[A-Za-z0-9._-]{2,40}` not `-`/none/x, expiry within 400 days),
  per-file/rule finding cap (`security/registry.yaml limits.max_findings_per_file_rule: 200`, reported in `truncatedFindings`), cached schema validator.
- Artifact egress fails closed on unrecognised content: magic-based container classification, recursive scan of zip (incl. junk-prefixed)/gzip/bz2/xz/zlib/tar,
  UTF-16/32 decoding, joined OOXML text runs, PNG text chunks; unsupported containers and unknown binary are `UNSCANNABLE`.
- Completion-gate evidence needs a producer attestation (`EvidenceRefStore.put(attest=...)`, `shabi evidence put --attest`); the runner is not wired
  (handoff), so production stays fail-closed unless an operator attests.
- Plans: an integration review counts only for a plan loaded through a signed `PlanStore`; self-listed `evidence_files` hashes must appear in the
  evidence store when one is present. Tools: `probe:` limited to `version|health|smoke|detect` with a positive token allowlist.
  `hub import-manifest --allow-unsigned` never overrides a present-but-invalid signature. Browser evidence gate requires `--junit` under CI.

### Fixed - Independent verification round 7 (governance, plans, hooks, checkpoints)
- `tools_read_only` / `write_tools`: plans now list tools selected as `ALLOW_READ_ONLY` under `plan.tools_read_only` (with `plan.tool_permissions`),
  and `tool_policy.write_tools` is the per-tool write grant under the `allow_write` upper bound (documented in `docs/PROJECT_PROFILES.md`,
  `docs/TOOL_GOVERNANCE.md`).
- Governance: `version_policy: pinned` requires a concrete exact `tested_version` (not `latest`, ranges, wildcards or empty). Scanner: MCP JSON
  `args` form, bare `npx`/`bunx`/`pnpm dlx`, `uvx`/`uv tool run`/`pipx run` and `deno run` of unpinned remote URLs (multi-line aware).
- Plans: done-state evidence refs must resolve (evidence store or hash-verified file) for ANY risk, at the transition and at load;
  `schemas/plan.schema.json` + `allowed_resources` (db/port/artifact) drive overlap detection; tasks without `allowed_paths` take the whole-repo
  footprint unless `read_only`; a plan with more than one task is cross-task and needs an integrator review record before completion.
- Tool probes of every tier are read-only (`probe_policy`, neutral cwd, allowlisted env). Model policy records every spec-15 input and each check
  and fails closed on unknown region/retention/training use for corporate projects.
- Checkpoints carry decisions, redacted commands/results, tool versions, reviewer obligations and budget (`schemas/engineering-checkpoint.schema.json`);
  secret-looking content rejects the write. Hook push gate parses the git argv (global options, wrappers, aliases) instead of regexes; the completion
  gate needs an evidence ref that resolves in the evidence store; hook install/uninstall restores `settings.json` byte-identically.
- Profiles: password/credential/secret/token/api key/money transfer/bank/payout/invoice/salary/ssn/passport work classifies CRITICAL.

### Added - Release gate tooling, scanner coverage (W11)
- `shabi release-gate [--json]`: preliminary readiness assessment from on-disk evidence (backlog, git state, VERSION/pyproject vs target,
  exact-head CI via a read-only GitHub CLI provider, independent gate record, FlowProof record). Statuses are `NOT_READY` or
  `CANDIDATE_FOR_GATE`; it never prints GO. Exit 1 unless candidate.
- `shabi final-report --markdown`: section 49 report generated strictly from repository data; unknown values print `NOT_RECORDED` / `NOT_VERIFIED`.
- Security scanner: rules for download-piped-to-interpreter, PowerShell `iex` of a remote download, Dockerfile floating base images
  (extension-less `Dockerfile*` by filename), `docker run/pull :latest`, plaintext remote endpoints; Markdown is scanned inside fenced
  blocks only; the scan report lists the 16 governed checks as DETECTED or NOT_VERIFIED (`checkCoverage`, `notVerifiedChecks`).
- Harness list for the support matrix is derived from `adapters/registry.yaml` (`label`, `export_only`) plus data in `config/public-readiness.yaml`.

### Added - Documentation, supply-chain inventory, packaging evidence (W10)
- `shabi sbom`: CycloneDX 1.5 SBOM (Python dependencies with installed versions, licenses from package metadata, recorded
  hashes; governed tools as `external-capability` components with license/provenance/disposition) written to
  `docs/release/v0.4.0/sbom/`, plus a generated `docs/THIRD_PARTY_LICENSES.md` with license risk flags (GPL/AGPL/noncommercial/unknown)
  and upstream-concept notices. Structural validation only (the CycloneDX schema is not vendored); inventory, not legal advice.
- `shabi backlog report --markdown` generates `docs/release/v0.4.0/TRACEABILITY.md` from `backlog.yaml`; a test requires the committed file to equal the generated output.
- `python -m shabi_platform.docs_gen`: generated `docs/CLI_REFERENCE.md` and the README command overview from the real argparse tree.
- Docs: README rewritten English-first with an honest status matrix; new THREAT_MODEL, COMPATIBILITY, MIGRATION_AND_ROLLBACK,
  QUICKSTART, GUIDED_START (non-coder, Hebrew notes), USE_CASES, VERSIONING, COMMUNITY_PACKAGES; ARCHITECTURE, CAPABILITY_MODEL,
  PROJECT_PROFILES and TROUBLESHOOTING updated; feature-request and capability-intake issue templates.
- `tests/test_docs_consistency.py`: every CLI command and repository path named in the docs exists, no personal paths/emails,
  generated docs reproducible, ARCHITECTURE module map matches `src/`.
- Packaging: `build==1.3.0` added to the `dev` extra; `tests/test_packaging_hygiene.py` now builds with `python -m build` and checks the
  wheel/sdist contents (data directories present, no tests/evidence/personal paths in the wheel).

### Changed - public-readiness remediation (W10)
- `docs/START_HERE_HE.md` no longer names a personal profile path. `config/public-readiness.yaml` allowlists reserved placeholder domains
  (`example.invalid`, `example.local`, `shabi.invalid`); the email check ignores package-URL version pins (`name@1.2.3`).
  Remaining findings are test fixtures that plant such strings on purpose and git history metadata (see `docs/release/v0.4.0/PUBLIC_READINESS_SUMMARY.md`). The repository stays private; status is NOT_READY.

### Added - Engineering execution, packs, onboarding, benchmark, readiness (slice 4)
- `shabi profile` / `shabi run`: registry-driven FAST/STANDARD/DEEP/CRITICAL profiles (unknown risk never FAST; a lower requested profile cannot weaken gates) and a persisted plan lifecycle. `run` reports PLAN_ONLY/NOT_CONNECTED because no execution provider is connected.
- `shabi packs`: 13 DRAFT domain pack manifests with schema, cross-reference validation and truthful dry-run plans; audited by `shabi audit`.
- `shabi init`: read-only project detection and conservative schemaVersion 3 manifest (dry run by default, never overwrites).
- `shabi benchmark`: 35 deterministic offline-fixture scenarios; live A/B is NOT VERIFIED.
- `shabi skill`: static offline skill/plugin inspection with quarantine dispositions, dry-run import, catalog search (no install, no execution).
- `shabi readiness` / `shabi harness-matrix`: honest public-readiness audit (currently NOT_READY) and harness matrix (0 of 3 natively verified). Added SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, bug-report template.
### Fixed - second independent review
- String-valued policy lists no longer fail open; egress vetoes apply to every non-`none` egress; fingerprint covers version probe/risk/ranking; BLOCKED/STALE tools never have commands executed; web-cookie provider requires the private profile.

### Added - Tool Governance, Context & Model Policy (slice 3)
- `governance` block on every tool (trust tier CORE/VERIFIED/PILOT/EXPERIMENTAL/BLOCKED, license, pinning,
  network/egress/telemetry/storage, read/write capabilities, drift fingerprint); validated by `tool.schema.json`
  and `shabi audit` (missing governance, fingerprint drift and non-BLOCKED noncommercial licenses are errors).
- Generic Tool Broker (`governance.py`): ALLOW / ALLOW_READ_ONLY / DEFER / DENY / NOT_ELIGIBLE with inspectable
  reasons; one provider per capability; default cap of 5 immediate tools; `shabi broker`; `shabi plan` now
  reports `tool_decisions`, `deferred_tools`, `denied_tools`, `not_eligible_tools`. All security values are allowlist-checked and fail closed; trust tier outranks self-declared preference; the 5-tool cap applies to governed tools (and to CORE only when `max_immediate_tools` is set).
- Project adapter schemaVersion 3 (`tool_policy`, `context.compression`, `model_routing`, data classification
  and `external_egress`); `shabi migrate` upgrades v1/v2 preserving all values (dry-run default; byte-exact non-clobbering backup and atomic write on apply; YAML comments are not preserved in the migrated file). v1/v2 still validate.
- Context/memory precedence, compression policy with exact-evidence bypass + exactness probes, model routing
  policy (`context_policy.py`, `config/governance.yaml`); four new policies.
- 13 governed external candidates registered fail-closed (all facts NOT_VERIFIED; GitNexus BLOCKED noncommercial;
  LiteLLM 1.82.7/1.82.8 prohibited); `shabi intake` report generator.
- Scanner rules: SEC-CURL-PIPE-SH, SEC-FLOATING-IMAGE, SEC-WILDCARD-CORS, SEC-PUBLIC-BIND.
- Docs: TOOL_GOVERNANCE, CONTEXT_INTELLIGENCE, TOKEN_EFFICIENCY, release traceability matrix.

### Changed
- `audit` orphaned-tool check applies to CORE tools only (governed tools are broker-discovered, not agent-bound).
- Not done in this slice (see `docs/release/v0.4.0/TRACEABILITY.md`): live pilots/benchmarks, version bump,
  push/PR/CI (remote not accessible), independent review gates.

### Added - Verified Tool Runtime (slice 1)
- `tools/<id>.yaml` per-tool contracts (installation, detection, version bounds,
  configuration/authentication requirements, declared health/smoke commands, risk level,
  permissions, evidence support, platform-required and project-relevance flags) replacing
  the previous name-only `tools/registry.yaml` entries, validated against a new
  `schemas/tool.schema.json`.
- `src/shabi_platform/tool_runtime.py`: a registry-driven state machine (`NOT_INSTALLED`,
  `MISCONFIGURED`, `UNAUTHORIZED`, `BLOCKED`, `FAILED`, `DEGRADED`, `READY`) that never
  reports a tool READY merely because its executable exists on PATH -- health, version,
  required configuration/authentication, and risk-gated permissions are each checked
  independently.
- `shabi tool inspect|doctor|smoke|evidence <id>` and `shabi tools-status` CLI commands.
- `shabi doctor` is now fully registry-driven (previously a hardcoded Python checklist);
  adding a tool never requires a Python change, proven by a new config-driven-proof test.
- Supabase added as a controlled, high-risk, read-only-by-default tool (`tools/supabase.yaml`,
  `integrations/supabase/README.md`) -- blocked by default, requires explicit project
  enablement, no automatic write/production path.
- New `tool-trust` policy; 18 unit/negative/integration tests in `tests/test_tool_runtime.py`.

### Added - Lifecycle Hooks Engine (slice 2)
- `hooks/registry.yaml` + category files (`git.yaml`, `security.yaml`, `database.yaml`,
  `qa.yaml`, `release.yaml`, `evidence.yaml`) defining deterministic rules, validated
  against a new `schemas/hook-rule.schema.json`.
- `src/shabi_platform/hooks.py`: a real evaluator (`evaluate(event, context, rules)`)
  returning one of `ALLOW`/`DENY`/`WARN`/`REQUIRE_APPROVAL`/`REQUIRE_EVIDENCE`/`RUN_CHECK`,
  with the most restrictive matching rule winning when several match.
- `shabi hook check <event> --context '<json>'` and `shabi hooks` CLI commands.
- `shabi hooks-install`: installs a real, testable `before_commit` git hook (denies direct
  commits to `main`/`master` and commits when `shabi security-scan` reports a finding) --
  opt-in per clone, honestly documented as bypassable via `--no-verify` and not a
  substitute for server-side branch protection.
- Honesty disclosure in `hooks/registry.yaml` (matching the existing `runtime/registry.yaml`
  disclosure): only `before_commit` is wired to a real automatic trigger today; every other
  event is evaluable on demand but not yet invoked automatically by any git hook or CI job.
- New `hook-enforcement` policy; 20 unit/negative/integration/config-driven-proof tests in
  `tests/test_hooks.py`.

## [0.3.0] - 2026-08-16 - Adaptive Runtime, Learning & Command Platform

### Added
- Generic runtime events and registered hooks, secure project-scoped state, atomic
  checkpoints, stale-aware resume, context/history, and archive-first retention.
- Governed Observation -> Instinct -> Candidate lifecycle with deterministic confidence,
  immutable lineage, enrolled Ed25519 hash-bound approvals, stage-only project promotion,
  and fail-closed global promotion pending authenticated cross-project provenance.
- Ten executable deterministic eval definitions, baselines, and correct repeated-run
  `pass@1`, `pass@k`, and `pass^k` metrics.
- Project-aware `shabi verify`, read-only `shabi security-scan`, and reversible
  Claude/Codex/generic harness adapters with honest support matrices.
- CLI commands: `checkpoint`, `resume`, `context`, `history`, `learn`, `instincts`,
  `evolve`, `promote`, `prune`, `eval`, `verify`, `security-scan`, `adapters`, and `sync`.
- Durable ECC capability audit and adaptive-runtime threat model. ECC was an audited
  reference only; no ECC source was copied.
- A canonical registry of 149 vendor-neutral visual, QA, debugging, database, API,
  repository, project-management, documentation, UI/UX, AI/Agent, help, and discovery
  commands, with globally validated names, aliases, related commands, and capability links.
- A formal command JSON Schema, generic loader, cross-reference audit, argument parser,
  deterministic presentation/execution composition, project-profile enrichment, help,
  listing, and intent-based discovery.
- CLI entry points: `shabi commands`, `shabi command-help`, `shabi find-command`,
  `shabi command`, and `shabi generate-commands`.
- Project profiles for my-agent-platform, Example-Web-App, Example-Data-Export, and Message Reader.
- Generated Claude and Codex Skill adapters, generic and CLI JSON adapters, a complete
  command reference, and landing-page data under `generated/slash-commands.json`.
- Regression coverage for registry integrity, aliases, parsing, composition, project
  profiles, discovery, CLI dispatch, adapter generation, and invalid invocations.

### Changed
- Platform version and all example adapter pins advance to 0.3.0.
- Architecture and capability documentation now include Commands as a first-class
  registry resource without changing the existing registry-driven routing contract.
- The previously unreleased slash-command commit is intentionally included in this one
  combined v0.3.0 release; no duplicate v0.3.0 release exists.

## [0.2.0] - 2026-08-12 - Capability Foundation

### Fixed (P0 architecture defect)
- The runtime routing engine (`build_plan`) previously hard-coded agent/skill/tool/workflow
  selection in Python if/elif chains and never consulted the registries or
  `conductor/routing-rules.yaml`. It is now fully registry/config-driven: adding a new
  Agent, Skill, Tool, Workflow or routing trigger requires editing YAML only, never
  `src/shabi_platform/*.py`. Proven by `tests/test_config_driven.py`, which adds a
  synthetic agent/skill/routing-rule fixture and asserts the generic loader/router
  discovers it with zero Python changes.

### Added - Runtime
- `registry.py`: generic registry + resource loader (agents, skills, tools, workflows,
  policies, routing rules, task taxonomy, risk rules) with explicit load errors.
- `schemas.py` + `schemas/agent.schema.json` + `schemas/workflow.schema.json`: formal
  Agent and Workflow definition schemas; skill/policy markdown structural validation
  (rejects skeleton/placeholder content).
- `validation.py`: full cross-reference validation (unknown agent/skill/tool/policy
  references, duplicate ids, invalid versions, broken paths, invalid YAML) with explicit
  per-resource error messages.
- `classify.py`: task classification and risk classification, both driven entirely by
  `conductor/task-taxonomy.yaml` and `conductor/risk-rules.yaml` (no keyword is hard-coded
  in Python).
- `routing.py`: generic routing engine applying `conductor/routing-rules.yaml`.
- `graph.py`: capability graph over the validated registry bundle, with agent/skill/tool
  inspection queries.
- Project Adapter schema upgraded to v2 (`schemaVersion: 1 or 2`), with new optional
  sections (repository, languages, directionality, environments, security, data,
  observability, artifacts, project_conventions, known_risks, owners).

### Added - CLI
- New commands: `shabi agents`, `shabi skills`, `shabi tools`, `shabi workflows`,
  `shabi graph`, `shabi inspect <kind> <id>`, `shabi audit`.
- `shabi doctor` now reports `NOT REQUIRED` for tools/capabilities not relevant to the
  current project adapter, alongside PASS/WARN/FAIL, and covers more local tools
  (mongosh, sqlcmd, Newman, ADB, Gradle, Docker).

### Added - Capability catalog
- 14 new Agents: solution-architect, autonomous-project-executor,
  incident-root-cause-investigator, performance-observability, python-data-engineer,
  data-quality-reconciliation, api-test-automation-engineer, android-mobile, mobile-qa,
  voice-bluetooth-integration, agent-system-architect, knowledge-architect,
  technical-documentation, accessibility-i18n-rtl (27 agents total; all 13 pre-existing
  agents deeply expanded to the new Agent Definition Standard with real READMEs).
- 38 new Skills spanning a general QA pack (regression/negative/boundary/integration/e2e
  /browser/accessibility/performance-smoke/release-validation/coverage/flaky/CI-failure/
  evidence/contract/data-integrity testing) and domain packs (Metabase, Mongo data
  pipelines, golden-data drift, Python data engineering, Postman/API automation, Android,
  mobile QA, voice/TTS/STT, Bluetooth, accessibility/RTL, identity-preserving image
  restoration, knowledge graph/transfer, agent/skill authoring, documentation accuracy,
  incident response, solution architecture, autonomous execution governance, dependency
  upgrade, configuration/secrets, technical debt, CI/CD, observability, performance
  reliability) (57 skills total; all 18 pre-existing skills deeply expanded into real
  playbooks with a consistent 13-section structure).
- 13 new Workflows: mobile-feature, data-export-reconciliation, golden-data-drift,
  ci-failure-recovery, dependency-upgrade, agent-system-change, documentation-kt,
  autonomous-project-execution, image-restoration, performance-investigation,
  deployment-verification, security-review, api-contract-change (18 workflows total; all
  5 pre-existing workflows upgraded to the new Workflow Standard with agents/skills/tools/
  gates/evidence/definition_of_done).
- 7 new Policies: data-safety, secrets-handling, documentation-accuracy, mobile-safety,
  accessibility-standard, destructive-operations, dependency-management (12 policies
  total, with a new `policies/registry.yaml`).
- 13 new Tool registrations: python, pytest, node, docker, mongosh, sqlcmd, postman,
  newman, curl, gradle, adb, codeql, sbom (18 tools total).
- 8 new project profiles under `examples/`: ai-academy, android-message-reader,
  sql-metabase-reporting, golden-data-drift, api-batch-runner, web-automation,
  mobile-automation, agent-platform-self (10 profiles total).

### Added - Tests
- `test_config_driven.py` (mandatory config-driven proof), `test_registry.py`,
  `test_validation_negative.py` (12 negative-configuration cases), `test_routing_matrix.py`
  (16 routing-matrix scenarios across every required domain), `test_project_profiles.py`
  (validates every example profile and produces a plan for each), `test_cli.py` (all
  CLI subcommands, success and failure paths).

### Changed
- CI (`quality.yml`) now runs on an ubuntu-latest + windows-latest matrix and runs
  `shabi audit` as a required check in addition to `pytest --cov`.
- `VERSION`, `pyproject.toml` bumped to `0.2.0`.

## [0.1.0] - 2026-08-12

### Added
- Central Conductor and routing policy.
- Core expert agent registry.
- Reusable Skill registry.
- Tool registry for Context7, Playwright CLI, SkillUI, Strix and GitHub.
- Project Adapter schema and templates.
- Workflows: feature, bug fix, database change, incident and release.
- Quality, security, Git, release and evidence policies.
- Functional CLI: `shabi doctor`, `project`, `capabilities`, `validate`, `plan`.
- PowerShell bootstrap scripts, examples, tests and GitHub Actions quality workflow.
