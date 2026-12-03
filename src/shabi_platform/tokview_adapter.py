"""TokView adapter guard (P2-10.1-01): enforces the EXPERIMENTAL adapter defaults and isolates TokView failures.

The platform never starts or calls TokView; this module only validates ``config/tokview-adapter.yaml`` (localhost only, no
prompt/response capture, bounded retention, no telemetry, no persisted secrets) and wraps any future call so that a TokView
failure degrades to ``UNAVAILABLE`` instead of breaking a ``shabi`` run."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import yaml

CONFIG_RELPATH = Path("config") / "tokview-adapter.yaml"
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ADAPTER_ID = "tokview"  # the one adapter this module validates (data constant, not a vendor branch)
MAX_RETENTION_DAYS = 30


def load_config(root: Path | None = None) -> dict[str, Any]:
    if root is None:
        from .registry import platform_root
        root = platform_root()
    data = yaml.safe_load((Path(root) / CONFIG_RELPATH).read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _section(cfg: dict, name: str) -> dict:
    return cfg.get(name) if isinstance(cfg.get(name), dict) else {}


_ALLOWED = {
    "": {"schema", "adapter", "trust_tier", "enabled", "network", "capture", "storage", "telemetry", "secrets", "failure"},
    "network": {"bind_host", "proxy_host", "proxy_port", "dashboard_port", "remote_access"},
    "capture": {"prompts", "responses"},
    "storage": {"kind", "path", "retention_days"},
    "telemetry": {"enabled"},
    "secrets": {"persist_provider_keys", "forward_from_env_only"},
    "failure": {"on_unavailable"},
}


def _port_ok(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 1024 <= v <= 65535


def validate_config(cfg: Any) -> list[str]:
    """Problems that make the adapter config unsafe; [] means it satisfies every listed default. Unknown keys, unknown
    or missing values all fail (every key is validated, none is passed through)."""
    if not isinstance(cfg, dict):
        return ["config is not a mapping"]
    p: list[str] = []
    for sec, allowed in _ALLOWED.items():
        block = cfg if sec == "" else cfg.get(sec)
        if sec and not isinstance(block, dict):
            p.append(f"{sec} section is missing or not a mapping")
            continue
        for k in sorted(map(str, set(block) - allowed)):
            p.append(f"unknown key rejected: {(sec + '.' if sec else '') + k}")
    if cfg.get("schema") != "shabi-tokview-adapter/1" or cfg.get("adapter") != ADAPTER_ID:
        p.append("schema must be shabi-tokview-adapter/1 and adapter must be tokview")
    if cfg.get("trust_tier") != "EXPERIMENTAL":
        p.append("trust_tier must be EXPERIMENTAL")
    if cfg.get("enabled") is not False:
        p.append("enabled must be false (no live use without an owner decision, B1)")
    net = _section(cfg, "network")
    for key in ("bind_host", "proxy_host"):
        if key in net and (not isinstance(net[key], str) or net[key] not in LOCAL_HOSTS):
            p.append(f"network.{key} must be loopback")
    if "bind_host" not in net:
        p.append("network.bind_host must be loopback")
    for key in ("proxy_port", "dashboard_port"):
        if not _port_ok(net.get(key)):
            p.append(f"network.{key} must be an integer port 1024..65535")
    if net.get("remote_access") is not False:
        p.append("network.remote_access must be false")
    cap = _section(cfg, "capture")
    if cap.get("prompts") is not False or cap.get("responses") is not False:
        p.append("capture.prompts and capture.responses must both be false")
    st = _section(cfg, "storage")
    days = st.get("retention_days")
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= MAX_RETENTION_DAYS:
        p.append(f"storage.retention_days must be an integer 1..{MAX_RETENTION_DAYS}")
    if st.get("kind") != "local-sqlite":
        p.append("storage.kind must be local-sqlite")
    path = st.get("path")
    if not isinstance(path, str) or not path.strip() or "://" in path or path.startswith(("\\\\", "//")) or ".." in Path(path).parts:
        p.append("storage.path must be a local file path (no URL, UNC share or parent traversal)")
    if _section(cfg, "telemetry").get("enabled") is not False:
        p.append("telemetry.enabled must be false")
    sec = _section(cfg, "secrets")
    if sec.get("persist_provider_keys") is not False:
        p.append("secrets.persist_provider_keys must be false")
    if sec.get("forward_from_env_only") is not True:
        p.append("secrets.forward_from_env_only must be true")
    if _section(cfg, "failure").get("on_unavailable") != "degrade_and_continue":
        p.append("failure.on_unavailable must be degrade_and_continue")
    return p


def check(root: Path | None = None) -> dict[str, Any]:
    """Load and validate the adapter config inside the isolation boundary: a missing/unparseable file or any exception is
    reported as UNAVAILABLE (never raised); problems make the status REFUSED. Never starts or calls TokView."""
    def _run() -> list[str]:
        return validate_config(load_config(root))
    res = isolated(_run)
    if res["status"] != "OK":
        return {"status": "UNAVAILABLE", "problems": [res["reason"]], "live": False}
    problems = res["value"]
    return {"status": "REFUSED" if problems else "VALID_DISABLED", "problems": problems, "live": False}


def isolated(call: Callable[[], Any]) -> dict[str, Any]:
    """Run a TokView interaction; any failure is reported as UNAVAILABLE and never propagates into the shabi run."""
    try:
        return {"status": "OK", "value": call()}
    except Exception as exc:  # noqa: BLE001 - isolation boundary by design
        return {"status": "UNAVAILABLE", "reason": f"{type(exc).__name__}: tokview interaction failed; continuing without it"}
