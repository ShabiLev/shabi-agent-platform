"""Source allowlist + fetch bounds (``config/radar-sources.yaml``). Invalid configuration fails loudly."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import yaml

from ..registry import platform_root

KINDS = ("github", "pypi", "npm", "doc")
_GH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9._-]{1,100}\Z")
_PKG = re.compile(r"^(?:@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]{0,213}\Z")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}\Z")
_CRED_KEYS = ("token", "password", "secret", "api_key", "credentials", "auth", "headers")


def valid_github_full_name(v: object) -> bool:
    """Strict ``owner/repo`` (no extra slashes, dot segments, query or fragment) so upstream data can never steer a request path."""
    return isinstance(v, str) and bool(_GH.match(v)) and not any(p in (".", "..") for p in v.split("/"))


class RadarConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    id: str
    kind: str
    ident: str
    areas: tuple[str, ...]
    intake_source: str | None = None
    license_note: str = ""
    trust_note: str = ""

    @property
    def public_url(self) -> str:
        if self.kind == "github":
            return f"https://github.com/{self.ident}"
        if self.kind == "pypi":
            return f"https://pypi.org/project/{self.ident}/"
        if self.kind == "npm":
            return f"https://www.npmjs.com/package/{self.ident}"
        return self.ident


@dataclass(frozen=True)
class RadarConfig:
    defaults: dict[str, Any]
    allowed_hosts: tuple[str, ...]
    hosts: dict[str, dict[str, Any]]
    api_bases: dict[str, str]
    restrictive_markers: tuple[str, ...]
    areas: dict[str, tuple[str, ...]]
    sources: tuple[Source, ...]
    snapshot: str
    snapshot_sha256: str = ""
    root: Path = field(default_factory=platform_root)

    def source(self, source_id: str) -> Source:
        for s in self.sources:
            if s.id == source_id:
                return s
        raise RadarConfigError(f"unknown radar source: {source_id}")

    def host_interval(self, host: str) -> float:
        h = self.hosts.get(host) or {}
        return float(h.get("min_interval_seconds", self.defaults["min_interval_seconds"]))

    @property
    def snapshot_path(self) -> Path:
        return self.root / self.snapshot


def default_config_path() -> Path:
    return platform_root() / "config" / "radar-sources.yaml"


def _num(d: dict, key: str, lo: float, hi: float, where: str) -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise RadarConfigError(f"{where}.{key} must be a number in [{lo}, {hi}] (got {v!r})")
    return v


def parse_config(data: Any, root: Path | None = None) -> RadarConfig:
    if not isinstance(data, dict) or data.get("version") != 1:
        raise RadarConfigError("radar-sources.yaml must be a mapping with version: 1")
    d = data.get("defaults")
    if not isinstance(d, dict):
        raise RadarConfigError("defaults must be a mapping")
    _num(d, "cache_ttl_seconds", 0, 30 * 86400, "defaults")
    _num(d, "stale_after_days", 0, 3650, "defaults")
    _num(d, "timeout_seconds", 0.1, 60, "defaults")
    _num(d, "max_response_bytes", 1024, 16 * 1024 * 1024, "defaults")
    _num(d, "max_redirects", 0, 5, "defaults")
    _num(d, "min_interval_seconds", 0, 3600, "defaults")
    _num(d, "max_requests_per_run", 1, 1000, "defaults")
    if "total_deadline_seconds" in d:
        _num(d, "total_deadline_seconds", 1, 600, "defaults")
    ua = d.get("user_agent")
    if not isinstance(ua, str) or not ua or "@" in ua or re.search(r"[A-Za-z]:\\|/Users/|/home/", ua):
        raise RadarConfigError("defaults.user_agent must be a generic string with no personal information")
    allowed = data.get("allowed_hosts")
    if not isinstance(allowed, list) or not allowed or not all(
            isinstance(h, str) and h == h.lower() and "/" not in h and ":" not in h for h in allowed):
        raise RadarConfigError("allowed_hosts must be a non-empty list of bare lower-case hostnames")
    bases = data.get("api_bases")
    if not isinstance(bases, dict):
        raise RadarConfigError("api_bases must be a mapping")
    for k, v in bases.items():
        u = urlparse(str(v))
        if k not in ("github", "pypi", "npm") or u.scheme != "https" or u.hostname not in allowed or u.path not in ("", "/"):
            raise RadarConfigError(f"api_bases.{k} must be an https URL on an allowed host")
    for h, v in (data.get("hosts") or {}).items():
        if h not in allowed or not isinstance(v, dict):
            raise RadarConfigError(f"hosts.{h}: not an allowed host")
        if "min_interval_seconds" in v:
            _num(v, "min_interval_seconds", 0, 3600, f"hosts.{h}")
    areas_raw = data.get("capability_areas")
    if not isinstance(areas_raw, dict) or not areas_raw:
        raise RadarConfigError("capability_areas must be a non-empty mapping")
    areas: dict[str, tuple[str, ...]] = {}
    for a, kws in areas_raw.items():
        if not isinstance(kws, list) or not kws or not all(isinstance(x, str) and x for x in kws):
            raise RadarConfigError(f"capability_areas.{a} must be a non-empty list of keywords")
        areas[str(a)] = tuple(x.lower() for x in kws)
    srcs: list[Source] = []
    seen_ids: set[str] = set()
    seen_idents: set[tuple[str, str]] = set()
    for i, s in enumerate(data.get("sources") or []):
        if not isinstance(s, dict):
            raise RadarConfigError(f"sources[{i}] must be a mapping")
        bad_keys = sorted(k for k in s if str(k).lower() in _CRED_KEYS)
        if bad_keys:
            raise RadarConfigError(f"sources[{i}]: credential-like keys are not allowed: {bad_keys}")
        sid, kind, ident = s.get("id"), s.get("kind"), s.get("ident")
        if not isinstance(sid, str) or not _ID.match(sid):
            raise RadarConfigError(f"sources[{i}].id invalid: {sid!r}")
        if kind not in KINDS:
            raise RadarConfigError(f"{sid}: kind must be one of {KINDS}")
        if not isinstance(ident, str):
            raise RadarConfigError(f"{sid}: ident must be a string")
        if kind == "github" and (not _GH.match(ident) or any(part in (".", "..") for part in ident.split("/"))):
            raise RadarConfigError(f"{sid}: github ident must be owner/name")
        if kind in ("pypi", "npm") and not _PKG.match(ident):
            raise RadarConfigError(f"{sid}: invalid package name {ident!r}")
        if kind == "doc":
            u = urlparse(ident)
            if u.scheme != "https" or u.hostname not in allowed or u.username or u.password or u.query:
                raise RadarConfigError(f"{sid}: doc url must be https on an allowed host without credentials or query")
        a = s.get("areas")
        bad = [x for x in (a or []) if x not in areas] if isinstance(a, list) else ["<not a list>"]
        if not a or bad:
            raise RadarConfigError(f"{sid}: areas must be a non-empty list of known capability areas (bad: {bad})")
        key = (kind, ident.lower())
        if sid in seen_ids or key in seen_idents:
            raise RadarConfigError(f"duplicate source: {sid} / {ident}")
        seen_ids.add(sid)
        seen_idents.add(key)
        srcs.append(Source(sid, kind, ident, tuple(a), s.get("intake_source"),
                           str(s.get("license_note") or ""), str(s.get("trust_note") or "")))
    if not srcs:
        raise RadarConfigError("sources must not be empty")
    snap_path = str(data.get("snapshot") or "")
    pin = data.get("snapshot_sha256")
    if snap_path and (not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin)):
        raise RadarConfigError("snapshot_sha256 must pin the approved snapshot (64 lower-case hex chars); a snapshot cannot vouch for itself")
    return RadarConfig(dict(d), tuple(allowed), dict(data.get("hosts") or {}), dict(bases),
                       tuple(str(m).lower() for m in data.get("restrictive_license_markers") or []), areas, tuple(srcs),
                       snap_path, str(pin or ""), root or platform_root())


def load_config(path: Path | None = None, root: Path | None = None) -> RadarConfig:
    p = Path(path) if path else default_config_path()
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RadarConfigError(f"cannot load {p}: {exc}") from exc
    return parse_config(data, root)


def api_urls(src: Source, cfg: RadarConfig, default_branch: str | None = None) -> dict[str, str]:
    """Public API URLs for a source. They carry public identifiers only (owner/name, package name)."""
    if src.kind == "github":
        b = cfg.api_bases["github"]
        u = {"repo": f"{b}/repos/{src.ident}", "release": f"{b}/repos/{src.ident}/releases/latest"}
        if default_branch:
            u["commit"] = f"{b}/repos/{src.ident}/commits/{quote(default_branch, safe='')}"
        return u
    if src.kind == "pypi":
        return {"package": f"{cfg.api_bases['pypi']}/pypi/{quote(src.ident)}/json"}
    if src.kind == "npm":
        return {"package": f"{cfg.api_bases['npm']}/{quote(src.ident, safe='@')}"}
    return {"doc": src.ident}
