# Sanitized benchmark fixtures (synthetic)

Tiny synthetic repositories for the codebase-intelligence benchmark shapes `legacy-csharp`, `react-typescript` and
`python-api` (the fourth shape, `shabi-platform`, is this repository). They contain no proprietary source, no real
names, hosts or credentials. Results measured on them remain NOT_VERIFIED until a live benchmark runs (see manifest.yaml).

## Additional synthetic families (P1-B-04)

`sql-reports` (T-SQL), `mongo-exports` (Mongo pipeline/export), `android-mobile` (Kotlin + manifest) and `business-artifact` (summary document)
complete the seven families (python, TypeScript/React, legacy C#, SQL, Mongo, mobile, business/artifact). `tests/test_benchmark_fixtures.py` loads all seven.
