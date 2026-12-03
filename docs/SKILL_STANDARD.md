# Skill Definition Standard

Every Skill lives at `skills/<id>/SKILL.md`, registered in `skills/registry.yaml` as
`{id, path}`. Skills are reusable playbooks: methodology, not a giant prompt.

## Required structure

`src/shabi_platform/schemas.py::validate_skill_markdown` enforces these `## ` headings
must all be present, each with a real (>=40 char) body, and the whole document must be
well over 200 characters:

```text
## Purpose
## When to use
## When not to use
## Procedure
## Validation
## Evidence Requirements
## Outputs
## Anti-patterns
```

The house style used across this platform's skills (`shabi skills` lists them) also includes (recommended, not
schema-enforced): `## Triggers`, `## Required context`, `## Decision rules`,
`## Failure modes and recovery`, `## Examples`.

## What each section is for

- **Purpose** -- why this exists as a reusable capability.
- **When to use / When not to use** -- concrete boundaries, especially vs. similarly
  named sibling skills (e.g. `negative-testing` vs `boundary-testing` vs
  `exploratory-testing`).
- **Procedure** -- the actual senior-practitioner methodology. This is the most
  important section; "do the task carefully" is not a procedure.
- **Validation** -- how to prove the work is correct, in concrete terms.
- **Evidence Requirements** -- what evidence a completion claim needs. Never accept
  "looks good" / "should work" / "probably fixed" as evidence (see `policies/evidence.md`).
- **Anti-patterns** -- specific things not to do, each with a reason.

## Adding a new Skill

Write `skills/<id>/SKILL.md`, add `{id, path}` to `skills/registry.yaml`, reference it
from any Agent that should use it, add a routing trigger in
`conductor/routing-rules.yaml` if relevant, then run `shabi audit` and `pytest`.
`shabi audit` will reject skeleton content (missing sections, too-short sections, or a
document under ~200 characters) before it reaches `main`.
