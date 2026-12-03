# Personal Slash Command Platform

This directory is the canonical, vendor-neutral source of truth for 155 reusable
commands. Commands compose the existing central Agents, Skills, Tools, Workflows, and
Policies; they are not a parallel agent architecture.

## Registry layout

- `registry.yaml` lists category files and is the discovery entry point.
- `categories/*.yaml` are validated by `schemas/command.schema.json`.
- `projects/*.yaml` add bounded project context without hard-coded project branches.
- `generated/slash-commands.json` is the landing-page/search interface.
- `generated/adapters/` contains reproducible environment snapshots.

Run `shabi audit` after every registry change. Unknown capability or related-command
references, duplicate names, and colliding aliases fail loudly.

## Command types and accuracy

`implementation_type` is mandatory. The library uses `visual-prompt`, `custom-prompt`,
`agent-command`, `workflow-command`, `repo-command`, `data-command`, and
`documentation-command`. No entry is marked `native` because native support has not
been established for these custom definitions.

Codex custom prompts can expose slash commands but are deprecated in favor of Skills;
Claude Code has merged custom commands into Skills and recommends Skills for their
additional controls. Both generated adapters therefore use Skill packages:

- [OpenAI Codex custom prompts](https://developers.openai.com/codex/custom-prompts/)
- [Claude Code Skills and slash commands](https://code.claude.com/docs/en/slash-commands)

## Usage

```powershell
shabi commands
shabi commands --category debugging
shabi command-help rootcause
shabi find-command investigate API issue
shabi command /rootcause "intermittent payment failure" --format report
shabi command /flowchart /rootcause "payment failure" --format diagram
shabi generate-commands
```

Resolution returns a prompt plus the exact capability, guardrail, and output contract.
It does not claim those capabilities executed; the consumer must collect evidence.

## Naming standard

Names are lowercase ASCII, memorable, and hyphenated only where useful. Aliases are
globally unique. Add a command only for a recurring use case with a distinct method or
output; superficial synonyms belong in `aliases`.

Never use `implementation_type: native` unless current vendor documentation proves the
name and behavior in that environment.

## Arguments

```text
/command [/execution-command] [subject] [--flag value ...]
```

Flags are declared per command. Common flags are `--project`, `--repo`, `--tenant`,
`--env`, `--from`, `--to`, `--platform`, `--format`, `--depth`, `--scope`, `--output`,
and `--priority`. Unknown, repeated, valueless, or irrelevant flags fail explicitly.
Quote a subject or value containing spaces.

## Composition

Composition supports exactly two adjacent commands:

```text
/<presentation> /<execution> <subject> [flags]
```

The first must be `visual-prompt` or `custom-prompt`; the second performs analysis or
execution. Both must support the selected format, and their capabilities are combined.

```text
/xray /repo Example-Web-App --format diagram
/flowchart /rootcause "payment failure" --format diagram
/stickynotes /retro "sprint 17" --format markdown
/dashboard /project-status Example-Web-App --format markdown
```

Reversed composition, two presentation commands, more than two commands, late command
tokens, unknown flags, and incompatible formats fail rather than being guessed.

## Project profiles

`--project <id-or-alias>` adds rules from `commands/projects/`. Profiles cover
`my-agent-platform`, `example-web-app`, `example-data-export`, and `message-reader`. They refine
safety, stack, evidence, and tests; they cannot bypass repository instructions.

To add a profile, create one non-confidential YAML file, register it in
`projects/registry.yaml`, and add a resolution test.

## Adapters

Run `shabi generate-commands` to regenerate all snapshots:

- Claude: copy required directories from `generated/adapters/claude/skills/` into an
  authorized `.claude/skills/` location.
- Codex: install required directories from `generated/adapters/codex/skills/` as Skills.
- Generic/ChatGPT/VS Code: consume `generated/adapters/generic/commands.json`.
- CLI: use `shabi command`; the CLI JSON is a lightweight discovery index.
- Future Web/landing page: consume `generated/slash-commands.json`; do not duplicate data.

Generated files are snapshots. Edit category YAML, never generated Skill or JSON files.

## How to add a command

1. Search `shabi commands --json` for overlap; prefer an alias when methods match.
2. Add the definition to the best category file using existing defaults.
3. Declare exact arguments, formats, guardrails, examples, and related commands.
4. Reference only registered capabilities.
5. Add focused resolver, negative, and discovery tests.
6. Run `shabi audit`, `shabi generate-commands`, and the full coverage gate.
7. Review generated output for accidental native claims or confidential data.

## Troubleshooting

- `Unknown command`: inspect `shabi commands` for spelling and aliases.
- `Unsupported flag`: use `shabi command-help <name>`.
- `No compatible output format`: choose a format common to both composed commands.
- `Unknown capability reference`: register or reuse a real capability id.
- Stale adapter: run `shabi generate-commands` and check for a generated diff.
- Windows encoding issue: set `$env:PYTHONUTF8='1'` before invoking the CLI.
