# axe-core intake (P1-L-10 accessibility)

Vendored for TEST-TIME accessibility checks only (`tests/browser`). It is never imported by the package, never shipped in the wheel, and
**never loaded from a CDN at runtime**; the real-Chromium tests read the file from disk and inject it with a CDP `evaluate` (the page CSP is not relaxed).

| Field | Value |
|---|---|
| Package | `axe-core` (Deque Systems) |
| Pinned version | **4.14.0** (published 2026-10-05; the newer 4.14.1 from 2026-11-16 was < 2 weeks old at intake on 2026-11-28, so the freshness policy stepped back one release) |
| License | **MPL-2.0** (file-level copyleft; file vendored unmodified, see `tests/browser/vendor/LICENSE` and `NOTICE`) |
| Source | npm registry tarball `https://registry.npmjs.org/axe-core/-/axe-core-4.14.0.tgz` (read-only HTTPS GET; no install, no npm, no scripts run) |
| Registry integrity | sha1 `shasum` and `sha512` `integrity` from `https://registry.npmjs.org/axe-core/4.14.0` both matched the downloaded tarball |
| Registry `shasum` (sha1, tarball) | `a9819d3932a8198fbe935d8cbd8afcdfecbcf31d` |
| Registry `integrity` (sha512, tarball) | `sha512-9WTZxEjsZ7b13TH8JPmbV2z8CHbl80/2hm3XPEG4JgNdQLK81IBRXmSxHfMAOkSqQeRxT/0dwNDz2GOm3zzpcQ==` |
| Tarball sha256 | `2277b0a3ef47af9b52497faa3e71598e86e0a0e5e6eb295207a5657ede4709af` |
| `axe.min.js` sha256 | `20c09fe157a8a34a30e241aaa1fcdade657734f08ab379ecfbeb7d45cc46e878` (652140 bytes, extracted from `package/axe.min.js`) |
| `LICENSE` sha256 | `af175b9d96ee93c21a036152e1b905b0b95304d4ae8c2c921c7609100ba8df7e` (from `package/LICENSE`) |
| `LICENSE-3RD-PARTY.txt` sha256 | `4f8563870d0fca38bbc3e00b6f670cb7fa9f380ba9f26a7f7d1184a6b18b1653` |
| Files in repo | `tests/browser/vendor/axe.min.js`, `LICENSE`, `LICENSE-3RD-PARTY.txt`, `NOTICE` |

## Verification

- `tests/browser/conftest.py::axe_source()` asserts the file sha256 on every use; `test_vendored_axe_is_the_pinned_version_and_unmodified` checks the pin, header version, license and notice.
- Zero `serious`/`critical` violations are asserted in real Chromium for Mission Control (light + dark, en + he, task detail with dependency graph; catalog panel; demo mode) and for generated HTML artifacts (report en/he, dashboard; light + dark).
- `test_axe_detects_violations_on_a_known_bad_page` proves the run is not vacuous.
- Real violation found and fixed: `label-content-name-mismatch` (serious) on the dependency-graph nodes in `mission_control/static/app.js`
  (accessible name did not contain the visible text; now `"<id> <state> <title>"` with the visible text matching).
- Re-vendoring: download the new tarball, verify registry `integrity`, replace the four files, update `AXE_VERSION`/`AXE_SHA256` in `tests/browser/conftest.py` AND the `axe.min.js sha256` / registry `shasum` / `integrity` rows of this table (a PR must change both records; `tests/test_browser_unit.py::test_vendored_axe_matches_the_pin_used_by_the_browser_suite` asserts they agree and that the registry digests are well-formed).

## Not claimed

axe-core covers a subset of WCAG; automated tools find roughly a third of issues. This is not a WCAG conformance claim and does not replace manual screen-reader testing.
