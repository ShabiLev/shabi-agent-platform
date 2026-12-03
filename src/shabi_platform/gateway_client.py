"""Operational model-gateway client (round 16). Standard library only; no vendor SDK.

It implements the provider-neutral ``GatewayAdapter`` contract over one wire protocol (``openai-chat``: ``POST <base>/v1/chat/completions``,
``GET <base>/v1/models``), which gateway products and many providers speak. Policy stays in ``context_policy.model_policy_decision``;
this module only executes a request that policy already ALLOWed and adds the controls an operational client needs:

* explicit provider configuration (``config/model-gateway.yaml``): everything is disabled by default, nothing is contacted until
  the operator enables a provider AND supplies the credential through the named environment variable;
* endpoint validation: https only (plain http solely for an explicitly allowed loopback host), the host must be in the provider's
  ``allowed_hosts`` allowlist, no userinfo/query/fragment, IP-literal hosts are refused unless loopback, redirects are never followed,
  and the resolved address is checked again at connect time (private, link-local and metadata addresses are refused);
* credentials are read from the environment at call time, validated, sent only as the Authorization header and never logged,
  returned or written to a ledger; every error string is scrubbed of the secret value;
* request/response validation (roles, sizes, JSON shape, token fields); the model text is passed through the shared redactor;
* total deadline + per-attempt timeout, cooperative cancellation, bounded retry with capped back-off, ordered fallback that must be
  re-approved by policy (a fallback with no ``decide`` callback is refused);
* local, fail-closed request/token/cost budgets with worst-case reservation before every call, and token/cost observability
  records that contain sizes and hashes, never content.

HONEST LIMITS. The budget is a CLIENT-SIDE guard in this process (totals can be persisted, but concurrent processes or any other
use of the same API key bypass it); a provider console budget is a separate control and is NOT shown here to be a hard
enforcement boundary. ``actual_model`` is what the provider's own response claims (``provider_self_reported``). Cost is computed
from operator-supplied prices and is NOT_VERIFIED against any invoice. This module has only ever been run against a local fake
HTTP server in tests; it has never contacted a real provider and no credential was used.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from .model_gateway import GatewayAdapter
from .redaction import redact_text
from .registry import platform_root

NOT_CONNECTED = "NOT_CONNECTED"
NOT_VERIFIED = "NOT_VERIFIED"
CONNECTED = "CONNECTED"
SERVED = "SERVED"
BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
BLOCKED_BY_BUDGET = "BLOCKED_BY_BUDGET"
INVALID_REQUEST = "INVALID_REQUEST"
CANCELLED = "CANCELLED"
TIMED_OUT = "TIMED_OUT"
FAILED = "FAILED"

PROTOCOLS = ("openai-chat",)
ROLES = ("system", "user", "assistant")
RETRYABLE_STATUS = (408, 429, 500, 502, 503, 504)
LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1")
_HOST = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?\Z")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}\Z")
_ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{1,63}\Z")
_CRED = re.compile(r"[\x21-\x7e]{8,512}\Z")  # printable ASCII, no whitespace/control (blocks header injection)
_MICRO = 1_000_000

PROVIDER_KEYS = {"enabled", "protocol", "base_url", "allowed_hosts", "allow_loopback", "credential_env", "models", "timeout_seconds",
                 "total_timeout_seconds", "max_retries", "backoff_seconds", "max_request_bytes", "max_response_bytes", "max_output_tokens",
                 "allowed_data_classifications", "on_secret", "fallback", "pricing", "description"}
TOP_KEYS = {"version", "description", "providers", "budget"}
BUDGET_KEYS = {"max_requests", "max_total_tokens", "max_cost_usd", "max_cost_per_request_usd", "ledger_path"}


class GatewayConfigError(ValueError):
    pass


class EndpointError(ValueError):
    pass


def default_config_path() -> Path:
    return platform_root() / "config" / "model-gateway.yaml"


# ================================================================ configuration
def _num(spec: Mapping[str, Any], key: str, default, lo, hi, kind=float):
    value = spec.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (lo <= value <= hi):
        raise GatewayConfigError(f"{key} must be a number between {lo} and {hi}")
    return kind(value)


def load_gateway_config(path: str | os.PathLike | None = None) -> dict[str, Any]:
    """Load and strictly validate the gateway config. Unknown keys, bad types and malformed endpoints fail loudly."""
    source = Path(path) if path else default_config_path()
    try:
        raw = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise GatewayConfigError(f"cannot read gateway config: {type(exc).__name__}") from exc
    if not isinstance(raw, dict) or set(raw) - TOP_KEYS:
        raise GatewayConfigError(f"unknown or malformed top-level keys: {sorted(set(raw) - TOP_KEYS) if isinstance(raw, dict) else 'not a mapping'}")
    providers = raw.get("providers") or {}
    if not isinstance(providers, dict):
        raise GatewayConfigError("providers must be a mapping")
    out: dict[str, Any] = {"providers": {}, "budget": validate_budget(raw.get("budget") or {})}
    for name, spec in providers.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,40}", name):
            raise GatewayConfigError(f"invalid provider name {name!r}")
        if not isinstance(spec, dict) or set(spec) - PROVIDER_KEYS:
            raise GatewayConfigError(f"provider {name}: unknown keys {sorted(set(spec) - PROVIDER_KEYS) if isinstance(spec, dict) else 'not a mapping'}")
        out["providers"][name] = validate_provider(name, spec)
    for name, spec in out["providers"].items():
        for fb in spec["fallback"]:
            if fb not in out["providers"] or fb == name:
                raise GatewayConfigError(f"provider {name}: fallback {fb!r} is not another configured provider")
    return out


def validate_budget(budget: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(budget, dict) or set(budget) - BUDGET_KEYS:
        raise GatewayConfigError("budget has unknown keys")
    out: dict[str, Any] = {}
    for key, hi in (("max_requests", 10**9), ("max_total_tokens", 10**12), ("max_cost_usd", 10**9), ("max_cost_per_request_usd", 10**6)):
        if budget.get(key) is not None:
            out[key] = _num(budget, key, None, 0, hi, float if "cost" in key else int)
    if budget.get("ledger_path"):
        out["ledger_path"] = str(budget["ledger_path"])
    return out


def validate_provider(name: str, spec: Mapping[str, Any]) -> dict[str, Any]:
    if set(spec) - PROVIDER_KEYS:
        raise GatewayConfigError(f"provider {name}: unknown keys {sorted(set(spec) - PROVIDER_KEYS)}")
    protocol = spec.get("protocol", "openai-chat")
    if protocol not in PROTOCOLS:
        raise GatewayConfigError(f"provider {name}: protocol must be one of {PROTOCOLS}")
    enabled = spec.get("enabled", False)
    if not isinstance(enabled, bool):
        raise GatewayConfigError(f"provider {name}: enabled must be a boolean")
    hosts = spec.get("allowed_hosts") or []
    if not isinstance(hosts, list) or not all(isinstance(h, str) and (_HOST.fullmatch(h) or h == "::1") for h in hosts):
        raise GatewayConfigError(f"provider {name}: allowed_hosts must be exact lowercase host names")
    models = spec.get("models") or []
    if not isinstance(models, list) or not all(isinstance(m, str) and _MODEL.fullmatch(m) for m in models):
        raise GatewayConfigError(f"provider {name}: models must be a list of model ids")
    cred = spec.get("credential_env")
    if cred is not None and not (isinstance(cred, str) and _ENV_NAME.fullmatch(cred)):
        raise GatewayConfigError(f"provider {name}: credential_env must be an environment-variable NAME (never the secret itself)")
    on_secret = spec.get("on_secret", "block")
    if on_secret not in ("block", "redact"):
        raise GatewayConfigError(f"provider {name}: on_secret must be block or redact")
    classes = spec.get("allowed_data_classifications", ["PUBLIC", "INTERNAL"])
    if not isinstance(classes, list) or not all(isinstance(c, str) for c in classes):
        raise GatewayConfigError(f"provider {name}: allowed_data_classifications must be a list")
    pricing = spec.get("pricing") or {}
    if not isinstance(pricing, dict):
        raise GatewayConfigError(f"provider {name}: pricing must be a mapping")
    prices: dict[str, dict[str, float]] = {}
    for model, p in pricing.items():
        if model not in models or not isinstance(p, dict) or set(p) != {"input_per_mtok_usd", "output_per_mtok_usd"}:
            raise GatewayConfigError(f"provider {name}: pricing for {model!r} must list a configured model with input_per_mtok_usd and output_per_mtok_usd")
        prices[model] = {k: _num(p, k, None, 0, 10**6) for k in p}
    fallback = spec.get("fallback") or []
    if not isinstance(fallback, list) or not all(isinstance(f, str) for f in fallback):
        raise GatewayConfigError(f"provider {name}: fallback must be a list of provider names")
    allow_loopback = spec.get("allow_loopback", False)
    if not isinstance(allow_loopback, bool):
        raise GatewayConfigError(f"provider {name}: allow_loopback must be a boolean")
    base_url = spec.get("base_url")
    if enabled:
        if not base_url:
            raise GatewayConfigError(f"provider {name}: an enabled provider needs base_url")
        validate_endpoint(base_url, hosts, allow_loopback)  # raises EndpointError (a ValueError) on any unsafe endpoint
        if not models:
            raise GatewayConfigError(f"provider {name}: an enabled provider needs a models allowlist")
    return {"name": name, "enabled": enabled, "protocol": protocol, "base_url": base_url, "allowed_hosts": [h.lower() for h in hosts],
            "allow_loopback": allow_loopback, "credential_env": cred, "models": list(models),
            "timeout_seconds": _num(spec, "timeout_seconds", 30, 0.05, 600),
            "total_timeout_seconds": _num(spec, "total_timeout_seconds", 120, 0.05, 1800),
            "max_retries": _num(spec, "max_retries", 2, 0, 5, int),
            "backoff_seconds": _num(spec, "backoff_seconds", 1.0, 0, 30),
            "max_request_bytes": _num(spec, "max_request_bytes", 200_000, 1024, 5_000_000, int),
            "max_response_bytes": _num(spec, "max_response_bytes", 1_000_000, 1024, 20_000_000, int),
            "max_output_tokens": _num(spec, "max_output_tokens", 4096, 1, 200_000, int),
            "allowed_data_classifications": [c.upper() for c in classes], "on_secret": on_secret, "fallback": list(fallback), "pricing": prices}


# ================================================================ endpoint validation
def _is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _blocked_address(addr: str, allow_loopback: bool) -> bool:
    """Only globally routable addresses are allowed (plus loopback when explicitly enabled). Unwraps IPv4-mapped IPv6; refuses CGNAT
    (100.64.0.0/10), private, link-local, multicast, reserved and unspecified ranges."""
    ip = ipaddress.ip_address(addr)
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    elif ip.version == 6 and ip in ipaddress.ip_network("64:ff9b::/96"):  # NAT64: judge the embedded IPv4 address
        ip = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    if ip.is_loopback:
        return not allow_loopback
    return not ip.is_global or ip.is_multicast


def validate_endpoint(base_url: str, allowed_hosts: list[str], allow_loopback: bool = False) -> dict[str, Any]:
    """Return ``{scheme, host, port, prefix}`` for an approved endpoint or raise ``EndpointError``."""
    if not isinstance(base_url, str) or not base_url or len(base_url) > 500 or re.search(r"[\x00-\x20\x7f\\]", base_url):
        raise EndpointError("base_url is empty, too long or contains whitespace/control characters")
    parts = urllib.parse.urlsplit(base_url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in ("https", "http"):
        raise EndpointError("base_url scheme must be https")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise EndpointError("credentials in the URL are refused")
    if parts.query or parts.fragment:
        raise EndpointError("query strings and fragments are refused")
    if not host or host not in [h.lower() for h in allowed_hosts]:
        raise EndpointError("host is not in the provider's allowed_hosts allowlist")
    loopback = _is_loopback(host)
    if scheme == "http" and not (loopback and allow_loopback):
        raise EndpointError("plain http is only allowed for an explicitly allowed loopback host")
    if loopback and not allow_loopback:
        raise EndpointError("loopback host requires allow_loopback: true")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and not loopback:
        raise EndpointError("IP-literal hosts are refused (use a DNS name from the allowlist)")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise EndpointError("invalid port") from exc
    prefix = parts.path.rstrip("/")
    if ".." in prefix.split("/") or "//" in prefix or not re.fullmatch(r"[A-Za-z0-9/_.-]*", prefix):
        raise EndpointError("unsafe path")
    return {"scheme": scheme, "host": host, "port": port, "prefix": prefix}


# ================================================================ budget
class BudgetGuard:
    """Local fail-closed request/token/cost budget. A worst-case reservation is taken BEFORE each call and settled after it.

    Client-side and per process; ``ledger_path`` persists the totals so later runs continue from them. Not a distributed limit."""

    def __init__(self, limits: Mapping[str, Any] | None = None):
        self.limits = dict(limits or {})
        self._lock = threading.Lock()
        self.requests = 0
        self.tokens = 0
        self.cost_micro = 0
        self._reserved = {"requests": 0, "tokens": 0, "cost_micro": 0}
        self.path = Path(self.limits["ledger_path"]) if self.limits.get("ledger_path") else None
        self.broken = False  # set when the ledger cannot be written: a budget that cannot be recorded must not be spent
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.requests, self.tokens, self.cost_micro = (int(data["requests"]), int(data["tokens"]), int(data["cost_micro_usd"]))
                if min(self.requests, self.tokens, self.cost_micro) < 0:
                    raise ValueError("negative ledger value")
            except (OSError, ValueError, KeyError, TypeError):
                # an unreadable ledger must never reset the budget to zero: fail closed
                self.requests, self.tokens, self.cost_micro = 10**12, 10**15, 10**18

    def reserve(self, tokens: int, cost_micro: int | None) -> tuple[bool, str, dict[str, int] | None]:
        lim = self.limits
        with self._lock:
            if self.broken:
                return False, "the budget ledger could not be written; refusing further requests (fail closed)", None
            req = self.requests + self._reserved["requests"] + 1
            tok = self.tokens + self._reserved["tokens"] + tokens
            if lim.get("max_requests") is not None and req > lim["max_requests"]:
                return False, f"request budget exhausted (max_requests={lim['max_requests']})", None
            if lim.get("max_total_tokens") is not None and tok > lim["max_total_tokens"]:
                return False, f"token budget would be exceeded (max_total_tokens={lim['max_total_tokens']})", None
            if lim.get("max_cost_usd") is not None or lim.get("max_cost_per_request_usd") is not None:
                if cost_micro is None:
                    return False, "a cost limit is set but this model has no configured price, so the cost cannot be bounded (fail closed)", None
                if lim.get("max_cost_per_request_usd") is not None and cost_micro > lim["max_cost_per_request_usd"] * _MICRO:
                    return False, f"worst-case cost of this request exceeds max_cost_per_request_usd={lim['max_cost_per_request_usd']}", None
                total = self.cost_micro + self._reserved["cost_micro"] + cost_micro
                if lim.get("max_cost_usd") is not None and total > lim["max_cost_usd"] * _MICRO:
                    return False, f"worst-case total cost would exceed max_cost_usd={lim['max_cost_usd']}", None
            res = {"requests": 1, "tokens": tokens, "cost_micro": cost_micro or 0}
            for k, v in res.items():
                self._reserved[k] += v
            return True, "reserved", res

    def settle(self, reservation: Mapping[str, int], *, tokens: int | None = None, cost_micro: int | None = None, release: bool = False) -> None:
        """``release``: the call provably consumed nothing (refused before sending / HTTP error status). Otherwise actual usage is
        booked, or the full worst-case reservation when usage is unknown (a timeout after sending may still have been billed)."""
        with self._lock:
            for k, v in reservation.items():
                self._reserved[k] -= v
            if release:
                return
            self.requests += 1
            self.tokens += reservation["tokens"] if tokens is None else tokens
            self.cost_micro += reservation["cost_micro"] if cost_micro is None else cost_micro
            self._persist()

    def _persist(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"requests": self.requests, "tokens": self.tokens, "cost_micro_usd": self.cost_micro}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            self.broken = True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"requests": self.requests, "tokens": self.tokens, "cost_usd": self.cost_micro / _MICRO, "limits": dict(self.limits),
                    "scope": "this process (+ persisted ledger if configured); NOT a distributed or provider-side limit"}


def estimate_tokens(text_bytes: int) -> int:
    """UPPER bound for budget reservation: one token is never shorter than one UTF-8 byte, so bytes bounds tokens for any script (a chars/4
    estimate under-counts Hebrew, CJK and code). It over-reserves; real usage is booked from the provider's report."""
    return max(1, int(text_bytes))


def cost_micro(price: Mapping[str, float] | None, tokens_in: int, tokens_out: int) -> int | None:
    if not price:
        return None
    return int(round((tokens_in * price["input_per_mtok_usd"] + tokens_out * price["output_per_mtok_usd"])))  # (tokens * USD/Mtok) == micro-USD


# ================================================================ transport
class _Conn:
    """One connection to a validated endpoint. The host is resolved HERE and every address is checked before connecting."""

    def __init__(self, ep: Mapping[str, Any], allow_loopback: bool, timeout: float):
        self.ep, self.timeout, self.allow_loopback = ep, timeout, allow_loopback
        self.conn: http.client.HTTPConnection | None = None
        self.closed = False  # set by the caller on timeout/cancel: a worker still resolving/connecting must not go on to send

    def connect(self) -> http.client.HTTPConnection:
        host, port = self.ep["host"], self.ep["port"]
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addrs = [i[4][0].split("%")[0] for i in infos]
        if not addrs or any(_blocked_address(a, self.allow_loopback) for a in addrs):
            raise EndpointError("host resolves to a private, link-local, CGNAT or otherwise refused address")
        loop_name = _is_loopback(host)
        if loop_name != all(ipaddress.ip_address(a).is_loopback or getattr(ipaddress.ip_address(a), "ipv4_mapped", None) is not None
                            and ipaddress.ip_address(a).ipv4_mapped.is_loopback for a in addrs):
            raise EndpointError("a loopback host name must resolve only to loopback, and a non-loopback name must not resolve to loopback")
        if self.closed:
            raise EndpointError("cancelled before connecting")
        sock = socket.create_connection((addrs[0], port), timeout=self.timeout)
        if self.closed:
            sock.close()
            raise EndpointError("cancelled before sending")
        if self.ep["scheme"] == "https":
            ctx = ssl.create_default_context()
            sock = ctx.wrap_socket(sock, server_hostname=host)
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=self.timeout, context=ctx)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=self.timeout)
        conn.sock = sock  # pre-connected socket to the validated address; Host header / SNI still carry the name
        self.conn = conn
        return conn

    def close(self) -> None:
        self.closed = True
        try:
            if self.conn is not None:
                self.conn.close()
        except Exception:  # noqa: BLE001 - best-effort teardown from another thread
            pass


def _http(ep: Mapping[str, Any], allow_loopback: bool, method: str, path: str, body: bytes | None, headers: Mapping[str, str],
          timeout: float, max_bytes: int, cancel) -> dict[str, Any]:
    """One bounded, cancellable HTTP exchange in a worker thread. Never raises."""
    box: dict[str, Any] = {}
    holder = _Conn(ep, allow_loopback, timeout)

    def work() -> None:
        try:
            conn = holder.connect()
            conn.request(method, ep["prefix"] + path, body=body, headers=dict(headers))
            resp = conn.getresponse()
            data = resp.read(max_bytes + 1)
            box.update(status=resp.status, headers={k.lower(): v for k, v in resp.getheaders()}, body=data, sent=True)
        except EndpointError as exc:
            box.update(error="endpoint", detail=str(exc), sent=False)
        except TimeoutError:
            box.update(error="timeout", sent=bool(getattr(holder.conn, "sock", None)))
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            box.update(error="transport", detail=type(exc).__name__, sent=bool(getattr(holder.conn, "sock", None)))

    t = threading.Thread(target=work, daemon=True)
    t.start()
    deadline = time.monotonic() + timeout
    while t.is_alive():
        if cancel is not None and cancel.is_set():
            holder.close()
            t.join(1)
            return {"error": "cancelled", "sent": True}
        if time.monotonic() > deadline:
            holder.close()
            t.join(1)
            return {"error": "timeout", "sent": True}
        t.join(0.02)
    holder.close()
    return box


# ================================================================ client
class Cancel:
    """Minimal cancel token (the execution runner's CancelToken also satisfies ``is_set``)."""

    def __init__(self):
        self._e = threading.Event()

    def set(self) -> None:
        self._e.set()

    def is_set(self) -> bool:
        return self._e.is_set()


def _scrub(text: str, secret: str | None) -> str:
    if secret:
        text = text.replace(secret, "[REDACTED]")
    return redact_text(text, keep_hashes=True)[0][:300]


class HttpGateway(GatewayAdapter):
    """Operational gateway adapter. ``status()`` is CONNECTED only after a successful ``probe()``; it is never assumed."""

    def __init__(self, config: Mapping[str, Any] | None = None, *, environ: Mapping[str, str] | None = None, events_path: str | os.PathLike | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.config = dict(config) if config is not None else load_gateway_config()
        self.environ = environ if environ is not None else os.environ
        self.budget = BudgetGuard(self.config.get("budget"))
        self.events: list[dict[str, Any]] = []
        self.events_path = Path(events_path) if events_path else None
        self._sleep = sleep
        self._probed: dict[str, dict[str, Any]] = {}
        self._current_secret: str | None = None

    # ---------------------------------------------------------------- state
    def _credential(self, spec: Mapping[str, Any]) -> tuple[str | None, str | None]:
        """``(secret, problem)``. A loopback provider may declare no credential; every other provider must have one."""
        env = spec.get("credential_env")
        if not env:
            host = urllib.parse.urlsplit(spec["base_url"] or "").hostname or ""
            return (None, None) if _is_loopback(host.lower()) else (None, "no credential_env configured for a non-loopback provider")
        value = self.environ.get(env)
        if not value:
            return None, f"environment variable {env} is not set"
        if not _CRED.fullmatch(value):
            return None, f"environment variable {env} does not hold a plausible credential (printable ASCII, 8-512 chars, no whitespace)"
        return value, None

    def provider_report(self, name: str) -> dict[str, Any]:
        spec = self.config["providers"].get(name)
        if spec is None:
            return {"provider": name, "state": NOT_CONNECTED, "reason": "provider is not configured"}
        if not spec["enabled"]:
            return {"provider": name, "state": NOT_CONNECTED, "reason": "disabled in config/model-gateway.yaml (opt-in)"}
        _, problem = self._credential(spec)
        if problem:
            return {"provider": name, "state": NOT_CONNECTED, "reason": problem}
        probed = self._probed.get(name)
        if probed and probed["ok"]:
            return {"provider": name, "state": CONNECTED, "reason": "probe succeeded", "models_listed": probed.get("models")}
        return {"provider": name, "state": NOT_VERIFIED, "reason": probed["reason"] if probed else "configured; connection not probed (no call made)"}

    def status(self) -> str:
        return CONNECTED if any(self.provider_report(n)["state"] == CONNECTED for n in self.config["providers"]) else NOT_CONNECTED

    def probe(self, name: str, cancel_token=None) -> dict[str, Any]:
        """``GET /v1/models`` with the credential: no model is run and nothing is spent. Records the outcome."""
        spec = self.config["providers"].get(name)
        rep = self.provider_report(name)
        if spec is None or rep["state"] == NOT_CONNECTED:
            return rep
        secret, _ = self._credential(spec)
        ep = validate_endpoint(spec["base_url"], spec["allowed_hosts"], spec["allow_loopback"])
        r = _http(ep, spec["allow_loopback"], "GET", "/v1/models", None, self._headers(secret), spec["timeout_seconds"], spec["max_response_bytes"], cancel_token)
        ok, reason, models = False, "", None
        if "error" in r:
            reason = f"probe failed: {r['error']} {_scrub(str(r.get('detail', '')), secret)}".strip()
        elif r["status"] != 200:
            reason = f"probe failed: HTTP {r['status']}"
        else:
            try:
                data = json.loads(r["body"])
                models = [m.get("id") for m in data.get("data", []) if isinstance(m, dict) and isinstance(m.get("id"), str)]
                ok, reason = True, "probe succeeded"
            except (ValueError, AttributeError, TypeError):
                reason = "probe failed: response is not the expected model listing"
        self._probed[name] = {"ok": ok, "reason": reason, "models": models}
        return self.provider_report(name)

    @staticmethod
    def _headers(secret: str | None) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "shabi-gateway/1"}
        if secret:
            h["Authorization"] = "Bearer " + secret
        return h

    # ---------------------------------------------------------------- request validation
    def _validate_request(self, spec: Mapping[str, Any], request: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        model = request.get("model")
        if not isinstance(model, str) or not _MODEL.fullmatch(model) or model not in spec["models"]:
            return None, f"model {model!r} is not in provider {spec['name']}'s models allowlist"
        msgs = request.get("messages")
        if not isinstance(msgs, list) or not (1 <= len(msgs) <= 200):
            return None, "messages must be a list of 1-200 items"
        clean: list[dict[str, str]] = []
        for m in msgs:
            if not isinstance(m, dict) or set(m) - {"role", "content"} or m.get("role") not in ROLES or not isinstance(m.get("content"), str) \
                    or "\x00" in m["content"]:
                return None, "each message must be {role: system|user|assistant, content: text} without NUL characters"
            clean.append({"role": m["role"], "content": m["content"]})
        max_tokens = request.get("max_tokens", min(1024, spec["max_output_tokens"]))
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not (1 <= max_tokens <= spec["max_output_tokens"]):
            return None, f"max_tokens must be an integer between 1 and {spec['max_output_tokens']}"
        temperature = request.get("temperature")
        if temperature is not None and (isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not (0 <= temperature <= 2)):
            return None, "temperature must be a number between 0 and 2"
        return {"model": model, "messages": clean, "max_tokens": max_tokens, "temperature": temperature}, None

    # ---------------------------------------------------------------- one provider
    def _event(self, **kw: Any) -> None:
        kw["time"] = datetime.now(timezone.utc).isoformat()
        self.events.append(kw)
        if self.events_path:
            try:
                self.events_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.events_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(kw, sort_keys=True) + "\n")
            except OSError:
                pass

    def _call_provider(self, name: str, request: Mapping[str, Any], cancel_token, deadline: float) -> dict[str, Any]:
        spec = self.config["providers"].get(name)
        if spec is None or not spec["enabled"]:
            return {"status": NOT_CONNECTED, "reason": f"provider {name} is not configured or not enabled", "provider": name}
        secret, problem = self._credential(spec)
        if problem:
            return {"status": NOT_CONNECTED, "reason": problem, "provider": name}
        self._current_secret = secret
        body_req, bad = self._validate_request(spec, request)
        if bad:
            return {"status": INVALID_REQUEST, "reason": bad, "provider": name}
        classification = str(request.get("data_classification") or "CONFIDENTIAL").upper()  # unknown classification is treated as the strictest common default
        if classification not in spec["allowed_data_classifications"]:
            return {"status": BLOCKED_BY_POLICY, "provider": name,
                    "reason": f"data classification {classification} is not allowed for provider {name} (allowed: {spec['allowed_data_classifications']})"}
        redactions = 0
        for m in body_req["messages"]:
            clean, n = redact_text(m["content"], keep_hashes=True)
            if n:
                redactions += n
                if spec["on_secret"] == "block":
                    return {"status": BLOCKED_BY_POLICY, "provider": name,
                            "reason": f"secret-shaped content detected in the request ({n} span(s) in one message); nothing was sent"}
                m["content"] = clean
        payload = {"model": body_req["model"], "messages": body_req["messages"], "max_tokens": body_req["max_tokens"], "stream": False}
        if body_req["temperature"] is not None:
            payload["temperature"] = body_req["temperature"]
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if len(body) > spec["max_request_bytes"]:
            return {"status": INVALID_REQUEST, "provider": name, "reason": f"request is {len(body)} bytes; the limit is {spec['max_request_bytes']}"}
        try:
            ep = validate_endpoint(spec["base_url"], spec["allowed_hosts"], spec["allow_loopback"])
        except EndpointError as exc:
            return {"status": NOT_CONNECTED, "provider": name, "reason": f"endpoint refused: {exc}"}
        est_in = estimate_tokens(sum(len(m["content"].encode("utf-8")) + 8 for m in body_req["messages"]))
        price = spec["pricing"].get(body_req["model"])
        worst_cost = cost_micro(price, est_in, body_req["max_tokens"])
        req_hash = hashlib.sha256(body).hexdigest()
        attempts = 0
        last: dict[str, Any] = {}
        for attempt in range(spec["max_retries"] + 1):
            if cancel_token is not None and cancel_token.is_set():
                return {"status": CANCELLED, "provider": name, "reason": "cancelled before sending", "attempts": attempts}
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {"status": TIMED_OUT, "provider": name, "reason": "total deadline exhausted", "attempts": attempts}
            ok, why, reservation = self.budget.reserve(est_in + body_req["max_tokens"], worst_cost)
            if not ok:
                return {"status": BLOCKED_BY_BUDGET, "provider": name, "reason": why, "attempts": attempts}
            attempts += 1
            t0 = time.monotonic()
            r = _http(ep, spec["allow_loopback"], "POST", "/v1/chat/completions", body, self._headers(secret),
                      min(spec["timeout_seconds"], remaining), spec["max_response_bytes"], cancel_token)
            latency = int((time.monotonic() - t0) * 1000)
            ev = {"provider": name, "model": body_req["model"], "attempt": attempts, "latency_ms": latency, "request_sha256": req_hash,
                  "request_bytes": len(body), "classification": classification, "redactions": redactions}
            if "error" in r:
                err = r["error"]
                # connection refused / endpoint refused before sending: nothing was consumed. Timeout/transport/cancel after sending: assume billed (worst case).
                self.budget.settle(reservation, release=not r.get("sent"))
                self._event(**ev, outcome=err, tokens_in=None, tokens_out=None, cost_usd=None, cost_status=NOT_VERIFIED)
                if err == "cancelled":
                    return {"status": CANCELLED, "provider": name, "reason": "cancelled", "attempts": attempts}
                last = {"status": TIMED_OUT if err == "timeout" else FAILED, "provider": name, "attempts": attempts,
                        "reason": _scrub(f"{err}: {r.get('detail', '')}", secret), "retryable": err in ("timeout", "transport")}
            elif r["status"] != 200:
                # only a plain client error (4xx other than 408) is treated as unbilled; 5xx/408/3xx may have consumed provider resources
                self.budget.settle(reservation, release=400 <= r["status"] < 500 and r["status"] != 408)
                self._event(**ev, outcome=f"http_{r['status']}", tokens_in=None, tokens_out=None, cost_usd=None, cost_status=NOT_VERIFIED)
                if 300 <= r["status"] < 400:
                    return {"status": FAILED, "provider": name, "attempts": attempts, "reason": "redirects are refused", "retryable": False}
                last = {"status": FAILED, "provider": name, "attempts": attempts, "http_status": r["status"],
                        "reason": f"provider returned HTTP {r['status']}", "retryable": r["status"] in RETRYABLE_STATUS}
                if last["retryable"] and r["status"] == 429:
                    last["retry_after"] = _retry_after(r.get("headers", {}))
            else:
                try:
                    parsed = self._parse_response(r, spec, body_req)
                except (RecursionError, MemoryError):
                    parsed = {"error": "response could not be parsed safely (nesting/size)"}
                if "error" in parsed:
                    # the provider consumed the request but returned something unusable: book the worst case, never retry silently
                    self.budget.settle(reservation)
                    self._event(**ev, outcome="invalid_response", tokens_in=None, tokens_out=None, cost_usd=None, cost_status=NOT_VERIFIED)
                    return {"status": FAILED, "provider": name, "attempts": attempts, "reason": parsed["error"], "retryable": False}
                u = parsed["usage"]
                tin, tout = u.get("prompt_tokens"), u.get("completion_tokens")
                actual_cost = cost_micro(price, tin, tout) if tin is not None and tout is not None else None
                if tin is None or tout is None:
                    self.budget.settle(reservation)  # usage not reported: book the worst case
                else:
                    self.budget.settle(reservation, tokens=tin + tout, cost_micro=actual_cost if actual_cost is not None else reservation["cost_micro"])
                self._event(**ev, outcome="served", http_status=200, tokens_in=tin, tokens_out=tout,
                            cost_usd=None if actual_cost is None else actual_cost / _MICRO,
                            cost_status="COMPUTED_FROM_CONFIGURED_PRICES_NOT_INVOICE_VERIFIED" if actual_cost is not None else NOT_VERIFIED)
                served = parsed["actual_model"]
                return {"status": SERVED, "provider": name, "requested_model": body_req["model"], "actual_model": served,
                        "actual_provider": name, "actual_model_verified": served == body_req["model"],
                        "actual_model_basis": "provider_self_reported_in_response", "text": parsed["text"],
                        "response_redactions": parsed["redactions"], "request_redactions": redactions, "attempts": attempts,
                        "usage": {"prompt_tokens": tin, "completion_tokens": tout,
                                  "usage_status": "PROVIDER_REPORTED" if tin is not None and tout is not None else NOT_VERIFIED,
                                  "cost_usd": None if actual_cost is None else actual_cost / _MICRO,
                                  "cost_status": "COMPUTED_FROM_CONFIGURED_PRICES_NOT_INVOICE_VERIFIED" if actual_cost is not None else NOT_VERIFIED},
                        "latency_ms": latency, "request_sha256": req_hash}
            if not last.get("retryable") or attempt >= spec["max_retries"]:
                break
            delay = min(spec["backoff_seconds"] * (2 ** attempt), 30.0)
            if last.get("retry_after") is not None:
                delay = min(max(delay, float(last["retry_after"])), 30.0)
            if delay >= deadline - time.monotonic():
                break
            end = time.monotonic() + delay
            while time.monotonic() < end:  # cancellable back-off
                if cancel_token is not None and cancel_token.is_set():
                    return {"status": CANCELLED, "provider": name, "reason": "cancelled during back-off", "attempts": attempts}
                self._sleep(min(0.05, max(0.0, end - time.monotonic())))
        return last or {"status": FAILED, "provider": name, "reason": "no attempt was made", "attempts": attempts}

    def _parse_response(self, r: Mapping[str, Any], spec: Mapping[str, Any], body_req: Mapping[str, Any]) -> dict[str, Any]:
        if len(r["body"]) > spec["max_response_bytes"]:
            return {"error": f"response exceeds max_response_bytes={spec['max_response_bytes']}"}
        if "json" not in str(r.get("headers", {}).get("content-type", "")).lower():
            return {"error": "response is not JSON (content-type)"}
        try:
            data = json.loads(r["body"])
            model = data["model"]
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            return {"error": "response does not have the expected shape (model, choices[0].message.content)"}
        if not isinstance(model, str) or not _MODEL.fullmatch(model) or not isinstance(content, str):
            return {"error": "response model/content have invalid types"}
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        out_usage: dict[str, int | None] = {}
        for k in ("prompt_tokens", "completion_tokens"):
            v = usage.get(k)
            out_usage[k] = v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10**9 else None
        text, n = redact_text(content, keep_hashes=True)
        secret = self._current_secret
        if secret and secret in text:
            text, n = text.replace(secret, "[REDACTED]"), n + 1
        return {"actual_model": model, "text": text, "redactions": n, "usage": out_usage}

    # ---------------------------------------------------------------- public contract
    def complete(self, request: Mapping[str, Any], decision: Mapping[str, Any], *, cancel_token=None,
                 decide: Callable[[dict[str, Any]], Mapping[str, Any]] | None = None) -> dict[str, Any]:
        """Execute ONE request that ``decision`` ALLOWed. Fallback providers are tried only if ``decide`` (policy re-evaluation for the
        fallback provider/model) also ALLOWs; without ``decide`` no fallback is attempted."""
        provider = request.get("provider")
        if not _decision_covers(decision, request):
            return {"status": BLOCKED_BY_POLICY, "actual_model_verified": False,
                    "reason": "no ALLOW policy decision that covers this provider, model and data classification; nothing was sent"}
        if self.config["providers"].get(provider) is None:
            return {"status": NOT_CONNECTED, "actual_model_verified": False, "reason": f"provider {provider!r} is not configured"}
        total = self.config["providers"][provider]["total_timeout_seconds"]
        deadline = time.monotonic() + total
        result = self._call_provider(provider, request, cancel_token, deadline)
        tried = [provider]
        if result["status"] not in (SERVED,) and result.get("retryable") is not False and result["status"] in (FAILED, TIMED_OUT, NOT_CONNECTED):
            for fb in self.config["providers"][provider]["fallback"]:
                if decide is None or fb in tried or not self.config["providers"][fb]["enabled"]:
                    continue
                fb_models = self.config["providers"][fb]["models"]
                fb_req = {**request, "provider": fb, "model": fb_models[0], "fallback_from_provider": provider, "fallback_provider_changed": True}
                fb_decision = decide(fb_req)
                if not _decision_covers(fb_decision, fb_req):
                    tried.append(fb)
                    continue
                tried.append(fb)
                again = self._call_provider(fb, fb_req, cancel_token, deadline)
                if again["status"] == SERVED:
                    again["fallback_used"] = True
                    again["fallback_from"] = provider
                    again["requested_model"] = request.get("model")
                    again["tried"] = tried
                    result = again
                    break
        result.setdefault("fallback_used", False)
        result.setdefault("actual_model_verified", False)
        result["tried"] = tried
        return result


def _decision_covers(decision: Any, request: Mapping[str, Any]) -> bool:
    """An ALLOW decision counts only for the provider, model and data classification it was made for (``decision['inputs']``)."""
    if not isinstance(decision, Mapping) or decision.get("decision") != "ALLOW" or decision.get("provider") != request.get("provider"):
        return False
    inputs = decision.get("inputs")
    if not isinstance(inputs, Mapping) or inputs.get("model") != request.get("model"):
        return False
    want = str(request.get("data_classification") or "CONFIDENTIAL").upper()
    return str(inputs.get("data_classification") or "CONFIDENTIAL").upper() == want


def _retry_after(headers: Mapping[str, str]) -> float | None:
    v = headers.get("retry-after")
    try:
        return max(0.0, float(v)) if v is not None else None
    except ValueError:
        return None


__all__ = ["BLOCKED_BY_BUDGET", "BLOCKED_BY_POLICY", "BudgetGuard", "CANCELLED", "CONNECTED", "Cancel", "EndpointError", "FAILED", "GatewayConfigError",
           "HttpGateway", "INVALID_REQUEST", "NOT_CONNECTED", "NOT_VERIFIED", "SERVED", "TIMED_OUT", "load_gateway_config", "validate_endpoint"]
