# Threat model

Scope: the Shabi Agent Platform code in this repository (v0.4.0 work in progress), run locally by one operator on a
workstation. It is STRIDE-style and per component. It states what the code does and does **not** defend against.
Mitigations cite code and tests; where a claim rests only on a design or on a test double it says so.

This model has had self-review and three read-only independent review rounds of the execution runtime
([`release/v0.4.0/REVIEW_DISPOSITIONS.md`](release/v0.4.0/REVIEW_DISPOSITIONS.md)); it has **not** had a full independent security
review of the whole platform, and no independent privacy or license review. Companion document for the adaptive runtime:
[`ADAPTIVE_RUNTIME_THREAT_MODEL.md`](ADAPTIVE_RUNTIME_THREAT_MODEL.md). Reporting vulnerabilities: [`../SECURITY.md`](../SECURITY.md).

## Assets

| Asset | Why it matters |
|---|---|
| The operator's source repositories and working tree | Integrity (no unreviewed code runs against them), confidentiality |
| Per-user signing keys (`execution/keys.py`) | Forging trust, evidence or approvals |
| Evidence, plan and ledger files | Completion claims depend on them |
| The registries (`agents/`, `skills/`, `tools/`, ...) | They ARE the runtime; a bad entry changes behavior |
| Secrets and customer data in project files | Must not reach models, logs, reports or the network |

## Trust boundaries and attacker capabilities

| Boundary | Trusted side | Untrusted side |
|---|---|---|
| Operator action vs file content | Operator CLI actions (`shabi trust add`, approvals with reviewer keys) | Anything a repo, plan, skill, spec, event file or upstream source contains |
| Platform process vs target code | Platform code, pinned executables | The target repository's own code (conftest, plugins, build scripts, tests) |
| Local machine vs network | Offline core | Any host the radar or a model provider would contact (all off by default) |
| Registry vs drafts | Committed, audited registries | Factory drafts, imported skills, learned records, radar candidates (inert data) |

Attacker capabilities considered: (a) an author of a repository or plan the operator runs; (b) an author of a skill, tool
definition or upstream release the operator imports; (c) a local process running as another OS user; (d) a local process
running as **the same OS user** (partial: see limits); (e) a remote client that can reach a local HTTP port.
Not considered: a compromised OS or Python interpreter, a malicious operator, physical access, side channels,
supply-chain compromise of pinned dependencies beyond what pinning and SBOM visibility give (see "Supply chain").

## 1. Execution runtime (`src/shabi_platform/execution/`, `plan_lifecycle.py`)

The most security-relevant component: it runs commands. Detail and history: [`EXECUTION_RUNTIME.md`](EXECUTION_RUNTIME.md).

**Trust model.** Pytest executes the target repository's own code, so that code can fabricate its own exit code and
junit report. `EXECUTED_VERIFIED` is an attestation by the operator, not proof: it is awarded only for a clean tree the
operator explicitly trusted (`shabi trust add <repo>`, a signed record bound to the repository identity and the HEAD tree
hash, 30-day default expiry, any tree change voids it) and is void if untrusted code ran as the same user since. Untrusted
repositories and agent providers are refused by default and, with `--accept-untrusted-code`, produce
`EXECUTED_UNISOLATED` (exit code 3), which is never verified. The claims (R1-R5) are in `EXECUTION_RUNTIME.md`.

| STRIDE | Threat | Mitigation (code / tests) | Residual risk |
|---|---|---|---|
| Spoofing | A plan or repo claims completion or supplies fake evidence | Fresh runs must start at `planned` with no evidence; persisted done tasks need hash-verifiable, HMAC-bound evidence refs (`evidence.py`, `plan_lifecycle.py`; `tests/test_execution_security.py`, `tests/test_execution_round4.py`) | Same-user hostile code can read the key and forge records (hence unisolated runs are never verified) |
| Spoofing | Cloned repo with spoofed `remote.origin.url` borrows trust | `repo_id` = sha256(remote URL + realpath of the git COMMON dir); a different clone needs fresh trust (`trust.py`) | Operator trusting a malicious repo is out of scope |
| Spoofing | A hand-written plan file claims `verified` | A plan with any done-state task (verified/completed/review-needed with evidence) can be loaded or saved only through a `PlanStore` that has an evidence store or signing; the schema rejects unknown keys; a recorded integrator review is re-verified at load from its chain (derived from the plan, hash recomputed); file evidence refs must match the hash AND be listed in the task's `evidence_files` (`tests/test_round8_plan.py`) | Same-user key readability |
| Tampering | Plan author injects a malicious command | Plan `commands` are not an allowlist; argv must match a reviewed template in `config/execution.yaml: command_policy`; shell strings, eval flags, `git -c`, pytest plugin/config injection never match; unlisted commands make the plan `BLOCKED_BY_POLICY` before anything runs (`policy.py`, `boundary.py`) | The eight reviewed templates in `config/execution.yaml` (git-apply and pytest kinds) still run target code |
| Tampering | Target code writes outside `allowed_paths`, edits `.git` hooks/config | Before/after filesystem manifest (ignored/hidden files, `.git` by content hash) around every command; `Sandbox.verify_integrity` after each command; sandbox is a `git clone --local --no-hardlinks` of committed HEAD so uncommitted/ignored files never enter it (`sandbox.py`, `boundary.py`) | Writes elsewhere on the filesystem **cannot be detected without isolation** |
| Tampering | Malicious git config, attributes, filters or hooks in the repo | Local config parsed by git itself and every key must be on an explicit allowlist, else the repo is refused; attribute drivers refused; hardened git invocation (`gitsafe.py`; round-4 tests). git-lfs repos unsupported | New git features not on the allowlist are refused (fail closed) |
| Tampering | Planted executables / PATH hijack | Executables resolved only from absolute PATH entries outside cwd/repo/sandbox; children get a minimal PATH (`gitsafe.py`, `procs.py`) | Absolute PATH entries are part of the operator's trusted environment |
| Repudiation | Denied or failed actions not recorded | Every boundary decision, including denials, is in the ledger; evidence content-addressed and re-hashed on use | Ledger is local; same-user process can delete it |
| Information disclosure | Secrets or classified data sent to a model | Classification floor = max(operator-signed floor, committed `.shabi/project.yaml`, plan values); plans can only raise; egress gate default allows only PUBLIC/INTERNAL, never PRODUCTION_SENSITIVE/SECRET (`governance.py`, `boundary.py`); scrubbed child environment | No OS-level network isolation without a container backend; a harness acts opaquely and enforcement is post-hoc |
| Denial of service | Runaway commands or output | Per-action timeout, task deadline, output cap, max actions; Windows Job Object `KILL_ON_JOB_CLOSE` with suspended-create (no race), POSIX process-group kill (`procs.py`) | A POSIX descendant that `setsid`s escapes; no cgroup/namespace limits without isolation |
| Elevation | Container escape / host compromise | A not-yet-wired, contract-tested adapter would pass `--network none --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit --user 65534` to the engine (`isolation.py`); it is not reachable from the CLI | **BLOCKED_EXTERNAL:** the adapter is contract-tested only against a fake engine; it has never run a real container on the validation host |

**Limits to state plainly.** (1) The trust model is operator-reviewed-code, not a sandbox for hostile code. Do not run
untrusted repositories. (2) Same-OS-user attackers can read the signing keys; HMACs give tamper-evidence against file
edits, not protection from that user. (3) The harness providers (`claude_code`, `codex`) are contract-tested against a
fake executable; no real model has been run and per-action enforcement of a harness's internal tool calls does not
exist. (4) Budgets (cost/tokens) are not enforced.

## 2. Tool governance and broker (`governance.py`, `tools/*.yaml`, `intake.py`)

| STRIDE | Threat | Mitigation | Residual risk |
|---|---|---|---|
| Spoofing | A tool definition self-declares a better trust tier | Trust tier outranks self-declared preference; all security values are allowlist-checked and fail closed; unknown/unverified/unpinned/untested tools are denied or deferred (`tests/test_governance.py`) | Facts recorded as `NOT_VERIFIED` stay unverified until an intake pilot runs (none has; B1 below) |
| Tampering | Tool definition edited after review | Drift fingerprint covers version probe, risk and ranking; drift makes the tool `STALE` and `shabi audit` errors | Fingerprint proves change, not intent |
| Information disclosure | Tool sends data externally | Data-boundary and egress rules in the broker; `data.external_egress` default false in schema v3 | Broker-level only: no live egress enforcement exists outside the broker and execution boundary |
| Elevation | Restrictively licensed or prohibited tools used | Non-BLOCKED noncommercial licenses are an audit error; GitNexus BLOCKED; LiteLLM 1.82.7/1.82.8 prohibited; web-cookie providers need the private profile | License facts are as recorded, not legally reviewed |

## 3. Skill hub (`skillhub.py`, `skillhub_store.py`)

Static, offline, read-only inspection; nothing from an inspected folder is executed, imported or fetched; no network code.

| STRIDE | Threat | Mitigation | Residual risk |
|---|---|---|---|
| Tampering | Zip-slip, symlinks, absolute paths, markdown link traversal in an imported skill | Archives inspected without extraction; links, traversal and absolute entries rejected (`tests/test_skillhub.py`) | Heuristic detection of prompt injection and dangerous instructions: misses are possible |
| Tampering | Stored skill altered after approval | Content copied into a sha256-keyed store; every use re-verifies the pinned checksum, mismatch auto-quarantines (`tests/test_skillhub_store.py`) | Single writer; no inter-process lock |
| Elevation | Import promoted to active without review | No auto-enable; quarantine to approved needs an `ApprovalAuthority`-verified approval by a reviewer distinct from the importer; activation writes only `<project>/.shabi/skills.enabled.yaml`; state dir inside the repo or a link is refused | Provenance/signature verification is not implemented: source metadata is declared by the importer |
| Repudiation | History rewritten | Append-only hash-chained ledger | Tamper-evident against partial edits only; a disk writer can recompute the chain |

## 4. Agent factory (`agent_factory.py`)

Duplicate-role detection is bounded and registry-driven (`duplicate_detection.role_domains` in `config/agent-factory.yaml`), not a universal semantic matcher. A phrase that resolves to one entry is reused; a phrase that overlaps an existing entry by name but does not resolve is NOT generated: the factory reports `possible_duplicate_needs_confirmation` with the candidate entries and requires the request to repeat the role in `confirmed_new_roles`. `tests/test_round14_factory_taxonomy.py` is the finite regression corpus.

Deterministic, templated drafts; the same request yields a byte-identical bundle. Drafts are written to a draft directory,
never to the registries, and are non-executable until promoted. Promotion needs a reviewer who did not author the draft,
verified by `ApprovalAuthority`, then produces a reviewed patch; `apply_patch` runs the audit and rolls back on failure.

Threats: a request or model proposal smuggling commands or code (stored as inert data, never executed; `MODEL_ASSISTED`
mode is `NOT_CONNECTED` and any external proposal is untrusted draft data); path traversal in generated names (validated
names; `tests/test_agent_factory.py`); self-approval (rejected). Residual: generated capability quality is not evaluated
beyond schema/audit checks; reviewer-key custody is the operator's responsibility (`SHABI_REVIEWER_KEY_<IDENTITY>`).

## 5. Lifecycle hooks (`hooks.py`, `engineering/hook_dispatcher.py`, `engineering/hook_install.py`)

| STRIDE | Threat | Mitigation | Residual risk |
|---|---|---|---|
| Spoofing | Forged hook event grants a gate | Events are SIGNED, PROJECT_TRUSTED or UNAUTHENTICATED; invalid signatures rejected; unauthenticated events cannot grant anything and mandatory gates fail closed to `REQUIRE_EVIDENCE`; project-trust store is user-level and HMAC-signed (`tests/test_engineering_hooks.py`, `tests/test_hooks.py`) | Same-user key readability |
| Tampering | Command injection via event data | Event data never reaches a command line; secrets redacted before storage; recursion guard | - |
| Repudiation / Replay | Replayed events | Event-id dedup store with replay horizon; freshness window; a full store refuses new events instead of evicting | - |
| Elevation | Hook install changes global config | Installer is opt-in and project-scoped (`shabi hooks-install`); `shabi sync` never writes `.claude/settings.json` or hook scripts | **Live harness enforcement is NOT verified**: no real Claude Code/Codex hook invocation has been recorded; most enforcement is `INSTRUCTION_BACKED`/`PARTIAL` |

Round 8 notes. **Command-text gates are best effort.** The git push gate (`engineering/gitcmd.py`) is an advisory speed bump (see round 9
below); any gate that reads command text can be evaded by what it cannot see (a script, an indirect executable, another harness). The real
control is server-side branch protection in the repository settings. The completion gate accepts only evidence records bound to the claimed
plan and task. The settings installer is locked, re-verifies the file hash before every write, writes through symlinked dotfiles to their
real (in-root) target, and signs its manifest.

Round 9 notes (independent re-review 8b). **The hook push gate is an ADVISORY SPEED BUMP against accidental plain pushes by an agent; it is
NOT a security boundary and is not described as fail-closed.** Reviewer bypasses: `git pu{s..s}h -f origin main` (brace expansion to a force
push), `git pus[h]`, `cmd /c git pu^sh`, `git pu%X%sh`, `make push`, `npm run push`, `./push.sh`, `gh pr merge`, `gh api -X PUT .../merge`,
`python -c` string concatenation. Text hardening now denies the brace/glob/caret/percent forms, any git subcommand outside a known-safe list and
the literal `gh` write verbs, and resolves HEAD from the Bash `cwd`; it cannot catch scripts, make/npm targets or concatenated commands. The
control is server-side branch protection: `shabi branch-protection` verifies it read-only and `shabi release-gate` blocks on anything but
PROTECTED (this repository's own protection is NOT_VERIFIED until an operator with admin rights runs it). Other round 9 changes: the security
scanner's suppression grammar is linear and bounded (line cap, owner shape, 400-day horizon, per-file/rule finding cap); artifact egress fails
closed on every unrecognised container, encoding or binary type (UTF-16/32, gzip/bz2/xz/zlib/tar, junk-prefixed zips, OLE2/7z/RAR/zstd denied,
OOXML text runs joined before matching); completion-gate evidence needs a producer attestation (same-user processes can still sign); an
integration review counts only in a plan loaded through a signed PlanStore and a self-listed `evidence_files` hash must appear in the evidence
store; a tool's `probe:` map is limited to `version|health|smoke|detect` with a positive token allowlist; `hub import-manifest
--allow-unsigned` never overrides a present-but-invalid signature; the browser evidence gate requires `--junit` under CI (the seal is not a
security control).

## 6. Mission Control (`mission_control/`)

| STRIDE | Threat | Mitigation | Residual risk |
|---|---|---|---|
| Spoofing / Tampering | Forged or edited events | Hash-chained, HMAC-signed JSONL; corrupt lines quarantined and located, never trusted; deleted lines show as chain gaps; event-reported state never overrides the plan (`tests/test_mission_control.py`) | Same-user key readability |
| Information disclosure | Secrets/PII in events or reports | Prompt/tool payloads stored as `{bytes, sha256}` only; emails, phones, IPv4, home paths and tokens redacted at storage and again in reports | Redaction is pattern-based |
| Elevation (remote) | Another host reaches the server | Binds `127.0.0.1`; non-loopback needs `--allow-remote` (unauthenticated reads, warning printed); Host allow-list; GET-only API; ingest route absent unless `--enable-ingest` and then needs a per-session token plus Origin/Sec-Fetch-Site/content-type/body-cap checks (`tests/test_mission_control.py`: loopback, remote refusal, cross-origin) | `http.server` is not hardened for hostile networks; keep it on loopback |
| Denial of service | Slow-drip body or connection flood | The oversized-body drain sets a 0.5 s socket timeout and checks a 2 s total deadline per read; concurrent handler threads are capped (`server.max_connections`, default 64) and excess connections get an immediate 503 (`tests/test_round8_mc_server.py`) | Still a single-process local server |
| Spoofing | Forged execution result ingested | `ingest-run` treats the result JSON as a pointer only: it loads the run through a SIGNED `PlanStore` with the runner's evidence verification (signed, plan/task/definition/repo-bound) and derives the verdict from verified task states; `status`/`source` labels are never copied (`tests/test_mission_control_run_events.py`) | Same-user key readability |
| Tampering (XSS) | Hostile text in the UI | Strict CSP without inline script/style, nosniff, frame deny; real-Chromium tests assert XSS payloads inert and no external requests (`tests/browser/`) | Browser tests need Chromium; screen-reader testing not done |

## 7. Capability radar (`radar/`)

Candidate-only records; `activation: NONE`. Threats and mitigations: discovery granting execution (the package does not
import `subprocess` or the runner; static and import-time tests in `tests/test_radar.py`); credential leakage (no
environment, token, `gh` login or netrc access; credential-like config keys rejected); SSRF/redirect abuse (https only, host
allowlist, no off-list redirects, size/time caps, no proxies, no file/ftp handlers); poisoned upstream metadata (every fact
is `NOT_VERIFIED`; restrictive or unknown licenses recommend `BLOCKED`); store tampering (hash-chained store, appends to a broken
chain refused); self-approval (reviewer must differ from proposer, token bound to the record hash). Offline by default;
**online mode has only been exercised against local servers, never the real GitHub/PyPI/npm APIs.** Single local writer.

## 8. Artifact engine and browser checks (`artifacts/`, `browser/`)

| Threat | Mitigation | Residual risk |
|---|---|---|
| Path traversal / overwrite via output names | Output paths validated and confined (`artifacts/paths.py`); existing files are not overwritten without `--overwrite`; traversal attempts are exit-code-2 input errors | - |
| Script injection in HTML output | HTML sanitizer drops scripts, handlers, `javascript:` URLs, non-data images; text/attributes escaped (`tests/test_artifacts_core.py`) | Sanitizer is allowlist-based but not a full HTML5 parser audit |
| Spreadsheet formula injection | `artifacts/formula.py`; XlsxWriter writes cached values, no evaluation of strings | Consuming apps' behavior is out of scope |
| XML entity attacks in SVG | lxml used with entity resolution disabled | - |
| Secrets in browser evidence | `browser/redact.py`; evidence recorded as redacted, hash-recorded artifacts | Pattern-based redaction |
| Optional library compromise | Exact pins and recorded hashes ([`release/v0.4.0/intake/artifact-libs.md`](release/v0.4.0/intake/artifact-libs.md)); core imports none of them | Pinned wheels are only as trustworthy as upstream |

## 9. Local state and keys (cross-cutting)

Keys live under `$SHABI_KEY_DIR` or the per-user state directory (0700 / owner-only ACL on a best-effort basis), are
created atomically and regenerated if missing, empty or shorter than 32 bytes (`execution/keys.py`). All local
integrity features (execution state, evidence, hooks trust store, ledgers, Mission Control chain) depend on them. They
protect against accidental or unprivileged edits, **not** against a process running as the same user.

## 10. Supply chain and public release

* Python dependencies are declared in `pyproject.toml` (runtime ranges; optional extras exactly pinned). `shabi sbom`
  generates a CycloneDX 1.5 SBOM and [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md); the SBOM is an inventory from the generating
  environment, structurally validated only (the schema is not vendored), with hashes only where intake recorded them.
* CI does not install floating external tools; third-party candidates are never installed by the platform.
* Public-readiness: repository is private and **NOT_READY**; git history contains personal author metadata that has not
  been rewritten ([`release/v0.4.0/PUBLIC_READINESS_SUMMARY.md`](release/v0.4.0/PUBLIC_READINESS_SUMMARY.md)).

## 11. Release gate (`release_gate.py`, `final_report.py`)

* `shabi release-gate` is a **preliminary** assessment: it outputs `NOT_READY` (with the exact blockers) or `CANDIDATE_FOR_GATE`
  and never `GO`. Only a record written by an independent reviewer (`docs/release/v0.4.0/gate/verdict.yaml`) can carry a verdict,
  and it is echoed only if it names the exact head SHA (or a head that differs only by gate-record commits), its reviewer identity
  is not an author, committer or co-author of the implementation, it cites repository evidence (external-tool output needs
  provenance and cannot be the only evidence), every mandatory requirement is verified, CI is green for the exact head SHA and the
  tree is clean. A copied or older-SHA record is reported `STALE`; a malformed or self-issued record is `INVALID` and blocks.
* The tool cannot prevent a person with write access from authoring a record under a false name: the identity check compares
  strings against git metadata and is a guard against accidents and self-approval, not against a malicious maintainer. Branch
  protection and human review of the gate record remain the control for that.
* FlowProof stays external: when the project manifest enables it the gate reads an independent record
  (`gate/flowproof-verdict.yaml`) and reports `NOT_RUN` when none exists; the platform never creates or computes that verdict.
* CI evidence comes from a pluggable provider; the GitHub CLI provider runs only `gh run list` with fixed argv and no shell, and
  runs for any other SHA are ignored. Unavailable CI is `NOT_VERIFIED`, which blocks. Nothing in this path pushes, tags, publishes or
  changes visibility.
* The security scanner reports checks it cannot decide (drifted tool definitions, shadowing, canonical-file modification, write-MCP
  approval, unapproved or web-cookie providers) as `NOT_VERIFIED` with a reason in `notVerifiedChecks`; they are not silently claimed.

## 12. Review rounds 6-9: outcomes in one place

Each item names the control and its honest limit; details are in the sections above.

* **Advisory push gate (round 9).** The hook push gate is a speed bump against accidental plain pushes, not a security boundary and
  not fail-closed. The control is server-side branch protection, verified read-only by `shabi branch-protection` (PROTECTED /
  PARTIAL / UNPROTECTED / NOT_VERIFIED); `shabi release-gate` blocks on anything but PROTECTED. This repository's own protection is
  NOT_VERIFIED.
* **Egress fails closed by content type (rounds 8-9).** Artifact egress denies every unrecognised container, encoding or binary
  type; recognised text is scanned with the shared linear-time redactor (`redaction.py`).
* **Egress residual risks, PROPOSED and NOT yet accepted by an owner or independent security reviewer (round 12; see 12a).** The scanner is regex- and structure-based best effort, not a proof that a file holds no
  secret. It does NOT claim that every byte is understood: bytes inside a recognised structure are skipped only when that structure
  has the fixed layout it is allowed (ZIP extra fields by id and exact layout, PDF xref tables, JPEG/PNG/GIF/WebP segments, known
  boilerplate by hash); everything else is scanned as text or refused. Disclosed limits (not accepted, see 12a): (1) steganography / data hidden in pixel,
  audio or entropy-coded data; (2) a secret split by zero-width characters, URL-encoding, markdown emphasis, or any encoding other than
  the tag/run/CDATA/comment/attribute joins the scanner models; (3) detection is regex- and entropy-based: it flags 40+ character
  runs and 24-39 character letter+digit runs unless demonstrably structural, but a random run of fewer than 24 characters that is not
  hexadecimal, a letters-only run of 24-39 characters, and 24-31 character hex ids are not flagged; (4) a secret that is
  ordinary words (a passphrase) is not recognisable; (5) the strict-run vocabulary (`redaction._FORMAT_VOCAB`) is derived from the
  platform's own fixtures, so benign content with unusual long identifiers or URLs may be flagged (false positives are preferred
  over false negatives); (6) the provenance sidecar is a checksum, not a signature; (7) (round 13, independent re-attack) vocabulary-
  shaped tokens with random digit groups (for example camel-case format words joined with 3-digit groups, or lone-letter/digit groups
  joined by hyphens) pass strict mode: the vocabulary skip trades recall for not refusing platform-generated artifacts; (8) chunked
  printable data inside structural ZIP extra fields is scanned only as the concatenation of all structural payload bytes of one entry,
  and PDF comments are scanned as a joined stream, so deliberately engineered encodings across other structural fields may still pass (round 14: a token split across ZIP ENTRIES and 9-byte `%PDF-`/`%%EOF` prefixed PDF comments were found by an independent review and are now joined archive-wide / payload-wise, with caps on structural volume and comment count; a second review found the same split with non-allowlisted extra-field ids and with two long PDF comments, now joined too). A token split over ZIP ENTRY NAMES, per-entry comments or separate member files is scanned per unit and is NOT joined: a disclosed limit of per-unit scanning. Because every review round has found another "split across units" variant, this is a recurring structural limit of heuristic egress scanning, not a closed class; the durable control is the owner's choice of an allow-list egress policy (B5);
  (9) the git command gate (advisory) does not see aliases or commands injected through `GIT_CONFIG_*` environment variables,
  `--config-env`, `rebase --exec` or `submodule foreach`, and it conservatively blocks some reversible operations (alias writes,
  `branch -m`, `rebase -i`); real control is server-side branch protection. Property test: `tests/test_round12_egress.py`.
* **Attested completion evidence (round 9).** Completion-gate evidence needs a producer attestation bound to the claimed plan and
  task; integration reviews count only from a signed PlanStore. Same-user processes that can read the key can still sign.
* **Signed manifests (rounds 8-9).** The hook settings installer and the hub export manifest are signed; `--allow-unsigned` never
  overrides a present-but-invalid signature. Signing keys are per-user, so this detects edits, not a same-user attacker.
* **Lingering close (round 6-7, Mission Control).** The loopback server half-closes and drains a strictly bounded amount
  (64 KiB / 0.25 s) after each response so a client never sees a reset instead of an error body; it is a robustness measure, not a
  new trust boundary.
* **`fsutil.replace_retry` (round 8).** Atomic state saves retry only a transient Windows `PermissionError` for at most 3 s; any
  other error and the final failure are raised unchanged, so a real permission problem is never hidden.
* **Links and junctions.** Directory links (symlink or NTFS junction) are refused by the evidence-ref store, adapters, artifacts
  and the execution boundary; link tests run with a junction fallback on Windows without the symlink privilege.
* **Real-browser evidence rule (release gate).** Changed functional UI files with no passing browser evidence recorded at or
  after the last UI change are NOT VERIFIED and block the gate (`UI_CHANGES_WITHOUT_BROWSER_EVIDENCE`).
* **TokView adapter.** EXPERIMENTAL and disabled; `config/tokview-adapter.yaml` is validated for loopback-only, no prompt/response
  capture, bounded retention, no telemetry and no persisted secrets (`tokview_adapter.validate_config`). Nothing starts or calls it.
* **Not claimed.** No Linux/hosted-CI result exists (B6); no live harness or isolation-backend run exists (B1/B2).

## 12a. Control classes and who may accept a residual risk (round 14)

Every control named in this model belongs to exactly one class. The class, not the wording of a doc, says what it may be relied on for.

| Class | Meaning | Examples here |
|---|---|---|
| **Enforceable boundary** | Code that refuses the action regardless of the caller's cooperation, inside the stated trust boundary | egress REFUSES unrecognised containers and over-budget or malformed structures (the detection of secrets inside recognised content is heuristic, below); `write_atomic` refuses link targets; the execution runner never marks a task `verified` without resolvable evidence; plan state machine (blocked/failed/INCOMPLETE are never ALL_VERIFIED) |
| **Advisory control** | A speed bump that a determined or same-user caller can step around; real control is elsewhere | the git push/command gate (real control: server-side branch protection, B4/B6); hook installs; the agent-factory confirmation gate |
| **Heuristic detection** | Pattern/entropy/vocabulary based; has measurable false negatives and positives and no completeness claim | egress secret detection inside recognised content (ZIP extra fields, PDF comments, text), compression exactness probes (corpus v2), agent-factory role matching (`role_domains`), Part II to Part I cross-reference |
| **Same-user tamper evidence** | HMAC/Ed25519 over a key the same OS user can read: detects accidental or later edits, NOT a hostile same-user process | signed reviewer-run approvals, evidence refs, hook/hub manifests, the platform signature on native live records |
| **Consistency check (unauthenticated)** | Plain hashes or JSON anyone with write access can recompute or forge; they catch accidents and drift, not an adversary | `code_tree_id`, `evidence/test-summary.json`, generated reports |
| **Genuine independent authorization** | A decision by a person or party who is not the implementer, recorded outside the implementer's authorship | owner decisions B4, independent reviews B5 (including the gate verdict), an Ed25519 review signature from a reviewer key the OWNER pinned in `config/native-reviewers.yaml` (shipped empty) |

**Residual-risk acceptance.** The residual risks listed in section 12 are DISCLOSED by the implementer. A disclosure is not an
acceptance: nothing in this repository can accept a residual risk on the owner's or an independent security reviewer's behalf. Each
stays `PROPOSED_RESIDUAL` until the owner (or an independent security reviewer named by the owner) records an acceptance with
identity, date and the exact SHA reviewed; the checklist item is in `release/v0.4.0/OWNER_ACTION_CHECKLIST.md` (B5). Until then they
count against the release gate as open risks, not as closed ones.

### Round 16 controls (all implemented, none live-verified)

| Control | Class | Honest limit |
|---|---|---|
| Container isolation behind `shabi run --isolation` | Enforceable boundary (when a real engine is configured and validated); fake-engine contract-tested only | limits the host damage, not the result; image/engine must be configured, validated live and reviewed |
| `shabi isolation validate` | Same-user self-run record | `independent: false`; probes pass only on the specific errno that proves a property |
| Native live records (`native_live.py`) | Same-user tamper evidence + genuine independent authorization | the code-tree binding is nominal (the harness runs in a scratch dir); a same-user attacker who can edit the pin list and holds the HMAC key can forge both: the owner must compare pinned key fingerprints out of band |
| Gateway client budget and egress checks | Enforceable in-process; advisory against other processes | not a distributed or provider-side limit |
| Skill-hub sandbox probe and optional activation gate | Self-run probe; gate is a same-user ledger check | skill code is never executed; the gate defaults off (owner decision) |
| MCP stdio introspection | Read-only client | launching the server runs its code on the host; untrusted servers need interactive isolation, which does not exist yet |

## BLOCKED_EXTERNAL items affecting this model

Full list with operator actions: [`release/v0.4.0/BLOCKED_EXTERNAL.md`](release/v0.4.0/BLOCKED_EXTERNAL.md).

* **B1 isolation backend** (no Docker/Podman/WSL on the validation host): container isolation and all third-party-tool
  pilots are unverified; verified execution is limited to operator-trusted runs.
* **B2 live harness sessions and a third harness**: no real-model run, no native verification of hook enforcement, 0 of 3
  harnesses fully verified.
* Owner decisions (license choice, history strategy) and independent privacy/security/license reviews have not happened.
