# Engineering layer (workstream W2)

Operational, Superpowers-style engineering mechanics built on the W1 execution runtime and the existing
record validators. Everything here is code with tests; nothing is a renamed plan printer. Policy lives in
`config/worktrees.yaml`, `config/hook-dispatch.yaml` and `config/engineering.yaml`.

Status of every item below is **IMPLEMENTED_NOT_VERIFIED**: it has real tests (`tests/test_engineering_*.py`),
but none of it has had an independent review or a live native-harness session. See "Honest limits".

| Module | What is real |
| --- | --- |
| `engineering/worktrees.py` | Real `git worktree` lifecycle under a tool-owned state directory outside the repo. Manifests (magic + secret token + path + task + owner + base SHA) are the ownership marker. Base SHA / optional origin-ref / clean-source / clean-new-worktree verification; bounded concurrency; overlap detection on allowed paths and declared artifacts/ports/databases; conflicting tasks are refused so the caller serializes them (`serialize_batches` does the grouping). Removal is `git worktree remove` only (never `--force`, no recursive delete anywhere in the module), requires an owned + git-listed + clean worktree and merged commits unless the caller explicitly retains the branch or discards. `inspect()` classifies the user's own worktrees as FOREIGN (never touched); stale manifests are detected against `git worktree list --porcelain`; `recover()` closes stale entries but keeps dirty worktrees and unmerged branches. Results leave a worktree only as a patch (`export_patch`) or a branch. |
| `engineering/parallel.py` | Wave scheduler over a plan: ready set from dependencies, collision-free subset (never two tasks with overlapping paths or shared declarations at once), default `max_parallel_implementers: 2`, one worktree + one runner sandbox per task via `execution.runner.execute_plan` with the supplied provider, patches integrated in task-id order into a tool-owned integration branch (`git apply --check` first). Not connected provider: nothing is created. Tasks needing independent review are not integrated. No merge to any user branch. |
| `engineering/dispatch.py` | Bounded worker briefs (`build_brief`/`validate_brief`, hash-protected), `Dispatcher` with honest `NATIVE_DELEGATION` / `SEQUENTIAL_FALLBACK` / `NOT_CONNECTED` labelling, review-chain assignment to distinct eligible identities with exact head SHA + diff hash (`plan_reviews`), self-review refusal, `INDEPENDENCE_UNAVAILABLE` when too few independent identities exist, proof invalidation on a new head (`invalidate_prior_proofs`, reusing `review_roles`). |
| `engineering/hook_dispatcher.py`, `hook_install.py`, `gitcmd.py` | `gitcmd.py` is an ADVISORY speed bump against accidental plain pushes by an agent, NOT a security boundary (see "Push gate" below; the real control is server-side branch protection, verified by `shabi branch-protection`); the completion gate needs an evidence ref that resolves through an injected resolver; uninstall restores `settings.json` byte-identically from the recorded original. Local event intake (Shabi JSON or Claude's native hook payload) with HMAC / project-trust authentication, adapter-bound event mapping, size/time bounds, idempotent dedup store, project scoping, redaction, recursion guard, decisions from `hooks.py`, fail-closed mandatory gates, per-event enforcement report. Owned `.claude/settings.json` hook entries with preview/apply/uninstall/rollback, backups, conflict detection and verification. |
| `engineering/debugging.py` | Structured systematic-debugging record + validator (see `skills/root-cause-analysis/SKILL.md`). |
| `engineering/tdd_runner.py` | RED/GREEN/REFACTOR run for real through the execution runner; records come from stored, hash-verified evidence; `verify_records_against_store` rejects fabricated records. |
| `engineering/host.py` | Safe `--version` probes, absolute-resolved, neutral cwd, scrubbed env; NOT_VERIFIED for everything not probed. |
| `engineering/checkpoint.py` | Atomic, redacted checkpoints outside the repo and `resume_check` (identity, branch, SHA, dirty state, plan revision, evidence revalidation, duplicate-resume claim). |
| `engineering_cli.py` | `shabi engineering host | worktree | hook | debug-validate | checkpoint` (needs the two-line registration in `cli.py`). |

## Enforcement states (hooks)

Per event and harness, `enforcement_for` reports exactly one of:

* **UNSUPPORTED** — the harness adapter in `adapters/registry.yaml` does not map the event (Codex has no
  failure event; the generic adapter maps none). Such events are never dispatched or recorded.
* **NOT_CONNECTED** — the adapter maps the event, but nothing invokes the dispatcher: our owned entries are
  not installed in the project's `.claude/settings.json`, or the harness is not Claude (this module generates
  Claude artifacts only; signed local intake works but no Codex hook is wired).
* **PARTIAL** — installed. For the blocking-capable events (`pre_tool`, `turn_start`, `stop`) the native contract
  documents blocking by exit code 2, but no live native-session verification is on record; observe-only events
  can record and decide but cannot block.
* **ENFORCED** — only when an operator has recorded a live native-session verification for that exact event
  (`shabi engineering hook verify`, which demands the harness version and a real evidence description). The
  dispatcher never records one itself, and none exists in this repository.
* **INSTRUCTION_BACKED** — reserved for advisory-only wiring; nothing here claims it for hooks.

Mandatory gates (`config/hook-dispatch.yaml`) fail closed: a git commit/push or a completion claim without the
required evidence gets REQUIRE_EVIDENCE, an unauthenticated event can never satisfy a gate, and evidence the
dispatcher can compute locally (branch, force flag, bounded secret scan) is computed here instead of being
trusted from the event.

## Push gate: an ADVISORY speed bump, not a security boundary (`engineering/gitcmd.py`)

**Conclusion of independent review round 8b: command-text filtering of arbitrary shell cannot be made sound, so this gate is NOT a
fail-closed control.** It is a speed bump that stops an agent from accidentally running a plain `git push` to a protected branch (and a
broad family of obvious variants). It does not stop a determined or merely creative caller. The real control is server-side branch
protection, which `shabi branch-protection` verifies read-only and `shabi release-gate` requires (see below).

What it does. `assess_push` normalises the text (backslash-newline collapsed, zero-width characters stripped, NFKC, casefold) and calls a
command **push-class** when it contains a `git` token in any form AND any of: a push-capable word (`push`, `send-pack`, `receive-pack`,
`--mirror`, `alias`, ...); a git subcommand that is not on the explicit known-safe list (`gitcmd.SAFE_SUBCOMMANDS`: status, diff, log, show,
add, commit, checkout, switch, branch, fetch, pull, stash, restore, merge-base, rev-parse, tag, `remote -v`, `config --get`, ls-files,
blame, describe, ...; reason "unrecognised git subcommand"); or any of `{ } ^ % [ ] ~ ! # \` or a backtick outside the exact simple form
(revision suffixes such as `HEAD~1`/`HEAD^`/`stash@{0}`, `--format=`/`--pretty=` values, `-m` messages and drive-letter paths are exempt).
`gh` invocations that can change the server are push-class too: `gh pr merge`, `gh api` with `-X`/`--method` PUT|POST|PATCH|DELETE (or a
request body flag), `gh release create`, `gh repo delete|edit|archive`; read-only `gh` forms are not. A shell/interpreter wrapper fed by an
expansion (`bash -c "$CMD"`) and a repo/user alias that resolves to a push are push-class as well. A push-class command is ALLOWED only if it is
exactly

    git [-C <plain path>] push [-u|--set-upstream] [<remote>] [<branch>|HEAD]

(one simple command; plain `[A-Za-z0-9._/-]+` tokens) AND the resolved destination (the branch token, or the current branch for
`HEAD`/no branch) is not in `protected_branches` (default `main`, `master`). The current branch is resolved from the Bash payload's `cwd`
(adapter `hook_contract.cwd_field`) when present; a `cwd` or `-C` target outside the project root is unresolvable and denied. Denied
commands get "unverifiable git push (fail closed); use the plain form or push from a human shell", with the specific reason appended for
the hardening classes.

**What it cannot catch (documented, tested as limits in `tests/test_round9_hooks.py`).** Anything that pushes without the text `git` in the
command or by a route the tokenizer does not see: `make push`, `npm run push`, `./push.sh`, `python -c "...'gi'+'t'..."` string
concatenation, a script or alias defined elsewhere, a different tool/harness, or any process not launched through the hooked Bash tool.
Reviewer examples that the text hardening can only partly address: `git pu{s..s}h -f origin main` (brace expansion), `git pus[h]` (glob),
`cmd /c git pu^sh`, `git pu%X%sh` (the hardening above denies these specific forms, but each new encoding is another form).
`gh pr merge` and `gh api -X PUT .../merge` are caught only in their literal forms. Do not rely on this gate.

Known costs: a harmless command that mentions git together with a hardening character (for example `git log --grep="a!"`) or an unknown
subcommand is denied; use the plain form or run it from a human shell.

**Server-side branch protection is the control.** `shabi branch-protection [--repo owner/name] [--branch main] [--json]`
(`branch_protection.py`) reads `gh api repos/<owner>/<repo>/branches/<branch>/protection` (a GET with fixed argv, through a pluggable
provider) and reports the required approving reviews, dismiss-stale-reviews, required status checks, enforce-admins, force-push and deletion
permissions and required conversation resolution. Verdicts: `PROTECTED` (every criterion holds), `PARTIAL` (a rule exists; gaps are listed),
`UNPROTECTED` (GitHub says "Branch not protected"), `NOT_VERIFIED` (gh missing/unauthenticated/no admin permission/403/a 404 that cannot be
told apart from no access: nothing is concluded). `shabi release-gate` includes it as a criterion for the default branch; anything other
than `PROTECTED` blocks `CANDIDATE_FOR_GATE` and prints the exact operator action. This repository's own protection is NOT_VERIFIED here:
verifying it needs a `gh` login with repository admin rights.

The completion gate (`task_complete`) needs `evidence_refs` that resolve, through the dispatcher's resolver, to a record BOUND to the
event's `plan_id` and `task_id` (and a non-empty `evidence_name`); a valid hash that belongs to another plan or task, or a bare
"exists" answer, is rejected. `HookDispatcher.from_config` builds the resolver from the configured evidence store
(`evidence_store_home`, default ledger home) when that store exists, otherwise there is no resolver and the gate fails closed.

Round 9: `EvidenceRefStore.put` is unauthenticated (any process can write a blob that claims a plan and task), so the resolver now accepts
only records with a PRODUCER ATTESTATION: `put(..., attest={plan_id, task_id, evidence_name, producer})` stores an HMAC
(`keys.user_key('evidence-refs')`) over blob hash + plan + task + evidence name + producer, `producer` being `execution-runner` or `operator`
(`shabi evidence put --attest PLAN:TASK:NAME` signs an operator attestation). The execution runner records its evidence in its own
`EvidenceStore`, not in this store, and is NOT wired to attest: **until it is (handoff), only operator-attested records satisfy the completion
gate, and the production default stays fail-closed.** A process running as the same user can read the key and sign: this is best effort, not a
boundary.

`hook_install.py` takes an exclusive project lock, re-verifies the settings hash immediately before restoring/writing, writes (temp file
+ `os.replace`) to the REALPATH of the settings file so a symlinked dotfile keeps its link (a target outside the project root is
refused), and signs its manifest with an HMAC (`hooks` key); an unsigned or edited manifest is refused.

## Investigation vs edit phases (D1/D3)

`config/execution-profiles.yaml` declares two phases, `investigate` (`read_only`) and `edit` (`write`, requires
`investigate`), and `profile_phases` says which gates each profile attaches to each phase (DEEP/CRITICAL
investigations carry `dependency_investigation`; CRITICAL adds the security and data-protection reviews). The list is
derived by `profiles.build_phases` and appears as `execution_profile.phases` and the top-level `phases` of
`routing.build_plan` (a read-only task carries only `investigate`). There is no second decomposition table in code.

`phases.split_phases(tasks, root=...)` post-processes the tasks a decomposition already produced and is independent of
`plan_lifecycle`: every edit task must depend (transitively) on a read-only investigation task, otherwise
`<id>-investigate` is inserted. A read-only task may declare `read_paths` but never `allowed_paths` (the execution
boundary treats those as writable) or `write_paths`; `PhaseError` is raised otherwise, and because the boundary refuses
writes for a task without `allowed_paths`, read-only is enforced at runtime as well as labelled.

## Native worktree seam (D4-06)

`engineering/native_worktrees.py` reads `native_worktree: {status, evidence, note}` from `adapters/registry.yaml`
(no harness name appears in code). Native isolation is selected only when an adapter reports `VERIFIED` **with** an
evidence reference; everything else (`NOT_VERIFIED`, `UNSUPPORTED`, undeclared, malformed) uses the Shabi
`WorktreeManager`. Today the only declaration is `claude: NOT_VERIFIED`, so the Shabi manager is always chosen.

## Behavioral evaluation suite (Part I section Q, Part II section 39)

`shabi behavior-eval` runs the scenarios in `benchmarks/v0.4.0/behavioral/*.yaml` through the real components
(plan lifecycle, skill hub and converters, hook dispatcher, TDD validator, evidence stores, routing, cost ledger,
A/B adoption) with temporary fixtures: pressure prompts, conflicting profile requests, malicious skills and plugins,
skipped verification, self-approval and forged approval tokens, fake RED/GREEN, wrong-repo paths, secrets, over-budget
plans, injection in tool output, stale evidence, unsupported harnesses and a candidate that worsens quality
(`DISABLED_RECOMMENDED`), each paired with safe positive paths. Every result records PASS/FAIL, the observed
behavior and the component, and is labelled `offline-fixture`: it is not live certification of any harness.
`tests/test_behavior_eval.py` also switches individual guards off with `monkeypatch` and requires the matching
scenario to fail, so the suite cannot pass vacuously.

## Honest limits

* **No live native session was run.** Claude Code's real hook payload fields, exit-code-2 blocking, the
  `stop_hook_active` flag and the `tool_use_id` field are implemented from the documented contract and tested
  with representative payloads and real subprocesses (including Git Bash), not against a live Claude session.
  Hence nothing is reported ENFORCED. Re-check the Claude Code hooks documentation before relying on any of it.
* **Codex:** the adapter registry maps events, but this layer generates no Codex configuration; Codex is
  NOT_CONNECTED. Native delegation is likewise not used by any provider today (`dispatch_briefs` is not
  implemented by any shipped provider), so dispatch always reports SEQUENTIAL_FALLBACK in practice.
* **Windows:** generated hook commands are bash-quoted (Claude Code on Windows runs hooks through Git Bash);
  `cmd.exe`/PowerShell command forms are not generated. Windows junction/symlink handling is tested for repo and
  state paths; ACL-level edge cases are not.
* **Worktrees:** `git worktree` is used directly; the harness-native adapter seam exists but no harness is
  VERIFIED for native worktrees, so it is never selected. Overlap detection is declaration-based (allowed paths and declared artifacts/ports/databases): an
  undeclared shared resource cannot be detected. The dependency integration of a task's patch can still conflict
  in principle; that marks the task `conflict` and blocks its dependants rather than being forced.
* **Parallel:** wave-based, so a slow task delays its wave. Review-needed tasks are not integrated and block
  dependants; approvals must come through `plan_lifecycle.approve_task` as before.
* **Reviewer independence** is by identity declared by the caller. This layer refuses to assign a review to the
  implementer/author or to a deterministic runner and reports INDEPENDENCE_UNAVAILABLE, but it cannot prove two
  differently-named identities are different humans/models; that remains an operator responsibility.
* **TDD:** the broader run must include the declared test (the runner requires it in the junit report); only
  pytest-shaped commands from the execution command-policy templates are supported.
* **Checkpoints** store paths and hashes only; they cannot detect an edit that restores a file's old content.
  Resume claims are advisory file locks (stale after `resume_claim_stale_seconds`).
* Hook decisions cost one short Python process per invocation (plus a bounded secret scan for commits).

## What is and is not dispatched (`engineering/hook_dispatcher.py`)

The dispatcher only ever handles a canonical event that the harness adapter in `adapters/registry.yaml` maps. `(blocking)` marks the
events whose documented native contract can block (`blocking_capable` in `config/hook-dispatch.yaml`). "Installed" means our owned
entry is in the project's `.claude/settings.json` (Claude only; this layer generates no Codex or generic hook configuration).
`tests/test_engineering_hooks.py::test_dispatch_table_in_docs_matches_policy_and_adapters` asserts this table.

| Canonical event | Claude native hook | Codex | Generic | Dispatched by this layer |
|---|---|---|---|---|
| `session_start` | `SessionStart` | mapped (not installed) | UNSUPPORTED | observe only |
| `turn_start` (blocking) | `UserPromptSubmit` | mapped (not installed) | UNSUPPORTED | yes, once installed |
| `pre_tool` (blocking) | `PreToolUse` | mapped (not installed) | UNSUPPORTED | yes, once installed |
| `post_tool` | `PostToolUse` | mapped (not installed) | UNSUPPORTED | observe only |
| `failure` | `PostToolUseFailure` | UNSUPPORTED | UNSUPPORTED | observe only (Claude) |
| `compaction` | `PreCompact` | mapped (not installed) | UNSUPPORTED | observe only |
| `stop` (blocking) | `Stop` | mapped (not installed) | UNSUPPORTED | yes, once installed |
| `session_end` | `SessionEnd` | mapped (not installed) | UNSUPPORTED | observe only |

Events not in this table, and events the adapter does not map, return `UNSUPPORTED_EVENT` and are never recorded. Whether a live
Claude Code session actually invokes the dispatcher for each event is NOT verified here (B2: live harness session).
