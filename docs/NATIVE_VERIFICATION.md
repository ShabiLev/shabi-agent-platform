# Native harness verification: what counts

A harness is **VERIFIED** only through a live record that `src/shabi_platform/native_live.py` verifies from first principles. A hand-written
`tests/native/<harness>/evidence.yaml` with `result: PASS` is self-attestation and is **rejected** (`shabi harness-matrix` reports why).

| Level | Meaning |
|---|---|
| `VERIFIED` | a complete live record with a valid platform signature AND an Ed25519 review signature from a reviewer key the owner pinned in `config/native-reviewers.yaml`, whose reviewer is not the recorded executor |
| `LIVE_RECORDED_UNREVIEWED` | complete and internally consistent, platform-signed, but no independent authorization. **Local tamper evidence only** (same-OS-user HMAC key). Counts for nothing |
| `INVALID` | unsigned, forged, altered, replayed, stale, future-dated, wrong harness/version/tree, missing or altered artifacts, a result that does not follow from the recorded commands, an unconfigured scenario, or self-review |
| `NOT_VERIFIED` | no record |

A record binds: harness id, installed version, executable sha256; a fresh UUID execution id; the code-tree identity; the exact argv, exit code and
timing of every command observed by the platform's runner; sha256 of every stdout/stderr artifact (redacted before hashing); a result recomputed
from the commands and expected markers (the markers must not appear in the prompt); and a verification window (default 90 days).

Commands: `shabi native-verify --check-live [harness...]` verifies existing records. `shabi native-verify --live-run SCENARIO --executor ID
--allow-paid-model-usage <harness>` RECORDS one authorized scenario (it consumes paid model usage; it never writes `evidence.yaml` and never
produces VERIFIED). A reviewer then signs `review_message(...)` over the record hash with a private key this machine never holds.

Honest limits: the shipped reviewer pin list is empty, so nothing can be VERIFIED today; no harness has had a live run; Gemini CLI has an adapter
written from its official documentation but was never run (not installed); Cursor has no adapter because its documentation could not be read.
