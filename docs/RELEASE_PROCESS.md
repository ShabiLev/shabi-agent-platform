# Release Process

Mirrors `workflows/release.yaml` and `policies/release.md`.

1. **Scope confirmation** -- confirm what is actually shipping.
2. **Version** -- bump `VERSION` and `pyproject.toml` `[project].version` together; they
   must always agree (checked informally today; see `docs/TROUBLESHOOTING.md` if they drift).
3. **Changelog** -- add a dated `## [x.y.z]` section to `CHANGELOG.md` before tagging.
4. **Full test suite** -- `pytest --cov=shabi_platform --cov-report=term-missing`.
5. **Registry audit** -- `shabi audit` must report `PASS` with zero orphaned
   skills/tools and zero validation errors.
6. **Independent QA** -- a review pass that does not just restate developer-reported
   results (see `agents/senior-qa`).
7. **Security validation** -- when the project adapter's `quality.security_scan` is
   enabled.
8. **FlowProof** -- when `flowproof.enabled: true` on the project adapter, its verdict is
   required and is never simulated by this platform.
9. **Git workflow** -- intentional branch, scoped commits, push, PR against `main`.
10. **CI** -- must be green on the required checks (`quality` workflow: pytest matrix +
    `shabi audit`). On failure: inspect logs, fix the root cause, re-run locally, push,
    repeat -- never `--no-verify` or skip a required check.
11. **Merge** -- once every gate above passes.
12. **Post-release verification** -- checkout `main`, pull, verify the expected commit,
    `VERSION`, and `CHANGELOG` entry; re-run the essential test suite against the merged
    state.
13. **Tag** -- only after `main` is verified, tag `vX.Y.Z`.

Adaptive-runtime releases also require `shabi security-scan .`, registered evals,
checkpoint/learning/adapter negative tests, and `shabi verify` evidence. A required
`NOT_VERIFIED`, unresolved Critical/High finding, or candidate without exact-hash
independent approvals blocks release. Internal evals never substitute for FlowProof.
The scanner must report `PASSED`; `NOT_VERIFIED` (including skipped oversized,
unreadable, linked, or reparse-point files) is incomplete and blocking. Release evidence
uses native `shabi eval --execute`; synthetic `--smoke` output is not acceptance evidence.

## Hard rules

- Never force-push, never `git reset --hard`, never skip hooks, without the user's
  explicit authorization for that specific action (`policies/destructive-operations.md`).
- Never leave a completed release only on a feature branch.
- FlowProof, when enabled, is the final external authority on a release decision -- this
  platform's own gates are necessary but not sufficient when FlowProof is in the loop.
