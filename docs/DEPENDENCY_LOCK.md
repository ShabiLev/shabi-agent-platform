# Dependency lock for the deterministic CI jobs (P2-44-01)

The `test`, `clean-install` and `browser` jobs install only from `requirements/ci-lock.txt`: every package an exact version with the sha256 of
every published file of that release (all wheels and the sdist), so one lock serves Linux and Windows on Python 3.12. The jobs run
`pip install pip==26.3`, then `pip install --require-hashes -r requirements/ci-lock.txt`, then `pip install --no-deps --no-build-isolation -e .`
(setuptools and wheel are in the lock, so no build backend is fetched unpinned). Nothing uses `--upgrade` or an unpinned extra.
`pyproject.toml` keeps its compatible ranges for users; the lock is the CI-reproducibility layer, and a test asserts it covers every declared
dependency and agrees with every exact pin.

Verified: a real `pip install --require-hashes` of the lock into a fresh Windows virtualenv (Python 3.13) succeeded, `pip check` was clean and
`shabi audit` passed. Linux and Python 3.12 are verified only by the hosted run. The versions are those hosted run 46597054620 resolved on
ubuntu-latest and windows-latest; setuptools and wheel were added by hand for the build step and upgraded after the 2026-12-01 audit (below).

Vulnerability status (assessed 2026-12-01, `pip-audit 2.10.1` against the public PyPI/OSV advisory data, `-r requirements/ci-lock.txt --require-hashes`):
the first run found **4 known vulnerabilities in 2 packages**, all in build-only tooling: setuptools 80.9.0 (PYSEC-2026-3447 / CVE-2026-59890, fixed in 83.0.0;
GHSA-xmj3-9gf7-h52w, fixed in 84.1.0) and wheel 0.45.1 (CVE-2026-24049, fixed in 0.46.2). None is a runtime dependency of the shipped package (runtime:
PyYAML, jsonschema, cryptography had no findings). The lock was upgraded to **setuptools 84.1.0 and wheel 0.46.2** by the procedure below; the re-run reports
**no known vulnerabilities in 37 pinned packages**, and a hash-pinned install into a fresh virtualenv, `pip check` and `shabi audit` pass. Limits: this
reflects the advisory databases on that date only, covers the Python 3.12 CI lock rather than every version a user may resolve, and says nothing about
unknown vulnerabilities. The audit is repeated by the manual `optional-pilot-network-checks` job; re-run it before any release.

Upgrade procedure: edit the version in `requirements/ci-lock.in` (and `pyproject.toml` if an exact pin changes) -> `python scripts/ci_lock.py`
(reads public PyPI metadata, sends no project data) -> review the diff -> `python scripts/ci_lock.py --check` -> push and read the hosted run.
Only the `clean-install` test itself still resolves dependencies freshly: that is its purpose (a user's first install).
