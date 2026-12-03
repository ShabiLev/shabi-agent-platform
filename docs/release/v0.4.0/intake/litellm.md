# Intake report: litellm

- Name: LiteLLM
- Retrieved: 2026-11-28
- Disposition: **BLOCKED**
- Trust tier / verification_status in tools/litellm.yaml: unchanged by this intake (verification_status stays NOT_VERIFIED until our own pinned test).

## Identity and source
- Source repository: https://github.com/BerriAI/litellm
- URL status: exists (matches claim)
- Current stable version: v1.111.0 (PyPI litellm 1.111.0; Rust-core wheels)
- Release date: 2026-11-25
- Commit/tag SHA: e3370c9d6152cc4407a55e06c101e3c7dd4168ab (tag v1.111.0)
- Maintenance: Extremely active (daily pushes, 64k stars); very high advisory cadence on the proxy component.

## License
- SPDX: MIT (registry restriction field: none)
- Notes: Root LICENSE: MIT for everything EXCEPT litellm/enterprise/, which is under litellm/enterprise/LICENSE (commercial/source-available). GitHub reports NOASSERTION because of this split. The directory litellm/enterprise exists in the repo. Do not use or copy enterprise/ content without a commercial licence. Registry value 'MIT' applies to non-enterprise code only.

## Integrity (how a pinned install would be verified)
PyPI sha256 present for each file (e.g. 1.82.6 wheel 164a3ef3e19f309e..., 1.111.0 cp310-abi3 macosx x86_64 715d457d60248b78...). Official docs: Docker images from v1.83.0-nightly are cosign-signed (cosign.pub pinned to commit 0112e53046018d726492c814b3644b7d376029d0); 'Verified safe versions' sha256 tables are published for v1.78.0-v1.82.6. Pin by hash; never floating latest.

## Install, network, telemetry, persistence
- Install: PyPI SDK / proxy Docker image (ghcr.io/berriai/litellm; the official image pins deps in requirements.txt).
- Network: Calls many external LLM providers; proxy server with admin UI, keys, typically Postgres.
- Telemetry: NOT_VERIFIED (README grep found no statement; proxy has configurable callbacks/logging integrations).
- Persistence: Proxy: DB for keys/spend/logs; SDK: none.
- MCP transport/auth: Has MCP gateway/client features (stdio client example); gateway transport/auth NOT_VERIFIED.
- Data egress: By design: prompts + provider credentials go to configured providers.
- Read/write powers: Holds provider API keys and forwards all prompts: highest-sensitivity position.
- Windows: NOT_VERIFIED (Rust-core wheel availability for Windows not checked)

## Security advisories / supply chain
- SUPPLY-CHAIN INCIDENT 2026-03-24: PyPI releases 1.82.7 and 1.82.8 were malicious (credential stealer; 1.82.7 payload in proxy_server.py, 1.82.8 also litellm_init.pth). Live from 10:39 UTC for ~40 min before PyPI quarantine (official post uses 10:39-16:00 UTC as the exposure window). PyPI-only: the official ghcr.io/berriai/litellm image and GitHub source installs were NOT affected; Docker images built with unpinned pip in the window WERE. Per vendor/third-party reports the attacker (TeamPCP) obtained a PyPI publish token via a prior Trivy CI compromise. Vendor audited v1.78.0-v1.82.6 as clean; v1.83.0 was the first release from CI/CD v2. Verified 2026-11-28: PyPI JSON lists NO files for 1.82.7, 1.82.8 or 1.82.9 (removed). Exfil indicators: models.litellm[.]cloud, checkmarx[.]zone.
- 2026 GHSAs (first 12 returned by API): critical GHSA-w4c7-34wj-hqm8 unauthenticated file read leaks master key on Enterprise proxy (fixed 1.103.10/1.104.8/1.105.6/1.106.5); critical GHSA-7hp6-4w63-5g45 privilege escalation to proxy admin via salt key reuse (fixed 1.100.4+); high GHSA-m8fp-3f3g-j5p7 deployment poisoning via client api_base (<1.103.0); high GHSA-2rwg-2wh4-7c4f secret exfiltration via Azure Entra params (fixed 1.106.9/1.108.6/1.109.1/1.110.0-rc.2); plus medium/low (SSRF, plaintext passwords, tenant data reads). v1.111.0 is above the fixed versions shown, but the list is truncated and must be re-pulled at pilot time.

## Disposition
**BLOCKED**

Blockers:
- Policy: corporate profile denies (tools/litellm.yaml corporate-blocked); only an isolated private-lab pilot is conceivable
- March 2026 PyPI supply-chain compromise (1.82.7/1.82.8) and 2026 critical proxy advisories require hash-pinned, signature-verified install and no public proxy binding
- No isolation runtime yet to hold provider credentials safely
- enterprise/ directory licensing must be excluded

Conditions / notes:
- Hash-pinned (PyPI sha256 / cosign-verified image digest), version >=1.111.0, never 1.82.7/1.82.8, never floating latest
- Re-pull advisory list at pilot time
- Unblock = private lab only, localhost bind, no enterprise features

## Benchmark / own test
NOT_VERIFIED: no live pinned run recorded (research-only intake).

## NOT_VERIFIED items
- Telemetry defaults
- MCP gateway auth
- Windows wheel availability
- Advisory list beyond the first 12 returned

## Evidence (retrieved 2026-11-28)
- https://github.com/BerriAI/litellm
- https://docs.litellm.ai/blog/security-update-march-2026
- https://github.com/BerriAI/litellm/security/advisories
- https://pypi.org/pypi/litellm/json
- https://github.com/BerriAI/litellm/blob/main/LICENSE
- https://github.com/BerriAI/litellm/issues/24518
- https://research.jfrog.com/post/litellm-compromised-teampcp/
