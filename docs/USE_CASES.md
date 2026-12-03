# Use cases

Concrete things the platform does today, each with the command to try it, what you get, and what it does **not**
give you. All run locally and offline unless stated. Maturity words follow [`release/v0.4.0/TRACEABILITY.md`](release/v0.4.0/TRACEABILITY.md).

## 1. Turn a task into a governed plan

`shabi plan "add customer analytics dashboard"` classifies the task and its risk, then lists the agents, skills, tools, workflow and
gates that apply, plus which tools are allowed, deferred or denied. `shabi profile "<task>"` shows whether it is FAST, STANDARD, DEEP or CRITICAL.
Not: it does not do the work; routing is rule-based keyword/tag matching you can inspect in `conductor/*.yaml`.

## 2. Decide which external tools a project may use

`shabi broker "analyse the codebase"` explains per tool `ALLOW`, `ALLOW_READ_ONLY`, `DEFER`, `DENY` or `NOT_ELIGIBLE`, with reasons (trust tier,
license, version pinning, data egress vs the project's data classification). `shabi intake <tool-id>` lists exactly which
facts are missing. Not: no external candidate has been installed, piloted or benchmarked, so all are denied by design.

## 3. Run a deterministic check against your code with real evidence

Write a plan whose task runs `python -m pytest` (see `shabi quickstart --write-plan`), then `shabi run plan.json --execute --repo <PROJECT_ROOT>`.
The run happens in a sandbox clone of the committed HEAD; evidence comes from the boundary's action ledger and the junit report. For a repository you
reviewed and trusted (`shabi trust add`), the result can be `EXECUTED_VERIFIED`. Not: an untrusted repo never reaches that
status, and no AI model is involved (the provider is the deterministic `local_command`).

## 4. Prove test-first and review discipline

`shabi tdd-check <file>` validates a Red-Green-Refactor evidence record (a real RED must be an assertion failure, not an import error).
`shabi review-check <file>` validates a review chain (distinct roles, no self-approval). Not: these validate supplied records; they do not run tests or reviewers themselves
(the engineering layer does, via `shabi engineering`, with hash-verified evidence).

## 5. Vet a skill or plugin before using it

`shabi skill inspect <folder>` statically inspects a skill (nothing is executed or fetched) and returns ACCEPT_FOR_REVIEW, QUARANTINE or REJECT.
`shabi hub import`, `evaluate`, `approve` and `enable` add durable, checksum-pinned, reviewer-gated state. Not: detection is heuristic and there is no behavioural sandbox.

## 6. Draft a new specialist agent or team

`shabi factory generate` produces a deterministic DRAFT agent/team/workflow bundle that reuses existing specialists first, and
`shabi factory dry-run` walks the workflow graph without executing anything. Promotion into the registries needs a reviewer-signed approval.
Not: there is no model-assisted mode connected.

## 7. Produce real documents and dashboards, including Hebrew RTL

With `pip install -e ".[artifacts]"`: `shabi artifact new --kind qa-report --format docx --spec spec.yaml --out ./out` writes a real
DOCX/PDF/HTML/XLSX/PPTX/SVG file and `shabi artifact validate` checks what is actually inside it (RTL, tables, formulas, placeholders). Without the libraries
it reports `NOT_AVAILABLE`. Not: visual fidelity of DOCX/PDF is validated structurally, not by human review.

## 8. See what your agents are doing

`shabi mission-control register` then `shabi mission-control serve` gives a local, read-only dashboard of plan progress, evidence integrity,
events, approvals and blockers, with explicit LIVE / STALE / UNAVAILABLE / DEMO labels. Not: nothing streams from a harness unless an adapter writes events.

## 9. Keep a domain's rules in one place

`shabi packs list` shows 13 domain pack manifests (software engineering, data/BI, DevOps/security, documents, product, quality, editorial and others) and
`shabi packs dry-run <pack>` prints a truthful plan including each pack's declared gaps. `examples/` holds sanitized project adapters for classes of project
such as a mobile app with Hebrew RTL, SQL/Metabase reporting, MongoDB exports and API batch runners ([`PROJECT_PROFILES.md`](PROJECT_PROFILES.md)). Not: packs are DRAFT; many dedicated domain skills do not exist yet.

## 10. Audit supply chain and public readiness

`shabi sbom` writes a CycloneDX 1.5 SBOM and `docs/THIRD_PARTY_LICENSES.md` with license risk flags; `shabi readiness` audits files and git history for personal paths, emails,
secret-shaped strings and missing public docs; `shabi harness-matrix` shows honest per-harness support. Not: these are inventories and heuristics, not a legal or privacy review.

## 11. Watch upstream tools without adopting them

`shabi radar scan` (offline snapshot by default), `shabi radar drift` and `shabi radar gaps` produce reviewable candidate-only records; nothing is installed or promoted automatically.
