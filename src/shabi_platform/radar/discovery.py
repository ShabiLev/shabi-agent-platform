"""Discovery: pluggable fetchers, bounded scan and scheduled-run PLANNING.

* ``OfflineSnapshotFetcher`` reads an approved local snapshot and labels results as SNAPSHOT (and STALE with age
  once older than the configured threshold).
* ``HttpFetcher`` (stdlib urllib) reads unauthenticated public metadata only: https, host allowlist, timeouts, size
  caps, no redirects off the allowlist, generic user agent, request budget, per-host rate bound, TTL cache.
No credentials are read or sent and nothing is executed. Scheduling is never installed: ``schedule_plan`` only
returns text for a human to review.
"""
from __future__ import annotations

import dataclasses
import hashlib
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol
from urllib.parse import urlparse

from . import _sign
from .sources import RadarConfig, Source, api_urls, valid_github_full_name

ORIGIN_LIVE = "ONLINE"
ORIGIN_CACHE = "CACHE"
ORIGIN_SNAPSHOT = "OFFLINE_SNAPSHOT"
_UNKNOWN_LICENSES = {"", "unknown", "noassertion", "other", "none", "not_detected", "not_verified"}
_ADVISORY = re.compile(r"\b(?:GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}|CVE-\d{4}-\d{4,}|security advisor(?:y|ies)|vulnerabilit(?:y|ies))\b", re.I)


class FetchError(Exception):
    code = "FETCH_ERROR"


class NotAllowed(FetchError):
    code = "NOT_ALLOWED"


class SizeExceeded(FetchError):
    code = "SIZE_EXCEEDED"


class RateBudgetExhausted(FetchError):
    code = "RATE_BUDGET_EXHAUSTED"


class RemoteLimited(FetchError):
    code = "REMOTE_RATE_LIMITED"


class Malformed(FetchError):
    code = "MALFORMED_RESPONSE"


class NoSnapshot(FetchError):
    code = "SKIPPED_NO_SNAPSHOT"


class SnapshotIntegrityError(FetchError):
    code = "SNAPSHOT_INTEGRITY"


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode("utf-8")


def sha256_hex(obj: Any) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def snapshot_hash(data: Mapping[str, Any]) -> str:
    """Hash over EVERY snapshot field except the hash itself (retrieved, method, generated_from, schema, ... are all covered)."""
    return sha256_hex({k: v for k, v in data.items() if k != "content_sha256"})


# ---- sanitising upstream strings (control characters, newlines and ANSI escape sequences never reach reports or terminals)
_ANSI = re.compile(chr(27) + re.escape("[") + "[0-9;?]*[ -/]*[@-~]|" + chr(27) + "[@-Z[-_]")
_CTRL = re.compile("[" + "".join(chr(c) for c in list(range(0, 32)) + list(range(127, 160))) + "]")
_VERSION_OK = re.compile("[0-9A-Za-z._+-]{1,64}")
MAX_UPSTREAM_STR = 500


def clean_str(v: str, limit: int = MAX_UPSTREAM_STR) -> str:
    v = _ANSI.sub("", v)
    v = _CTRL.sub(" ", v)
    return v[:limit]


def clean_value(v: Any) -> Any:
    if isinstance(v, str):
        return clean_str(v)
    if isinstance(v, list):
        return [clean_value(x) for x in v]
    if isinstance(v, dict):
        return {clean_str(str(k), 100): clean_value(x) for k, x in v.items()}
    return v


def safe_version(v: Any) -> str | None:
    """Upstream version/tag restricted to ``[0-9A-Za-z._+-]{1,64}``; anything else is dropped (NOT_VERIFIED)."""
    return v if isinstance(v, str) and _VERSION_OK.fullmatch(v) else None


def classify_license(spdx: Any, restrictive_markers: tuple[str, ...] = ()) -> dict[str, str]:
    """{status: KNOWN|UNKNOWN|RESTRICTED|PER_ITEM, spdx, note}. Unknown or restricted never means 'free to use'."""
    raw = spdx if isinstance(spdx, str) else ""
    low = raw.strip().lower()
    if low in _UNKNOWN_LICENSES or low.startswith(("not_detected", "not_verified", "noassertion")):
        return {"status": "UNKNOWN", "spdx": raw.strip() or "UNKNOWN", "note": "licence not verified; blocks corporate use until reviewed"}
    if low.startswith("per-"):
        return {"status": "PER_ITEM", "spdx": raw.strip(), "note": "licence is per item; verify each item at ingestion"}
    for m in restrictive_markers:
        if m in low:
            return {"status": "RESTRICTED", "spdx": raw.strip(), "note": f"restrictive licence marker '{m}'; do not copy; legal review required"}
    note = "mixed or conditional licensing; read the full text" if re.search(r"except|separate|\bnot\b| / ", low) else ""
    return {"status": "KNOWN", "spdx": raw.strip(), "note": note}


def _today(now: datetime | None) -> date:
    return (now or datetime.now(timezone.utc)).date()


def apply_freshness(obs: dict[str, Any], now: datetime | None, stale_after_days: float) -> dict[str, Any]:
    """Annotate age/stale in place. Unparseable dates are STALE (never silently fresh)."""
    try:
        age = (_today(now) - date.fromisoformat(str(obs.get("observed_at"))[:10])).days
    except ValueError:
        age = None
    obs["age_days"] = age
    obs["stale"] = age is None or age > stale_after_days
    return obs


def make_observation(src: Source, **facts: Any) -> dict[str, Any]:
    obs: dict[str, Any] = {
        "source_id": src.id, "kind": src.kind, "requested_ident": src.ident, "resolved_ident": src.ident,
        "renamed_to": None, "exists": True, "version": None, "commit_sha": None, "license_spdx": None,
        "archived": False, "deprecated": False, "advisories_mentioned": False, "description": "",
        "observed_at": None, "origin": ORIGIN_LIVE, "notes": [],
    }
    obs.update(clean_value(facts))
    obs["description"] = str(obs.get("description") or "")[:240]
    if obs.get("version") is not None:
        obs["version"] = safe_version(obs["version"])
    return obs


class Fetcher(Protocol):
    mode: str

    def observe(self, src: Source) -> dict[str, Any]:
        """Return one observation dict for ``src`` or raise ``FetchError``."""


# ---------------------------------------------------------------- offline snapshot

def load_snapshot(path: Path, expected_sha256: str | None = None) -> dict[str, Any]:
    """Load an approved snapshot. ``expected_sha256`` is the hash PINNED in config/radar-sources.yaml: a snapshot whose own
    content hash was recomputed by an attacker still fails because it no longer equals the pin."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SnapshotIntegrityError(f"cannot read snapshot {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != "radar-snapshot/1" or not isinstance(data.get("observations"), list):
        raise SnapshotIntegrityError("snapshot has the wrong schema")
    if data.get("content_sha256") != snapshot_hash(data):
        raise SnapshotIntegrityError("snapshot content hash mismatch (modified after approval)")
    if expected_sha256 is not None and data.get("content_sha256") != expected_sha256:
        raise SnapshotIntegrityError("snapshot does not match the hash pinned in config/radar-sources.yaml (replaced or re-hashed)")
    return data


class OfflineSnapshotFetcher:
    mode = "offline"

    def __init__(self, snapshot: Mapping[str, Any] | Path, cfg: RadarConfig | None = None, *, now: datetime | None = None,
                 stale_after_days: float | None = None):
        pin = (cfg.snapshot_sha256 or None) if cfg else None
        data = snapshot if isinstance(snapshot, Mapping) else load_snapshot(Path(snapshot), pin)
        if isinstance(snapshot, Mapping) and data.get("content_sha256") != snapshot_hash(data):
            raise SnapshotIntegrityError("snapshot content hash mismatch")
        if isinstance(snapshot, Mapping) and pin and data.get("content_sha256") != pin:
            raise SnapshotIntegrityError("snapshot does not match the hash pinned in config/radar-sources.yaml")
        self.meta = {k: data.get(k) for k in ("retrieved", "method", "generated_from", "content_sha256")}
        self._obs = {o["source_id"]: o for o in data["observations"] if isinstance(o, dict) and "source_id" in o}
        self._now = now
        self._stale_days = stale_after_days if stale_after_days is not None else (cfg.defaults["stale_after_days"] if cfg else 7)

    def observe(self, src: Source) -> dict[str, Any]:
        o = self._obs.get(src.id)
        if o is None:
            raise NoSnapshot(f"no approved snapshot entry for {src.id}")
        obs = clean_value(json.loads(json.dumps(o)))
        obs["origin"] = ORIGIN_SNAPSHOT
        obs["observed_at"] = obs.get("observed_at") or self.meta.get("retrieved")
        return apply_freshness(obs, self._now, self._stale_days)


# ---------------------------------------------------------------- http (opt-in)

class _NoUnlistedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, fetcher: "HttpFetcher"):
        self.fetcher = fetcher

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.fetcher._check_url(newurl)
        self.fetcher.requests_made += 1
        if self.fetcher.requests_made > self.fetcher.max_requests:
            raise RateBudgetExhausted("request budget exhausted while following a redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpFetcher:
    mode = "online"

    def __init__(self, cfg: RadarConfig, *, cache_dir: Path | None = None, now: Callable[[], datetime] | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 allow_loopback_http: bool = False, api_bases: Mapping[str, str] | None = None,
                 extra_allowed_hosts: tuple[str, ...] = (), resolver: Callable[..., Any] | None = None):
        if api_bases:  # test seam: point API bases at a local server
            cfg = dataclasses.replace(cfg, api_bases={**cfg.api_bases, **dict(api_bases)})
        self.cfg = cfg
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._clock, self._sleep = clock, sleep
        self._allow_loopback_http = allow_loopback_http  # test seam: http only to a loopback address
        self._allowed = set(cfg.allowed_hosts) | set(extra_allowed_hosts)
        d = cfg.defaults
        self.timeout = float(d["timeout_seconds"])
        self.max_bytes = int(d["max_response_bytes"])
        self.max_requests = int(d["max_requests_per_run"])
        self.ttl = float(d["cache_ttl_seconds"])
        self.user_agent = str(d["user_agent"])
        self.total_deadline = float(d.get("total_deadline_seconds", max(10.0, self.timeout * 3)))
        self._resolver = resolver or socket.getaddrinfo
        self.requests_made = 0
        self.cache_hits = 0
        self._last: dict[str, float] = {}
        self._mem: dict[str, dict[str, Any]] = {}
        redirect = _NoUnlistedRedirect(self)
        redirect.max_redirections = int(d["max_redirects"])
        self._opener = urllib.request.OpenerDirector()  # http(s) only: no file/ftp/data handlers, no proxies
        for h in (urllib.request.ProxyHandler({}), urllib.request.UnknownHandler(), urllib.request.HTTPHandler(),
                  urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor(), redirect):
            self._opener.add_handler(h)

    # -- url policy
    @staticmethod
    def _is_loopback(host: str) -> bool:
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def _check_public_host(self, host: str) -> None:
        """Resolve ``host`` and refuse it unless EVERY address is a public (global) IP: no loopback, private, link-local,
        carrier-NAT, multicast or reserved ranges, even when an allowlisted name resolves there."""
        if self._allow_loopback_http and self._is_loopback(host):
            return
        try:
            infos = self._resolver(host, 443, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as exc:
            raise NotAllowed(f"cannot resolve {host!r}: {exc}") from exc
        addrs = {i[4][0].split("%")[0] for i in infos}
        if not addrs:
            raise NotAllowed(f"{host!r} resolved to no addresses")
        for a in addrs:
            try:
                ip = ipaddress.ip_address(a)
            except ValueError:
                raise NotAllowed(f"{host!r} resolved to an unparseable address") from None
            if ip.version == 6 and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if not ip.is_global:
                raise NotAllowed(f"{host!r} resolves to a non-public address ({ip}); refused")

    def _check_url(self, url: str) -> None:
        try:
            u = urlparse(url)
            port = u.port  # ValueError on a bad port (e.g. a hostile redirect to :99999 or :abc)
        except ValueError as exc:
            raise NotAllowed(f"malformed URL refused: {exc}") from exc
        host = (u.hostname or "").lower()
        if u.username or u.password:
            raise NotAllowed("URL with embedded credentials refused")
        if u.scheme == "https":
            if port not in (None, 443) and not self._allow_loopback_http:
                raise NotAllowed("non-default port refused")
        elif u.scheme == "http" and self._allow_loopback_http and self._is_loopback(host):
            pass
        else:
            raise NotAllowed(f"only https is allowed (got {u.scheme!r})")
        if host not in self._allowed and not (self._allow_loopback_http and self._is_loopback(host)):
            raise NotAllowed(f"host not on the allowlist: {host!r}")
        self._check_public_host(host)

    # -- transport
    def _cache_path(self, url: str) -> Path | None:
        return self.cache_dir / (hashlib.sha256(url.encode("utf-8")).hexdigest() + ".json") if self.cache_dir else None

    def _cache_read(self, url: str) -> dict[str, Any] | None:
        rec = self._mem.get(url)
        p = self._cache_path(url)
        if rec is None and p is not None and p.is_file():
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                rec = None
            # a local writer must not be able to forge CACHED_PRIMARY evidence: entries carry an HMAC under the per-user key
            if not (isinstance(rec, dict) and _sign.verify("radar-cache", {k: v for k, v in rec.items() if k != "mac"}, rec.get("mac"))):
                rec = None
        if isinstance(rec, dict) and rec.get("url") == url and isinstance(rec.get("body"), str) and \
                isinstance(rec.get("fetched_at"), (int, float)) and 0 <= self._now().timestamp() - rec["fetched_at"] < self.ttl:
            return rec
        return None

    def _cache_write(self, rec: dict[str, Any]) -> None:
        self._mem[rec["url"]] = rec
        p = self._cache_path(rec["url"])
        if p is not None:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps({**rec, "mac": _sign.sign("radar-cache", rec)}), encoding="utf-8")
                tmp.replace(p)
            except OSError:
                pass

    def _get(self, url: str) -> dict[str, Any]:
        self._check_url(url)
        cached = self._cache_read(url)
        if cached is not None:
            self.cache_hits += 1
            return {**cached, "from_cache": True}
        if self.requests_made >= self.max_requests:
            raise RateBudgetExhausted(f"max_requests_per_run={self.max_requests} reached")
        host = (urlparse(url).hostname or "").lower()
        wait = self.cfg.host_interval(host) - (self._clock() - self._last[host]) if host in self._last else 0
        if wait > 0:
            self._sleep(wait)
        self._last[host] = self._clock()
        self.requests_made += 1
        deadline = time.monotonic() + self.total_deadline
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent, "Accept": "application/json, text/html;q=0.5",
                                                   "Accept-Encoding": "identity"}, method="GET")
        try:
            resp = self._opener.open(req, timeout=self.timeout)
            status = resp.status
        except urllib.error.HTTPError as exc:
            resp, status = exc, exc.code
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, FetchError):
                raise exc.reason from None
            raise FetchError(f"network error: {exc.reason}") from exc
        except ValueError as exc:  # e.g. a redirect to a malformed port: one bad redirect must not abort the whole scan
            raise NotAllowed(f"malformed redirect refused: {exc}") from exc
        except (TimeoutError, OSError) as exc:
            raise FetchError(f"network error: {exc}") from exc
        try:
            final = resp.geturl()
            self._check_url(final)
            enc = str(resp.headers.get("Content-Encoding") or "identity").strip().lower()
            if enc not in ("", "identity"):
                raise Malformed(f"unexpected Content-Encoding {enc!r} (identity was requested; refusing to decompress)")
            chunks, got = [], 0
            while got <= self.max_bytes:
                if time.monotonic() > deadline:
                    raise FetchError(f"total request deadline of {self.total_deadline:g}s exceeded")
                part = getattr(resp, "read1", resp.read)(min(16384, self.max_bytes + 1 - got))  # read1: return as soon as ANY data arrives
                if not part:
                    break
                chunks.append(part)
                got += len(part)
            body = b"".join(chunks)
        except (OSError, ValueError) as exc:
            raise FetchError(f"network error while reading: {exc}") from exc
        finally:
            resp.close()
        if len(body) > self.max_bytes:
            raise SizeExceeded(f"response larger than {self.max_bytes} bytes")
        if status in (403, 429):
            raise RemoteLimited(f"HTTP {status} from {host}; stop and retry later (no credentials are used to raise limits)")
        if status >= 500:
            raise FetchError(f"HTTP {status} from {host}")
        rec = {"url": url, "final_url": final, "status": status, "body": body.decode("utf-8", "replace"),
               "fetched_at": self._now().timestamp()}
        if status in (200, 404):
            self._cache_write(rec)
        return {**rec, "from_cache": False}

    @staticmethod
    def _json(rec: Mapping[str, Any]) -> dict[str, Any]:
        try:
            data = json.loads(rec["body"])
        except ValueError as exc:
            raise Malformed("response is not valid JSON") from exc
        if not isinstance(data, dict):
            raise Malformed("response JSON is not an object")
        return data

    # -- per kind
    def observe(self, src: Source) -> dict[str, Any]:
        stamp = self._now().date().isoformat()
        if src.kind == "github":
            obs, cached = self._github(src)
        elif src.kind == "pypi":
            obs, cached = self._pypi(src)
        elif src.kind == "npm":
            obs, cached = self._npm(src)
        else:
            rec = self._get(src.ident)
            cached = rec["from_cache"]
            obs = make_observation(src, exists=rec["status"] == 200, description=f"document sha256 {hashlib.sha256(rec['body'].encode()).hexdigest()[:16]}",
                                   content_sha256=hashlib.sha256(rec["body"].encode()).hexdigest())
        obs["observed_at"] = stamp
        obs["origin"] = ORIGIN_CACHE if cached else ORIGIN_LIVE
        return apply_freshness(obs, self._now(), self.cfg.defaults["stale_after_days"])

    def _github(self, src: Source) -> tuple[dict[str, Any], bool]:
        urls = api_urls(src, self.cfg)
        repo = self._get(urls["repo"])
        cached = repo["from_cache"]
        if repo["status"] == 404:
            return make_observation(src, exists=False, notes=["repository not found (deleted, private or renamed without redirect); NOT a different project"]), cached
        data = self._json(repo)
        full = data.get("full_name") or src.ident
        if not valid_github_full_name(full):
            raise Malformed("upstream full_name is not a valid owner/repo; refusing to build request paths from it")
        lic = data.get("license") if isinstance(data.get("license"), dict) else {}
        obs = make_observation(src, resolved_ident=full, license_spdx=lic.get("spdx_id"), archived=bool(data.get("archived")),
                               description=data.get("description"), renamed_to=full if full.lower() != src.ident.lower() else None)
        if obs["renamed_to"]:
            obs["notes"].append(f"redirected: {src.ident} -> {full} (treated as drift, never silently as the same project)")
        if data.get("disabled"):
            obs["deprecated"] = True
            obs["notes"].append("repository disabled")
        branch = data.get("default_branch")
        branch = branch if isinstance(branch, str) and re.fullmatch("[A-Za-z0-9._/-]{1,100}", branch) and ".." not in branch else ""
        rel = self._get(f"{self.cfg.api_bases['github']}/repos/{full}/releases/latest")
        cached = cached and rel["from_cache"]
        if rel["status"] == 200:
            rd = self._json(rel)
            obs["version"] = safe_version(rd.get("tag_name"))
            obs["release_date"] = str(rd.get("published_at") or "")[:10] or None
            obs["advisories_mentioned"] = bool(_ADVISORY.search(str(rd.get("body") or "")))
        if branch:
            try:
                com = self._get(api_urls(Source(src.id, "github", full, src.areas), self.cfg, default_branch=branch)["commit"])
                cached = cached and com["from_cache"]
                if com["status"] == 200:
                    sha = self._json(com).get("sha")
                    obs["commit_sha"] = sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) else None
            except RateBudgetExhausted:
                obs["notes"].append("commit SHA not fetched: request budget exhausted (NOT_VERIFIED)")
        return obs, cached

    def _pypi(self, src: Source) -> tuple[dict[str, Any], bool]:
        rec = self._get(api_urls(src, self.cfg)["package"])
        if rec["status"] == 404:
            return make_observation(src, exists=False, notes=["package not found on PyPI"]), rec["from_cache"]
        info = self._json(rec).get("info")
        info = info if isinstance(info, dict) else {}
        lic = info.get("license_expression") or info.get("license")
        classifiers = [c for c in info.get("classifiers") or [] if isinstance(c, str)]
        return make_observation(src, version=safe_version(info.get("version")), license_spdx=(lic if isinstance(lic, str) and len(lic) < 80 else None),
                                deprecated=any("Inactive" in c for c in classifiers) or bool(info.get("yanked")),
                                description=info.get("summary")), rec["from_cache"]

    def _npm(self, src: Source) -> tuple[dict[str, Any], bool]:
        rec = self._get(api_urls(src, self.cfg)["package"])
        if rec["status"] == 404:
            return make_observation(src, exists=False, notes=["package not found on npm"]), rec["from_cache"]
        data = self._json(rec)
        tag = (data.get("dist-tags") or {}).get("latest") if isinstance(data.get("dist-tags"), dict) else None
        ver = (data.get("versions") or {}).get(tag) if isinstance(data.get("versions"), dict) and tag else None
        ver = ver if isinstance(ver, dict) else {}
        lic = ver.get("license") if isinstance(ver.get("license"), str) else (data.get("license") if isinstance(data.get("license"), str) else None)
        return make_observation(src, version=safe_version(tag), license_spdx=lic, deprecated=bool(ver.get("deprecated")),
                                description=data.get("description")), rec["from_cache"]


# ---------------------------------------------------------------- scan

def dedupe_observations(observations: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Drop observations that resolve to the same upstream (e.g. two sources redirecting to one repo)."""
    seen: dict[tuple[str, str], str] = {}
    out, dropped = [], []
    for o in observations:
        key = (o["kind"], str(o.get("resolved_ident") or o["requested_ident"]).lower())
        if key in seen:
            dropped.append({"source_id": o["source_id"], "duplicate_of": seen[key]})
            continue
        seen[key] = o["source_id"]
        out.append(o)
    return out, dropped


def scan(cfg: RadarConfig, fetcher: Fetcher, *, only: list[str] | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Observe every (selected) allowlisted source. Failures are recorded per source and never abort the run."""
    wanted = set(only or [])
    unknown = sorted(wanted - {s.id for s in cfg.sources})
    if unknown:
        raise ValueError(f"unknown source ids: {unknown}")
    observations, errors = [], []
    exhausted = False
    for src in cfg.sources:
        if wanted and src.id not in wanted:
            continue
        if exhausted:
            errors.append({"source_id": src.id, "code": RateBudgetExhausted.code, "message": "skipped: request budget exhausted earlier in this run"})
            continue
        try:
            observations.append(fetcher.observe(src))
        except RateBudgetExhausted as exc:
            exhausted = True
            errors.append({"source_id": src.id, "code": exc.code, "message": str(exc)})
        except RemoteLimited as exc:
            exhausted = True  # stop hammering a limiting remote
            errors.append({"source_id": src.id, "code": exc.code, "message": str(exc)})
        except FetchError as exc:
            errors.append({"source_id": src.id, "code": exc.code, "message": str(exc)})
    observations, dups = dedupe_observations(observations)
    return {"mode": fetcher.mode, "observations": observations, "errors": errors, "duplicates": dups,
            "requests_made": getattr(fetcher, "requests_made", 0), "cache_hits": getattr(fetcher, "cache_hits", 0),
            "stale_count": sum(1 for o in observations if o.get("stale")),
            "label": "OFFLINE SNAPSHOT DATA (not live; STALE where marked)" if fetcher.mode == "offline" else "ONLINE public metadata (unauthenticated; NOT_VERIFIED beyond what is shown)"}


# ---------------------------------------------------------------- schedule planning (print only)

def schedule_plan(cfg: RadarConfig, *, cadence: str = "weekly", store: str = "radar-records.jsonl") -> dict[str, Any]:
    if cadence not in ("daily", "weekly"):
        raise ValueError("cadence must be daily or weekly")
    cmd = f"shabi radar scan --online --store {store}"
    cron = "17 6 * * *" if cadence == "daily" else "17 6 * * 1"
    day = "" if cadence == "daily" else " /D MON"
    return {
        "notice": "PRINT ONLY. Nothing was installed, scheduled or enabled. Review, then install it yourself if you want it. "
                  "The job only reads unauthenticated public metadata, needs no credentials, and never installs or promotes anything.",
        "cron": f"{cron} {cmd}\n",
        "task_scheduler": f"schtasks /Create /SC {'DAILY' if cadence == 'daily' else 'WEEKLY'}{day} /TN ShabiCapabilityRadar /ST 06:17 /TR \"{cmd}\"\n",
        "github_actions": (
            "name: capability-radar\n"
            "on:\n  schedule:\n    - cron: '%s'\n  workflow_dispatch: {}\n"
            "permissions:\n  contents: read\n"
            "jobs:\n  radar:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@<PIN_TO_COMMIT_SHA>\n"
            "      - uses: actions/setup-python@<PIN_TO_COMMIT_SHA>\n        with: {python-version: '3.12'}\n"
            "      - run: pip install .\n"
            "      - run: %s\n"
            "      - run: shabi radar report --format json > radar-report.json\n"
            "      - uses: actions/upload-artifact@<PIN_TO_COMMIT_SHA>\n        with: {name: radar-report, path: radar-report.json}\n" % (cron, cmd)),
        "bounds": {"max_requests_per_run": cfg.defaults["max_requests_per_run"], "cache_ttl_seconds": cfg.defaults["cache_ttl_seconds"],
                   "allowed_hosts": list(cfg.allowed_hosts)},
    }
