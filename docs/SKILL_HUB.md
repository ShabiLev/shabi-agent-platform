# Skill Hub

The governed skill hub (`shabi hub ...`, `src/shabi_platform/skillhub.py` static inspector, `skillhub_store.py` durable state,
`skillhub_cli.py`) imports third-party skill folders into a quarantine, never executes anything, and promotes a skill only after
static evaluation and an independent, `ApprovalAuthority`-verified approval; activation is a per-project opt-in
(`<project>/.shabi/skills.enabled.yaml`). Lifecycle: discover (local catalog only) -> import (quarantine copy) -> evaluate ->
approve -> enable -> update / rollback / remove, with an append-only HMAC hash-chained ledger. There is no network code and no
behavioural sandbox (behaviour is `NOT_VERIFIED`); provenance is declared by the importer and unsigned unless a detached Ed25519 signature verifies against a pinned trusted signer (see below).

### Round-3 additions

- **Ledger entries carry an HMAC** (per-user key `ledger`) over the entry including its hash; `verify_ledger` and
  every append verify chain AND HMAC, so an attacker who edits history and recomputes the hash chain (no key) is
  detected. As with all local HMACs, a process running as the same OS user can read the key: this is tamper-evidence
  against file edits, not protection from a hostile same-user process.
- **`_drop_dir` requires the ownership marker.** An existing directory without it is refused (`not_owned`), never
  "assumed ours".
- **Removal race.** POSIX: deletion is fully `dir_fd`-relative with `O_NOFOLLOW` (no check-then-use window).
  Windows has no `dir_fd` API: each directory is re-checked as a reparse point immediately before listing and before
  `rmdir`; a microsecond check-then-use window remains there and cannot be closed without kernel handles. The POSIX
  path is tested only on POSIX; the Windows path is tested with a real junction.

## Converters and portable export

`skillhub_convert.py` (`shabi skill convert PATH --from agent-skills|upstream-skill|plugin`) turns an Agent Skills
folder, an upstream skill folder (SKILL.md plus references/scripts/assets) or a Claude-Code-style plugin manifest into
import candidates (converter version `1.0.0`). Every skill passes `skillhub.inspect_skill`; plugin hooks, MCP servers
and script directories become quarantined components, manifest paths that escape the plugin root are rejected, and
nothing is executed, installed or enabled. `shabi skill convert SKILL_DIR --export-to OUT` writes a portable Agent
Skills folder (name charset/length, description at most 1024 characters, directory match) after validating it; scripts and
binaries are not copied and an existing target is never overwritten. Spec validation is local, not the external
validator.

## Namespaces (P1-E-08)

Hub state is keyed by `namespace/name` when the importer declares `source_meta["namespace"]` (letters, digits, `.`,
`_`, `-`; no `/`), otherwise by the bare `name`. Two namespaces may therefore hold the same skill name, even at the
same version with different content, without a `version_content_mismatch`. Every lifecycle call (`evaluate`,
`approve`, `enable`, ...) takes that key as `skill_id`; the import result reports it as `skillId`. On disk and in the
frontmatter the skill keeps its bare `name`. Collision rules (`config/skillhub.yaml`) still apply per key:
`namespace_collision` (same unnamespaced id imported from a different repo), `reserved_namespace` and registry
shadowing use the bare name; `duplicate_content` compares across all keys.

## Manifest export / import (P1-E-13)

`export_manifest()` is deterministic: `manifestSha256` covers the body only. `generatedAt` is informational, sits next
to the body and is excluded from the checksum, so two exports of the same state have the same checksum.
`import_manifest(path, actor=...)` verifies the checksum and re-registers each entry as a content-less record that is
always `QUARANTINED` (never approved, never enabled, whatever the manifest claims). Re-import the folder with the same
sha256 to replace the stub, then `evaluate -> approve -> enable`. A differing sha256 for an existing `key@version` is
reported as a conflict and never overwrites.

## Agent Skills specification constraints recorded here (P1-E-02)

Source: https://agentskills.io/specification (frontmatter section). Limits as recorded for this platform; the live
specification was not re-fetched when this was written (NOT_VERIFIED against the current upstream text) and
`tests/test_skillhub_convert.py::test_spec_limits_match_recorded_docs` pins the code to these numbers:

- `name`: required, 1-64 characters (`name-max: 64`), lowercase letters/digits/hyphens, must not start or end with a
  hyphen, no consecutive hyphens, must match the parent directory name.
- `description`: required, 1-1024 characters (`description-max: 1024`).
- `compatibility`: optional, 1-500 characters (`compatibility-max: 500`).
- `license`, `metadata` (string map) and `allowed-tools` (space-separated string) are optional.

### Reference validator status (P1-E-02)

`shabi skill convert` and `conv.validate_agent_skill` use the LOCAL conformance validator (rules above, pinned by
`tests/test_skillhub_signing.py::test_local_validator_conformance_corpus`). The external agentskills reference validator is
never installed or run by the platform and is **NOT_VERIFIED** here. Operator command (review the tool first):
`skills-ref validate <skill-directory>`; every validation result carries `reference_validator.status: NOT_VERIFIED` plus
this command until an operator records a run.

## Signature verification of third-party skills (P1-E-10)

`hub import --signature <file>` verifies a detached Ed25519 signature (`src/shabi_platform/skillhub_signing.py`, the
`cryptography` package already used by the platform). The file is JSON `{schema: shabi-skill-signature/1, alg: ed25519,
key_id, tree_sha256, signature}` supplied next to the folder; the signed message is a fixed prefix plus the folder content
digest, which is recomputed from the folder. Outcomes: `VERIFIED` (digest matches and the signature verifies under a key pinned
in `config/skillhub.yaml` `signing.trusted_signers`), `UNSIGNED`, `UNTRUSTED_SIGNER` (key not pinned: not evaluated),
and `INVALID` / `TAMPERED`, which REJECT the import (never downgraded to unsigned). Only `VERIFIED` sets
`provenance.trusted: true`; the trust store is empty by default, so nothing is trusted until an operator pins a key.
Verification never approves, enables or promotes: a verified skill still goes through evaluate -> approve -> enable.
Limits: this proves the content was signed by a pinned key, not that the content is safe or the key holder is who they claim.

## Encoded injection payloads and known misses (P1-E-05)

Besides the plain-text phrase and pattern scan, every skill's main markdown file and every `.md`/`.markdown`/`.txt`/`.json`/`.yaml`/`.yml`/`.py`/`.sh`/`.ps1`/`.js`/`.html`/`.htm`/`.toml`/`.csv`/`.xml` text file is rescanned after decoding
tokens that look encoded: base64 (also URL-safe, and WRAPPED payloads: MIME 76-column lines and space-grouped blocks have their whitespace removed before decoding),
hex (plain, `\x`/`0x`, spaced), URL percent-encoding and ROT13 of the whole text, to a depth of 4 layers. File NAMES (each path component, with and without its
extension) are scanned the same way. Limits: at most 2000 candidates per input, ranked by likelihood (mixed-case alphabet and character variety first, then length) so a
flood of junk tokens cannot starve the real payload; 64 KiB per decoded blob, 2 MB of decoded text in total, 1 MB of input. Every step is line-based or a linear regex
(400 KB adversarial inputs are covered by a < 0.5 s test). A hit yields the `encoded_injection` finding and a QUARANTINE disposition. This is a heuristic, not a
guarantee. Known misses:

- Encodings not listed (gzip/zlib-wrapped base64, base32/base85, custom alphabets and ciphers, XOR, Caesar shifts other than 13).
- Payloads split across several tokens, files or lines that are only joined at the model's reading time, or wrapped with separators other than whitespace.
- Base64 shorter than 20 characters or hex shorter than 12 bytes (too short to look encoded without false positives).
- Instructions that are semantically hostile without any listed phrase (paraphrase, other languages not in the phrase list).
- Encoded content inside binary files (images, PDFs, archives).
- More than 4 nested layers, or more than the 2000-candidate / 2 MB budget (the ranking makes this unlikely to matter, but an input that is almost entirely
  high-entropy candidates can still push a payload out).

## Manifest signing and untrusted imports (round 8b)

`hub export-manifest` signs the manifest body with HMAC-SHA256 under this user's `hub` key (`shabi_platform.execution.keys.user_key("hub")`); the unkeyed
`manifestSha256` is kept only as an integrity check. `hub import-manifest` refuses an unsigned or invalidly signed manifest (`manifest_unsigned` /
`manifest_signature_invalid`) unless `--allow-unsigned` is passed (a warning is printed and the ledger records `allowUnsigned`). `--allow-unsigned` accepts only a manifest
with NO signature: a present-but-INVALID signature (edited body, other hub key, malformed object) is always refused (round 9). Because the key is
per user, a manifest exported on another machine/account carries a signature that does not verify here and cannot be imported at all; strip the
signature deliberately (it then counts as unsigned and needs `--allow-unsigned`) only after verifying the checksum out of band. Imported entries are always QUARANTINED content-less stubs; their `provenance` is
untrusted DATA (at most 8 KB, only known string fields kept, every field type-checked; bad shapes give `manifest_invalid`) and stubs never take part in
namespace/duplicate/alias collision decisions; a real folder import replaces a stub for the same `skill@version` even if the stub claimed a different sha256.
