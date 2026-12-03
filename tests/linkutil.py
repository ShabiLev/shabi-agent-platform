"""Directory-link helper for tests: a real symlink where the OS allows it, otherwise an NTFS junction (Windows without the
symlink privilege). Returns the kind created ('symlink' | 'junction') or None when neither can be made (caller skips)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def make_dir_link(link, target) -> str | None:
    link, target = Path(link), Path(target)
    try:
        os.symlink(target, link, target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        cp = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if cp.returncode == 0:
            return "junction"
    return None
