# Prioritization and Roadmap

## Purpose
Rank candidate work with an explicit, reproducible scoring method and turn the ranking into a now, next, later roadmap with stated assumptions. Scores are inputs to a human decision, not the decision.

## When to use
- There are more candidate items than capacity and a documented ranking is needed.
- A roadmap must be drafted or refreshed with dependencies and risks visible.
- Stakeholders challenge an ordering and the rationale must be inspectable.

## When not to use
- Writing the detail of a single feature; use prd-authoring.
- Release go or no-go decisions; use release-gating.
- Committing dates to customers; dates need human owners and are not produced here.

## Procedure
1. List candidate items, each with outcome, requester and evidence reference.
2. Choose a scoring method (for example value, effort, risk, confidence on a 1 to 5 ordinal scale) and write the definition of each scale point once for all items.
3. Score every item with a one-line rationale and the evidence behind it; label unsupported scores LOW CONFIDENCE.
4. Compute the ranking with the stated formula and show the table; run a sensitivity check by changing the weights or the least certain score and note items whose rank changes.
5. Mark dependencies and hard constraints (regulatory, contractual, platform) that override the score.
6. Group into now, next, later with the capacity assumption stated; leave dates off unless an owner supplies them.
7. Record what was deprioritized and why, and who made the final call.

## Validation
- Recomputing the ranking from the table gives the same order.
- Every item has a rationale and an evidence reference or a LOW CONFIDENCE label.
- Overrides to the score are listed with the reason and the decision owner.

## Evidence Requirements
- Scoring table, formula and weights.
- Sensitivity note.
- Roadmap with assumptions and the decision record.

## Outputs
- Ranked list.
- Now/next/later roadmap.
- Deprioritized items and reasons.

## Anti-patterns
- Treating the score as objective truth when inputs are guesses.
- Silent weight tuning to reach a preferred order.
- Promising delivery dates the team did not agree to.
