# Artifact Engine and Browser Intelligence: library intake (W7)

Recorded at implementation time (2026-11-28) from the public PyPI JSON API (`https://pypi.org/pypi/<name>/<version>/json`); nothing else was installed. These are our own build/test-time libraries, installed only through the optional extras `artifacts` and `browser` in `pyproject.toml` with exact pins (no `@latest`, no ranges). The core platform imports none of them at import time and reports `NOT_AVAILABLE` when one is missing.

## Selection rationale

| Need | Chosen | Why | Rejected |
|---|---|---|---|
| DOCX | python-docx (MIT) | de-facto standard, pure Python, exposes the OOXML tree needed for RTL attributes | docx templating engines (extra attack surface) |
| XLSX write | XlsxWriter (BSD-2) | can store cached formula values, so non-recalculating viewers show correct numbers; no formula evaluation of strings | openpyxl for writing (cannot write cached values) |
| XLSX read/validate | openpyxl (MIT) | reads formulas and cached values separately | pandas (heavy, hides formulas) |
| PPTX | python-pptx (MIT) | standard, pure Python | - |
| PDF write | reportlab (BSD) | permissive license, deterministic output (`invariant`), TrueType subset embedding | fpdf2 (LGPL-3.0-only: rejected on license) |
| PDF validate | pypdf (BSD-3-Clause) | strict parser, page count, text, fonts, catalog actions | PyMuPDF (AGPL: rejected) |
| Image diff | Pillow (MIT-CMU / HPND) | needed by reportlab, python-pptx and the visual-regression comparison | - |
| XML | lxml (BSD-3-Clause) | required by python-docx/python-pptx; used with entity resolution disabled for SVG validation | - |
| Browser | playwright 1.62.0 (Apache-2.0, already pinned by W8) | existing capability; chromium revision 1234 installed locally | a new framework |

axe-core is vendored for tests only (see `axe-core.md`; the runtime scenario runner still uses its own DOM-rule subset). Not vendored and not installed: Playwright MCP (NOT_CONNECTED), LibreOffice, OpenMontage, any mermaid renderer, python-bidi (a small stdlib-only visual reordering routine is used for Hebrew PDF lines).

## Freshness policy applied

The newest releases of reportlab (5.1.2), pypdf (7.2.0), lxml (6.2.0), XlsxWriter (3.3.4) and charset-normalizer (3.5.3) were less than two weeks old at selection time. Pins deliberately step back to the newest release that was at least two weeks old (reportlab 5.1.0, pypdf 7.1.0, lxml 6.1.3, XlsxWriter 3.3.1, charset-normalizer 3.5.2). Re-evaluate when bumping.

## Pins, licenses and PyPI sha256 hashes

Pure-Python packages publish one universal wheel; compiled packages (Pillow, lxml, charset-normalizer) publish per-platform wheels, so the hashes below list the wheels for the two CI/dev targets (Linux x86_64 and Windows amd64, CPython 3.12/3.13). Licenses are taken from PyPI metadata (SPDX expression or classifier); the project license files were not re-read, so treat `license verified: metadata only`. All are permissive (MIT, BSD, HPND/MIT-CMU, PSF-2.0, Apache-2.0).

### python-docx==1.2.0
- license (PyPI metadata): MIT; classifier: MIT License
- released: 2025-06-16
- `python_docx-1.2.0-py3-none-any.whl` sha256 `3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7`

### openpyxl==3.1.5
- license (PyPI metadata): MIT; classifier: MIT License
- released: 2024-06-28
- `openpyxl-3.1.5-py2.py3-none-any.whl` sha256 `5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2`

### XlsxWriter==3.3.1
- license (PyPI metadata): BSD-2-Clause
- released: 2026-10-28
- `xlsxwriter-3.3.1-py3-none-any.whl` sha256 `8e2c89e59d733fe59e112317218c64fbbc276d90a8c144ebd6f7fa15e7ab184a`

### python-pptx==1.0.2
- license (PyPI metadata): MIT; classifier: MIT License
- released: 2024-08-07
- `python_pptx-1.0.2-py3-none-any.whl` sha256 `160838e0b8565a8b1f67947675886e9fea18aa5e795db7ae531606d68e785cba`

### reportlab==5.1.0
- license (PyPI metadata): BSD (PyPI classifier: BSD License)
- released: 2026-10-22
- `reportlab-5.1.0-py3-none-any.whl` sha256 `59fdbaec5efe437095ad1d7292ec9a271c8ca2d3ec75e889c6e61400929b90df`

### pypdf==7.1.0
- license (PyPI metadata): BSD-3-Clause
- released: 2026-11-13
- `pypdf-7.1.0-py3-none-any.whl` sha256 `47cca6b24bdcf4c4d65b5f7b8b972535c61710a061261e737688777cfd9a7bfb`

### Pillow==13.0.0
- license (PyPI metadata): MIT-CMU
- released: 2026-10-16
- `pillow-13.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` sha256 `42d63be3af4f9b951b199b0a9d23365d37ab14687e6d77b74940432c8515c4ca`
- `pillow-13.0.0-cp312-cp312-win_amd64.whl` sha256 `ff3fe9eb621fbb9db4c4be33ab946f6bac5f98ab50ca8d3260503653656c961b`
- `pillow-13.0.0-cp313-cp313-win_amd64.whl` sha256 `9dda0788a9932776a75d8bcc020076edc308ce2508b51f6739a45e3158b3fc42`

### lxml==6.1.3
- license (PyPI metadata): BSD-3-Clause
- released: 2026-09-03
- `lxml-6.1.3-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl` sha256 `379f8a75cf6eb7eef0af074b55f49ab73b868388a98de14646abcdfa4564bb11`
- `lxml-6.1.3-cp312-cp312-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl` sha256 `909f4e927bb051f7740d6367285fc60cdcfdaf0258c2dba4ff5ba7eadadc250c`
- `lxml-6.1.3-cp312-cp312-win_amd64.whl` sha256 `3e9a00d1c2c30936f7add097c41afc5da6556c580909104aafd382cac92a855c`
- `lxml-6.1.3-cp313-cp313-win_amd64.whl` sha256 `e477aca0bc0d19f3b4ae9e4f2a1cfd687c31bf772d78734910658186b40b2477`

### et-xmlfile==2.0.0
- license (PyPI metadata): MIT; classifier: MIT License
- released: 2024-10-25
- `et_xmlfile-2.0.0-py3-none-any.whl` sha256 `7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa`

### charset-normalizer==3.5.2
- license (PyPI metadata): MIT
- released: 2026-09-30
- `charset_normalizer-3.5.2-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl` sha256 `3d31298449090ab8d47b7b1b2a555ff73cac7ed438a08b7ac160980c7ebed649`
- `charset_normalizer-3.5.2-cp312-cp312-win_amd64.whl` sha256 `780fbe7cab297b81dad9fb8dc5eb003c0468ffb0d9e5f65068c53a34661a96bc`
- `charset_normalizer-3.5.2-cp313-cp313-win_amd64.whl` sha256 `78456a747de8dc58360ffa581f30a002baf5aa28cb262536545e91f113ed7639`
- `charset_normalizer-3.5.2-py3-none-any.whl` sha256 `b6b751274acb69d77b3323d6b7dbaa3c7fdfc1eb829b7eb61d262f32e1af9685`

### typing-extensions==4.16.0
- license (PyPI metadata): PSF-2.0
- released: 2026-07-02
- `typing_extensions-4.16.0-py3-none-any.whl` sha256 `481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8`

### playwright==1.62.0
- license (PyPI metadata): Apache-2.0
- released: 2026-07-31

## How to re-verify

```
pip install -e ".[artifacts,browser]"
pip download <name>==<version> --no-deps -d /tmp/x   # then: sha256sum the wheel and compare with the table above
python -m pytest tests/test_artifacts_core.py tests/test_artifacts_engine.py tests/test_browser_unit.py -q
```

Transitive dependencies of the extras are pinned too (XlsxWriter, et-xmlfile, charset-normalizer, typing-extensions, lxml, Pillow). `pip-audit`/SBOM generation was not run as part of this workstream (NOT_VERIFIED).
