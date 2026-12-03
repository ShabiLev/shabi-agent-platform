"""Small filesystem helpers shared by the atomic writers."""
from __future__ import annotations

import os
import time


def replace_retry(src, dst, *, total_seconds: float = 3.0) -> None:
    """``os.replace`` that tolerates a *transient* sharing violation.

    On Windows, replacing a file that another process (a dashboard, an indexer, a virus scanner) currently has open
    for reading fails with ``PermissionError`` even though the replace is perfectly legitimate and succeeds a few
    milliseconds later. Without a retry, a state save would fail whenever something is reading that state.

    Only ``PermissionError`` is retried, only on Windows, and only for ``total_seconds``; anything else (and the
    final failure) is raised unchanged, so a real permission problem still surfaces."""
    if os.name != "nt":
        os.replace(src, dst)
        return
    deadline = time.monotonic() + total_seconds
    delay = 0.005
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.1)
