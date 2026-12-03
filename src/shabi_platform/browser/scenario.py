"""Typed YAML browser scenarios (schema-validated, fixed action vocabulary: no eval, no arbitrary JavaScript)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from ..schemas import load_json_schema

DEFAULT_VIEWPORTS = [{"name": "desktop", "width": 1280, "height": 800}]
DEFAULT_CHECKS = {"console_errors": True, "network_errors": True, "external_requests": True, "accessibility": False}
LOOPBACK = {"127.0.0.1", "localhost", "[::1]"}
_URL_FORBIDDEN = re.compile(r"[\\@\s\x00-\x1f\x7f]")  # backslash, userinfo '@', whitespace/control: classic host-confusion inputs


def parse_allowed_host(h: str) -> tuple[str, int]:
    """``host:port`` with an EXPLICIT port 1-65535 and a loopback host (no implicit any-port allowance)."""
    host, sep, port = str(h).partition(":")
    if host not in LOOPBACK:
        raise ScenarioError(f"allowed_hosts entry {h!r} is not loopback; external navigation is blocked and cannot be enabled from a scenario (needs explicit project authorization)")
    if not sep or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ScenarioError(f"allowed_hosts entry {h!r} needs an explicit port in 1-65535 (e.g. 127.0.0.1:8080); there is no implicit any-port allowance")
    return host, int(port)


def check_target_url(url: str, allowed: set[tuple[str, int]]) -> tuple[str, int]:
    """Validate ``target.url``: no backslash/``@``/whitespace anywhere, valid port, loopback host listed WITH its port."""
    if _URL_FORBIDDEN.search(url):
        raise ScenarioError("target url must not contain backslashes, '@' (userinfo), whitespace or control characters")
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise ScenarioError("target url is malformed (bad port or host)") from None
    if u.scheme not in ("http", "https"):
        raise ScenarioError("target url must be http or https")
    port = port if port is not None else (443 if u.scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise ScenarioError("target url port must be 1-65535")
    host = (u.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost"}:
        raise ScenarioError(f"target url host {host!r} is not loopback")
    if (host, port) not in allowed:
        raise ScenarioError(f"target url {host}:{port} must be listed in allowed_hosts with its explicit port")
    return host, port


class ScenarioError(ValueError):
    """Invalid scenario (usage error, not a test failure)."""


def load_scenario(path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise ScenarioError(f"scenario file not found: {p}")
    raw = p.read_bytes()
    if len(raw) > 200_000:
        raise ScenarioError("scenario file too large")
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ScenarioError(f"scenario is not valid YAML: {str(exc)[:150]}") from None
    if not isinstance(data, dict):
        raise ScenarioError("scenario must be a mapping")
    errs = sorted(Draft202012Validator(load_json_schema("browser-scenario.schema.json")).iter_errors(data), key=lambda e: list(e.path))
    if errs:
        raise ScenarioError("invalid scenario: " + "; ".join(f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errs[:5]))
    sc = dict(data)
    sc.setdefault("allowed_hosts", [])
    sc.setdefault("timeout_ms", 15000)
    sc.setdefault("browsers", ["chromium"])
    sc.setdefault("viewports", DEFAULT_VIEWPORTS)
    sc.setdefault("color_scheme", "light")
    sc.setdefault("locale", "en-US")
    sc["checks"] = {**DEFAULT_CHECKS, **(data.get("checks") or {})}
    sc["_path"] = str(p.resolve())
    sc["_sha256"] = hashlib.sha256(raw).hexdigest()
    for i, s in enumerate(sc["steps"]):
        _check_step(s, i)
    allowed = {parse_allowed_host(h) for h in sc["allowed_hosts"]}
    if sc["checks"].get("visual_regression") and not any(s["action"] == "screenshot" for s in sc["steps"]):
        raise ScenarioError("visual_regression requires at least one screenshot step")
    t = sc["target"]
    if "url" in t:
        check_target_url(t["url"], allowed)
    return sc


_NEEDS = {"goto": ["path"], "click": ["selector"], "fill": ["selector", "value"], "press": ["key"], "wait_for": ["selector"], "expect_text": ["selector", "text"],
          "expect_visible": ["selector"], "expect_hidden": ["selector"], "expect_count": ["selector", "count"], "screenshot": ["name"]}


def _check_step(s: dict, i: int) -> None:
    for k in _NEEDS[s["action"]]:
        if k not in s:
            raise ScenarioError(f"steps[{i}] ({s['action']}) requires '{k}'")
    if s["action"] == "goto" and not s["path"].startswith("/") and "://" in s["path"]:
        raise ScenarioError(f"steps[{i}]: goto takes a path relative to the target, not an absolute URL")
    if s["action"] == "goto" and ("\\" in s["path"] or s["path"].startswith("//") or re.search(r"[\x00-\x1f\x7f]", s["path"])):
        raise ScenarioError(f"steps[{i}]: goto path must not contain backslashes, control characters or start with '//'")
