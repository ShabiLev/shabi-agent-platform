# External Capability Intake Policy

## Rules
- Upstream agents, skills, plugins and tools are intelligence sources, not installs. Discover, verify license, classify, compare with the registry, then create a candidate proposal; nothing is auto-installed, auto-promoted or bulk-imported.
- Every candidate gets an intake report (`shabi intake <id>`); promotion beyond EXPERIMENTAL requires a pinned tested version, recorded fingerprint, verification_status VERIFIED, and independent review.
- Non-commercial or unknown licenses block corporate use (tier BLOCKED / DENY). Third-party notices are preserved when content is adapted.
- Prefer extending an existing Shabi capability over adding a new agent; a new agent needs a distinct responsibility.

## Rationale
Capability sprawl and unreviewed upstream content are supply-chain and prompt-injection risks.

## Exceptions
None; the pace of adoption never overrides the independent-review gate.
