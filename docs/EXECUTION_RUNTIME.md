# Execution runtime (workstream W1)

`shabi run <plan.json> --execute --repo PATH` executes a persisted plan: it clones the committed HEAD of `PATH` into a
tool-owned sandbox, runs the argv lists the plan declares (only those that match a reviewed command template), records
what really happened, and reports an honest status. Without `--execute` it is a dry run that reports `PLAN_ONLY`.

## Claims and threat model

This is the ONE place that says what the runtime claims. History of earlier designs lives in
`docs/release/v0.4.0/REVIEW_DISPOSITIONS.md`.

| # | Statement (operator wording) |
| --- | --- |
| R1 | EXECUTED_VERIFIED means the plan's policy-approved commands ran on the tree you trusted plus any in-tree patches that plan applied, and reported success. It is your attestation, not proof against tampering. It is void if any code you did not trust (another repository, changes written by an agent, a newly installed dependency) has run as your user since you created the trust record. That code can forge trust records, evidence, and this tool itself. |
| R2 | Running untrusted code (--accept-untrusted-code) is arbitrary code execution as you. It can read your files and credentials, use the network, and stay on the machine. No isolation backend is installed here. Its results are self-reported and never verified. |
| R3 | The Python environment that runs your tests (this tool's interpreter, its site-packages and auto-loaded pytest plugins) is part of what you attest; the tree hash does not cover it. |
| R4 | Signatures on local state detect accidental or offline edits. They do not resist code running as your user. |
| R5 | Network is not blocked for test commands. On POSIX a test process that starts its own session can outlive the run. |

What follows from them:

* **Default deny.** A repository that is not operator-trusted, or any provider whose kind is not
  `deterministic-reference` (agent-written edits), is refused with `BLOCKED_BY_POLICY` BEFORE a sandbox exists. The
  operator can override with `--accept-untrusted-code` (CLI) or the library parameter `accept_untrusted_code=True` on
  `execute_plan`, `run_tdd_cycle` and `ParallelScheduler.run` (all default to False; no library caller hardcodes it); the
  result is then `EXECUTED_UNISOLATED` and is never verified. `ParallelScheduler.run` refuses up front (nothing created)
  when the repository is untrusted or the provider is agent-kind, and reports `BLOCKED_BY_POLICY` per task and overall
  for later waves that run on an integration tree you did not trust.
* **Trust record lifetime:** records have a bounded life: `--ttl-days` / `ttl_days` must be a finite number with 0 < ttl <=
  `trust.max_ttl_days` (90); nan, inf, negative and zero are refused. A tracked file marked assume-unchanged or
  skip-worktree (hidden from `git status`) makes `trust add` refuse.
* **Trust is checked at the start and again at the end of every run.** If the trust record was removed, expired or the
  tree changed while the tests ran, `EXECUTED_VERIFIED` is not returned.
* **Stale state is refused.** Evidence objects are bound to the repository identity and the base tree hash; reusing a
  state directory for a different repository, or after the tree changed, is `INVALID` ("stale state; re-run with fresh
  state") and `ran` is false.
* **Trust records** are created by `shabi trust add <repo>` (an operator action) and only for a clean work tree
  (including untracked and ignored files) whose tree has no symlink (mode 120000) or submodule (160000) entries; they
  expire (default 30 days) and any tree change voids them. The repository identity is sha256(remote URL + realpath of
  the git common dir), so a different clone needs fresh trust and linked worktrees share it.
* **The code that runs is the committed snapshot.** Modified, untracked and ignored files of the source work tree never
  enter the sandbox, and the sandbox tree hash must equal the trusted tree hash.
* **Isolation (wired, not live-verified).** `shabi run --execute --isolation <backend>` runs the plan's boundary-authorized
  commands inside a container backend from `config/execution.yaml` (`container_docker`, `container_podman`; both disabled by
  default). Selection is explicit: there is no default backend and no host fallback. The backend is refused (nothing runs)
  unless the engine and daemon answer, the image is pinned by digest (`name@sha256:<64 hex>`) and already present locally
  (shabi never pulls), a required rootless engine is confirmed, and the project's data classification is one the backend may
  hold (`allowed_data_classifications`, default PUBLIC, PRIVATE_PERSONAL, INTERNAL, CONFIDENTIAL). The container is created
  with network none, all capabilities dropped, no-new-privileges, a read-only root, pids/memory/swap/cpu limits, a cleared
  entrypoint and `--pull never`; only the sandbox clone is mounted (at `/work`, with `/work/.git` re-mounted read-only);
  cancellation kills the container; the container is removed afterwards and a removal failure is reported as a violation, not
  hidden. An agent-harness provider is refused with `--isolation` because it would run on the host. A run stays
  `EXECUTED_ISOLATED_SELF_REPORTED` (exit 3): the container limits what the code can do to the host, not what the code
  reports; an operator-trusted repository is still labelled by the operator's own attestation. `shabi isolation status`
  discovers what is actually present; `shabi isolation validate --backend NAME` runs hardening probes inside a throwaway
  container and records a SELF-RUN result (`independent: false`, `live_validated: false`). **No real engine has ever run any
  of this** (contract tests use fake engines); installing Docker/Podman later needs configuration and that live validation, a
  reviewer re-run on the target host, and the owner's approval, not more integration code. Known unverified detail: some
  engines cannot copy a report out of a stopped container's tmpfs; the failure is safe (no report, no evidence).

### Plugins under the runner (R3)

The runner sets `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` for the pytest it launches, so plugins that pytest would normally
discover through entry points are not loaded. A trusted repository whose tests rely on autoloaded plugins
(pytest-asyncio, pytest-cov, pytest-xdist and similar) will fail or skip under the runner. Declaring required plugins
explicitly is NOT supported: no shipped command template accepts `-p <plugin>` (the only `-p` form allowed is
`-p no:cacheprovider`), and adding one is a reviewed change to `config/execution.yaml: command_policy`.

## Statuses and exit codes

`EXECUTED_VERIFIED` (0), `REVIEW_NEEDED` (2), `EXECUTED_UNISOLATED` (3), `EXECUTED_ISOLATED_SELF_REPORTED` (3), and 1 for
`FAILED`, `CANCELLED`, `NOT_CONNECTED`, `NOT_VERIFIED`, `PLAN_ONLY`, `INVALID`, `BLOCKED_BY_POLICY`, `INCOMPLETE`.
Evidence objects carry a label: `operator-trusted` (trusted tree, deterministic-reference provider),
`isolated_self_reported`, or `target_code_self_reported`. TDD records carry the same label and `tdd_validation` is
informational unless the label is `operator-trusted`. If the provider is not `CONNECTED`, nothing runs, nothing is
persisted, and every task state stays unchanged.

## What the runtime does and does not do

| Piece | Behaviour |
| --- | --- |
| `execution/boundary.py` | Every action goes through it. Paths are confined to `allowed_paths` (realpath containment; secret files, `.git*` and backslash paths denied); a command runs only if its argv matches a reviewed template in `config/execution.yaml: command_policy` (`git apply <path>`, `{python} -m pytest ...`); network is not an action but is NOT blocked for test commands (R5); per-action timeout, output cap, max actions. Changes INSIDE the sandbox (including ignored and hidden files and watched `.git` files, by hash) outside `allowed_paths` fail the task. Writes elsewhere are not detected. |
| `execution/sandbox.py` | `git clone --local` of the committed HEAD into a tool-owned directory with an ownership marker; cleanup deletes only that directory. `reset_to` uses `git clean -fdx` so ignored files do not survive an attempt. |
| `execution/runner.py` | Dependency order, atomic revision-checked persistence after every transition, bounded retries, cooperative cancellation, recovery of interrupted tasks, evidence derived only from the boundary's action ledger and stored content-addressed (`sha256:` refs), review-needed stops (approvals only through `ApprovalAuthority`). |
| pytest evidence | The runner injects `--junitxml=<runner-owned path>` and sets `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`; the verdict and failure class come from the report. The report is written by the code under test (R1, R3). |
| `local_command` provider | Deterministic reference, not an AI agent: it runs only the declared, policy-approved argv lists. |
| `claude_code` / `codex` | CLI adapters, disabled by default, contract-tested against a fake executable only, no live verification recorded, paid usage needs explicit opt-in. Their edits are agent-authored code, so they always need `--accept-untrusted-code`. |
| git handling | Local config is parsed by git (`git config --list --file`) against a deny-by-default allowlist; repositories with unlisted keys (any `filter.*`, `diff.*`, `include*`, unlisted `core.*`, `alias.*`, `credential.*` ...) or attribute drivers are refused (git-lfs repos are unsupported). `git` is pinned to an absolute path outside the cwd and the repository, and child processes get a minimal PATH. |
| Windows processes | Commands run in a Job Object created suspended and resumed after assignment, closed after every command. POSIX: a process group killed after every command (R5). |

## Plan task additions

`commands`: the execution allowlist, a list of `{name, argv:[...], expect: zero|nonzero|any, evidence: <expected_evidence
name>, tdd_phase, test_id, timeout}`. `argv[0]` may be the placeholder `{python}`. Shell strings and unknown keys (e.g.
`env`) are rejected. `commands` is part of the approval content hash (every task key except `state`, `attempts`,
`evidence`, `history`).

## Providers (`config/execution.yaml`)

Providers are data (kind, enabled flag, allowed data classifications); `kind` selects the implementation. The status
ladder for a CLI harness is `NOT_CONNECTED` (disabled / not installed / a `.cmd` shim) -> `NOT_VERIFIED` (a real
`--version` probe works and `--help` advertises the required flags, but no signed live-verification record exists for
that version) -> `CONNECTED`. Data classification for the egress gate is `max(operator floor or CONFIDENTIAL, the
committed `.shabi/project.yaml` value, plan values)`; only the operator can lower the floor (`shabi trust classify`).

## Still NOT real

* No live pilot of Claude Code or Codex was run; no real container engine was used; no real model was run by tests.
* Budgets (cost/tokens) are not implemented; the sandbox is a clone, not a worktree manager.
* The CLI supplies no `ApprovalAuthority`, so a persisted `verified` task that required review is reported unverified.
* Windows `.cmd`/`.bat` shims are refused (argument injection).
