# artifact-production

## Purpose
Produce real, openable document files (DOCX, PDF, XLSX, PPTX, Markdown, HTML reports and dashboards, SVG diagrams and mind maps with Mermaid source) through the platform's typed Artifact Engine instead of describing them in prose, and prove with structural validation what the file actually contains. The engine is provider-neutral and local: it never sends content to an external service, writes only under an approved output root, records provenance and a checksum for every file, and states plainly what it could not verify (visual rendering of DOCX/PPTX/PDF, Mermaid rendering, media).

## When to use
Use when a task needs a deliverable file: a QA report, an architecture or requirements document, a status deck, a data workbook with totals, a KPI dashboard, a flow diagram or a mind map, in English or Hebrew (RTL). Use it to validate an existing file someone else produced (open/parse, placeholders, citations, formulas, duplicates, RTL attributes, sanitization) and to verify a generated HTML artifact in a real Chromium render.

## When not to use
Do not use it for free-form prose that stays in chat, for editing the content of an existing Office file in place (it creates new files from a spec), for generative images or video (that interface is NOT_CONNECTED and no provider is installed), or for claims about visual layout of DOCX/PPTX/PDF/XLSX: no renderer is available, so those stay NOT_VERIFIED. Do not use it to render untrusted HTML in a browser before static validation has passed.

## Procedure
1. Pick the artifact kind and template with `shabi artifact list-templates`; write the spec (YAML/JSON) with real content, the language (`en` or `he`), the template's required sections and, when claims are made, numbered citations with a reference list.
2. Choose the approved output root and a relative file name; never pass absolute paths, `..`, reserved Windows names or links. Overwriting needs an explicit flag.
3. Run `shabi artifact new --kind K --format F --spec S --out DIR` and read the exit code: 0 PASS, 1 validation FAIL, 2 invalid input, 3 NOT_AVAILABLE (missing optional library or font).
4. State expectations when they matter (required text, citations, page or slide counts, expected totals, decimals, unique keys, direction) and run `shabi artifact validate FILE --expect FILE`.
5. For HTML and SVG run `shabi artifact render-check FILE` to get a real Chromium render with non-blank, console, network and DOM accessibility checks; treat NOT_VERIFIED for every other format as final.
6. Run `shabi artifact inspect FILE` to confirm the checksum and provenance sidecar still match the file before handing it over.

## Validation
A file counts as produced only when it exists on disk, re-opens with an independent library call, its checksum matches the sidecar, and the validation report has no error findings. Workbook formulas are recomputed in Python and compared with cached values; totals, duplicate rows, data types and rounding are checked against the expectation; hostile cells (formula injection) must be neutralized, not merely flagged. HTML must contain no scripts, event handlers, javascript: URLs or external resources. Hebrew documents must carry RTL attributes (paragraph bidi, run rtl, table bidiVisual, sheet right-to-left, slide rtl, html dir).

## Evidence Requirements
Cite the command, its exit code, the file path, the sha256, and the validation report (check names with PASS/FAIL/NOT_VERIFIED). Quote the NOT_VERIFIED checks verbatim in the report. Never write that a document looks right, renders correctly, or is pixel-accurate unless a real render check ran for that exact format; never claim images or video exist unless a valid media file exists and decodes.

## Outputs
The artifact file(s), the `<file>.artifact.json` provenance sidecar (kind, format, template, version, language, direction, checksum, generator, inputs hash, tool versions), the validation report, and for HTML/SVG the render-check evidence directory with hashed screenshots.

## Anti-patterns
Pasting generated text into a chat and calling it a document; hand-editing a produced file and keeping the old checksum; writing outside the approved root or following a symlink; suppressing a placeholder or citation finding instead of fixing the content; reporting PASS when a library was missing (it is NOT_AVAILABLE); claiming layout or page-count verification for DOCX/PPTX/PDF; embedding untrusted HTML without the sanitizer; sending confidential content to an external service to produce a file.
