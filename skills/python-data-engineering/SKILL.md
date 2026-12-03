# python-data-engineering

## Purpose

Establish consistent, defensible Python engineering practices for the class of tooling used across this
platform's data pipelines and reports: CLI scripts, Mongo/SQL integrations, CSV/Excel processing, and
long-running batch jobs. This exists so that every script in this family shares the same baseline of
testability (pytest), safe CLI design (argparse), safe file writes (atomic temp-then-rename), safe
configuration handling (dotenv/YAML/JSON, never secrets in code), and resilience (retry/backoff, structured
logging, progress reporting) instead of each script reinventing (or skipping) these concerns inconsistently.

## When to use

- Writing or reviewing a new Python script/module that will read/write data files, talk to Mongo/SQL, or run
  as a scheduled/batch job.
- Adding a CLI entry point (argparse) to an existing script, or reviewing one for usability/safety.
- Adding retry/backoff, logging, or progress reporting to a script that currently lacks it.
- Reviewing how a script reads configuration/secrets (dotenv, YAML, JSON, environment variables) for safety
  and clarity.
- Adding or reviewing pytest coverage for a data-processing function or CLI.

## When not to use

- The task is about the specific business logic of the Mongo export pipeline shape itself (discovery,
  exclusion-before-schema, reconciliation accounting) -- use `mongo-data-pipeline` for that domain-specific
  procedure; use this skill for the underlying Python craftsmanship instead.
- The task is about golden-data snapshot mechanics specifically -- use `golden-data-drift`.
- The language/runtime in question isn't Python (e.g. Kotlin/Android) -- use `android-development`.
- Pure algorithm/data-structure design with no I/O, CLI, or configuration surface -- general coding practice
  applies and this skill's specific guidance (atomic writes, dotenv, CLI ergonomics) doesn't add value.

## Triggers

- Mentions of "argparse", "pytest", "openpyxl", "PyMongo", "dotenv", "retry/backoff", "atomic write", or
  "write to temp then rename".
- A request to add a CLI flag, config file, or environment-variable-driven option to a Python script.
- A bug where a script's output file appears truncated/corrupted after a crash or interrupted run.
- A request to add tests to an existing Python data-processing script.
- A review of how a script currently reads secrets/config, especially before it touches production data.

## Required context

- The Python version/interpreter constraints already in use in this repo (check `pyproject.toml`/`setup.cfg`/
  CI config rather than assuming a version).
- Whether the project already has a test runner/config (pytest.ini, conftest.py, existing `tests/` layout) so
  new tests match existing conventions rather than introducing a second style.
- Whether secrets are currently sourced from `.env`/environment variables/a secret manager, and which one this
  project already uses -- never introduce a new secrets mechanism without checking first.
- The expected input/output data volumes (rows/documents), since that determines whether streaming/chunked
  processing is required versus loading everything into memory being acceptable.
- Any existing logging convention (format, log level defaults, log destination) already used by sibling
  scripts, so a new script's logs are consistent with the rest of the platform's tooling.

## Procedure

1. **Design the CLI with argparse** before writing logic: define explicit, well-named flags with `--help`
   text, sensible defaults, and clear required-vs-optional arguments; support a `--dry-run` mode for anything
   that writes/mutates data, and a `--verbose`/`--log-level` flag for troubleshooting.
2. **Load configuration safely**: read secrets only from environment variables or a secret manager (never
   hardcoded, never committed in a config file checked into git); use `python-dotenv` for local development
   convenience only, and YAML/JSON for non-secret structured configuration (exclusion rules, field mappings,
   thresholds).
3. **Validate inputs at the boundary**: as soon as data enters the program (CLI args, config file, CSV/Excel
   row, Mongo document, SQL row), validate shape/type/required-fields immediately and fail with a clear error
   message -- do not let malformed data silently propagate deep into the pipeline before failing confusingly.
4. **Process CSV/Excel with the right tool for the job**: use `openpyxl` for Excel read/write when formatting,
   multiple sheets, or streaming large workbooks matters (`openpyxl`'s read-only/write-only modes for large
   files); use the standard `csv` module for simple CSV I/O; always specify encoding explicitly (UTF-8, and
   UTF-8-with-BOM if the file will be opened in Excel on Windows and contains non-ASCII/Hebrew text).
5. **Integrate PyMongo/SQL safely**: use connection pooling/context managers so connections are always closed;
   parameterize all queries (never string-format user/config values directly into a query); set explicit
   timeouts so a hung connection doesn't hang the whole job silently.
6. **Log structurally and at the right level**: use the `logging` module (not bare `print`) with a consistent
   format including timestamp, level, and module; log progress at INFO (e.g. every N records or every
   collection/table), and reserve WARNING/ERROR for genuine anomalies, not routine flow.
7. **Add retry/backoff for transient failures**: wrap network/database calls that can transiently fail
   (connection resets, timeouts, rate limits) with exponential backoff and a bounded max-retry count; log each
   retry attempt with the reason, and fail loudly once retries are exhausted rather than swallowing the error.
8. **Write output files atomically**: write to a temp file in the same target directory (so the later rename
   is same-filesystem and atomic), validate the temp file (non-empty, expected row count/columns), then
   rename it over the final destination -- never write incrementally to the live output path.
9. **Make long-running jobs thread/progress-safe**: if using multiple threads/processes, use thread-safe
   counters/queues for shared progress state (not raw shared mutable variables) and ensure log lines from
   different workers are distinguishable (include a worker ID/thread name).
10. **Write pytest coverage** for the core transformation/validation logic (pure functions ideally,
    independent of live Mongo/SQL connections), using fixtures for sample input data and asserting both the
    happy path and at least one boundary/malformed-input case.

## Decision rules

- If a value could be a secret (API key, password, connection string, token), it must come from an environment
  variable or secret manager -- never from a hardcoded literal, a checked-in config file, or a CLI argument
  default.
- If a script writes any file that downstream processes depend on, it must use the temp-then-rename atomic
  write pattern -- there is no acceptable exception for "small" or "fast" outputs, since a crash can happen at
  any size.
- If a network/database call can transiently fail (most can), it needs retry/backoff; if a failure is
  deterministic (bad credentials, malformed query), retrying is pointless and the code should fail immediately
  with a clear message instead of retrying blindly.
- If input data volume is large enough that loading it fully into memory is a real risk, prefer streaming/
  chunked processing (generator-based iteration, `openpyxl` read-only mode, Mongo cursor batching) over
  `list()`-ing everything upfront.
- Prefer `argparse` subcommands over a growing pile of boolean flags once a script accumulates more than a
  couple of distinct "modes" of operation.

## Validation

- Run the script's pytest suite and confirm both happy-path and boundary/malformed-input tests pass.
- Run the CLI with `--help` and confirm every flag has clear, accurate help text and correct required/optional
  marking.
- Simulate a crash mid-write (e.g. kill the process after the temp file is created but before rename) and
  confirm the previous good output file is untouched.
- Simulate a transient failure (e.g. a mocked connection error) and confirm retry/backoff triggers the
  expected number of attempts, then fails loudly after exhausting retries.
- Grep the codebase/config for the literal secret value (or a placeholder) to confirm it is not present in any
  committed file, log line, or error message.

## Failure modes and recovery

- **Script crashes with a raw traceback instead of a clear error**: input validation is missing at the
  boundary; add explicit checks with actionable error messages as soon as data enters the program.
- **Output file is corrupted/truncated after an interrupted run**: the script wrote directly to the final
  output path; switch to write-to-temp-then-rename.
- **Secret appears in logs or error messages**: a config/env value is being logged directly (e.g. logging the
  full connection string); redact secrets before logging, and audit existing log statements for the same
  mistake.
- **Job appears to hang with no output**: missing progress logging, or a network call has no timeout; add
  periodic progress logs and explicit timeouts on all network/database calls.
- **Retry loop never terminates**: no max-retry bound was set; add a bounded retry count and a clear final
  failure message once exhausted.
- **Tests pass locally but the script fails against real Mongo/SQL data**: tests only cover pure/mocked logic
  and never exercised real connection edge cases (timeouts, auth failures, empty result sets); add at least
  one integration-style test (or a documented manual test) against a real or realistic test instance.

## Evidence Requirements

- pytest output showing tests passed, including at least one boundary/malformed-input case per core function.
- Confirmation that no secret literals appear in source, config, logs, or test fixtures (grep result or
  equivalent).
- Evidence of the atomic-write behavior working under a simulated crash (temp file present, final file
  untouched until rename).
- Evidence of retry/backoff behavior under a simulated transient failure, including the log lines showing
  attempt count and eventual outcome.

## Outputs

- The finished script/module with argparse CLI, validated inputs, structured logging, retry/backoff on
  network calls, and atomic output writes.
- A pytest test file covering the core logic's happy path and at least one boundary case.
- A short note on configuration/secrets sourcing (which env vars/config keys are required) suitable for a
  README or handoff note.

## Anti-patterns

- Using bare `print()` statements for operational logging instead of the `logging` module, making log-level
  filtering and structured troubleshooting impossible.
- Hardcoding a connection string, API key, or password directly in a script "temporarily" during development
  and forgetting to move it to an environment variable before committing.
- Writing output directly to the final destination file/path, so any crash mid-run corrupts or truncates data
  that downstream consumers rely on.
- Wrapping every function call in a blanket `try/except: pass`, silently swallowing errors that should stop
  the pipeline or at least be logged.
- Retrying indefinitely with no backoff and no max-attempt cap, which can hammer a struggling downstream
  service and never surface a clear failure.

## Examples

Atomic write pattern:

```python
import os
import tempfile

def write_csv_atomic(rows, final_path):
    directory = os.path.dirname(final_path) or "."
    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as f:
            write_rows(f, rows)  # validate row shape as it writes
        os.replace(tmp_path, final_path)  # atomic on the same filesystem
    except Exception:
        os.remove(tmp_path)
        raise
```

Retry with backoff around a transient network call:

```python
import time
import logging

def call_with_retry(fn, max_attempts=5, base_delay=0.5):
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except TransientError as exc:
            if attempt == max_attempts:
                logging.error("Exhausted %d retries: %s", max_attempts, exc)
                raise
            delay = base_delay * (2 ** (attempt - 1))
            logging.warning("Attempt %d/%d failed (%s); retrying in %.1fs", attempt, max_attempts, exc, delay)
            time.sleep(delay)
```
