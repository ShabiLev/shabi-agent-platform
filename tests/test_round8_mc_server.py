"""Round 8 (LOW): Mission Control server drains with a short socket timeout under a hard deadline, and caps handler threads."""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import mc_fixtures as F  # noqa: E402

from shabi_platform.mission_control.config import load_config  # noqa: E402
from shabi_platform.mission_control.server import make_server, serve_in_thread  # noqa: E402

TOKEN = "tok-" + "x" * 30


@pytest.fixture
def home(tmp_path):
    return F.make_home(tmp_path)


def _start(home, **server_cfg):
    home.cfg["server"].update(server_cfg)
    httpd = make_server(home, port=0, ingest_token=TOKEN)
    serve_in_thread(httpd)
    return httpd


def _stop(httpd):
    httpd.shutdown()
    httpd.server_close()


def _connect(httpd):
    return socket.create_connection(("127.0.0.1", httpd.server_address[1]), timeout=10)


def test_default_max_connections_is_64():
    assert load_config()["server"]["max_connections"] == 64


def test_slow_drip_oversized_body_is_cut_off_by_the_drain_deadline(home):
    httpd = _start(home, request_timeout_seconds=10, max_body_bytes=1000)
    try:
        s = _connect(httpd)
        port = httpd.server_address[1]
        s.sendall((f"POST /api/v1/projects/alpha/ingest HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nX-MC-Token: {TOKEN}\r\n"
                   "Content-Type: application/json\r\nContent-Length: 5000000\r\n\r\n").encode())
        stop = threading.Event()

        def drip():
            while not stop.is_set():
                try:
                    s.sendall(b"x")
                except OSError:
                    return
                time.sleep(0.3)  # one byte just inside any per-recv timeout

        t = threading.Thread(target=drip, daemon=True)
        t.start()
        t0 = time.monotonic()
        s.settimeout(8)
        data = b""
        try:
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
        except OSError:
            pass
        elapsed = time.monotonic() - t0
        stop.set()
        s.close()
        assert b" 413 " in data.split(b"\r\n", 1)[0], data[:80]
        assert elapsed < 4.5, f"drain held the handler for {elapsed:.1f}s (deadline is 2s, socket timeout 0.5s)"
    finally:
        _stop(httpd)


def test_drain_uses_a_short_socket_timeout_and_checks_the_deadline_per_read():
    """Unit-level: a socketpair that never sends is abandoned after ~0.5s per read, within the total deadline."""
    from shabi_platform.mission_control import server as srv
    src = Path(srv.__file__).read_text(encoding="utf-8")
    assert "DRAIN_SOCKET_TIMEOUT = 0.5" in src and "settimeout(min(self.DRAIN_SOCKET_TIMEOUT, remaining))" in src
    a, b = socket.socketpair()
    try:
        class H:  # the bound method only needs these attributes
            DRAIN_CAP_BYTES = 1 << 20
            DRAIN_DEADLINE_SECONDS = 2.0
            DRAIN_SOCKET_TIMEOUT = 0.5
            connection = b
            rfile = b.makefile("rb")

        # extract the handler class's _drain via a throwaway server
        import types
        from shabi_platform.mission_control.server import make_server as ms
        httpd = ms(F.make_home(Path(__import__("tempfile").mkdtemp())), port=0)
        try:
            drain = httpd.RequestHandlerClass._drain
        finally:
            httpd.server_close()
        t0 = time.monotonic()
        drain(H(), 1 << 20)
        assert time.monotonic() - t0 < 1.5  # one 0.5s timeout, then it gives up
        assert isinstance(types.SimpleNamespace(), object)
    finally:
        a.close()
        b.close()


def test_connection_flood_beyond_the_cap_gets_an_immediate_503(home):
    httpd = _start(home, max_connections=3, request_timeout_seconds=10)
    idle = []
    try:
        for _ in range(3):
            idle.append(_connect(httpd))
        time.sleep(0.3)  # let the three handler threads start and block reading
        t0 = time.monotonic()
        extra = _connect(httpd)
        extra.settimeout(3)
        data = extra.recv(4096)
        assert data.startswith(b"HTTP/1.0 503"), data[:40]
        assert time.monotonic() - t0 < 1.5
        extra.close()
        # a 4th..Nth connection never starts a thread: the active handler count stays at the cap
        flood = [_connect(httpd) for _ in range(20)]
        for f in flood:
            f.settimeout(3)
            assert f.recv(64).startswith(b"HTTP/1.0 503")
            f.close()
        assert threading.active_count() < 40
    finally:
        for c in idle:
            c.close()
        _stop(httpd)


def test_slots_are_released_so_new_connections_work_after_the_flood(home):
    httpd = _start(home, max_connections=2, request_timeout_seconds=10)
    try:
        held = [_connect(httpd), _connect(httpd)]
        time.sleep(0.2)
        for c in held:
            c.close()
        deadline = time.monotonic() + 5
        ok = False
        while time.monotonic() < deadline and not ok:
            s = _connect(httpd)
            s.sendall(b"GET /api/v1/projects HTTP/1.0\r\nHost: 127.0.0.1:%d\r\n\r\n" % httpd.server_address[1])
            s.settimeout(3)
            first = s.recv(64)
            s.close()
            ok = first.startswith(b"HTTP/1.0 ") and not first.startswith(b"HTTP/1.0 503")
            if not ok:
                time.sleep(0.1)
        assert ok, "slots were not released after the held connections closed"
    finally:
        _stop(httpd)
