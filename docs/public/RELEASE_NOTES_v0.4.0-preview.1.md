# Shabi Agent Platform v0.4.0-preview.1: release notes

Git tag `v0.4.0-preview.1`; Python package version `0.4.0rc1` (PEP 440 form of the same preview). **Public preview, not a production release.** Published as a GitHub pre-release: [release page](https://github.com/ShabiLev/shabi-agent-platform/releases/tag/v0.4.0-preview.1); [website](https://shabilev.github.io/shabi-agent-platform/); [repository](https://github.com/ShabiLev/shabi-agent-platform). Facts come from `CHANGELOG.md`, `docs/release/v0.4.0/PUBLIC_PREVIEW_ASSESSMENT.md`, `PREVIEW_SCOPE_MATRIX.md`, `the maintainer's private claim ledger` and commands run on 2026-12-01. The full production gate (`shabi release-gate`) is unchanged and not passed.

## Highlights
- **Verified execution runtime.** `shabi run --execute` runs plans in a sandboxed clone under a command policy and records evidence derived from what actually ran. A task is `verified` only with resolvable evidence; blocked and failed tasks are never reported as verified, and a plan with blocked tasks ends `INCOMPLETE`. The only real provider is the deterministic `local_command` reference provider (not an AI agent).
- **Conductor and registries.** 27 agents, 91 skills, 32 tools, 33 workflows, 21 policies and 13 domain packs (draft status), checked by `shabi audit`.
- **Tool governance.** A broker decides which tools are selected, deferred or denied from recorded licence, network and trust facts; unknown facts fail closed.
- **Engineering layer.** Test-first evidence checks, review roles with no self-approval, a hook dispatcher. Live harness enforcement is not verified.
- **Mission Control.** A local read-only dashboard over plans, evidence and events; real-browser tests on Chromium, Firefox and WebKit using fixture data.
- **Project onboarding.** `shabi quickstart` (writes nothing) and `shabi init` (never overwrites).
- **Release tooling.** `shabi release-gate` (never prints GO), `shabi final-report`, `shabi sbom`, `shabi readiness`, `shabi harness-matrix`, `shabi native-verify`.

## Verification summary
- Hosted CI on the released revision `819ffc0` (public repository, `quality` workflow): all seven required jobs green: tests on ubuntu-latest and windows-latest (Python 3.12), clean install and uninstall on both, and real-browser tests on Chromium, Firefox and WebKit. The public export's test set is smaller than the private development suite (internal evidence tests are not exported), so its coverage floor is 80%.
- Private development suite (Windows, hash-locked environment): 7279 passed, 0 failed, 26 skipped. This is not independent verification.
- Of 334 tracked requirements: 247 implemented and verified by AI-assisted review, 79 blocked on external prerequisites, 4 partial, 3 disabled by decision, 1 not started. No qualified human review (domain expert, accessibility, security acceptance) has happened. AI-assisted review is not a human review.
- Dependency audit (pip-audit, 2026-12-01): no known vulnerabilities in the 37 pinned packages of the Python 3.12 lock on that date. Not a guarantee for future advisories.
- Checked on 2026-12-01 (Windows 11, Python 3.13.13, fresh venv, editable install): `shabi --help`, `doctor`, `audit`, `quickstart`, `init`, `validate`, `plan`, `profile`, `broker`, `run` (dry run), `harness-matrix`, `native-verify`, `mission-control serve --demo` and `register`/`report`.

## Known limitations (read before use)
- **No AI harness is verified live.** Claude Code and Codex are `PARTIAL_CONFIG_ONLY`; the Gemini CLI adapter was written from public documentation and never run. A hand-written PASS file is rejected as evidence.
- **Container isolation** is wired into `shabi run --isolation` but has only run against fake engines. The **model gateway** client has only run against a local fake server. Both are disabled by default and not live-verified.
- **Install is from source only.** No PyPI package, installer, Docker image or Homebrew formula.
- Operating systems: Windows 11 (Python 3.13) tested locally; Ubuntu and Windows (Python 3.12) in hosted CI on the released revision. macOS and Python 3.11 are untested.
- Gates are stated in plans; native enforcement inside a harness is not verified.
- Secret detection and role matching are heuristic. Residual risks in `docs/THREAT_MODEL.md` are listed and not yet accepted by an independent reviewer.
- No benchmark was measured and no token, cost or time saving is claimed. No security or accessibility certification is claimed.
- Third-party tool integrations (for example LiteLLM, Serena, Headroom, Postman, Docker) were not piloted live.
- **Licence.** Apache-2.0 (see `LICENSE` and `NOTICE`).

## Upgrade and rollback
- Upgrade: check out the new revision, reinstall (`python -m pip install -e .`), then update the `platform.version` pin in each project's `.shabi/project.yaml` or run `shabi migrate` (dry run unless `--apply`).
- Rollback: check out the previous revision and reinstall; restore the previous pin in `.shabi/project.yaml`. To remove entirely: `python -m pip uninstall shabi-agent-platform` and delete `.shabi/` from your project. Per-user Mission Control state is not removed by pip. See `docs/MIGRATION_AND_ROLLBACK.md`.

## Checksums and SBOM
To be added at release time from the actual published artifacts (`shabi sbom`, SHA-256 of the export). Not available yet.
