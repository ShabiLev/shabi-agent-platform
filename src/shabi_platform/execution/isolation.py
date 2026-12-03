"""Isolation backends, selectable with ``shabi run --isolation NAME`` (explicit; there is no default and no silent fallback).

An ``IsolationBackend`` would run a command inside an OS-level boundary (container: no network, read-only root, no
capabilities, no new privileges, pids/memory limits, only the sandbox mounted read-write) to limit what the target code
can do to the host. It does NOT make the result true: the exit code and junit report still come from the target's own
code, so a run in a container is ``EXECUTED_ISOLATED_SELF_REPORTED``, never verified.

``ContainerBackend`` is a docker/podman adapter. HONEST STATUS: wired into ``shabi run`` and contract-tested against a
fake executable and test doubles only; no container engine exists on the development host, it reports NOT_CONNECTED
there and has never run a real container. ``shabi isolation validate`` is the live validation to run once an engine is
installed and configured; until a human has run it and a reviewer has re-run it, isolation is NOT live-verified.
Fail-closed: an unavailable engine, an unpinned or absent image, a missing rootless engine when required, or a data
classification the backend is not allowed to hold means NOTHING is run (never a silent host-side fallback).

The junit report is written inside the container to a path on its private tmpfs (not a bind mount), and the RUNNER
copies it out with ``cp`` after the container stopped, accepting only a regular file. UNVERIFIED against a real engine: some engines
cannot ``cp`` from a tmpfs of a stopped container; the failure mode is safe (no report, so no evidence).
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, runtime_checkable

from . import procs
from .provider import CONNECTED, NOT_CONNECTED, NOT_VERIFIED, StatusReport

DIGEST_PINNED = re.compile(r"@sha256:[0-9a-f]{64}\Z")
# Classes the isolation backends may hold by default. A container sees the sandbox clone only, but the policy is explicit and fail-closed.
DEFAULT_ALLOWED_CLASSIFICATIONS = ("PUBLIC", "PRIVATE_PERSONAL", "INTERNAL", "CONFIDENTIAL")
MAX_MOUNTS = 4
CONTAINER_JUNIT_PATH = "/tmp/junit.xml"
CONTAINER_JUNIT = CONTAINER_JUNIT_PATH
PROBE_TIMEOUT = 30.0
_NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,60}\Z")
# registry/host:port/repo/name:tag@sha256:digest  -- lowercase, no leading '-', no spaces/commas/control chars
_IMAGE = re.compile(r"[a-z0-9](?:[a-z0-9._/:@-]{0,200})\Z")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
MAX_ARTIFACT_BYTES = 5 * 1024 * 1024


def valid_image(name) -> bool:
    return isinstance(name, str) and bool(_IMAGE.fullmatch(name)) and ".." not in name and "//" not in name


def check_mount(host: str, container: str, mode: str) -> None:
    """Reject host paths that could smuggle extra mount options (``,`` ``:`` outside a Windows drive prefix,
    quotes) or control characters; container path must be absolute and plain."""
    if not isinstance(host, str) or not host or _CTRL.search(host) or "," in host or '"' in host or "'" in host:
        raise ValueError("unsafe mount host path")
    rest = host[2:] if re.match(r"[A-Za-z]:[\\/]", host) else host
    if ":" in rest:
        raise ValueError("unsafe mount host path (colon)")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]*", str(container)):
        raise ValueError("unsafe mount container path")
    if mode not in ("ro", "rw"):
        raise ValueError("mount mode must be ro or rw")


@dataclass
class IsolatedResult:
    run: procs.ProcResult
    artifacts: dict[str, bytes] = field(default_factory=dict)
    backend: str = ""
    cleanup_ok: bool = True          # False when the container could not be removed (reported, never hidden)
    evidence: dict[str, Any] = field(default_factory=dict)   # engine version, image, hardening-profile hash


@runtime_checkable
class IsolationBackend(Protocol):
    name: str
    kind: str

    def status(self) -> StatusReport: ...

    def allowed_classifications(self) -> tuple[str, ...]: ...

    def run(self, argv: list[str], *, mounts: list[tuple[str, str, str]], network: str = "none", readonly: bool = True,
            timeout: float, max_output_bytes: int, collect: list[str] | None = None, cancel_token=None) -> IsolatedResult: ...


class ContainerBackend:
    kind = "container"

    def __init__(self, name: str, spec: Mapping[str, Any]):
        self.name = name
        self.spec = dict(spec)

    # --------------------------------------------------------------- probes
    def _binary(self) -> str | None:
        from .gitsafe import pinned_exe
        found = pinned_exe(self.spec["binary"])
        if not found:
            return None
        real = os.path.realpath(found)
        return None if real.lower().endswith((".bat", ".cmd")) else real

    @staticmethod
    def _env(exe: str) -> dict:
        from .gitsafe import child_path
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "DOCKER_HOST", "DOCKER_CONFIG",
                                           "XDG_RUNTIME_DIR") if k in os.environ}
        env["PATH"] = child_path([exe])
        return env

    def _probe(self, exe: str, argv: list[str]) -> procs.ProcResult:
        env = self._env(exe)
        return procs.run_bounded([exe] + list(argv), cwd=tempfile.gettempdir(), env=env, timeout=PROBE_TIMEOUT,
                                 max_output_bytes=262144)

    def status(self) -> StatusReport:
        if not self.spec.get("enabled"):
            return StatusReport(NOT_CONNECTED, "disabled in config/execution.yaml (isolation backends are opt-in)")
        exe = self._binary()
        if exe is None:
            return StatusReport(NOT_CONNECTED, f"container engine {self.spec['binary']!r} not found on PATH")
        host = os.environ.get("DOCKER_HOST", "")
        if host and not host.startswith(("unix://", "npipe://")):
            return StatusReport(NOT_VERIFIED, "DOCKER_HOST points at a remote daemon; local bind mounts and the host boundary would be ambiguous", {"binary": exe})
        v = self._probe(exe, self.spec["version_argv"])
        if v.exit_code != 0 or v.timed_out:
            return StatusReport(NOT_CONNECTED, "--version probe failed", {"binary": exe})
        info = self._probe(exe, self.spec["info_argv"])
        if info.exit_code != 0 or info.timed_out:
            return StatusReport(NOT_CONNECTED, "engine installed but its daemon/info probe failed", {"binary": exe})
        if not self.spec.get("image"):
            return StatusReport(NOT_VERIFIED, "engine reachable but no sandbox image is configured", {"binary": exe})
        if not valid_image(self.spec["image"]):
            return StatusReport(NOT_VERIFIED, "configured sandbox image name is not a valid image reference", {"binary": exe})
        if self.spec.get("require_digest_pin", True) and not DIGEST_PINNED.search(self.spec["image"]):
            return StatusReport(NOT_VERIFIED, "sandbox image is not pinned by digest (name@sha256:<64 hex>); a mutable tag is refused", {"binary": exe})
        inspect = self._probe(exe, list(self.spec.get("image_inspect_argv", ["image", "inspect"])) + [self.spec["image"]])
        if inspect.exit_code != 0 or inspect.timed_out:
            return StatusReport(NOT_VERIFIED, "sandbox image is not present locally; shabi never pulls images, pull it yourself and re-check", {"binary": exe})
        rootless = self._rootless(exe)
        if self.spec.get("require_rootless") and rootless is not True:
            return StatusReport(NOT_VERIFIED, f"rootless engine is required and could not be confirmed (rootless={rootless})", {"binary": exe})
        return StatusReport(CONNECTED, "container engine reachable", {"binary": exe, "image": self.spec["image"], "rootless": rootless,
                                                                      "version": (v.stdout or v.stderr).decode("utf-8", "replace").strip()[:120]})

    def _rootless(self, exe: str):
        """True/False from the configured probe, or None when no probe is configured or it is inconclusive (never guessed)."""
        probe = self.spec.get("rootless_probe")
        if not probe or not probe.get("argv"):
            return None  # an empty argv would run the bare engine and could match by accident
        r = self._probe(exe, list(probe.get("argv") or []))
        if r.exit_code != 0 or r.timed_out:
            return None
        text = (r.stdout or b"").decode("utf-8", "replace").strip().lower()
        want = str(probe.get("expect_contains", "true")).lower()
        return want in text

    def allowed_classifications(self) -> tuple[str, ...]:
        return tuple(str(c).upper() for c in self.spec.get("allowed_data_classifications", DEFAULT_ALLOWED_CLASSIFICATIONS))

    def discover(self) -> dict[str, Any]:
        """Runtime capability discovery: what is actually present, never what is assumed. ``live_validated`` is always False here:
        only ``shabi isolation validate`` (run by a human against a real engine, then re-run by a reviewer) can establish more."""
        st = self.status()
        out = {"backend": self.name, "engine": self.spec.get("binary"), "status": st.status, "reason": str(st.reason),
               "enabled": bool(self.spec.get("enabled")), "image": self.spec.get("image"),
               "image_digest_pinned": bool(DIGEST_PINNED.search(str(self.spec.get("image") or ""))),
               "network": "none (not configurable)", "pull": "never", "limits": self._limits(),
               "allowed_data_classifications": list(self.allowed_classifications()), "live_validated": False,
               "live_validation": "NOT_PERFORMED_BY_THIS_COMMAND"}
        for k in ("version", "rootless", "binary"):
            if k in (st.details or {}):
                out[k] = st.details[k]
        return out

    def _limits(self) -> dict[str, Any]:
        lim = {"pids": int(self.spec.get("pids_limit", 256)), "memory": str(self.spec.get("memory", "1g")),
               "cpus": str(self.spec.get("cpus", "1")), "user": str(self.spec.get("user", "65534:65534"))}
        if not (1 <= lim["pids"] <= 100000 and re.fullmatch(r"[1-9][0-9]{0,8}[kmgKMG]?", lim["memory"])
                and re.fullmatch(r"(?:[1-9][0-9]{0,2}|0?\.[0-9]{1,2}|[1-9][0-9]{0,2}\.[0-9]{1,2})", lim["cpus"])
                and re.fullmatch(r"[1-9][0-9]{0,8}(?::[0-9]{1,9})?", lim["user"])):  # a root (0) or malformed user, limit or cpu count is refused
            raise ValueError("invalid isolation limits (pids, memory, cpus or non-root user)")
        return lim

    # ------------------------------------------------------------- argv
    def build_create_argv(self, exe: str, cname: str, argv: list[str], *, mounts: list[tuple[str, str, str]],
                          network: str, readonly: bool) -> list[str]:
        """``create`` argv. No host path other than the declared mounts is visible; the junit path is NOT a mount."""
        if network != "none":
            raise ValueError("only network=none is supported")
        if not readonly:
            raise ValueError("a read-only root filesystem is mandatory")
        lim = self._limits()
        out = [exe, "create", "--name", cname, "--pull", "never", "--network", "none", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--pids-limit", str(lim["pids"]),
               "--memory", lim["memory"], "--memory-swap", lim["memory"], "--cpus", lim["cpus"], "--user", lim["user"],
               "--entrypoint", "", "--label", "shabi.managed=1",
               "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HOME=/tmp"]
        if readonly:
            out.append("--read-only")
        if not valid_image(self.spec.get("image")):
            raise ValueError("invalid image name")
        for host, cont, mode in mounts:
            check_mount(host, cont, mode)
            # --mount (key=value) instead of -v host:cont:mode, so a ':' in a host path cannot be misread
            out += ["--mount", f"type=bind,source={host},target={cont}" + (",readonly" if mode == "ro" else "")]
        out += ["-w", "/work", self.spec["image"]] + [self._in_container(a) for a in argv]
        return out

    @staticmethod
    def _in_container(arg: str) -> str:
        return "python" if arg == "{python}" else arg

    def _copy_out(self, exe: str, cname: str, path: str, cwd: str, env: dict) -> bytes | None:
        """``cp`` the artifact into a FRESH PRIVATE directory and read it only if it is a regular file."""
        tmpdir = tempfile.mkdtemp(prefix="shabi-art-")
        try:
            try:
                os.chmod(tmpdir, 0o700)
            except OSError:
                pass
            dest = os.path.join(tmpdir, "artifact")
            cp = procs.run_bounded([exe, "cp", f"{cname}:{path}", dest], cwd=cwd, env=env, timeout=60,
                                   max_output_bytes=65536)
            if cp.exit_code != 0:
                return None
            return _read_regular(dest, MAX_ARTIFACT_BYTES)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # -------------------------------------------------------------- mounts
    @staticmethod
    def controlled_mounts(mounts: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
        """Only existing, real (non-link) directories, only under /work, a bounded count. A writable /work gets its ``.git``
        directory re-mounted read-only so the target code cannot plant hooks or rewrite history inside the sandbox clone."""
        if not mounts or len(mounts) > MAX_MOUNTS:
            raise ValueError(f"between 1 and {MAX_MOUNTS} mounts are required")
        out: list[tuple[str, str, str]] = []
        for host, cont, mode in mounts:
            check_mount(host, cont, mode)
            if not (cont == "/work" or cont.startswith("/work/")):
                raise ValueError("mounts are only allowed under /work")
            if (not os.path.isabs(host) or os.path.islink(host) or not os.path.isdir(host)
                    or os.path.normcase(os.path.realpath(host)) != os.path.normcase(os.path.abspath(host))):
                raise ValueError("mount source must be an existing real directory (no links in the path)")
            out.append((host, cont, mode))
            git_dir = os.path.join(host, ".git")
            if mode == "rw" and os.path.isfile(git_dir):
                raise ValueError("a worktree-style .git file cannot be re-mounted read-only; refusing a writable mount")
            if mode == "rw" and os.path.isdir(git_dir) and not os.path.islink(git_dir):
                out.append((git_dir, cont.rstrip("/") + "/.git", "ro"))
        return out

    # -------------------------------------------------------------- run
    def run(self, argv: list[str], *, mounts: list[tuple[str, str, str]], network: str = "none", readonly: bool = True,
            timeout: float, max_output_bytes: int, collect: list[str] | None = None, cancel_token=None) -> IsolatedResult:
        exe = self._binary()
        st = self.status()
        if exe is None or st.status != CONNECTED:
            raise RuntimeError("isolation backend is not CONNECTED; refusing to run")
        mounts = self.controlled_mounts(mounts)
        cname = "shabi-" + secrets.token_hex(8)
        assert _NAME.match(cname)
        env = self._env(exe)
        cwd = tempfile.gettempdir()
        create_argv = self.build_create_argv(exe, cname, argv, mounts=mounts, network=network, readonly=readonly)
        evidence = {"backend": self.name, "engine": os.path.basename(exe), "engine_version": (st.details or {}).get("version"),
                    "image": self.spec.get("image"), "rootless": (st.details or {}).get("rootless"), "network": "none",
                    "profile_sha256": hashlib.sha256(chr(0).join(a for a in create_argv if a != cname).encode("utf-8")).hexdigest(),
                    "live_validated": False}
        if cancel_token is not None and getattr(cancel_token, "is_set", lambda: False)():
            return IsolatedResult(procs.ProcResult(create_argv, -1, b"", b"", cancelled=True), {}, self.name, True, evidence)
        create = procs.run_bounded(create_argv, cwd=cwd, env=env, timeout=60, max_output_bytes=262144)
        if create.exit_code != 0 or create.timed_out:
            # the engine may have registered the name before failing: remove it, and report if it cannot be removed (never claim a clean state)
            rm = procs.run_bounded([exe, "rm", "-f", "-v", cname], cwd=cwd, env=env, timeout=60, max_output_bytes=65536)
            gone = rm.exit_code == 0 or b"no such" in (rm.stderr or b"").lower()
            evidence["cleanup_ok"] = gone
            return IsolatedResult(create, {}, self.name, gone, evidence)
        artifacts: dict[str, bytes] = {}
        res = None
        cleanup_ok = False
        try:
            res = procs.run_bounded([exe, "start", "-a", cname], cwd=cwd, env=env, timeout=timeout,
                                    max_output_bytes=max_output_bytes, cancel_token=cancel_token)
            if res.timed_out or res.cancelled or res.output_limit_exceeded:
                procs.run_bounded([exe, "kill", cname], cwd=cwd, env=env, timeout=30, max_output_bytes=65536)
            for path in collect or []:
                data = self._copy_out(exe, cname, path, cwd, env)
                if data is not None:
                    artifacts[path] = data
        finally:
            for _attempt in range(2):  # remove (with its anonymous volumes); on failure kill once and retry; report if still present
                rm = procs.run_bounded([exe, "rm", "-f", "-v", cname], cwd=cwd, env=env, timeout=60, max_output_bytes=65536)
                if rm.exit_code == 0:
                    cleanup_ok = True
                    break
                procs.run_bounded([exe, "kill", cname], cwd=cwd, env=env, timeout=30, max_output_bytes=65536)
        evidence["cleanup_ok"] = cleanup_ok
        return IsolatedResult(res, artifacts, self.name, cleanup_ok, evidence)


# A probe reports OK ONLY for the specific errno that proves the property (EROFS for a read-only mount, ENETUNREACH/ENETDOWN for no network);
# any other failure (EACCES, ENOENT, a connect timeout, ...) is UNKNOWN and never counts as a pass.
_HELPERS = [
    "import errno, os, socket",
    "def emit(n, v): print('PROBE ' + n + ' ' + v)",
    "def write_probe(name, path):",
    "    try:",
    "        open(path, 'w').close(); emit(name, 'FAIL')",
    "    except OSError as e:",
    "        emit(name, 'OK' if e.errno == errno.EROFS else 'UNKNOWN')",
    "    except Exception:",
    "        emit(name, 'UNKNOWN')",
    "def network_probe():",
    "    s = socket.socket(); s.settimeout(3)",
    "    try:",
    "        s.connect(('1.1.1.1', 53)); emit('network', 'FAIL')",
    "    except OSError as e:",
    "        emit('network', 'OK' if e.errno in (errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTUNREACH) else 'UNKNOWN')",
    "    except Exception:",
    "        emit('network', 'UNKNOWN')",
]
_PROBE_SOURCE = chr(10).join(_HELPERS + [
    "network_probe()",
    "write_probe('rootfs_readonly', '/shabi_rootfs_probe')",
    "emit('non_root', 'OK' if os.getuid() != 0 else 'FAIL')",
    "caps = [l.split()[1] for l in open('/proc/self/status') if l.startswith('CapEff')]",
    "emit('no_capabilities', 'OK' if caps and int(caps[0], 16) == 0 else 'FAIL')",
    "write_probe('work_git_readonly', '/work/.git/shabi_probe')",
    "try:",
    "    m = open('/sys/fs/cgroup/memory.max').read().strip(); emit('memory_limit', 'OK' if m != 'max' else 'FAIL')",
    "except Exception:",
    "    emit('memory_limit', 'UNKNOWN')",
])
REQUIRED_PROBES = ("network", "rootfs_readonly", "non_root", "no_capabilities", "work_git_readonly")


def parse_probes(stdout: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (stdout or b"").decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "PROBE" and parts[2] in ("OK", "FAIL", "UNKNOWN"):
            out[parts[1]] = parts[2]
    return out


def validate_live(backend: "ContainerBackend") -> dict[str, Any]:
    """Live validation of a REAL engine + image: runs hardening probes inside a throwaway container and reports what the
    container itself observed. It is a SELF-RUN record (``independent: false``): the probes' output comes from the image's own
    interpreter, so it never establishes independent verification. A human must run it, and a reviewer must re-run it."""
    from datetime import datetime, timezone
    rec: dict[str, Any] = {"kind": "isolation-self-validation", "independent": False, "backend": backend.name,
                           "time": datetime.now(timezone.utc).isoformat(), "probes": {}}
    st = backend.status()
    rec["discovery"] = backend.discover()
    if st.status != CONNECTED:
        rec.update(result=st.status, reason=str(st.reason), note="nothing was run")
        return rec
    work = tempfile.mkdtemp(prefix="shabi-isoval-")
    try:
        os.makedirs(os.path.join(work, ".git"))
        res = backend.run(["python", "-c", _PROBE_SOURCE], mounts=[(work, "/work", "rw")], timeout=60, max_output_bytes=65536)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    probes = parse_probes(res.run.stdout)
    rec["probes"] = probes
    rec["cleanup_ok"] = res.cleanup_ok
    rec["exit_code"] = res.run.exit_code
    missing = [k for k in REQUIRED_PROBES if k not in probes]
    failed = [k for k, v in probes.items() if v == "FAIL"]
    required_not_ok = [k for k in REQUIRED_PROBES if probes.get(k) != "OK"]
    if res.run.exit_code != 0 or missing or failed or required_not_ok or not res.cleanup_ok:
        rec.update(result="FAIL", failed=failed, missing=missing, note="isolation did not demonstrate the required properties")
    else:
        rec.update(result="SELF_RUN_PASS", note="self-run on this host only; NOT independent verification. A reviewer must re-run it on the target host.")
    rec["live_validated"] = False  # never set by the implementer's own run; only a reviewer-attested record may say otherwise
    return rec


# Fixed, PLATFORM-AUTHORED probe the skill hub runs inside the isolation backend. It never executes anything from the skill: it only reads
# SKILL.md and tries (and must fail with the specific errno) to reach the network and to write inside or outside the read-only skill mount.
SKILL_SANDBOX_PROBE = chr(10).join(_HELPERS + [
    "try:",
    "    emit('skill_md_readable', 'OK' if open('/work/skill/SKILL.md', 'rb').read(3) == b'---' else 'FAIL')",
    "except Exception:",
    "    emit('skill_md_readable', 'FAIL')",
    "network_probe()",
    "write_probe('write_skill_dir', '/work/skill/.probe')",
    "write_probe('write_outside_mount', '/shabi_probe')",
])
SKILL_SANDBOX_REQUIRED = ("skill_md_readable", "network", "write_skill_dir", "write_outside_mount")


def _read_regular(dest: str, limit: int) -> bytes | None:
    """Read a copied-out artifact ONLY if it is a regular file (never a symlink/special file): lstat first, then
    open with O_NOFOLLOW where available and re-check with fstat (no check-then-use swap)."""
    try:
        st = os.lstat(dest)
        if not stat.S_ISREG(st.st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(dest, flags)
        try:
            fst = os.fstat(fd)
            if not stat.S_ISREG(fst.st_mode) or fst.st_ino != st.st_ino and os.name != "nt":
                return None
            with os.fdopen(fd, "rb", closefd=False) as fh:
                return fh.read(limit)
        finally:
            os.close(fd)
    except OSError:
        return None


def build_isolation(name: str, cfg: Mapping[str, Any]) -> IsolationBackend:
    spec = (cfg.get("isolation") or {}).get(name)
    if spec is None:
        raise ValueError(f"unknown isolation backend {name!r}; known: {sorted(cfg.get('isolation') or {})}")
    if spec.get("kind") != "container":
        raise ValueError(f"isolation backend {name}: unsupported kind {spec.get('kind')!r}")
    return ContainerBackend(name, spec)
