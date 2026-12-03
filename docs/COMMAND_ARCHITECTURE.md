# Slash Command Architecture

## Design goal

The slash-command layer provides memorable entry points without replacing the
capability graph. A command is declarative routing intent plus a prompt/output contract.
Execution remains governed by repository instructions, policies, and evidence gates.

## Runtime pipeline

```text
commands/registry.yaml
  -> category YAML loader
  -> command.schema.json validation
  -> cross-reference and alias validation
  -> invocation parser
  -> alias and argument resolution
  -> optional project-profile enrichment
  -> optional presentation + execution composition
  -> resolved prompt and capability contract
  -> CLI or generated adapter
```

`load_bundle()` remains the single entry point. Commands join Agents, Skills, Tools,
Workflows, and Policies in `RegistryBundle`; `shabi audit` validates the complete graph.

## Boundaries

- Core definitions are vendor-neutral YAML.
- Vendor adapters are deterministic artifacts, never independent sources.
- Project rules live in profiles and `.shabi/project.yaml`, not resolver branches.
- A resolution result describes required capabilities; it is not execution evidence.
- Help, listing, and discovery read the registry rather than separate data.
- The landing page reads `generated/slash-commands.json`; no UI is changed here.

## Composition

Only `presentation -> execution` is allowed. In `/flowchart /rootcause issue`, root-cause
methodology owns analysis and flowchart owns presentation. The resolver rejects reversed,
presentation-to-presentation, more-than-two, late-command, unknown-flag, and
incompatible-format combinations.

## Security and privacy

Definitions contain no credentials. Repository, database, API, and automation commands
carry non-fabrication and authorization guardrails. Profiles contain reusable,
non-confidential rules. Generated adapters state they are custom Skills, not native commands.

## Extension and compatibility

Category files can be split through `commands/registry.yaml` without code changes.
Adding a command does not require Python routing ids. Runtime code understands only
generic schema fields and capability classes. Legacy synthetic fixtures without a
command registry remain loadable for backward-compatible tests.
