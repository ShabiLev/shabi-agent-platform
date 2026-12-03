# Contributing

Thanks for your interest. This project is under active development and its
contribution process may change.

## Ground rules

- Registries are the runtime: add agents, skills, tools, workflows and policies
  by editing YAML/Markdown and registering them. See
  `docs/CONTRIBUTING_CAPABILITIES.md`.
- Keep changes small and reversible; do not refactor unrelated code.
- Do not include secrets, personal paths, company-specific names, or real
  customer data in any contribution.
- Claims of completion need evidence (test output, logs), not assertions.

## Development checks

Run before opening a pull request:

```
python -m pytest -q
shabi audit
shabi security-scan .
python -m shabi_platform.docs_gen --check      # generated CLI reference / README overview are current
shabi generate-commands && git diff --exit-code # generated command artifacts are reproducible
```

Generated files (`docs/CLI_REFERENCE.md`, `docs/COMMAND_REFERENCE.md`, `docs/THIRD_PARTY_LICENSES.md`,
`docs/release/v0.4.0/TRACEABILITY.md`, the SBOM) are regenerated, never hand-edited. Versioning rules:
`docs/VERSIONING.md`. Contributing a skill, plugin or tool: `docs/COMMUNITY_PACKAGES.md`.

## Pull requests

- Describe what changed, why, and how you validated it.
- Update the changelog and documentation when behavior changes.
- New third-party tools or dependencies need a recorded license and source
  (see `docs/TOOL_GOVERNANCE.md`).

## Conduct and security

By participating you agree to the `CODE_OF_CONDUCT.md`. Report vulnerabilities
privately as described in `SECURITY.md`.
