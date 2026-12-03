# Conversion Optimization

## Purpose
Improve a page or flow's conversion rate through evidence-led hypotheses and properly designed experiments, with honest statistics and ethical design. It builds on experiment-design and analytics-reporting and never invents baselines, uplift or testimonials.

## When to use
- A funnel step, landing page, form, pricing page or checkout underperforms and a change is proposed.
- A test needs a hypothesis, a primary metric, guardrails and a sample size.
- Results of an experiment must be interpreted.

## When not to use
- Manipulative design: fake urgency or scarcity, hidden costs, pre-ticked consent, confusing opt-outs.
- Running or publishing a test; this skill drafts the plan, a human launches it.
- Making claims without the user's baseline data.

## Procedure
1. Establish the baseline from user-supplied data: the funnel steps, visitors and conversions per step, period and source; where data is missing write NOT MEASURABLE YET.
2. Diagnose before proposing: review the funnel drop-off, page content and friction (clarity, trust, form length, speed, mobile, RTL layout) and cite the observation behind each idea.
3. Write each hypothesis as: because of observation X, changing Y for audience Z will change metric M; one primary metric, named guardrail metrics (refunds, complaints, unsubscribes, page speed).
4. Compute the required sample size from the baseline rate, the minimum detectable effect the owner cares about, significance level and power; show the formula and inputs and the resulting duration at current traffic.
5. Fix the design before launch: variants, allocation, randomisation unit, stopping rule, and the analysis method; no peeking-driven early stops.
6. Check ethics and compliance: honest claims, real urgency only when true and supplied, consent and unsubscribe handled, accessibility not reduced.
7. Interpret results only after the planned sample: report effect size with an interval, guardrail effects and any sample ratio mismatch; an inconclusive result is reported as inconclusive.
8. Label the plan DRAFT, record approval, and stop; launching is outside this skill.

## Validation
- The sample size recomputes from the stated inputs.
- Each hypothesis names its observation, one primary metric and guardrails.
- No manipulative pattern is present in a proposed variant.

## Evidence Requirements
- Baseline data table with source and period.
- Hypothesis register, sample size calculation and stopping rule.
- Results table with intervals and guardrails, when results exist, otherwise the statement that none exist.

## Outputs
- Conversion diagnosis and prioritised hypotheses.
- Experiment plan (DRAFT) with sample size and stopping rule.
- Result interpretation with limitations.

## Anti-patterns
- Stopping a test as soon as it looks significant.
- Testing many variants on low traffic and picking the best-looking one.
- Reporting uplift in relative terms without the absolute baseline.
- Using dark patterns to raise the number.
