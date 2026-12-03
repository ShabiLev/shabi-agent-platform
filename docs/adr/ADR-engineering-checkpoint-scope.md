# ADR: engineering checkpoint extends, not duplicates, the runtime checkpoint

Status: recorded waiver for P1-B-07 ("no second checkpoint system"); IMPLEMENTED_NOT_VERIFIED until an independent review.

## Context

`src/shabi_platform/runtime/` (StateStore, `shabi checkpoint`) persists AGENT SESSION state: events, session ids, a context
summary, resume with a staleness age. `src/shabi_platform/engineering/checkpoint.py` records a different fact set: REPOSITORY and PLAN
identity (root commit, hashed remote and path, branch, base/current SHA, dirty paths with ownership and content hashes, plan id and
revision, task states, worktree locations, evidence references with hashes, gate states) so that a resume can refuse a wrong repo,
rewritten history, a stale plan revision or unrecorded dirty changes.

## Decision

Keep both, with distinct responsibilities and no overlap of stored facts:

* the runtime StateStore owns SESSION checkpoints and the `shabi checkpoint` / `resume` CLI commands;
* the engineering checkpoint owns REPO/PLAN resume-safety records and never stores session context;
* the engineering checkpoint does not define its own store class or locking scheme: it writes through the shared atomic writer
  (`engineering.common.atomic_write_json` -> `fsutil.replace_retry`) and reads plans through `plan_lifecycle`.

## Consequences

A future change that makes the engineering checkpoint persist session context, or introduces a separate store/lock implementation in
`engineering/checkpoint.py`, must instead route through `runtime/store.py` StateStore. `tests/test_closure_checkpoint_reuse.py`
asserts the reuse boundary so that drift is caught.
