# Test layers and where each is covered (P1-R-01)

Mapping of the required test layers to files in this repository. A layer with no dedicated test is stated as such: it is
**NOT_VERIFIED**, not silently counted. "Local" means a recorded run on the Windows 11 validation host; hosted CI (Linux and
Windows matrix) is blocked by billing (B6) and has produced no result for the current head.

| Layer | Covered by | Status |
|---|---|---|
| Static / schema / validation | `shabi audit`, `shabi validate`, `tests/test_schema.py`, `tests/test_validation_negative.py`, `tests/test_registry.py` | covered; lint/type checking is **NOT_VERIFIED** (no ruff/mypy gate is configured) |
| Unit | most of `tests/test_*.py` (e.g. `test_governance.py`, `test_redaction.py`, `test_intake.py`) | covered |
| Integration | `tests/test_execution_e2e.py`, `test_verification.py`, `test_cli.py`, `test_cli_v040.py` | covered locally |
| Contract | `tests/test_commands.py`, `test_docs_consistency.py`, `test_docs_feature_claims.py`, generated-artifact diff in CI | covered |
| E2E / browser | `tests/browser/` (Mission Control on chromium/firefox/webkit, artifact render), `tests/test_browser_evidence_gate.py` | passes locally; hosted matrix NOT_VERIFIED (B6) |
| Accessibility | DOM rule set in `src/shabi_platform/browser/a11y.py` plus vendored axe-core run in `tests/browser/` | covered for Mission Control; not a screen-reader or keyboard audit |
| Migration | `tests/test_w3_onboarding.py`, `tests/test_initdetect.py` (manifest migration, `shabi migrate`) | covered |
| Concurrency | `tests/test_lock_release.py`, `tests/test_runtime_state.py`, `tests/test_round8_mc_server.py`, `tests/test_execution_round4.py` | covered locally |
| Data integrity | `tests/test_evidence_refs.py`, `test_round9_evidence_plan.py`, `test_artifact_pdf_integrity.py`, `test_ledger_*` | covered |
| Security | `tests/test_security_scan.py`, `test_round6_review.py`, `test_round8_scanner.py`, `test_round9_*`, `test_execution_security.py`, `test_qa_mutation_kills.py` | covered; no independent penetration test |
| Performance | `tests/browser/test_mission_control_browser.py` records 10k-event metrics into `evidence/mission-control-browser.json`; `tests/test_w4b_budget_bench.py` | measured, not budgeted: there are no regression thresholds, so a performance **gate** is NOT_VERIFIED |
| Packaging | `tests/test_clean_install.py` (wheel to fresh venv to CLI to uninstall), `tests/test_packaging_hygiene.py` | covered on Windows (`evidence/clean-install-windows.json`); Linux NOT_VERIFIED (B6) |
| CLI / docs examples | `tests/test_docs_consistency.py` (module map, command reference, README overview) | covered |
| Windows / Linux | all of the above run locally on Windows; the CI matrix covers both | Windows local only; Linux NOT_VERIFIED (B6) |
| Native pilot | `tests/native/`, `shabi native-verify` | `PARTIAL_CONFIG_ONLY`; no live session (B2) |
| Intake | `tests/test_intake.py`, `tests/test_superpowers_dispositions.py`, `docs/release/v0.4.0/intake/` | covered offline; no live pinned tool run (B1) |

Baseline for comparison: `evidence/baseline-pre-change.json` (the full suite at the pre-change SHA, measured by `scripts/record_baseline.py`).

## Specification section 38 layers (P2-38-01)

The 21 layers of the specification's test-layer list, each mapped to named test files. `tests/test_docs_consistency.py` is not
used for this table; `tests/test_governance.py::test_spec38_layer_table_names_existing_test_files` asserts that every named file exists.
Windows and Linux are execution environments rather than test files: the Windows row names the tests with Windows-specific behaviour,
and the Linux row is NOT_VERIFIED until hosted CI runs (B6).

| # | Layer | Named test files |
|---|---|---|
| 1 | Schema | `tests/test_schema.py` |
| 2 | Registry integrity | `tests/test_registry.py`, `tests/test_config_driven.py` |
| 3 | Negative validation | `tests/test_validation_negative.py` |
| 4 | Routing matrix | `tests/test_routing_matrix.py`, `tests/test_codebase_routing.py` |
| 5 | Migration | `tests/test_w3_onboarding.py`, `tests/test_initdetect.py` |
| 6 | Tool broker | `tests/test_governance.py`, `tests/test_round9_tools_hub.py` |
| 7 | Trust | `tests/test_execution_trust_model.py`, `tests/test_plan_approvals.py` |
| 8 | Permission boundary | `tests/test_execution_boundary.py`, `tests/test_hooks.py` |
| 9 | Data classification | `tests/test_round9_egress.py`, `tests/test_artifact_egress.py` |
| 10 | Provider | `tests/test_execution_cli.py`, `tests/test_round7_model_policy.py` |
| 11 | Precedence | `tests/test_governance.py` (context precedence), `tests/test_runtime_state.py` |
| 12 | Compression bypass | `tests/test_compression_probe_corpus.py`, `tests/test_w4b_compression.py` |
| 13 | Scanner | `tests/test_security_scan.py`, `tests/test_round8_scanner.py`, `tests/test_round9_scanner.py` |
| 14 | Supply chain | `tests/test_governance.py` (pinned/prohibited versions), `tests/test_skillhub_store.py` (integrity), `tests/test_sbom.py` |
| 15 | Drift | `tests/test_governance.py` (fingerprint drift), `tests/test_baseline_truth.py` |
| 16 | Benchmark harness | `tests/test_benchmark.py`, `tests/test_round6b_benchmark_ledger.py` |
| 17 | CLI | `tests/test_cli.py`, `tests/test_cli_v040.py` |
| 18 | Adapter generation | `tests/test_adapters.py`, `tests/test_commands.py` |
| 19 | Windows | `tests/test_adversarial_closure.py` (spaces in paths), `tests/test_execution_security.py` (Job Objects), `tests/test_engineering_worktrees.py` |
| 20 | Linux | NOT_VERIFIED locally; hosted CI blocked (B6). The same files run unchanged on Linux. |
| 21 | Regression | `tests/test_qa_mutation_kills.py`, `tests/test_w0_closure.py`, `tests/test_w1_review_followups.py`, `tests/test_w4_closure_governance.py` |
