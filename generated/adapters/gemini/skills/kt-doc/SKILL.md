---
name: kt-doc
description: Produce a comprehensive handover document covering technical and operational
  reality.
---

# /kt-doc

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Create a knowledge-transfer document for the subject supplied with this invocation covering: Purpose; Current status; Repositories; Architecture; Dependencies; Data model; Operational workflow; Testing; CI/CD; Known issues; Known fixes; Things that did not work; Open tasks; Risks; Technical debt; Important files; Important commands; Environment setup; Release procedure. Verify each claim and output the output format requested by the user.

Invocation syntax: `/kt-doc <subject> [--format document]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `documentation-command`
- Agents: `technical-documentation`
- Skills: `documentation-accuracy-review, knowledge-transfer`
- Tools: `none`
- Workflow: `documentation-kt`

## Guardrails

- Do not invent architecture
- commands
- API behavior
- versions
- status
- or test evidence.
