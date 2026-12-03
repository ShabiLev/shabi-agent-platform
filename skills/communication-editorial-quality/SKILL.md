# Communication Editorial Quality

Status: registered in `skills/registry.yaml` and referenced by the `technical-documentation` and
`accessibility-i18n-rtl` agents. The deterministic checker `src/shabi_platform/editorial.py` validates a
human or model rewrite against the source (it never rewrites text); English and Hebrew fidelity tests live
in `tests/test_editorial.py`.

## Purpose

Make writing clearer, better structured and audience-appropriate while sounding natural,
without changing what the text says. The skill edits form, never facts.

## When to use

- A user supplies a draft (email, document section, release note, summary) and asks for clearer or more natural wording.
- A text must be adapted to a stated audience or tone while keeping its content.
- Hebrew or mixed Hebrew/English text needs tightening with direction preserved.

## When not to use

- The user wants new facts, claims, statistics or quotes invented or "strengthened".
- The request is to evade AI-text detection; no such outcome is promised or attempted.
- The text is legal, financial or contractual and no human reviewer will check the result.

## Procedure

1. Identify the source language, text direction, audience and any requested style; if the style is unknown use plain neutral prose.
2. Extract protected tokens before editing: every number, date, currency amount, percentage, quotation, citation, URL, file path, code identifier, version, product name and proper noun.
3. Edit for clarity: shorten long sentences, remove filler and repetition, prefer concrete wording, keep the author's meaning and level of certainty (do not turn "may" into "will").
4. Keep the language of the source. Do not translate unless asked. Keep Hebrew text right-to-left, keep embedded English terms, numbers and identifiers unchanged and in place, and do not reorder or mirror them.
5. Re-extract protected tokens from the edited text and compare with the originals as a multiset; any missing, altered or added token is a defect.
6. On any mismatch or doubt, return the original text unchanged with a note listing what could not be safely improved (safe fallback).
7. Return the edited text plus a short list of what changed and any open questions for the author.

## Validation

- Protected tokens in the output equal those in the source (counted and compared exactly).
- No sentence adds a claim, number, source or quotation absent from the source.
- Language and direction of every paragraph match the source.
- A human reviews the result before it is sent or published.

## Evidence Requirements

Completion needs the before/after token comparison result, the list of changes made, and
the language/direction check. "Reads better" is not evidence. Run `shabi editorial check`
(`shabi_platform.editorial.check_rewrite`) on every rewrite; the English and Hebrew fidelity tests must stay green.

## Outputs

- Edited text in the source language and direction.
- A change summary and a protected-token comparison result.
- The unchanged original with an explanation when the safe fallback was used.

## Anti-patterns

- Inventing supporting detail to make prose "richer"; this introduces unverifiable claims.
- Promising or implying that the output passes or bypasses AI-detection tools.
- Normalizing quotes, numbers or identifiers (for example reformatting 1,200 or changing a quoted string), which silently alters facts.
- Translating or switching direction when the user did not ask, which breaks Hebrew layout.
- Over-polishing until the author's voice and hedging are lost.
