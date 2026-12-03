"""HMAC helpers for Capability Radar local state (store chain entries, cache entries).

The per-user key module lives under the execution package and pulls in process machinery, which the radar core must never
load at import time. It is therefore resolved lazily, only when a signature is actually made or checked.

Honest scope: signatures detect edits and re-chaining by anything that cannot read the per-user key file. Code running as
the same user can read that key and forge records.
"""
from __future__ import annotations

import importlib
from typing import Any


def _keys():
    return importlib.import_module("shabi_platform.execution.keys")


def sign(purpose: str, obj: Any) -> str:
    return _keys().sign(purpose, obj)


def verify(purpose: str, obj: Any, sig: Any) -> bool:
    if not isinstance(sig, str):
        return False
    try:
        return bool(_keys().verify(purpose, obj, sig))
    except Exception:
        return False
