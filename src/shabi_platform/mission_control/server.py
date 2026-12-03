"""Localhost-only, read-only-by-default Mission Control HTTP server (stdlib ``http.server``).

Security posture (see docs/adr/ADR-mission-control.md and docs/MISSION_CONTROL.md):
* binds 127.0.0.1 only; a non-loopback bind needs ``allow_remote=True``, an IP LITERAL (hostnames are refused before
  binding) and a READ TOKEN: every ``/api/`` GET then needs it in ``X-MC-Read-Token`` (or ``Authorization: Bearer``). The
  transport is still plain HTTP (no TLS): the token and the data cross the network in clear text. Put it behind an
  SSH tunnel / TLS-terminating proxy; static assets (no project data) stay public so the page can load
* GET only. The single mutating route (``POST /api/v1/projects/<id>/ingest``) exists only when an ingest token is
  configured, requires that per-session random token in ``X-MC-Token`` (constant-time compare), JSON content type
  (which cross-origin forms cannot send without a CORS preflight, and no CORS headers are ever emitted), a matching
  Origin when one is sent, and a body size cap
* Host header allow-list (DNS-rebinding defence); static files are served from a fixed in-memory allow-list built from
  the package ``static`` directory, so no request path is ever joined onto a filesystem path
* strict CSP (no inline script/style), nosniff, no-store, frame-ancestors none; no arbitrary exec/shell endpoints
* GET /api/v1/catalog is a read-only listing of registered capabilities and hub entries (no project data, no mutation)
* a project id can only select that project's partition; ids are validated and unknown ids are a uniform 404
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .config import McError, valid_project_id
from .store import MissionControlStore, report_markdown

STATIC_DIR = Path(__file__).resolve().parent / "static"
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml"}
TASK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SESSION_RE = TASK_RE
STATES = {"planned", "running", "blocked", "failed", "review-needed", "verified", "completed", "cancelled", "unknown"}
EVENT_TYPES = {"session.start", "session.end", "task.state", "task.action", "tool.call", "error", "retry", "approval", "blocker",
               "checkpoint", "review", "evidence", "artifact", "usage", "vcs", "runtime"}
ROUTE = re.compile(r"^/api/v1/projects/([^/]+)/(summary|tasks|sessions|events|report|ingest)$")
TASK_ROUTE = re.compile(r"^/api/v1/projects/([^/]+)/tasks/([^/]+)$")


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class BindRefused(McError):
    pass


def ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def make_server(store: MissionControlStore, host: str = "127.0.0.1", port: int = 8765, *, ingest_token: str | None = None,
                allow_remote: bool = False, allowed_hosts: tuple[str, ...] = (), catalog_root: Any = None,
                catalog_hub_dir: Any = None, read_token: str | None = None) -> ThreadingHTTPServer:
    if not is_loopback(host) and not allow_remote:
        raise BindRefused(f"refusing to bind non-loopback address {host!r}; Mission Control is localhost-only "
                          "(pass --allow-remote to override; this exposes local project data to your network)")
    if host != "localhost" and not ip_literal(host):  # BEFORE any bind: a hostname can resolve anywhere
        raise BindRefused(f"refusing host {host!r}: only IP literals are accepted for --host (hostnames can resolve to an "
                          "unintended interface)")
    cfg = store.cfg["server"]
    if host == "localhost":
        host = "127.0.0.1"
    remote = not is_loopback(host)
    if remote and not read_token:
        read_token = secrets.token_urlsafe(32)  # reads are never unauthenticated off-loopback; the caller must publish it
    if not remote:
        read_token = None
    deadline_s = float(cfg.get("ingest_deadline_seconds", 15))
    files = {}
    for p in STATIC_DIR.iterdir():
        if p.is_file() and p.suffix in MIME and not p.is_symlink():
            files["/" + p.name] = (p.read_bytes(), MIME[p.suffix])
    files["/"] = files["/index.html"]
    catalog_cache: dict[str, Any] = {"at": 0.0, "body": None}
    catalog_lock = threading.Lock()

    def catalog_view() -> dict:
        """Read-only capability catalog (registries + skill-hub entries); cached for a few seconds."""
        with catalog_lock:
            now = time.monotonic()
            if catalog_cache["body"] is None or now - catalog_cache["at"] > 5.0:
                from .catalog import build_catalog
                catalog_cache["body"], catalog_cache["at"] = build_catalog(catalog_root, catalog_hub_dir), now
            return catalog_cache["body"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "MissionControl"
        sys_version = ""
        timeout = float(cfg["request_timeout_seconds"])
        protocol_version = "HTTP/1.0"

        # ---- infrastructure
        def log_message(self, *a: Any) -> None:  # no request logging (paths may contain identifiers)
            return

        def _headers(self, status: int, ctype: str, length: int, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Security-Policy", cfg["csp"])
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        DRAIN_CAP_BYTES = 1 << 20
        DRAIN_DEADLINE_SECONDS = 2.0
        LINGER_BYTES = 64 * 1024
        LINGER_SECONDS = 0.25

        def finish(self) -> None:
            """Lingering close. After the response, half-close our side and discard a small, strictly bounded amount
            of inbound data before closing. Closing a socket that still holds unread request data makes the OS send
            a reset, which can destroy the response (seen on Windows as ConnectionAbortedError) for ANY early
            rejection (401, 403, 405, 415 ...) of a request that carries a body. The caps (64 KiB, 0.25 s per
            connection, connections themselves capped) keep this from being a resource-exhaustion lever."""
            try:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                end = time.monotonic() + self.LINGER_SECONDS
                left = self.LINGER_BYTES
                while left > 0 and time.monotonic() < end:
                    self.connection.settimeout(max(end - time.monotonic(), 0.01))
                    chunk = self.connection.recv(min(8192, left))
                    if not chunk:
                        break
                    left -= len(chunk)
            except (OSError, ValueError):
                pass
            finally:
                super().finish()
        DRAIN_SOCKET_TIMEOUT = 0.5

        def _drain(self, length: int) -> None:
            """Discard up to DRAIN_CAP_BYTES of an unwanted request body within a short TOTAL deadline. A short socket
            timeout is set BEFORE reading and the deadline is checked per read, so a slow-drip sender cannot hold the
            thread for the (much longer) per-request timeout on each recv."""
            left = min(length, self.DRAIN_CAP_BYTES)
            deadline = time.monotonic() + self.DRAIN_DEADLINE_SECONDS
            while left > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                try:
                    self.connection.settimeout(min(self.DRAIN_SOCKET_TIMEOUT, remaining))
                    chunk = self.rfile.read1(min(65536, left)) if hasattr(self.rfile, "read1") else self.rfile.read(min(4096, left))
                except (OSError, ValueError):  # includes socket.timeout: give up draining, the 413 is still sent
                    return
                if not chunk:
                    return
                left -= len(chunk)

        def _json(self, status: int, obj: Any, extra: dict | None = None) -> None:
            body = (json.dumps(obj, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e")
                    .replace("&", "\\u0026").encode("ascii"))
            self._headers(status, "application/json; charset=utf-8", len(body), extra)
            self.wfile.write(body)

        def _err(self, status: int, code: str, message: str, extra: dict | None = None) -> None:
            self._json(status, {"error": code, "message": message}, extra)

        @staticmethod
        def _safe(fn) -> None:
            try:
                fn()
            except OSError:
                pass

        def _host_ok(self) -> bool:
            h = (self.headers.get("Host") or "").strip().lower()
            return bool(h) and h in self.server.allowed_hosts

        def _guard(self) -> bool:
            if not self._host_ok():
                self._err(403, "bad_host", "Host header is not allowed")
                return False
            return True

        def _read_ok(self) -> bool:
            """Off-loopback every /api/ read needs the read token (constant-time compare)."""
            if not read_token:
                return True
            supplied = self.headers.get("X-MC-Read-Token") or ""
            auth = self.headers.get("Authorization") or ""
            if not supplied and auth.lower().startswith("bearer "):
                supplied = auth[7:].strip()
            return hmac.compare_digest(supplied.encode("utf-8", "replace"), read_token.encode())

        # ---- verbs
        def do_GET(self) -> None:
            if not self._guard():
                return
            try:
                self._get()
            except McError as exc:
                self._safe(lambda: self._err(400, "bad_request", str(exc)[:200]))
            except (ConnectionError, TimeoutError, OSError):
                return  # client went away / timed out
            except Exception:  # never leak internals
                self._safe(lambda: self._err(500, "internal_error", "internal error"))

        def _deny(self) -> None:
            if not self._guard():
                return
            self._err(405, "method_not_allowed", "this method is not allowed", {"Allow": "GET"})

        do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = _deny

        def do_POST(self) -> None:
            if not self._guard():
                return
            try:
                self._post()
            except McError as exc:
                self._safe(lambda: self._err(400, "bad_request", str(exc)[:300]))
            except (ConnectionError, TimeoutError, OSError):
                return
            except Exception:
                self._safe(lambda: self._err(500, "internal_error", "internal error"))

        # ---- GET
        def _qs(self, q: str) -> dict[str, str]:
            if len(q) > 1000:
                raise McError("query string too long")
            out = {}
            for k, vs in parse_qs(q, keep_blank_values=False, max_num_fields=10).items():
                out[k] = vs[-1]
            return out

        def _int(self, qs: dict, key: str, default: int, lo: int, hi: int) -> int:
            if key not in qs:
                return default
            try:
                v = int(qs[key])
            except ValueError:
                raise McError(f"{key} must be an integer") from None
            if not lo <= v <= hi:
                raise McError(f"{key} must be between {lo} and {hi}")
            return v

        def _get(self) -> None:
            parts = urlsplit(self.path)
            path = parts.path
            if path in files:
                body, ctype = files[path]
                self._headers(200, ctype, len(body), {"Cache-Control": "no-cache"})
                self.wfile.write(body)
                return
            if not path.startswith("/api/v1/"):
                return self._err(404, "not_found", "not found")
            if not self._read_ok():
                return self._err(401, "unauthorized", "a read token is required when bound to a non-loopback address "
                                 "(X-MC-Read-Token)", {"WWW-Authenticate": "Bearer"})
            qs = self._qs(parts.query)
            maxq, defq = int(cfg["max_query_limit"]), int(cfg["default_query_limit"])
            if path == "/api/v1/health":
                return self._json(200, {"status": "ok", "api": "v1", "demo": store.demo, "ingest_enabled": bool(ingest_token),
                                        "read_only": not ingest_token})
            if path == "/api/v1/projects":
                return self._json(200, {"projects": store.projects(), "demo": store.demo})
            if path == "/api/v1/catalog":  # read-only; not project data, so project isolation does not apply
                return self._json(200, catalog_view())
            m = TASK_ROUTE.match(path)
            if m:
                model = self._model(m.group(1))
                if model is None:
                    return
                if not TASK_RE.fullmatch(m.group(2)):
                    return self._err(404, "not_found", "task not found")
                d = model.task_detail(m.group(2))
                return self._json(200, d) if d else self._err(404, "not_found", "task not found")
            m = ROUTE.match(path)
            if not m:
                return self._err(404, "not_found", "not found")
            pid, what = m.groups()
            if what == "ingest":
                return self._err(405, "method_not_allowed", "ingest is POST-only", {"Allow": "POST"})
            model = self._model(pid)
            if model is None:
                return
            if what == "summary":
                return self._json(200, model.summary())
            if what == "tasks":
                status, session = qs.get("status"), qs.get("session")
                if status and status not in STATES:
                    raise McError("unknown status filter")
                if session and not SESSION_RE.fullmatch(session):
                    raise McError("invalid session filter")
                q = qs.get("q")
                if q and len(q) > 200:
                    raise McError("search text too long")
                return self._json(200, model.list_tasks(session=session, status=status, q=q, limit=self._int(qs, "limit", defq, 1, maxq),
                                                        offset=self._int(qs, "offset", 0, 0, 1_000_000)))
            if what == "sessions":
                return self._json(200, model.list_sessions(limit=self._int(qs, "limit", defq, 1, maxq),
                                                           offset=self._int(qs, "offset", 0, 0, 1_000_000)))
            if what == "events":
                typ = qs.get("type")
                if typ and typ not in EVENT_TYPES:
                    raise McError("unknown event type filter")
                task, session = qs.get("task"), qs.get("session")
                for v in (task, session):
                    if v and not TASK_RE.fullmatch(v):
                        raise McError("invalid filter")
                before = self._int(qs, "before_seq", 0, 0, 10**12) or None
                return self._json(200, model.list_events(limit=self._int(qs, "limit", defq, 1, maxq), before_seq=before, task=task,
                                                         session=session, type_=typ))
            if what == "report":
                fmt = qs.get("format", "json")
                if fmt not in ("json", "md"):
                    raise McError("format must be json or md")
                rep = model.report()
                if fmt == "json":
                    return self._json(200, rep, {"Content-Disposition": f'attachment; filename="mission-control-{pid}.json"'})
                body = report_markdown(rep).encode("utf-8")
                self._headers(200, "text/markdown; charset=utf-8", len(body), {"Content-Disposition": f'attachment; filename="mission-control-{pid}.md"'})
                self.wfile.write(body)
                return
            return self._err(404, "not_found", "not found")

        def _model(self, pid: str):
            model = store.model(pid) if valid_project_id(pid) else None
            if model is None:
                self._err(404, "not_found", "project not found")
            return model

        def _read_body(self, length: int) -> bytes:
            """Read exactly ``length`` bytes under ONE total deadline (a slow-drip POST cannot hold a thread open by
            sending a byte just inside the per-recv timeout)."""
            end = time.monotonic() + deadline_s
            chunks: list[bytes] = []
            got = 0
            while got < length:
                left = end - time.monotonic()
                if left <= 0:
                    raise McError("request body not received within the total deadline")
                try:
                    self.connection.settimeout(min(left, float(cfg["request_timeout_seconds"])))
                except OSError:
                    raise McError("connection closed") from None
                piece = self.rfile.read1(min(8192, length - got)) if hasattr(self.rfile, "read1") else self.rfile.read(min(8192, length - got))
                if not piece:
                    raise McError("truncated body")
                chunks.append(piece)
                got += len(piece)
            return b"".join(chunks)

        # ---- POST (disabled unless an ingest token was configured)
        def _post(self) -> None:
            parts = urlsplit(self.path)
            m = ROUTE.match(parts.path)
            if not ingest_token or not m or m.group(2) != "ingest":
                return self._err(405 if ingest_token else 403, "ingest_disabled" if not ingest_token else "method_not_allowed",
                                 "this server is read-only (ingestion is disabled)" if not ingest_token else "not allowed",
                                 {"Allow": "GET"})
            supplied = self.headers.get("X-MC-Token") or ""
            if not hmac.compare_digest(supplied.encode(), ingest_token.encode()):
                return self._err(401, "unauthorized", "missing or invalid X-MC-Token")
            # From here the caller is authenticated. Every early rejection first discards a BOUNDED amount of the
            # unread request body: answering and closing with unread data makes the OS reset the connection, which
            # can destroy the error response before the client reads it (Windows: ConnectionAbortedError).
            try:
                declared = max(int(self.headers.get("Content-Length") or "0"), 0)
            except ValueError:
                declared = 0

            def reject(status: int, code: str, message: str) -> None:
                self._drain(declared)
                return self._err(status, code, message)

            origin = self.headers.get("Origin")
            if origin and origin.lower() not in {f"http://{h}" for h in self.server.allowed_hosts}:
                return reject(403, "bad_origin", "cross-origin request refused")
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return reject(403, "bad_origin", "cross-site request refused")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return reject(415, "unsupported_media_type", "Content-Type must be application/json")
            try:
                length = int(self.headers.get("Content-Length") or "")
            except ValueError:
                return self._err(411, "length_required", "Content-Length is required")
            if length < 0 or length > int(cfg["max_body_bytes"]):
                # Read (and discard) a BOUNDED amount of the unread body before answering. Closing a socket that
                # still has unread data makes the OS send a reset, which can destroy the 413 response before the
                # client reads it (seen as ConnectionAbortedError on Windows). The cap and deadline keep this
                # from becoming a way to make the server read unbounded data.
                self._drain(max(length, 0))
                return self._err(413, "payload_too_large", "request body too large")
            pid = m.group(1)
            if not valid_project_id(pid):
                return reject(404, "not_found", "project not found")
            raw = self._read_body(length)
            try:
                doc = json.loads(raw)
            except ValueError:
                raise McError("body is not valid JSON") from None
            events = doc.get("events") if isinstance(doc, dict) and "events" in doc else [doc]
            if not isinstance(events, list):
                raise McError("events must be a list")
            self._json(200, store.ingest(pid, events))

    max_connections = max(1, int(cfg.get("max_connections", 64)))

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False
        _slots = threading.BoundedSemaphore(max_connections)

        def process_request(self, request, client_address) -> None:
            """Cap concurrent handler threads: beyond ``max_connections`` the connection is answered 503 IMMEDIATELY (no
            thread is started) so a flood of idle/slow connections cannot exhaust the process."""
            if not self._slots.acquire(blocking=False):
                try:
                    request.settimeout(0.5)
                    request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nRetry-After: 1\r\n"
                                    b"Connection: close\r\n\r\n")
                except OSError:
                    pass
                self.shutdown_request(request)
                return
            try:
                super().process_request(request, client_address)
            except BaseException:
                self._slots.release()
                raise

        def process_request_thread(self, request, client_address) -> None:
            try:
                super().process_request_thread(request, client_address)
            finally:
                self._slots.release()

        def handle_error(self, request, client_address) -> None:  # no tracebacks (they can carry paths/identifiers)
            return

    httpd = Server((host, port), Handler)
    bound = httpd.server_address
    p = bound[1]
    allowed = {f"127.0.0.1:{p}", f"localhost:{p}", f"[::1]:{p}"}
    if allow_remote:
        allowed |= {h.lower() for h in allowed_hosts}
        if not ipaddress.ip_address(host).is_unspecified:
            allowed.add(f"[{host}]:{p}".lower() if ":" in host else f"{host}:{p}".lower())
    httpd.allowed_hosts = allowed  # type: ignore[attr-defined]
    httpd.read_token = read_token  # type: ignore[attr-defined]  (None on loopback)
    return httpd


def serve_in_thread(httpd: ThreadingHTTPServer) -> threading.Thread:
    t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    t.start()
    return t
