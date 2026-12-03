# Intake report: tokview

- Name: tokview (PyPI token-viewer)
- Retrieved: 2026-11-28
- Disposition: **DEFERRED**
- Trust tier / verification_status in tools/tokview.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/chopratejas/tokview
- URL status: TRANSFERRED/RENAMED: headroomlabs-ai/tokview (PR3 claim) redirects to chopratejas/tokview (same repo; owner differs from the headroomlabs-ai org). Recorded; common ownership not assumed.
- Current stable version: v0.0.7 (PyPI token-viewer 0.0.7; command `tokview`)
- Release date: 2026-06-01
- Commit/tag SHA: 50f891e97f104600a4773ff5f1deb7018cfc0ba9 (tag v0.0.7)
- Maintenance: Low: 80 stars, alpha v0.0.x, last push 2026-09-30, last release 2026-06-01.

## License
- SPDX: MIT (registry restriction field: none)
- Notes: MIT (GitHub + PyPI). NOTICES.md present.

## Integrity (how a pinned install would be verified)
PyPI sha256 wheel 1156266a4b8b7c80b666227b798b40347950e13cd9e6cf973d9ad7fd4e1b207a, sdist fe480ba8896adbafc276349334e65b1ead48ddf9c135c4657ed50054d6f43e41 (as returned by PyPI JSON).

## Install, network, telemetry, persistence
- Install: `uv tool install token-viewer` / pipx. Depends on LiteLLM as proxy engine, soft-pinned within 1.x (pyproject): inherits LiteLLM supply-chain/advisory exposure.
- Network: Local proxy 127.0.0.1:4000 and dashboard 127.0.0.1:3000 (default bind); forwards provider API keys from env, never persists them.
- Telemetry: None (README: no account, cloud service, or telemetry).
- Persistence: ~/.tokview/db.sqlite accounting metadata; prompt/response capture off by default.
- MCP transport/auth: Not an MCP server (HTTP proxy).
- Data egress: Forwards traffic to configured providers only.
- Read/write powers: Reads proxied traffic metadata; writes local sqlite.
- Windows: NOT_VERIFIED

## Security advisories / supply chain
- None published for tokview itself; transitive: see litellm intake (many 2026 advisories)

## Disposition
**DEFERRED**

Conditions / notes:
- Re-evaluate after LiteLLM intake and a >=0.1 release; if piloted, require LiteLLM pinned with hashes and localhost bind
- Do not depend on it for token observability until platform-native accounting (spec s10) is shown insufficient

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Windows support
- Which LiteLLM version a fresh install resolves to

## Evidence (retrieved 2026-11-28)
- https://github.com/chopratejas/tokview
- https://pypi.org/project/token-viewer/0.0.7/
- https://github.com/chopratejas/tokview/blob/main/README.md
- https://github.com/chopratejas/tokview/blob/main/pyproject.toml
