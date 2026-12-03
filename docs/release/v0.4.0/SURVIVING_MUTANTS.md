# Mutant list: killed and justified survivors (W0-R3-Q, round 11)

Executable source: `tests/test_round11_mutants.py` (each mutant is ONE exact source replacement loaded into a fresh copy of the
module; the probe must hold on the real code and be breached on the mutant). `test_every_mutant_is_listed_in_the_doc` keeps this
file and the test in step.

## Honest scope

The round-3 survivor list (Q2-Q4) was **never preserved in the repository**, so it cannot be reproduced and no original round-3
survivor is claimed killed here (see S2). The list below covers the guards added or hardened in the round-11 closure. It is a
hand-chosen mutant set, not an automated mutation-testing run over the whole code base.

## Killed mutants

| Id | Module | Mutation | Killed by (probe) |
|---|---|---|---|
| M01-claim-gate-skips-high-risk | plan_lifecycle | claim gate ignores high-risk tasks | `validate_plan` reports an unverified index claim on a high-risk task |
| M02-require-run-default-off | plan_lifecycle | `ApprovalAuthority` default `require_run` False | default authority requires a signed reviewer-run record |
| M03-routing-budget-unusable-not-blocked | plan_lifecycle | missing routing budget becomes OK | missing/unusable routing budget fails closed (BLOCKED) |
| M04-budget-boundary-off-by-one | plan_lifecycle | `est > bud` becomes `est >= bud` | estimate equal to budget is not BLOCKED; one over is |
| M05-source-gate-only-critical | context_policy | source gate required only for critical | high-risk unverified claim is BLOCKED |
| M06-switch-record-pair-unchecked | context_policy | switch record pair not compared | a record approving a->c does not authorise a->b |
| M07-budget-denies-exact-spend | engineering.runtime_budget | `>` becomes `>=` | spending exactly the remaining amount is ALLOWED |
| M08-budget-allows-undeclared-key | engineering.runtime_budget | undeclared limit key not denied | charge on an undeclared key is DENIED |
| M09-brief-ignores-parent-cap | engineering.dispatch | parent budget cap unchecked | child brief above parent limit is refused |
| M10-brief-accepts-unresolved-ref | engineering.dispatch | unresolved evidence ref accepted | `build_brief` refuses an unresolvable ref |
| M11-exactness-ignores-occurrence-count | context_policy | count-aware check becomes presence check | one altered occurrence of a repeated probe is detected |
| M12-severity-probe-removed | observability.compression | severity probe pattern disabled | `[CRITICAL]` is an extracted probe |
| M13-write-through-link-allowed | artifacts.paths | link/junction refusal removed | writing through a link or junction is refused |

## Justified survivors (not claimed killed on this machine)

### S1-file-symlink-test-skips-on-windows

`tests/test_artifacts_core.py::test_write_atomic_refuses_link_target` creates a FILE symlink. Windows without the symlink
privilege cannot create one, so the test **skips on Windows** and is meaningful only on **Linux** (Linux-only note). Linux CI is
not available in this environment (B6, external). The guard it exercises is the single `is_link_or_junction(path)` refusal in
`write_atomic`; the Windows-reachable equivalent is
`tests/test_round11_mutants.py::test_link_target_refused_via_junction_or_symlink_equivalent_of_the_file_symlink_test` (an NTFS
junction / directory symlink is a reparse point and takes the same branch). Mutant M13 removes that branch and is killed by the
equivalent test on Windows. What stays unverified here: that a FILE symlink specifically is refused (same branch, different
object type) until the Linux job runs.

### S2-round-3-q2-q4-list-not-recoverable

The round-3 independent QA survivor list for Q2-Q4 is not in the repository, git history or the review records, so each survivor
cannot be killed or justified individually. Mutants already named in the docstrings of `tests/test_qa_mutation_kills.py` remain
the only round-3 mutants claimed killed. Recovering the list requires the original reviewer's output (external).

| M14-probe-matches-inside-longer-token | context_policy | token-boundary guard removed (a probe is found inside a longer value) | a probed value extended by a digit or suffix is detected |
