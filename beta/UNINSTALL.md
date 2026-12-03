# Uninstall (tested in a scratch environment on 2026-12-01; see `VERIFICATION_LOG.md`)

Run with the platform's virtual environment still active, from the sample project folder.

1. Remove the trust record: `shabi trust remove .` (prints `removed`), then `shabi trust list` (expect `[]` for your scratch repository).
2. Stop Mission Control if it is running (Ctrl+C in its terminal).
3. Remove the package: `python -m pip uninstall -y shabi-agent-platform` (expect `Successfully uninstalled shabi-agent-platform-0.4.0rc1`).
4. Delete the per-user run state and keys the platform created. Windows PowerShell: `Remove-Item -Recurse -Force "$env:LOCALAPPDATA\shabi"`; Git Bash: `rm -rf "$LOCALAPPDATA/shabi"`. Linux/macOS: the per-user state folder, or the folder you set with `SHABI_STATE_DIR` / `SHABI_MC_HOME`. Only do this if you used the platform for nothing else; it also holds Mission Control data and signing keys. Check the folder contents first.
5. Delete the scratch project folder (`~/shabi-beta-sample`) and the two plan files next to it, or just delete `.shabi/` inside it to confirm your own files were not changed.
6. Delete the platform checkout and its `.venv` folder. (An editable install leaves a `*.egg-info` folder inside the checkout's `src/`; deleting the checkout removes it.)
7. Confirm: `shabi doctor` is no longer found as a command (open a new shell if your shell cached it); the scratch project, if kept, contains only your own files plus the commits you made.

In the author run, platform state appeared only under the per-user folder in step 4 and in the scratch project (the whole disk was not scanned). If you find a file you cannot explain, report it (`DEFECT_REPORTING.md`, security path if it is outside your project and the folders above).
