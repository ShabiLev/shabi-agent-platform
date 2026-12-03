# Versioning and compatibility policy

## Scheme

Semantic Versioning (`MAJOR.MINOR.PATCH`). The authoritative value is the `VERSION` file; `pyproject.toml`
`[project].version` must agree with it (they are bumped together at release time, see [`RELEASE_PROCESS.md`](RELEASE_PROCESS.md)).
The platform is pre-1.0 (currently `0.4.0rc1`, the PEP 440 form of the preview tag `v0.4.0-preview.1`; **not released**), so MINOR releases may contain
breaking changes. They are listed in `CHANGELOG.md` and accompanied by migration notes.

## What is versioned

| Surface | Versioning rule |
|---|---|
| Platform (`VERSION`) | SemVer; bumped only when implementation and release readiness justify it |
| Project adapter (`schemaVersion` 1 to 3) | Older schema versions keep validating; `shabi migrate` upgrades; a new schema version is announced in the changelog |
| Registries and schemas (`schemas/*.json`) | Changes that make previously valid definitions invalid are breaking and need a MINOR (pre-1.0) or MAJOR (post-1.0) bump |
| Generated artifacts (`COMMAND_REFERENCE.md`, `CLI_REFERENCE.md`, SBOM, traceability) | Regenerated, never hand-edited; CI/tests check reproducibility where deterministic |
| CLI (`shabi ...`) | Commands are additive within a MINOR line; removals or renamed flags are changelog-listed breaking changes |
| State formats (keys, evidence, ledgers) | Carry schema/version fields; unknown or unverifiable records are ignored or refused, never silently accepted |

## Compatibility promises (and non-promises)

* A consumer manifest pins `platform.version`. `shabi validate` reports a mismatch with the installed platform; updating the pin is the consumer's explicit act.
* v1/v2 manifests keep validating on v0.4; there is no promise that future releases keep validating them forever: deprecation is announced one MINOR ahead.
* Supported Python and operating systems are those in [`COMPATIBILITY.md`](COMPATIBILITY.md); a version outside that table is unsupported.
* Harness support levels (`PARTIAL_CONFIG_ONLY`, `VERIFIED`, ...) are statements about recorded evidence at a tested harness version, not forward promises.
* No stability promise exists for experimental surfaces (anything labelled `EXPERIMENTAL`, `DRAFT`, `PILOT` or `NOT_VERIFIED`).

## Release flow (summary)

Feature branch, conventional commits, focused PR, CI on Ubuntu and Windows, independent review, changelog and version bump,
merge only when every mandatory gate is green and authorized, then tag `vX.Y.Z` after the merged state is verified. Tags are immutable: a bad release is
superseded by a patch release, never moved. Public visibility and package publishing require a separate, explicit owner decision
(see [`release/v0.4.0/PUBLIC_READINESS_SUMMARY.md`](release/v0.4.0/PUBLIC_READINESS_SUMMARY.md)).

## Deprecation

A deprecated command, field or file is documented in `CHANGELOG.md` under "Deprecated", keeps working for at least one MINOR release and then
is removed under "Removed" with a migration note in [`MIGRATION_AND_ROLLBACK.md`](MIGRATION_AND_ROLLBACK.md).
