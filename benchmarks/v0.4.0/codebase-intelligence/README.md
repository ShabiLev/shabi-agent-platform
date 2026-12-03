<!-- Provenance: ported from PR #3 commit 5178351 (benchmarks/v0.4.0/README.md) plus the benchmark paragraph of docs/TOKEN_EFFICIENCY.md. -->
# v0.4.0 codebase-intelligence benchmark

Run every variant against the same commit, task wording, acceptance criteria and evidence
rules. Corporate repositories are referenced only by a local ignored manifest; their
source and raw outputs are not committed. Store one JSON record per task/variant and
validate with shabi_platform.benchmark.compare.

BASELINE uses normal repository search/read. CBM and SERENA are live pinned pilots.
ROUTED lets the Tool Broker choose one provider. GRAFT is optional and public/synthetic
only. Missing provider token metrics remain null; estimates must be labelled.

This repository contains the harness and task matrix, not fabricated results. Current
results are NOT VERIFIED because no pinned live providers or Windows workstation were
available in the release environment.

The record contract covers legacy C#, React/TypeScript, Python API/automation and this platform.
Variants are BASELINE, CBM, SERENA, ROUTED and optional GRAFT. Adoption cannot regress correctness
or accept unsupported high-risk claims; token or tool-call reduction alone is insufficient.
Compare with `shabi_platform.benchmark_ab.compare`. Live Codebase Memory, Serena, Headroom and
Windows results are NOT VERIFIED until pinned isolated pilots run on the real workstation profile.
