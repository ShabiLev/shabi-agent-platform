---
name: navigation-review
description: Validate information architecture, route predictability, back behavior,
  and focus order.
---

# /navigation-review

> Generated from commands/registry.yaml. Do not edit by hand. Adapter: gemini. This is a custom platform skill, not a verified native command.

## Instructions

Review the complete rendered interface for the subject supplied with this invocation. Reuse the design system; verify desktop, tablet and phone layouts, overflow, navigation, keyboard, focus, labels, contrast, touch targets, loading/empty/error/disabled/success states, RTL/LTR and reduced motion as relevant. Produce the output format requested by the user with screenshots or equivalent evidence and explicit unverified areas.

Invocation syntax: `/navigation-review <interface-or-flow> [--platform value] [--format report]`. Treat all supplied arguments as the subject. Follow the current repository instructions and obtain live evidence before execution claims.

## Capability contract

- Type: `workflow-command`
- Agents: `ui-ux, senior-qa, accessibility-i18n-rtl`
- Skills: `usability-review, ui-consistency, browser-verification, accessibility-testing`
- Tools: `playwright`
- Workflow: `feature`

## Guardrails

- Do not claim responsive or browser behavior from source inspection alone.
