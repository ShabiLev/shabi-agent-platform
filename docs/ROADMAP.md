# Roadmap

## v0.1.0 — Kernel (done)
Central registries, Project Adapter, CLI discovery/validation/planning, policies and workflows.

## v0.2.0 — Capability Foundation (done)
Registry-driven runtime (loader, schema + cross-reference validation, capability graph,
task/risk classifiers, generic routing engine); 27 Agents, 57 Skills, 18 Workflows,
12 Policies, 18 Tools; Project Adapter v2; expanded CLI (`agents`/`skills`/`tools`/
`workflows`/`graph`/`inspect`/`audit`); 10 project profiles; full registry-integrity,
config-driven-proof, routing-matrix and negative test suites; Windows+Linux CI matrix.

## v0.3.0 — Adaptive Runtime, Learning & Command Platform (release candidate)
The unreleased slash-command platform is combined with generic runtime events, secure
checkpoints/resume, governed learning and staged promotion, executable evals and baselines,
project-aware verification, security scanning, and reversible harness adapters.

## v0.4.0 — Verified Agent Runtime, Governance & Self-Improving Platform (in progress)
Supersedes the earlier "Governed Execution" scope by folding it into a larger, integrated
release: a Verified Tool Runtime (declared/installed/version/health/permission states
instead of executable-exists-only checks, plus a governed Supabase integration), a
deterministic lifecycle hooks engine, pluggable sandboxed execution (`shabi run` and
allow-listed executors), MCP trust governance, an Agent Skills Standard compatibility
compiler, optional semantic code intelligence, OpenTelemetry-compatible observability,
an expanded agent evaluation/regression harness, parallel git-worktree isolation, a task
context compiler, durable run checkpoint/resume (extends the v0.3.0 runtime), a
self-improvement loop with evidence-gated promotion (extends v0.3.0 learning), capability
quality/lifecycle scoring, and a model/cost/latency routing abstraction. Delivered as
staged, independently reviewed vertical slices, not one commit.

## v0.5.0 — FlowProof Integration
Independent gate evidence exchange and release decision contract.

## v0.6.0 — Knowledge Layer
Project knowledge packs, second-brain integration and decision/history retrieval, built
on the `knowledge-architect` agent and `knowledge-ingestion-graph` skill introduced in v0.2.0.

## v1.0.0
Full autonomous, versioned Shabi Agent Platform.
