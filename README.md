# Shabi Agent Platform

> **PUBLIC PREVIEW (v0.4.0-preview.1, package version 0.4.0rc1). Not a production release.**
> Released as the pre-release [`v0.4.0-preview.1`](https://github.com/ShabiLev/shabi-agent-platform/releases/tag/v0.4.0-preview.1). Links: [repository](https://github.com/ShabiLev/shabi-agent-platform), [release](https://github.com/ShabiLev/shabi-agent-platform/releases/tag/v0.4.0-preview.1), [website](https://shabilev.github.io/shabi-agent-platform/), [quickstart](docs/public/QUICKSTARTS.md), [discussions](https://github.com/ShabiLev/shabi-agent-platform/discussions). Capability statements below were checked against the repository on 2026-12-01 and hosted CI is green on the released revision; anything not checked says so. This preview does not verify any AI harness live, certifies nothing about security, and claims no token saving.

**One request. Verified outcomes.** and **AI that works. Quality that proves it.** are design goals, not guarantees. Evidence levels are shown per capability in this document, and many capabilities are **not live-verified** (no AI harness has been verified in a live session).

Contents: 1 Introduction, 2 Who should use it, 3 Problem, 4 What it is and is not, 5 Architecture, 6 Conductor, 7 Building blocks, 8 Supported AI environments, 9 Installation, 10 Connecting a project, 11 First useful task, 12 Mission Control, 13 Examples, 14 Security model, 15 Limitations, 16 Experimental capabilities, 17 Roadmap, 18 Contributing, 19 Support, 20 License.

Companion files: [QUICKSTARTS](docs/public/QUICKSTARTS.md), [EXAMPLES](docs/public/EXAMPLES.md), [SUPPORT_MATRIX](docs/public/SUPPORT_MATRIX.md), [ARCHITECTURE_OVERVIEW](docs/public/ARCHITECTURE_OVERVIEW.md), [FAQ_TROUBLESHOOTING](docs/public/FAQ_TROUBLESHOOTING.md), [RELEASE_NOTES](docs/public/RELEASE_NOTES_v0.4.0-preview.1.md).

---

## 1. Product introduction

Shabi Agent Platform is a Python command-line tool plus a central library of reusable **agents, skills, tools, workflows and policies**. You connect an existing software project to the library with one small file, `.shabi/project.yaml`. For a request such as "fix the failing add test", the platform's **Conductor** classifies the task and its risk, then produces a **plan**: which agents, skills and gates apply, which tools would be allowed, and what evidence each task must produce.

The platform keeps a strict line between planning and execution. Planning, validation and the dashboard run offline. Execution happens only through a provider you explicitly connect, and a task is reported as *verified* only when recorded evidence supports it.

The repository registers 27 agents, 91 skills, 32 governed tools, 33 workflows, 21 policies, 13 domain packs, 155 slash-command definitions (output of `shabi audit` on 2026-12-01). These counts describe what exists, not how good it is.

## 2. Who should use it

Use it if you:
- work with AI coding assistants (for example Claude Code or Codex) and want repeatable, reviewable workflows instead of ad hoc prompts;
- want a per-project configuration that states data classification, allowed tools and quality gates;
- care that "done" is backed by evidence, and are comfortable with a preview that is mostly planning and governance today.

It is probably **not** for you yet if you need a hosted service, a GUI installer, a package from PyPI, or any capability verified live against an AI harness. None of those exist in this preview.

## 3. What problem it solves

AI assistants often report success without proof, behave differently per project, and have unclear permissions. The platform addresses this with:
- **One central library, small project files.** Capabilities live in one checkout; each project holds only `.shabi/project.yaml`.
- **Evidence instead of claims.** A provider saying "done" produces no evidence. Blocked or failed tasks stay blocked or failed.
- **Least privilege.** A tool broker decides which tools are allowed, deferred or denied for a task, using recorded licence, network and trust facts, and fails closed when facts are unknown.
- **Honest labels.** Each capability states whether it is verified, config-only, not connected or not verified.

This section describes the design and what the offline reference runtime does today. Plan-time gates are stated in the plan and are not enforced inside any AI tool, and the corresponding claims are not yet reviewer-approved.

## 4. What it is and is not

| It is | It is not |
|---|---|
| A CLI and a registry of YAML/Markdown capability definitions | An AI model or a hosted service |
| A planner that turns a request into tasks, gates and required evidence | A guarantee that any AI harness will follow the plan |
| An execution runtime with a deterministic reference provider (`local_command`) | An agent that writes code by itself (the reference provider only runs reviewed commands) |
| A local, read-only dashboard (Mission Control) | A cloud dashboard; it is fed by recorded data, not by a live harness today |
| Install-from-source software | Published on PyPI, Homebrew or Docker Hub (none of these exist) |
| A preview with known limits | A security certification, a benchmark result or a token-saving tool |

## 5. Architecture diagram

```mermaid
flowchart TD
  A[Your request + .shabi/project.yaml] --> B[Conductor: classify task and risk]
  B --> C[Routing rules: agents, skills, workflow, gates]
  C --> D[Tool broker: allow / defer / deny, fail closed]
  D --> E[Execution profile: FAST / STANDARD / DEEP / CRITICAL]
  E --> F[Plan: tasks, allowed paths, required evidence]
  F --> G{Provider connected?}
  G -- no --> H[PLAN_ONLY: nothing executed]
  G -- yes --> I[Execution runtime: sandbox clone, command policy]
  I --> J[Evidence ledger + independent review]
  J --> K[Status: verified / unisolated / failed / blocked ...]
  F -.-> L[Mission Control: local read-only dashboard]
  J -.-> L
```

A longer, module-level description is in [ARCHITECTURE_OVERVIEW.md](docs/public/ARCHITECTURE_OVERVIEW.md).

## 6. How the Conductor works

The Conductor is not a hard-coded router. It reads YAML rules (`conductor/task-taxonomy.yaml`, `risk-rules.yaml`, `routing-rules.yaml`) and the capability graph built from the registries. For a task it:
1. classifies the task type and risk (example from a real run: "fix the failing add test in calc.py" gave classification `bug-fix`, risk `low`, workflow `bug-fix`);
2. selects a team, skills and required gates (in that run: `senior-qa` and `shabi-conductor`; gates such as `automated_tests`, `evidence_report`, `independent_review`);
3. asks the tool broker which tools are allowed, deferred or denied;
4. assigns an execution profile. Unknown risk is never `FAST`, and a lower profile requested by a user cannot weaken gates (`shabi profile "<task>"`).

The plan output says `Context policy: gateway=NOT_CONNECTED enforcement=PLAN_TIME_ONLY`: gates are stated in the plan; they are not enforced inside an AI harness in this preview.

## 7. Agents, Skills, Tools and Workflows

| Concept | What it is | Inspect |
|---|---|---|
| **Agent** | a role (for example `senior-qa`) defined as a composition of skills, tools and policies, not a large isolated prompt | `shabi agents`, `shabi inspect agent <name>` |
| **Skill** | a reusable method (for example `root-cause-analysis`) | `shabi skills` |
| **Tool** | an external capability with a trust tier, licence, network and write facts, governed by the broker | `shabi tools`, `shabi tools-status`, `shabi broker "<task>"` |
| **Workflow** | an ordered set of steps and gates for a kind of task (for example `bug-fix`) | `shabi workflows` |
| **Policy / pack** | rules and domain packs (13 packs, all listed with status DRAFT, for example `software-engineering`, `data-bi`) | `shabi packs list` |

Adding a capability means editing YAML/Markdown and registering it, then running `shabi audit`. Invalid configuration fails loudly.

## 8. Supported AI environments and verification levels

Source: `shabi harness-matrix` and `docs/COMPATIBILITY.md`, 2026-12-01. **Nothing is live-verified.**

| Environment | What exists | Level |
|---|---|---|
| Claude Code | adapter and config-surface checks | `PARTIAL_CONFIG_ONLY` (no live session verified) |
| Codex | adapter and config-surface checks | `PARTIAL_CONFIG_ONLY` (no live session verified) |
| Gemini CLI | adapter written from public documentation, never run | not verified, disabled by default |
| Copilot, Cursor, OpenCode, Windsurf | nothing | `NOT_CONNECTED` |
| Any other assistant | Markdown/generic export of commands and instructions | `EXPORT_ONLY` (instructions, no enforcement) |

The only execution provider that really runs is `local_command`, a deterministic reference provider, not an AI agent. Claude Code and Codex providers are disabled by default and have only been tested against a fake executable. Full tables: [SUPPORT_MATRIX.md](docs/public/SUPPORT_MATRIX.md).

## 9. Installation

Install from source. Requires Git and Python 3.11 or newer.

```bash
git clone https://github.com/ShabiLev/shabi-agent-platform shabi-agent-platform
cd shabi-agent-platform
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash: source .venv/Scripts/activate ; PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e .
shabi --help
```

Check the platform:
```bash
shabi doctor     # ends "Overall: READY WITH WARNINGS" on a machine without optional tools; warnings are normal
shabi audit      # must end: PASS: all registries and cross-references are valid
```

Uninstall: `python -m pip uninstall shabi-agent-platform`. There is no PyPI package; install from the repository (`https://github.com/ShabiLev/shabi-agent-platform`) or from the release tag.

**Tested on:** Windows 11, Python 3.13.13, 2026-12-01: editable install from a local checkout into a fresh virtual environment, then `shabi --help`, `shabi doctor`, `shabi audit` and the commands in sections 10 to 12. Hosted CI (Python 3.12) is green on ubuntu-latest and windows-latest, with clean-install jobs on both and Chromium, Firefox and WebKit browser jobs, on the released revision `819ffc0`; the release notes link the run. macOS and Python 3.11 are not tested.

## 10. Connecting an existing project

Run these from a clone of the platform with its virtual environment active. `<project>` is your repository.

```bash
shabi quickstart <project>            # rehearsal: init preview + doctor + PLAN_ONLY sample; writes nothing
shabi init <project>                  # preview .shabi/project.yaml
shabi init <project> --apply          # writes it; never overwrites an existing file
```

`init` detects languages and layout read-only and defaults to `data.classification: CONFIDENTIAL` with external egress off and write access for tools off. It can keep or tighten the classification, never loosen it.


## 11. First useful task

A worked example on a synthetic project: a two-file Python repo whose `add()` function subtracts. Commands below were run on 2026-12-01 against such a repo; the output is trimmed.

```bash
cd <project>
shabi validate
shabi plan "fix the failing add test in calc.py"
```
Output (trimmed):
```
Classification: bug-fix
Risk: low
Workflow: bug-fix
Team:   - senior-qa  - shabi-conductor
Skills: - exploratory-testing - negative-testing - regression-analysis - risk-analysis - root-cause-analysis - test-design
Tools:  - none
Gates:  - automated_tests - evidence_report - independent_review - scoped_change - scoped_design - targeted_verification - written_plan
```

Check how much scrutiny a task gets, and which tools would be allowed:
```bash
shabi profile "fix a typo in the readme"        # profile: FAST (reason: trivial reversible work)
shabi broker "analyse the API"                  # with this project: nothing selected, deferred or denied
```

Save a plan and rehearse it:
```bash
shabi quickstart . --write-plan plan.json
shabi run plan.json                             # status: PLAN_ONLY ("No execution provider connected; no task was executed or verified.")
```

`PLAN_ONLY` is the honest result without a provider. To really execute, the platform has the deterministic `local_command` provider (it applies reviewed commands; it is not an AI), or you opt in a harness provider by editing `config/execution.yaml`. Read `docs/EXECUTION_RUNTIME.md` first: executing with an agent provider runs arbitrary code as you, requires `--accept-untrusted-code`, and its results are self-reported. A synthetic fixture for experiments (a tiny git repo with a failing test) can be built with `python scripts/make_fixture.py <empty-dir>`; `shabi run <empty-dir>/plan.json --repo <empty-dir>/repo` then returns `PLAN_ONLY`. A full `--execute` run was **not** performed for this document.

## 12. Mission Control

A local, read-only dashboard and CLI over plans, evidence and events. It binds to `127.0.0.1` only unless you pass `--allow-remote`, which uses plain HTTP and is not recommended.

```bash
shabi mission-control serve --demo --port 8765       # http://127.0.0.1:8765/ with a persistent DEMO banner
shabi mission-control register --project demo --plan plan.json
shabi mission-control report --project demo --format md
```

Tested on 2026-12-01: `serve --demo` answered HTTP 200 with the title "Mission Control", and `register` + `report` printed a report for the one-task sample plan (progress 0/1, tokens/cost "unavailable"). State goes to a per-user directory, or `$SHABI_MC_HOME`. Progress is "verified tasks / planned tasks", never estimated, and demo data is never mixed with live data. The dashboard has real-browser tests (Chromium, Firefox, WebKit) on fixture data only; **no live harness has fed it**. Hebrew right-to-left layout exists; its Hebrew strings have not been reviewed by a native speaker. No screen-reader or accessibility certification is claimed.

## 13. Practical examples

The `examples/` folder holds project adapters (configuration, not running apps and not benchmarks): web automation, API batch runner, mobile automation, SQL/Mongo reporting, golden-data drift, an AI academy, and the platform applied to itself. Try one safely by copying its `project.yaml` to `<scratch>/.shabi/project.yaml` and running `shabi plan "<task>"` there. See [EXAMPLES.md](docs/public/EXAMPLES.md).

## 14. Security model

Design intent, each with limits:
- **Local by default.** Planning, validation and Mission Control do not need the network. Optional network features are off until enabled. A harness or model provider you connect has its own data policy.
- **Fail closed tool broker.** Unknown licence, network or trust facts lead to deferral or denial. Tools that write outside the project, or use external egress, are off by default in the generated project file.
- **Disabled by default:** the AI harness providers, container isolation, the model gateway and the Gemini CLI provider (`config/execution.yaml`, `config/model-gateway.yaml`). A fresh `shabi doctor` shows them as `NOT_CONNECTED`.
- **Evidence integrity.** Evidence is derived from the runtime's action ledger and content-hashed; signed records use a same-user key, which is tamper evidence, not separation of duty.
- **Secret and egress scanning is heuristic** and is not a guarantee. `shabi security-scan` reports findings; a clean result is not proof of safety.
- **Security testing only on targets you are authorised to test.**

The threat model, including residual risks not yet accepted by an independent reviewer, is in `docs/THREAT_MODEL.md`. Report vulnerabilities privately (`SECURITY.md`). No security certification or audit is claimed.

## 15. Limitations

- No AI harness is verified in a live session. Claude Code and Codex are config-surface only (`PARTIAL_CONFIG_ONLY`); the Gemini CLI adapter has never been run.
- Container isolation has only run against fake engines; agent-provider results remain self-reported.
- Gates in the plan are stated at plan time; enforcement inside a harness is not verified.
- macOS and Python 3.11 are not tested; CI uses Python 3.12 on Ubuntu and Windows, and the maintainer ran Python 3.13 on Windows 11.
- Install is from source only. No PyPI package, installer, Docker image or Homebrew formula exists.
- No benchmark has been measured. No token, cost or time saving is claimed.
- Secret detection and role matching are heuristics.
- Of 334 tracked requirements, 247 are marked implemented and AI-verified; 79 await external prerequisites (accounts, hosts, human reviewers), and the rest are partial, disabled or not started (`docs/release/v0.4.0/PREVIEW_SCOPE_MATRIX.md`). AI review is not a qualified human review.
- The project is a preview: expect rough edges (see `beta/KNOWN_LIMITATIONS.md` in the maintainer checkout).

## 16. Experimental capabilities

Off by default or not live-verified; do not rely on them:
- Container isolation backend (`shabi run --isolation`; docker/podman); implemented, tested with fake engines only.
- Model gateway client; tested against a local fake server only; its budget is a client-side guard, not a provider-side cap.
- Native enforcement through harness hooks (Claude Code hook installer is opt-in and project-scoped; live blocking not verified).
- Gemini CLI provider and adapter.
- Context and token tooling (routing, lossless compression checks); no saving is claimed; compression falls back to the original on any mismatch.
- Third-party tool integrations (for example LiteLLM, Serena, Headroom, Postman, Docker): candidates are unverified or disabled; none was piloted live.
- Agent factory (drafts inert bundles that a reviewer must promote) and the artifact engine (DOCX/XLSX/PPTX/PDF/HTML, optional extras).
- Learning, instincts and evolve commands (inert observations; promotion is gated).

## 17. Roadmap

From `docs/ROADMAP.md` (subject to change, no dates promised): finish v0.4.0 (verified agent runtime and governance, including live verification of at least three harnesses and independent human reviews); v0.5.0 FlowProof integration (an independent gate evidence exchange); v0.6.0 knowledge layer (project knowledge packs and decision retrieval); v1.0.0 a stable, versioned release. For the preview itself the remaining work is licence adoption, a clean public export, hosted CI on the exported revision and owner approvals.

## 18. Contributing

Read `CONTRIBUTING.md` and `CODE_OF_CONDUCT.md`. Useful first contributions: a reproducible bug report, a clearer error message, a documentation fix, or a synthetic example project. New capabilities go through intake (`docs/CONTRIBUTING_CAPABILITIES.md`) and must pass `shabi audit`. Do not include secrets, customer data or private paths in issues or pull requests.

## 19. Support and issue reporting

- Bugs and questions: open an issue at `https://github.com/ShabiLev/shabi-agent-platform/issues` (or ask in [Discussions](https://github.com/ShabiLev/shabi-agent-platform/discussions)) with your OS, Python version, `shabi --help | head -1`, the exact command and the output.
- Vulnerabilities: report privately as described in `SECURITY.md`; do not post exploit details publicly.
- No response-time guarantee is made. See [FAQ_TROUBLESHOOTING.md](docs/public/FAQ_TROUBLESHOOTING.md) first.

## Command overview

<!-- BEGIN CLI OVERVIEW (generated by python -m shabi_platform.docs_gen --write; do not edit) -->

| Command | Purpose |
|---|---|
| `shabi project` | Show current project adapter |
| `shabi capabilities` | Show enabled capabilities/tools |
| `shabi validate` | Validate current .shabi/project.yaml |
| `shabi agents` | List registered agents |
| `shabi skills` | List registered skills |
| `shabi tools` | List registered tools |
| `shabi workflows` | List registered workflows |
| `shabi graph` | Show the capability graph |
| `shabi audit` | Validate registries and report capability graph health |
| `shabi doctor` | Check platform, project, tool-governance, execution and harness readiness |
| `shabi tools-status` | Show verified runtime status for every registered tool |
| `shabi tool` | Inspect one tool through the verified tool runtime (`inspect`, `doctor`, `smoke`, `verify`, `evidence`) |
| `shabi broker` | Explain which governed tools are selected/deferred/denied for a task |
| `shabi packs` | List/validate/select domain packs or show a truthful pack dry-run plan |
| `shabi profile` | Classify a task into FAST/STANDARD/DEEP/CRITICAL (never weakened by --requested) |
| `shabi run` | Run a structured plan file; PLAN_ONLY/NOT_CONNECTED without an execution provider |
| `shabi mcp-introspect` | Read-only MCP stdio introspection: initialize + tools/list + fingerprint (never calls a tool; launches the server on the host, needs --allow-host-execution) |
| `shabi isolation` | Isolation backend capability discovery (status) and live self-validation (validate); validation is never independent |
| `shabi approval-run` | Sign the platform reviewer-run record that production approvals require (same-OS-user key: tamper evidence, not separation of duty) |
| `shabi trust` | Operator command: attest a repository state / set its classification floor |
| `shabi providers` | List execution providers and their honest status |
| `shabi init` | Preview or apply a conservative .shabi/project.yaml (never overwrites) |
| `shabi quickstart` | Safe rehearsal: init preview + doctor + PLAN_ONLY sample, then next steps (writes nothing) |
| `shabi benchmark` | Run the deterministic offline benchmark (not live certification) |
| `shabi readiness` | Read-only public-readiness audit (never publishes or changes visibility) |
| `shabi harness-matrix` | Honest harness support matrix (native verification counted separately) |
| `shabi native-verify` | Safe config-surface probes of installed harnesses (no model call, no live session) |
| `shabi skill` | Static offline skill inspection / dry-run import / catalog search (no install) |
| `shabi tdd-check` | Validate a Red-Green-Refactor evidence file (does not run tests) |
| `shabi review-check` | Validate a review chain file (distinct roles, no self-approval) |
| `shabi backlog` | Requirement backlog: validate / summary / next executable item |
| `shabi intake` | Generate the standard external-tool intake report |
| `shabi migrate` | Migrate .shabi/project.yaml to the current schema (dry run unless --apply) |
| `shabi hooks` | List configured lifecycle hook rules |
| `shabi hook` | Evaluate one lifecycle event against configured hook rules (`check`) |
| `shabi hooks-install` | Install the before_commit lifecycle git hook into a repo |
| `shabi plan` | Build a capability-driven execution plan |
| `shabi inspect` | Inspect a single agent/skill/tool/workflow |
| `shabi commands` | List canonical slash commands |
| `shabi command-help` | Show help for one slash command |
| `shabi find-command` | Discover commands for a natural-language intent |
| `shabi command` | Resolve a slash invocation into a capability prompt |
| `shabi generate-commands` | Regenerate command reference and adapter artifacts |
| `shabi checkpoint` | Create a bounded project checkpoint |
| `shabi resume` | Validate and resume a checkpoint |
| `shabi context` | Show the bounded context for a checkpoint |
| `shabi history` | List project runtime events |
| `shabi learn` | Record a project-scoped inert observation |
| `shabi instincts` | List project-scoped instincts |
| `shabi evolve` | Correlate observations or prepare an inert candidate |
| `shabi promote` | Stage a hash-bound candidate after all governance gates |
| `shabi prune` | Report retention candidates; archive is explicit |
| `shabi eval` | Run deterministic capability evaluations |
| `shabi verify` | Run trusted project-aware verification checks |
| `shabi security-scan` | Run the deterministic read-only platform scanner (exit 0 clean, 1 findings, 2 incomplete scan, 3 error/invalid config) |
| `shabi adapters` | Show harness capability support honestly |
| `shabi sync` | Plan, apply, or roll back managed harness artifacts |
| `shabi hub` | Governed skill hub: import/evaluate/approve/enable/update/rollback/remove (offline, never executes) (`discover`, `import`, `list`, `search`, `inspect`, `evaluate`, `approval-request`, `approve`, `enable`, `disable`, `update`, `rollback`, `remove`, `status`, `verify`, `export-manifest`, `import-manifest`, `export-evidence`, `export-registry-entry`) |
| `shabi factory` | Agent Factory: requirements to DRAFT bundles (never edits registries without approval) (`generate`, `list`, `preview`, `validate`, `dry-run`, `eval`, `history`, `export`, `import`, `approval-payload`, `promote`) |
| `shabi editorial` | Deterministic rewrite fidelity checker (validator only; does not rewrite text) (`check`) |
| `shabi engineering` | Engineering layer: worktrees, hooks, host facts, checkpoints, debugging records (`host`, `worktree`, `hook`, `debug-validate`, `checkpoint`) |
| `shabi mission-control` | Local-first Mission Control (read-only dashboard, event ingestion, redacted reports) (`serve`, `ingest`, `ingest-run`, `register`, `report`, `status`) |
| `shabi radar` | Continuous Capability Radar: discover, compare and report upstream capabilities (candidate-only) (`scan`, `drift`, `gaps`, `report`, `stage`, `approve`, `activate`, `activation-payload`, `reject`, `approval-payload`, `import`, `schedule`, `status`) |
| `shabi artifact` | Typed Artifact Engine: produce and validate real DOCX/PDF/XLSX/PPTX/MD/HTML/SVG files (`new`, `validate`, `list-templates`, `inspect`, `render-check`, `egress-check`) |
| `shabi browser` | Browser Intelligence: typed Playwright scenarios with redacted evidence and reviewed visual baselines (`run`, `baseline`, `report`, `ab-status`) |
| `shabi token-report` | Token usage report from the ledger or a records file (native vs estimate vs UNAVAILABLE) |
| `shabi token-ingest` | Ingest native token counts from local Claude Code / Codex logs (numbers only) |
| `shabi context-budget` | Show loaded-now vs deferred capabilities with estimated tokens and the budget check |
| `shabi compress` | Policy-gated lossless-safe compression with automatic exactness probes (lossy NOT_CONNECTED) |
| `shabi benchmark-ab` | Evaluate A/B benchmark records against the section 11 adoption criteria |
| `shabi benchmark-baseline` | Offline whole-file vs progressive loading estimate over this repository |
| `shabi route-check` | Model routing policy decision (gateway NOT_CONNECTED; actual model never verified) |
| `shabi tokview` | Validate the EXPERIMENTAL TokView adapter config (never starts TokView; failures never break shabi) |
| `shabi graph-verify` | Verify code-graph edges against real source lines; unverified edges are NOT_TRUSTED |
| `shabi intake-verify` | Digest pin + signature evidence check for a registered tool (offline; NOT_VERIFIED when evidence is absent) |
| `shabi sbom` | Generate the CycloneDX 1.5 SBOM + third-party license inventory (offline; inventory, not legal advice) |
| `shabi behavior-eval` | Run the behavioral evaluation suite (real components, temp fixtures; offline-fixture results) |
| `shabi cost-ledger` | Cost ledger: add/show/recalc/pressure (declared or UNKNOWN; never reads auth files or purchases) |
| `shabi evidence` | Shared content-addressed evidence references: put/get/verify/list |
| `shabi release-gate` | Preliminary release readiness assessment (never GO; exit 1 unless CANDIDATE_FOR_GATE) |
| `shabi final-report` | Generate the section 49 final report strictly from repository data |
| `shabi evidence-summary` | Record suite-wide test counts: --run (WHOLE suite, ~10 min, explicit only) or --from-junit FILE; no flag = show current state |
| `shabi qa-report` | Generate the QA report from review dispositions + evidence files (stdout, or --write docs/release/v0.4.0/QA_REPORT.md) |
| `shabi branch-protection` | Read-only check of server-side branch protection via `gh api` (PROTECTED/PARTIAL/UNPROTECTED/NOT_VERIFIED); exit 1 unless PROTECTED |
<!-- END CLI OVERVIEW -->

Full reference: [docs/CLI_REFERENCE.md](docs/CLI_REFERENCE.md). In documentation, `<PROJECT_ROOT>` stands for the folder that contains your checkout of this repository.

## 20. License

Licensed under the Apache License, Version 2.0 (see `LICENSE` and `NOTICE`). The vendored accessibility test asset `tests/browser/vendor/axe.min.js` is MPL-2.0 and keeps its own licence files beside it. Names and logos are not licensed (see `TRADEMARK.md`). Unless you state otherwise, a contribution you intentionally submit is licensed under Apache-2.0 as described in section 5 of the licence. This is not legal advice.
