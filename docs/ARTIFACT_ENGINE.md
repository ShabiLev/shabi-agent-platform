# Artifact Engine (W7)

A provider-neutral, local, typed lifecycle that produces **real files** (not text describing them) and validates what is actually inside. Code: `src/shabi_platform/artifacts/`. CLI: `shabi artifact ...`. Library pins and licenses: `docs/release/v0.4.0/intake/artifact-libs.md`. Browser side: `docs/BROWSER_INTELLIGENCE.md`.

```
pip install -e ".[artifacts]"        # DOCX / XLSX / PPTX / PDF production + validation
pip install -e ".[artifacts,browser]" # plus real-Chromium render checks for HTML / SVG
```

The core platform imports none of these libraries. A missing library yields status `NOT_AVAILABLE` (nothing is written, exit code 3), never a fake success; tests skip with a reason.

## Kinds, formats, templates

| kind | formats | default template |
|---|---|---|
| report, document | docx, pdf, md, html | generic-report |
| qa-report | docx, pdf, md, html | qa-report (required sections EN/HE) |
| architecture-doc | docx, pdf, md, html | architecture-doc |
| requirements-doc | docx, pdf, md, html | requirements-doc |
| dashboard | html | kpi-dashboard (needs a `kpi` block) |
| spreadsheet | xlsx | data-workbook |
| presentation | pptx | status-deck (16:9) |
| diagram, mindmap | svg (+ Mermaid `.mmd` companion), mmd | flow-diagram, mind-map |

Templates live in `src/shabi_platform/artifacts/templates/*.yaml` and are validated against `schemas/artifact-template.schema.json` (`shabi artifact list-templates`). A malformed template fails loudly. Engine limits and placeholder patterns are in `config/artifacts.yaml`.

Input is a YAML/JSON spec: `blocks` (heading, paragraph, bullets, numbered, table, code, quote, kpi, bars, citations, pagebreak, html), `sheets`, `slides`, or a `graph`/`root` tree. All text is control-character-stripped and size-bounded before any renderer sees it.

## Commands and exit codes

```
shabi artifact new --kind qa-report --format docx --spec spec.yaml --out ./out [--template T] [--name rel/name] [--overwrite] [--expect expect.yaml]
shabi artifact validate FILE [--expect expect.yaml] [--spec graph.yaml]
shabi artifact inspect FILE            # sidecar schema + checksum + companions
shabi artifact render-check FILE       # HTML/SVG only (real Chromium)
shabi artifact list-templates
```

Exit codes: 0 PASS, 1 validation FAIL, 2 invalid input (path traversal, bad spec, oversized input), 3 NOT_AVAILABLE / NOT_VERIFIED. Nothing exits 0 unless the checks that ran passed.

## Provenance, checksums, versions

Every file gets `<file>.artifact.json` (schema `schemas/artifact.schema.json`): kind, format, title, language, direction, template id, revision `version` (bumped on `--overwrite`), safe relative `path`, sha256 `checksum`, `provenance` (generator, inputs hash of the canonical spec, created time, tool versions), companions, a summary of the validation result, and `visual_validation` (always `NOT_VERIFIED` in the sidecar; render checks produce separate evidence). `inspect` detects any change to the file after generation. DOCX/XLSX/PPTX/SVG/HTML/MD are byte-reproducible for identical input, created time and library versions (zip timestamps are normalized); the PDF embeds a system TrueType subset, so its bytes vary by machine.

## Safe paths

Output exists only under the approved `--out` root. Rejected: `..`, absolute or drive-qualified names, backslashes, `:` (alternate data streams), reserved Windows device names, trailing dot/space, dot-prefixed names, overlong or deeply nested names, and any symlink or NTFS junction on the path (checked with `lstat` plus reparse-point attributes). Writes are atomic (temp file in the same directory, then create-if-absent via hard link or replace) and never overwrite without `--overwrite`. A failed overwrite leaves the original untouched.

## What each validator really checks

* **Container (DOCX/PPTX/XLSX):** zip integrity and CRC, required parts, main content type, zip-slip entry names (never extracted), duplicate entries, zip-bomb ratio/size/entry limits, macro parts, embedded objects, external-link parts, unsafe external relationships.
* **DOCX:** re-open with python-docx, text incl. tables/headers, required text, placeholders (`{{`, TODO, TBD, Lorem, ...), citations (`[n]` markers vs reference list), declared page size, empty headings, image alt text, Hebrew RTL attributes (`w:bidi`, `w:rtl`, `w:bidiVisual`, section `w:bidi`).
* **PPTX:** slide count and dimensions, empty slides, empty placeholders, missing titles (warning), shape bounds (geometric only), required text, placeholders, `rtl="1"` on Hebrew paragraphs.
* **XLSX:** formulas recomputed in Python for the supported subset (SUM, AVERAGE, MIN, MAX, COUNT, ROUND, `+ - * /`, A1 refs) and compared with the cached value; unsupported formulas are reported `FORMULA_UNVERIFIABLE`, hostile ones (`cmd|`, external refs, HYPERLINK, WEBSERVICE, INDIRECT, DDE patterns) are errors; text cells starting with `= + - @ TAB CR` are errors (the engine neutralizes them with a leading `'` when writing); duplicate rows and keys; column types (numeric text is flagged); hard-coded total rows vs column sums; expected totals, row counts, columns, decimals; sheet RTL; hyperlink schemes.
* **PDF:** header/trailer, strict pypdf parse, page count, extractable text per page, fonts embedded or not (standard-14 fonts are reported as a warning), page size, `/JavaScript` `/Launch` `/EmbeddedFile` `/URI` actions, title metadata.
* **HTML:** well-formedness, no scripts/handlers/`javascript:` URLs/external resources/meta refresh/forms/frames, CSP meta, static accessibility (lang, title, one h1, heading order, alt, labels, link names, duplicate ids, main landmark), WCAG contrast for literal/`var()` colour pairs in CSS, direction. Generated HTML is built from escaped values; `html` blocks go through an allowlist sanitizer (`sanitize.py`) that rebuilds markup from tokens.
* **Markdown:** headings, fences, links (no `javascript:`/`data:`/`file:`), raw active HTML, table column consistency, placeholders. Rendered Markdown escapes `<`, `|`, backticks and link syntax.
* **SVG/Mermaid:** XML parsed with entities and network disabled (DOCTYPE/ENTITY rejected), no script/foreignObject/animation/handlers/external refs, `<title>` and viewBox, and nodes/edges/labels compared with the graph spec when given. Mermaid source is checked structurally.

## Honest limits (read before claiming anything)

* **Visual rendering of DOCX, PPTX, XLSX and PDF is NOT_VERIFIED.** No renderer is installed (LibreOffice is deliberately not installed) and Chromium's PDF viewer is not a reliable headless rasterizer, so page count of DOCX/PPTX, pagination, text overflow and appearance are never claimed. Shape-bounds checks are geometric only.
* Only **HTML and SVG** artifacts get a real render check (Chromium, desktop + mobile: non-blank screenshot, console, network, external-request and DOM accessibility checks). The first run found and fixed a real defect: Hebrew RTL pages rendered blank because of an off-screen skip link (`left:-9999px`).
* **Hebrew PDF:** reportlab has no bidi engine; the renderer wraps in logical order and reorders each line visually with a simplified algorithm (strong runs, digits stay LTR, brackets mirrored). Extraction order of mixed Hebrew/Latin text depends on the extractor, so required-text checks accept logical or visual order and **citation checks on Hebrew PDFs are reported NOT_VERIFIED**. A Hebrew-capable TrueType font is required (`SHABI_ARTIFACT_FONT` or a common system font: Arial, DejaVu, Liberation); without one the PDF is `NOT_AVAILABLE`. The committed PDF fixture embeds a subset of the system font it was generated with.
* **XLSX formulas** are recomputed by our evaluator, not by Excel; only the subset above is verifiable.
* The DOCX/PPTX/HTML accessibility checks are mechanical attribute checks, not screen-reader tests.
* Mermaid is not rendered (no mermaid runtime installed).
* No confidential-content egress gate is implemented in the engine: it makes no network calls at all (nothing is uploaded), but a policy-level egress check for artifact upload (P1-H-08) is not built.
* The sidecar is not signed; `inspect` detects accidental or naive tampering, not a forged sidecar.

## Optional media (Part II section 22)

`artifacts/media.py` defines `MediaProvider`, `MediaRequest`, `MediaResult` and a `NotConnectedProvider` (the only registered provider; `config/artifacts.yaml: media.provider: not-connected`). It produces nothing and says `NOT_CONNECTED`. `validate_media_file` decodes images with Pillow; video gets only a container-signature sniff and is never claimable. OpenMontage is not installed; `tools/openmontage.yaml` stays a disabled, NOT_VERIFIED candidate and the release does not depend on it. Credentials, licensing and external-provider data policy must be evaluated before connecting any provider.

## Fixtures

`tests/fixtures/artifacts/` holds tiny committed outputs (EN/HE DOCX, XLSX, PPTX, HTML, MD, PDF, SVG, dashboard) plus `adversarial/` inputs built by hand: HTML with script/onload/`javascript:`/external image/iframe, a DOCX with a zip-slip entry, an XLSX with a formula-injection formula, and an XLSX with a wrong hard-coded total and a duplicate row. `MANIFEST.json` records hashes; `generate.py` regenerates them (fixed created time). Tests re-open the files with the libraries and prove the hostile ones are rejected or neutralized.

## Renderer registry and egress policy

* **Renderers are registry-driven** (`config/artifacts.yaml`, `renderers:`): each entry names `id`, `formats`, `kinds`, `module:function`,
  `enabled`, `required_libs` and a `license` note. The engine (`artifacts/registry.py`) validates the registry (invalid configuration raises
  `ArtifactError` naming every problem), picks the first enabled entry matching kind + format and calls
  `function(norm, cfg, created) -> bytes | (bytes, info) | (bytes, info, companions)`. A missing/disabled entry or a missing required library is
  `NOT_AVAILABLE` and nothing is written. `module` must start with a prefix in `renderer_module_prefixes` (default `shabi_platform.artifacts.`), so a
  config file cannot import arbitrary modules. Adding a renderer for an existing kind/format = a module + a YAML entry (`tests/test_artifact_registry.py`
  registers a synthetic renderer by YAML only). Introducing a brand-new kind or format also needs `types.KIND_FORMATS`.
* **Egress** (`artifacts/egress.py`, `shabi artifact egress-check PATH --dest https://host/... --classification X [--allow-unverified REASON]`): default deny and
  FAIL CLOSED. The host must be in `egress.allowed_hosts` (empty by default); the classification must be declared, not blocked, AND exactly one of
  `egress.allowed_classifications` (default `[public]`; typos/unknown values are denied); a missing provenance sidecar is `NOT_VERIFIED` and denies unless the
  operator passes `--allow-unverified REASON` (recorded under `overrides`); a sidecar that does not match the file denies. The content scan never truncates:
  a file over `max_scan_bytes`, an unreadable/encrypted/nested container, more than `max_entries` entries, declared decompressed size over `max_total_bytes`
  (refused up front from the headers), or a per-entry compression ratio over `max_ratio` is `UNSCANNABLE` and denies (`reason: unscannable`). Zip parts are
  streamed in 1 MB overlapping windows under a total decompression budget. Round 9: content is classified BY MAGIC and anything not recognised fails
  closed. zip (also junk-prefixed: the end-of-central-directory record is located from the end, the prefix, trailer, comment and entry names are scanned),
  gzip/bz2/xz/zlib/tar/tar.gz and nested containers are scanned recursively within the budget and `egress.max_depth` (default 4); UTF-16/UTF-32 text
  (BOM or heuristic) is decoded before matching; XML-like parts are scanned raw, tag-stripped AND with adjacent `<w:t>`/`<a:t>`/`<t>` runs joined per
  paragraph (entities unescaped; also joined with field-code/deleted-text elements removed, CDATA unwrapped, comments/PIs removed and scanned on their own, and attribute values glued to adjacent text);
  ZIP extra fields are skipped only when their payload has the exact fixed layout of the id; the engine PDF writes a non-secret-shaped trailer `/ID` and any hex `/ID` is scanned; PNG text chunks (incl. compressed zTXt/iTXt) are scanned; zstd, 7z, RAR, OLE2/CFB, CAB and other unsupported containers and
  any other binary data (NUL bytes / high control-byte ratio) are `UNSCANNABLE` ("unscannable content type"). Real secret hits are still reported as FAIL.
  Every other part is scanned as text. PDFs are
  scanned for page text, document metadata, annotations, form fields and raw bytes. Remaining gaps: secrets that are encoded/obfuscated, secrets inside images
  or other compressed formats, and a forged sidecar (the sidecar is a checksum, not a signature). It only decides; the engine performs no upload.
* **PDF integrity**: `validate_pdf` now loads the catalog (`/Root` must be a `/Catalog` with a `/Pages` tree), walks every page, extracts text and decodes every
  stream strictly (ASCII85/Flate via zlib, not pypdf's lenient decoders); corruption is `FAIL` (`tests/test_artifact_pdf_integrity.py`). DoS bounds: per-stream inflate cap 50 MB, total 200 MB, 50 000 objects, 5000 pages; exceeding any is a `FAIL`, never a silent truncation.
