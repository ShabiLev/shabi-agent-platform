# Codebase Memory: health, version, uninstall and rollback (P2-8.1-02)

Companion to `codebase-memory.md` (facts) for the PILOT_CANDIDATE `codebase-memory-mcp` v0.12.1. Everything here is derived from the recorded intake facts; no command below was executed against a live install (live verification is BLOCKED_EXTERNAL B1, see `../BLOCKED_EXTERNAL.md`).

## Health and version
- Version: `codebase-memory-mcp --version` (`tools/codebase-memory.yaml` declares no `version.command`/`probe` block yet, so today doctor reports `UNDETERMINED: no declared version.command`; add `version: {command: [codebase-memory-mcp, --version], regex: 'v(\d+\.\d+\.\d+)'}` and `probe: {version: [--version]}` at pilot time. The probe runs only through the Tool Broker execution gate, i.e. only when the project explicitly enables the tool and it is not BLOCKED/STALE). `shabi doctor` resolves it with `tool_runtime.resolve_installed_version`, which reports `DETERMINED` with the parsed `x.y.z` or `UNDETERMINED` with a reason; output it cannot parse is never guessed. The parser is tested on a recorded sample (`tests/test_codebase_memory_health.py`, fixture `tests/fixtures/codebase-memory/`); the fixture is a sample, not a live capture.
- Health: the MCP server is stdio; "healthy" means the pinned binary starts, answers the version probe, and the graph cache directory (`CBM_CACHE_DIR`, kept outside the repository) is writable. The optional UI binds 127.0.0.1:9749 and must stay unexposed. Pinned expectation: v0.12.1, zip sha256 `4e4e0f16b45233af5c757a1fcbe3c3b16e9056375b1fbe2ce020b6de75dedcc0` (windows-amd64), checked with `shabi`'s intake digest verification (`intake.verify_artifact_digest`) against the downloaded zip before first use.
- Version drift: any version other than the pinned one is reported by doctor as drift; never auto-update.

## Uninstall (manual install only)
1. Stop the process and any background coordination daemon (`codebase-memory-mcp` processes; the optional UI on 127.0.0.1:9749).
2. Remove the MCP server entry for it from the agent client configuration that you added by hand (the installer is never used, so no hooks or skills were written).
3. Delete the unzipped binary directory.
4. Delete the cache directory named by `CBM_CACHE_DIR` (graph database) and any opt-in `.codebase-memory/graph.db.zst` snapshot in a repository.
5. Disable it in the project: set `tools: {codebase-memory: false}` in `.shabi/project.yaml` (or remove the key).
Expected end state: no `codebase-memory-mcp` process, no binary directory, no cache directory, no client config entry. Whether a real uninstall leaves no processes or files is NOT_VERIFIED (B1).

## Rollback
- To a previous pin: stop the process, replace the binary directory with the previously pinned, digest-verified zip, and restore the previous cache or delete it (the graph is derived data and is rebuilt by indexing). Update the pinned version in the intake record first; never roll forward or back by auto-update.
- Platform-level rollback: disable the tool in `.shabi/project.yaml`; the Tool Broker then refuses it and nothing else depends on it (`required_by_default: false`).

## What is NOT verified
No live install, no real `--version` output, no real uninstall run, no cosign bundle verification, no Windows isolation test. All are B1.
