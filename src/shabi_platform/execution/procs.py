"""Bounded subprocess execution: argv lists only (shell=False), wall-clock
timeout, output cap, cooperative cancellation and whole process-tree kill.

Containment of descendants (applied on NORMAL exit as well as on timeout/cancel):

* Windows: the child is assigned to a Job Object with ``KILL_ON_JOB_CLOSE``; when the
  run ends (normally or not) the job handle is closed, which terminates every process
  still in the job, including detached grandchildren. ``taskkill /T`` is only a fallback
  when job assignment fails. Popen cannot start a process suspended on its own (neither can it
  pass a job list), so the child is created ``CREATE_SUSPENDED``,
  assigned to the job and only then resumed (``NtResumeProcess``): no child code runs before
  containment, so there is no spawn race. If the job cannot be created/assigned the
  ``taskkill /T`` fallback is used and ``contained`` says so.
* POSIX: the child leads a new session; the process group is SIGKILLed after the run
  (normal exit included).
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass, field

IS_WINDOWS = os.name == "nt"
CREATE_SUSPENDED = 0x00000004


def _resume_process(proc: subprocess.Popen) -> bool:
    """Resume a process created with CREATE_SUSPENDED (NtResumeProcess resumes all of its threads)."""
    try:
        import ctypes
        from ctypes import wintypes
        nt = ctypes.WinDLL("ntdll")
        nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
        nt.NtResumeProcess.restype = ctypes.c_long
        return nt.NtResumeProcess(int(proc._handle)) == 0  # type: ignore[attr-defined]
    except Exception:
        return False


@dataclass
class ProcResult:
    argv: list[str]
    exit_code: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    cancelled: bool = False
    output_limit_exceeded: bool = False
    duration: float = 0.0
    error: str | None = None
    contained: str = "none"  # job-object | process-group | taskkill-fallback | none
    extra: dict = field(default_factory=dict)


class _Job:
    """Windows Job Object with KILL_ON_JOB_CLOSE (ctypes; no third-party deps)."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32 = k32
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError("CreateJobObject failed")

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("a", "b", "c", "d", "e", "f")]

        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = EXT()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            k32.CloseHandle(self.handle)
            raise OSError("SetInformationJobObject failed")

    def assign(self, proc: subprocess.Popen) -> bool:
        return bool(self.k32.AssignProcessToJobObject(self.handle, int(proc._handle)))  # type: ignore[attr-defined]

    def close(self) -> None:
        if self.handle:
            self.k32.CloseHandle(self.handle)  # kills every process still in the job
            self.handle = None


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill ``proc`` and all of its descendants (best effort, never raises)."""
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=30)
        else:
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def run_bounded(argv: list[str], *, cwd: str, env: dict[str, str] | None, timeout: float,
                max_output_bytes: int, cancel_token=None) -> ProcResult:
    start = time.monotonic()
    kwargs: dict = {}
    job = None
    if IS_WINDOWS:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            job = _Job()
            flags |= CREATE_SUSPENDED  # no code of the child runs until it is inside the job (closes the race)
        except OSError:
            job = None
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, shell=False, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
    except (OSError, ValueError) as exc:
        if job is not None:
            job.close()
        return ProcResult(list(argv), None, b"", b"", error=f"{type(exc).__name__}: {exc}", duration=0.0)
    contained = "process-group"
    if IS_WINDOWS:
        contained = "taskkill-fallback"
        if job is not None:
            assigned = False
            try:
                assigned = job.assign(proc)
            except OSError:
                assigned = False
            if assigned:
                contained = "job-object"
            else:
                job.close()
                job = None
            if not _resume_process(proc):  # never leave a suspended process behind
                kill_tree(proc)
                if job is not None:
                    job.close()
                return ProcResult(list(argv), None, b"", b"", error="could not resume suspended process",
                                  duration=time.monotonic() - start)
    bufs = {"out": bytearray(), "err": bytearray()}
    total = [0]
    exceeded = threading.Event()
    lock = threading.Lock()

    def pump(stream, key):
        try:
            while True:
                chunk = stream.read(8192)
                if not chunk:
                    break
                with lock:
                    room = max_output_bytes - total[0]
                    if room > 0:
                        bufs[key].extend(chunk[:room])
                    total[0] += len(chunk)
                    if total[0] > max_output_bytes:
                        exceeded.set()
        except (OSError, ValueError):
            pass

    threads = [threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True)]
    for t in threads:
        t.start()
    timed_out = cancelled = False
    deadline = start + timeout
    try:
        while proc.poll() is None:
            if exceeded.is_set():
                kill_tree(proc)
                break
            if cancel_token is not None and cancel_token.is_set():
                cancelled = True
                kill_tree(proc)
                break
            if time.monotonic() >= deadline:
                timed_out = True
                kill_tree(proc)
                break
            time.sleep(0.02)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
    finally:
        # NORMAL exit too: nothing the command started may outlive the run.
        if job is not None:
            job.close()
        elif not IS_WINDOWS:
            try:
                import signal
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
    for t in threads:
        t.join(timeout=5)
    for s in (proc.stdout, proc.stderr):
        try:
            s.close()
        except Exception:
            pass
    return ProcResult(list(argv), proc.returncode, bytes(bufs["out"]), bytes(bufs["err"]), timed_out=timed_out,
                      cancelled=cancelled, output_limit_exceeded=exceeded.is_set(),
                      duration=time.monotonic() - start, contained=contained)
