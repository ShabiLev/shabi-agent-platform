---
name: mobile-check
description: Verify the entire interface across phone, tablet, and desktop interaction
  surfaces.
---

# /mobile-check

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: claude. This is a custom platform skill, not a verified native command.

## Instructions

Inspect the entire interface for the subject supplied with this invocation, not only the current page. Verify phone, tablet and desktop widths; overflow; navigation; tables; forms; modals; dropdowns; font sizes; touch targets; sticky elements; scroll behavior; keyboard/focus; RTL/LTR; loading, empty and error states. Use a real rendered browser or device where enabled and output the output format requested by the user evidence.

Invocation syntax: `/mobile-check <interface-or-flow> [--platform value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `ui-ux, senior-qa, accessibility-i18n-rtl`
- Skills: `usability-review, ui-consistency, browser-verification, accessibility-testing`
- Tools: `playwright`
- Workflow: `feature`

## Guardrails

- Do not claim responsive or browser behavior from source inspection alone.
