"""Round 16 (P2-32-01): Windows first-class validation. The Windows-specific cases skip with a reason elsewhere; the isolated-HOME and
Unicode cases run everywhere. Executed locally on Windows 11; a hosted Windows CI run is still pending billing (B6)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

WIN = os.name == "nt"
ROOT = Path(__file__).resolve().parents[1]
HEBREW = "תקן באג באימות המשתמש"


def _env(extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env["PYTHONPATH"] = str(ROOT / "src")
    env.update(extra or {})
    return env


def _cli(args, env=None, cwd=None):
    return subprocess.run([sys.executable, "-m", "shabi_platform.cli", *args], capture_output=True, env=env or _env(), cwd=cwd)


# ------------------------------------------------------------------ Unicode / Hebrew console I/O
@pytest.mark.parametrize("encoding", [None, "cp1252", "ascii", "utf-8"])
def test_hebrew_arguments_never_crash_under_any_console_encoding(encoding):
    env = _env({"PYTHONIOENCODING": encoding} if encoding else None)
    r = _cli(["profile", HEBREW], env=env)
    assert r.returncode == 0, r.stderr[-300:]
    assert json.loads(r.stdout.decode("utf-8", "replace"))["profile"] in ("FAST", "STANDARD", "DEEP", "CRITICAL")
    assert b"Traceback" not in r.stderr


def test_hebrew_in_a_file_path_and_content_round_trips(tmp_path):
    d = tmp_path / "תיקיית בדיקה with space"
    d.mkdir()
    (d / "שלום.py").write_text("x = 'עברית'\n", encoding="utf-8")
    r = _cli(["security-scan", str(d)])
    assert r.returncode == 0, r.stderr[-300:]
    assert json.loads(r.stdout.decode("utf-8"))["filesScanned"] == 1


# ------------------------------------------------------------------ quoting with spaces
def test_argv_with_spaces_is_passed_intact(tmp_path):
    d = tmp_path / "dir with  two  spaces"
    d.mkdir()
    (d / "a.py").write_text("x = 1\n", encoding="utf-8")
    r = _cli(["security-scan", str(d)])
    assert r.returncode == 0 and json.loads(r.stdout)["root"].endswith("dir with  two  spaces")


@pytest.mark.skipif(not WIN or shutil.which("powershell") is None, reason="Windows PowerShell is required")
def test_powershell_invocation_with_spaces_and_hebrew(tmp_path):
    d = tmp_path / "my project שלום"
    d.mkdir()
    (d / "a.py").write_text("x = 1\n", encoding="utf-8")
    script = f"& '{sys.executable}' -m shabi_platform.cli security-scan '{d}'"
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, env=_env(), cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr[-400:]
    assert json.loads(r.stdout.decode("utf-8", "replace"))["status"] == "PASSED"


# ------------------------------------------------------------------ short (8.3) and long paths
def _short(path: Path) -> str | None:
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 1024)
    return buf.value if n and buf.value else None


@pytest.mark.skipif(not WIN, reason="8.3 short names are a Windows feature")
def test_short_8_3_path_gives_the_same_scan_result(tmp_path):
    d = tmp_path / "A Rather Long Directory Name"
    d.mkdir()
    (d / "a.py").write_text("x = 1\n", encoding="utf-8")
    short = _short(d)
    if not short or short.lower() == str(d).lower():
        pytest.skip("8.3 short-name generation is disabled on this volume")
    a = json.loads(_cli(["security-scan", str(d)]).stdout)
    b = json.loads(_cli(["security-scan", short]).stdout)
    assert a["filesScanned"] == b["filesScanned"] == 1 and a["status"] == b["status"] == "PASSED"


@pytest.mark.skipif(not WIN, reason="the extended-length path prefix is a Windows feature")
def test_path_longer_than_260_characters_is_scanned(tmp_path):
    base = Path("\\\\?\\" + str(tmp_path))
    deep = base
    for i in range(8):
        deep = deep / ("segment-number-%d-" % i + "x" * 30)
    os.makedirs(str(deep))
    assert len(str(deep)) > 260
    with open(str(deep / "a.py"), "w", encoding="utf-8") as fh:
        fh.write("x = 1\n")
    try:
        r = _cli(["security-scan", str(tmp_path)])
        res = json.loads(r.stdout)
        assert res["filesScanned"] == 1 and res["status"] == "PASSED", res.get("skipped")  # never silently dropped
    finally:
        shutil.rmtree("\\\\?\\" + str(tmp_path), ignore_errors=True)


# ------------------------------------------------------------------ isolated HOME / never touches real user config
def test_cli_never_writes_into_the_real_home_when_home_is_redirected(tmp_path):
    fake = tmp_path / "home"
    fake.mkdir()
    env = _env({"HOME": str(fake), "USERPROFILE": str(fake), "APPDATA": str(fake / "AppData"), "LOCALAPPDATA": str(fake / "Local"),
                "SHABI_STATE_ROOT": str(tmp_path / "state"), "SHABI_KEY_DIR": str(tmp_path / "keys")})
    real_before = sorted(p.name for p in Path(os.path.expanduser("~")).glob(".shabi*"))
    for args in (["audit"], ["profile", "fix a bug"], ["adapters"], ["providers", "--json"]):
        assert _cli(args, env=env).returncode in (0, 1)
    assert sorted(p.name for p in Path(os.path.expanduser("~")).glob(".shabi*")) == real_before  # the real home is untouched
    leaked = [p for p in fake.rglob("*") if p.is_file()]
    assert all(".shabi" in str(p) or "shabi" in str(p).lower() for p in leaked)  # anything written stays inside the redirected home


# ------------------------------------------------------------------ process cleanup and MCP stdio lifecycle
def _alive(pid: int) -> bool:
    if WIN:
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_bounded_runner_kills_the_whole_tree_on_timeout(tmp_path):
    import time
    from shabi_platform.execution import procs
    pidfile = tmp_path / "gc.pid"
    code = ("import subprocess,sys,time;"
            f"p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);open(r'{pidfile}','w').write(str(p.pid));time.sleep(120)")
    res = procs.run_bounded([sys.executable, "-c", code], cwd=str(tmp_path), env=dict(os.environ), timeout=2, max_output_bytes=1000)
    assert res.timed_out
    pid = int(pidfile.read_text())
    for _ in range(40):
        if not _alive(pid):
            break
        time.sleep(0.25)
    assert not _alive(pid)


def test_mcp_stdio_lifecycle_start_handshake_list_stop_on_this_platform(tmp_path):
    from shabi_platform import mcp_introspect as mi
    srv = tmp_path / "srv with space.py"
    srv.write_text("import json,sys\nfor l in sys.stdin:\n    m=json.loads(l)\n    if 'id' in m:\n        r={'protocolVersion':'2025-06-18','capabilities':{},'serverInfo':{'name':'f','version':'1'}} if m['method']=='initialize' else {'tools':[{'name':'t','inputSchema':{}}]}\n        print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r}),flush=True)\n", encoding="utf-8")
    res = mi.introspect_stdio([sys.executable, str(srv)], cwd=str(tmp_path), allow_host_execution=True, timeout=20)
    assert res["status"] == mi.OK and res["tool_count"] == 1 and res["executed_tools"] is False
