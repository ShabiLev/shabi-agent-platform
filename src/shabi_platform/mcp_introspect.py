"""Read-only MCP stdio introspection (round 16): ``initialize`` + ``tools/list`` and a fingerprint of what the server REALLY reports.

Implements the missing client for P2-7-01 (intake introspection of tools/schemas without executing any tool) and P2-29-02 (a live
``tools/list`` hash compared with the stored one). It speaks newline-delimited JSON-RPC 2.0 over the child's stdin/stdout (the MCP stdio
transport) and ONLY ever sends ``initialize``, ``notifications/initialized`` and ``tools/list``: never ``tools/call``, resources or prompts.

HONEST LIMITS
* Launching a server runs that server's code as you. Direct host launch therefore needs ``allow_host_execution=True`` and is meant for
  servers you already trust or for test fixtures. An isolation backend cannot yet carry an interactive stdio session (``IsolationBackend.run``
  runs to completion), so introspecting an UNTRUSTED third-party server safely still needs that engine capability: that remains an external
  prerequisite and nothing here was run against a real third-party MCP server.
* The fingerprint covers what the server reports at this moment. A server can report different things later or to a different client.
* Every size and time is bounded; the child's whole process tree is killed on every exit path.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import threading
import time
from typing import Any, Mapping, Sequence

from .execution import procs

PROTOCOL_VERSION = "2025-06-18"
MAX_LINE_BYTES = 1_000_000
MAX_TOOLS = 500
MAX_PAGES = 20
SAFE_METHODS = ("initialize", "notifications/initialized", "tools/list")
OK, MATCH, DRIFT = "OK", "MATCH", "DRIFT"
REFUSED, TIMED_OUT, PROTOCOL_ERROR, LAUNCH_FAILED = "REFUSED", "TIMED_OUT", "PROTOCOL_ERROR", "LAUNCH_FAILED"


def fingerprint(tools: Sequence[Mapping[str, Any]]) -> str:
    """sha256 over the canonical JSON of (name, description, inputSchema) of every tool, sorted by name."""
    norm = sorted(({"name": t.get("name"), "description": t.get("description"), "inputSchema": t.get("inputSchema")} for t in tools), key=lambda x: str(x["name"]))
    return hashlib.sha256(json.dumps(norm, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).hexdigest()


class _Session:
    def __init__(self, argv: Sequence[str], cwd: str, env: Mapping[str, str] | None):
        kw: dict[str, Any] = {}
        if os.name == "nt":
            kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kw["start_new_session"] = True
        self.proc = subprocess.Popen(list(argv), cwd=cwd, env=dict(env) if env is not None else None, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False, **kw)
        self.lines: "queue.Queue[bytes | None]" = queue.Queue()
        self._t = threading.Thread(target=self._pump, daemon=True)
        self._t.start()
        self._next_id = 0

    def _pump(self) -> None:
        try:
            for raw in iter(lambda: self.proc.stdout.readline(MAX_LINE_BYTES + 1), b""):
                self.lines.put(raw)
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def send(self, obj: Mapping[str, Any]) -> None:
        if obj.get("method") not in SAFE_METHODS:  # defence in depth: nothing but the read-only handshake can ever be sent
            raise ValueError(f"method {obj.get('method')!r} is not allowed")
        self.proc.stdin.write(json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: Mapping[str, Any], deadline: float) -> dict[str, Any]:
        self._next_id += 1
        rid = self._next_id
        self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": dict(params)})
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            try:
                raw = self.lines.get(timeout=min(left, 0.25))
            except queue.Empty:
                continue
            if raw is None:
                raise ConnectionError("server closed stdout")
            if len(raw) > MAX_LINE_BYTES:
                raise ValueError("response line exceeds the size limit")
            try:
                msg = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue  # not JSON-RPC (banner/log noise on stdout is ignored, never trusted)
            if isinstance(msg, dict) and msg.get("id") == rid and msg.get("jsonrpc") == "2.0":
                return msg
            # notifications or server-initiated requests are ignored: this client never answers them (no sampling/roots/elicitation)

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        procs.kill_tree(self.proc)
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for stream in (self.proc.stdout,):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass


def introspect_stdio(argv: Sequence[str], *, cwd: str, env: Mapping[str, str] | None = None, allow_host_execution: bool = False,
                     timeout: float = 30.0, expected_fingerprint: str | None = None) -> dict[str, Any]:
    """Start ``argv`` as an MCP stdio server, list its tools, stop it. Never raises. ``status``: OK, MATCH, DRIFT, REFUSED, TIMED_OUT,
    PROTOCOL_ERROR or LAUNCH_FAILED. ``executed_tools`` is always False."""
    out: dict[str, Any] = {"status": REFUSED, "argv0": os.path.basename(str(argv[0])) if argv else None, "executed_tools": False, "tools": [],
                           "fingerprint": None, "host_execution": True,
                           "note": "launching the server ran its code on the host; the fingerprint covers what it reported to this client at this moment"}
    if not allow_host_execution:
        out["reason"] = "launching an MCP server runs its code as you; pass allow_host_execution=True only for a server you trust (isolated interactive stdio is not available yet)"
        return out
    if not argv or not all(isinstance(a, str) and a and "\x00" not in a for a in argv):
        out["reason"] = "argv must be a non-empty list of non-empty strings"
        return out
    deadline = time.monotonic() + float(timeout)
    try:
        sess = _Session(argv, cwd, env)
    except (OSError, ValueError) as exc:
        out.update(status=LAUNCH_FAILED, reason=f"could not start the server: {type(exc).__name__}")
        return out
    try:
        init = sess.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "shabi-introspect", "version": "1"}}, deadline)
        result = init.get("result")
        if not isinstance(result, dict) or "error" in init:
            out.update(status=PROTOCOL_ERROR, reason="initialize failed or returned no result")
            return out
        info = result.get("serverInfo") if isinstance(result.get("serverInfo"), dict) else {}
        out["server"] = {"name": str(info.get("name"))[:100], "version": str(info.get("version"))[:60], "protocolVersion": str(result.get("protocolVersion"))[:30]}
        out["declared_capabilities"] = sorted(k for k in (result.get("capabilities") or {}) if isinstance(k, str))[:20]
        sess.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools: list[dict[str, Any]] = []
        cursor = None
        for _ in range(MAX_PAGES):
            page = sess.request("tools/list", {"cursor": cursor} if cursor else {}, deadline)
            res = page.get("result")
            if not isinstance(res, dict) or not isinstance(res.get("tools"), list) or "error" in page:
                out.update(status=PROTOCOL_ERROR, reason="tools/list failed or returned a malformed result")
                return out
            for t in res["tools"]:
                if not isinstance(t, dict) or not isinstance(t.get("name"), str):
                    out.update(status=PROTOCOL_ERROR, reason="a tool entry has no string name")
                    return out
                tools.append({"name": t["name"][:200], "description": t.get("description") if isinstance(t.get("description"), str) else None,
                              "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else None})
            if len(tools) > MAX_TOOLS:
                out.update(status=PROTOCOL_ERROR, reason=f"more than {MAX_TOOLS} tools")
                return out
            cursor = res.get("nextCursor")
            if not cursor:
                break
        else:
            out.update(status=PROTOCOL_ERROR, reason=f"tools/list did not finish within {MAX_PAGES} pages")
            return out
        names = [t["name"] for t in tools]
        if len(set(names)) != len(names):
            out.update(status=PROTOCOL_ERROR, reason="duplicate tool names (shadowing within one server)")
            return out
        out.update(tools=tools, tool_count=len(tools), fingerprint=fingerprint(tools), status=OK)
        if expected_fingerprint is not None:
            out["status"] = MATCH if out["fingerprint"] == expected_fingerprint else DRIFT
            out["expected_fingerprint"] = expected_fingerprint
        return out
    except TimeoutError:
        out.update(status=TIMED_OUT, reason="the server did not answer within the timeout")
        return out
    except (ConnectionError, OSError, ValueError) as exc:
        out.update(status=PROTOCOL_ERROR, reason=f"{type(exc).__name__}: {exc}"[:200])
        return out
    finally:
        sess.close()


__all__ = ["DRIFT", "MATCH", "OK", "fingerprint", "introspect_stdio"]
