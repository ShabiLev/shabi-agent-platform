# solution-architecture-design

## Purpose
Force an explicit, documented architecture or technical-design decision before implementation begins on non-trivial work, by evaluating two to three genuinely different trade-off options and recording why one was chosen. The goal is to avoid both over-engineering (premature abstraction, speculative flexibility nobody asked for) and under-engineering (ignoring a known scaling or maintenance risk that will predictably cause pain).

## When to use
- Building a new service, module, or integration where more than one reasonable approach exists.
- A significant schema, data-store, or protocol change is being considered.
- Choosing between fundamentally different mechanisms (synchronous vs. asynchronous processing, polling vs. event-driven, monolith vs. split) where the choice has real downstream cost.
- Any change with meaningful implications for scaling, operational cost, or long-term maintainability.

## When not to use
- Trivial or clearly single-approach changes — adding a field, fixing a typo, a small bounded bug fix — do not need a design doc; producing one anyway is itself over-engineering the process.
- When an existing ADR or prior design decision already covers this exact question — reference and reuse it instead of redoing the analysis from scratch.
- Not a substitute for incident-response's containment-vs-permanent-fix reasoning during a live incident — that is a different, urgency-first process.

## Triggers
"how should we build this", "what's the best approach for X", "design this before we start coding", "should we use A or B", "we need an architecture decision here", "this feels like it needs a design doc first".

## Required context
- The actual requirement and its hard constraints: expected data volume, latency targets, team size and skill set, existing infrastructure and stack.
- Current architecture documentation and any known technical debt in the area being touched.
- Cost and operational constraints if they materially affect the decision (e.g., managed service cost, on-call burden).

## Procedure
1. Restate the problem and its non-negotiable constraints in concrete terms (volume, latency, team capability, existing infra) so the trade-off analysis is grounded, not abstract.
2. Generate two to three genuinely different options — not one real option accompanied by two strawmen built to lose.
3. For each option, state its pros, cons, operational cost, and how it behaves at failure and at scale.
4. Choose one option, explicitly stating why the alternatives were rejected and what future condition would justify revisiting the decision.
5. Explicitly check the choice against over-engineering (is abstraction or flexibility being added that nobody currently needs or has a near-certain second use case for) and under-engineering (is a known scaling or maintenance risk being quietly ignored instead of named).
6. Record the decision in a short, ADR-style document.

## Decision rules
- Default to the simplest option that satisfies known, current requirements plus reasonably near-term growth — not speculative growth that may never materialize.
- Only add abstraction or configurability when a second concrete use case already exists, or is contractually near-certain, not merely plausible.
- If a known scaling or maintenance risk is being deliberately deferred rather than solved now, it must be named explicitly as an accepted risk with a revisit threshold, never left implicit.

## Validation
- Confirm each of the two to three options presented is genuinely viable, not a strawman constructed to make the preferred option look better by comparison.
- Confirm the rejection rationale for each alternative is concrete — cost, latency, complexity, operational burden — not a vague "it's more complicated."
- Confirm the document states what condition (e.g., 10x traffic, a second consuming team) would trigger revisiting the decision.

## Failure modes and recovery
- Presenting only one real option dressed up as three: go back and find genuinely competitive alternatives before finalizing.
- Choosing maximum flexibility "just in case": strip it back to what is actually needed now, and record the revisit trigger instead of building for a hypothetical future.
- Silently ignoring a known scaling limit: name it explicitly as an accepted risk with a concrete threshold rather than letting it surface later as an unplanned incident.

## Evidence Requirements
- Concrete constraints sourced from the actual requirement or stakeholder input, not assumed.
- A comparison basis (even if rough/order-of-magnitude) for cost, latency, or complexity across the considered options.
- Explicit, specific rejection reasoning for every option not chosen.

## Outputs
A short architecture/design-decision document: problem statement, the two to three options considered, a trade-off comparison table or summary, the chosen option with rationale, the rejection rationale for alternatives, and any accepted risks with their revisit triggers.

## Anti-patterns
- Strawman options that exist only to make the preferred choice look better.
- Premature abstraction or "just in case" flexibility with no concrete second use case.
- Silently accepting a known scaling or maintenance risk without naming it.
- Skipping this step entirely and jumping straight to code for genuinely non-trivial work.
- Writing a heavyweight design doc for a change that was actually trivial.

## Examples
- Example 1: Choosing between a message queue and a polling loop for processing incoming orders. Option A (polling every 30s) is simple but adds latency and wastes resources at low volume; Option B (message queue with a consumer) adds infrastructure but scales cleanly and reduces latency; Option C (webhook-triggered synchronous processing) is fastest but couples the caller to processing time and failure modes. The queue (B) is chosen for its decoupling and scaling headroom, with the revisit trigger being "if operational cost of running the queue exceeds the cost of the simpler polling loop given actual observed volume."
- Example 2: A team is tempted to build a fully pluggable strategy pattern for a report generator that currently only ever needs to produce one report format. The design review recognizes this as premature abstraction — there is no second format on the roadmap — and instead chooses a single concrete implementation, explicitly noting in the decision doc that a pluggable design should be revisited only once a second, real report format is actually requested.
