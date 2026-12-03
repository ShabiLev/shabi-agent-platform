# Migration and rollback (v0.3 to v0.4)

v0.4.0 is **not released**: `VERSION` is still `0.3.0` and the version bump is a later, gated release step. This
guide describes what changes for a consumer project and for a user, what is reversible, and how to back out. It is
written against the current code; commands shown exist in [`CLI_REFERENCE.md`](CLI_REFERENCE.md).

## What changes for a consumer project

1. **Project adapter schema v3.** v1 and v2 manifests still validate; migration is optional but gives the new
   governance fields conservative values. See [`PROJECT_PROFILES.md`](PROJECT_PROFILES.md).
2. **New policy defaults take effect only through the manifest.** Without `tool_policy`, `context`, `model_routing` and
   `data.*` the platform behaves conservatively (data classification defaults to `CONFIDENTIAL`, no external egress, no
   compression, no model providers allowed).
3. **Pinned platform version.** If your manifest pins `platform.version: "0.3.0"`, `shabi validate` reports a
   mismatch once the platform version changes; update the pin after confirming compatibility. `shabi migrate` leaves the pin as written.
4. **New commands** are additive (`run`, `trust`, `providers`, `profile`, `broker`, `packs`, `init`, `quickstart`, `hub`, `factory`,
   `engineering`, `mission-control`, `radar`, `artifact`, `browser`, `sbom`, ...). No v0.3 command was removed.
5. **Optional extras.** `artifacts` and `browser` are opt-in; the core needs no new dependency beyond PyYAML, jsonschema and cryptography.

## Migrating a project manifest

```bash
cd <PROJECT_ROOT>
shabi migrate               # dry run: lists the changes, writes nothing
shabi migrate --apply       # byte-exact backup, atomic swap, journal entry
shabi validate              # confirm the migrated manifest
shabi migrate --rollback    # restore the exact original bytes (a safety copy of the migrated file is kept)
```

The backup sits next to the manifest (`.shabi/project.yaml.bak`, plus `project.yaml.bak.journal.json`), matching the repository
ignore pattern `.shabi/project.yaml.bak*` so it is not committed by accident. An earlier backup is never overwritten. YAML
comments are not preserved in the migrated file; the backup keeps them. `--rollback --force` exists for a manifest edited after the migration.

## Per-user state created by v0.4 features

Nothing is created by installing the package. These directories appear only when you use the feature, live **outside** your
repositories, and are not removed by `pip uninstall`:

| State | Default location | Override | Created by |
|---|---|---|---|
| Signing keys (trust, evidence, plans, hooks, ledgers) | `%LOCALAPPDATA%\shabi\keys` or `$XDG_STATE_HOME/shabi/keys` | `SHABI_KEY_DIR` | `shabi run`, `shabi trust`, hook dispatcher, Mission Control |
| Run state, tool-runtime state, skill hub, engineering state | project-scoped under `~/.shabi/state` (or the per-tool default) | `SHABI_STATE_DIR`, `--state-dir` | `shabi run`, `shabi tool verify`, `shabi hub`, `shabi engineering` |
| Mission Control event log | `%LOCALAPPDATA%\shabi\mission-control` or `$XDG_STATE_HOME/shabi/mission-control` | `SHABI_MC_HOME` | `shabi mission-control` |
| Radar records and cache | `~/.shabi/radar` | `--home`, `--store` | `shabi radar` |

Repository-local additions in v0.4 need no migration: `config/tokview-adapter.yaml` (EXPERIMENTAL adapter defaults, disabled), the
`release-gate` browser-evidence rule and `scripts/record_baseline.py` (measures a baseline in a throwaway worktree; never touches your tree).

Deleting a keys directory invalidates trust records, signed plans and ledgers created with it (they are then ignored or
refused, never silently accepted); re-run `shabi trust add <repo>` and re-create plans. Never share these directories.

## Rolling back

**A consumer project** that must stay on v0.3: keep the platform pinned to the v0.3.0 tag or wheel and keep the manifest
pin. `shabi migrate --rollback` restores the v1/v2 manifest. v1/v2 manifests keep validating on v0.4.

**A user install**: `python -m pip install shabi-agent-platform==0.3.0` from a v0.3.0 build, or in a clone
`git checkout v0.3.0` and `python -m pip install -e ".[dev]"`. Uninstall completely with `python -m pip uninstall shabi-agent-platform`,
then optionally remove the state directories above.

**Rolling back the release itself** (maintainers), after a v0.4.0 merge and tag exist:

1. Do not force-push `main` and do not rewrite or move a published tag.
2. `git revert -m 1 <merge-commit>` on a new branch, open a PR, run the full gates, merge.
3. If a bad tag/release was published, mark the release as withdrawn in the release notes and cut a patch release (`0.4.1`)
   rather than deleting history; see [`VERSIONING.md`](VERSIONING.md) and [`RELEASE_PROCESS.md`](RELEASE_PROCESS.md).
4. Consumers regenerate managed harness files with `shabi sync <harness> <target>` (dry run by default; `--rollback` restores
   the previous managed files) after switching versions.

**A bad external-tool integration** does not require a platform rollback: add the tool id to `tool_policy.denied_tools` or set its trust tier to
`BLOCKED` ([`TOOL_GOVERNANCE.md`](TOOL_GOVERNANCE.md)); no platform state depends on a third-party tool.

## What is not covered

There is no automated downgrade of per-user state written by v0.4 features to a v0.3 layout (v0.3 does not read it). Public release
and package publishing are separate, explicitly authorized steps and are not part of this guide.
