# Install checklist (from source; the preview has no PyPI package, installer or container image)

Placeholders: `https://github.com/ShabiLev/shabi-agent-platform` is the beta export URL the facilitator gives you; `<TAG_URL>` is the page of tag `v0.4.0-preview.1`. The Python package version is `0.4.0rc1` (the PEP 440 form of the same preview).

Needs: Git, Python 3.11 or newer (3.13 was used for the author run; 3.11 is declared but untested), a terminal, a few hundred MB of disk. No account, API key or AI tool is needed for this beta.

- [ ] 1. Use a throwaway working folder, not a real project and not a folder with credentials.
- [ ] 2. `git clone https://github.com/ShabiLev/shabi-agent-platform shabi-agent-platform`, then `cd shabi-agent-platform`. Confirm the checkout is tag `v0.4.0-preview.1` (release page `<TAG_URL>`). If the facilitator sent a checksum, compare it.
- [ ] 3. `python -m venv .venv`, then activate: PowerShell `.venv\Scripts\Activate.ps1`; Git Bash `source .venv/Scripts/activate`; Linux/macOS `source .venv/bin/activate`.
- [ ] 4. `python -m pip install -e .`, then `python -m pip install pytest` (the sample project's test needs pytest in the same environment).
- [ ] 5. `python -m pip show shabi-agent-platform` shows `Version: 0.4.0rc1`.
- [ ] 6. `shabi doctor`: expect the last line `Overall: READY WITH WARNINGS`. Warnings about tools you did not install (docker, newman, postman, codeql, sbom) are normal, not failures.
- [ ] 7. `shabi quickstart`: expect `PLAN_ONLY: no provider is connected, so no task was executed or verified. Nothing was written to your project.`
- [ ] 8. Write down how many minutes steps 1 to 7 took and anything that confused you (feedback form, first row).

Windows note: keep your user profile and working folders on normal short paths. Run state is stored under `%LOCALAPPDATA%\shabi`; very long paths can make `shabi run --execute` fail (see `KNOWN_LIMITATIONS.md`).

If a step fails, stop and report it using `DEFECT_REPORTING.md`; do not work around it silently (a workaround you needed counts as "needed help").
