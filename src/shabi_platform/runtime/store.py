"""Cross-platform atomic JSON state storage with recovery backups."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import tempfile
import time
from typing import Any, Iterator

from .models import MAX_DOCUMENT_BYTES
from shabi_platform.fsutil import replace_retry

_COMPONENT = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_WINDOWS_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def _is_windows_reserved_name(component: str) -> bool:
    return component.split(".")[0].upper() in _WINDOWS_RESERVED_NAMES


class StateStoreError(RuntimeError):
    pass


class CorruptStateError(StateStoreError):
    pass


class StateLockTimeout(StateStoreError):
    pass


class StateStore:
    """Store JSON below one explicit root; callers never provide raw paths."""

    def __init__(self, root: Path | str, namespace: str) -> None:
        if not _COMPONENT.fullmatch(namespace) or _is_windows_reserved_name(namespace):
            raise ValueError("invalid project namespace")
        raw_root = Path(root).expanduser().absolute()
        current = raw_root
        while current != current.parent:
            if current.exists() and self._is_link_or_reparse(current):
                raise StateStoreError(f"links and reparse points are not allowed in state root: {current.name}")
            current = current.parent
        self.root = raw_root.resolve()
        self._ensure_private_directory(self.root)
        self.namespace = namespace
        self.project_root = self._safe_path("projects", namespace)
        self._ensure_private_directory(self.project_root)
        self._assert_no_symlink_chain(self.project_root)

    @staticmethod
    def _ensure_private_directory(directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            # Windows ACLs do not map reliably to POSIX modes; file contents still
            # receive best-effort 0600 and never leave the configured state root.
            pass

    def _safe_path(self, *components: str) -> Path:
        if not components or any(
            not isinstance(item, str) or not _COMPONENT.fullmatch(item) or _is_windows_reserved_name(item)
            for item in components
        ):
            raise ValueError("state path components must be safe identifiers")
        candidate = self.root.joinpath(*components)
        resolved_parent = candidate.parent.resolve()
        try:
            resolved_parent.relative_to(self.root)
        except ValueError as exc:
            raise StateStoreError("state path escapes configured root") from exc
        return candidate

    def _record_path(self, collection: str, record_id: str) -> Path:
        return self._safe_path("projects", self.namespace, collection, f"{record_id}.json")

    @staticmethod
    def _is_link_or_reparse(path: Path) -> bool:
        if path.is_symlink():
            return True
        try:
            attributes = path.lstat().st_file_attributes
        except (AttributeError, FileNotFoundError, OSError):
            return False
        return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))

    @classmethod
    def _reject_symlink(cls, path: Path) -> None:
        if cls._is_link_or_reparse(path):
            raise StateStoreError(f"links and reparse points are not allowed for state records: {path.name}")

    def _assert_no_symlink_chain(self, path: Path) -> None:
        current = path
        while current != self.root:
            if current.exists() and self._is_link_or_reparse(current):
                raise StateStoreError(f"links and reparse points are not allowed in state paths: {current.name}")
            current = current.parent

    @contextmanager
    def lock(self, name: str = "runtime", timeout_seconds: float = 5.0) -> Iterator[None]:
        lock_path = self._safe_path("projects", self.namespace, f"{name}.lock")
        deadline = time.monotonic() + timeout_seconds
        descriptor: int | None = None
        while descriptor is None:
            try:
                descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.write(descriptor, f"{os.getpid()}\n".encode("ascii"))
            except (FileExistsError, PermissionError):
                self._recover_abandoned_lock(lock_path)
                if time.monotonic() >= deadline:
                    raise StateLockTimeout(f"timed out acquiring state lock '{name}'")
                time.sleep(0.01)
        try:
            yield
        finally:
            if descriptor is not None:
                os.close(descriptor)
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _recover_abandoned_lock(lock_path: Path, stale_seconds: float = 300.0) -> None:
        """Remove only an old lock whose recorded process is demonstrably gone."""
        try:
            if time.time() - lock_path.stat().st_mtime < stale_seconds:
                return
            pid = int(lock_path.read_text(encoding="ascii").strip())
            if pid <= 0:
                return
            if not StateStore._pid_is_alive(pid):
                lock_path.unlink(missing_ok=True)
        except (FileNotFoundError, ValueError, UnicodeDecodeError, OSError):
            return

    @staticmethod
    def _pid_is_alive(pid: int) -> bool:
        if os.name == "nt":
            import ctypes
            process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if process:
                ctypes.windll.kernel32.CloseHandle(process)
                return True
            return ctypes.windll.kernel32.GetLastError() != 87  # ERROR_INVALID_PARAMETER means no such PID.
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def exists(self, collection: str, record_id: str) -> bool:
        path = self._record_path(collection, record_id)
        self._reject_symlink(path)
        return path.is_file()

    def write(self, collection: str, record_id: str, document: dict[str, Any]) -> Path:
        path = self._record_path(collection, record_id)
        self._ensure_private_directory(path.parent)
        self._assert_no_symlink_chain(path.parent)
        self._reject_symlink(path)
        payload = json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8") + b"\n"
        if len(payload) > MAX_DOCUMENT_BYTES:
            raise ValueError(f"state document exceeds maximum size {MAX_DOCUMENT_BYTES} bytes")
        if path.exists():
            try:
                previous = path.read_bytes()
                json.loads(previous)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise CorruptStateError(f"refusing to overwrite corrupt state: {collection}/{record_id}") from exc
            self._atomic_bytes(path.with_suffix(".json.bak"), previous)
        self._atomic_bytes(path, payload)
        return path

    def _atomic_bytes(self, destination: Path, payload: bytes) -> None:
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
        temporary = Path(temporary_name)
        try:
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            replace_retry(temporary, destination)
            self._sync_directory(destination.parent)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _sync_directory(directory: Path) -> None:
        if os.name == "nt":
            return
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def read(self, collection: str, record_id: str, *, recover: bool = True) -> dict[str, Any]:
        path = self._record_path(collection, record_id)
        self._reject_symlink(path)
        if not path.is_file():
            raise FileNotFoundError(f"state record not found: {collection}/{record_id}")
        try:
            return self._decode(path)
        except CorruptStateError:
            backup = path.with_suffix(".json.bak")
            self._reject_symlink(backup)
            if not recover or not backup.is_file():
                raise
            recovered = self._decode(backup)
            self._atomic_bytes(path, backup.read_bytes())
            return recovered

    @staticmethod
    def _decode(path: Path) -> dict[str, Any]:
        try:
            payload = path.read_bytes()
            if len(payload) > MAX_DOCUMENT_BYTES:
                raise CorruptStateError(f"state record exceeds maximum size: {path.name}")
            decoded = json.loads(payload)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CorruptStateError(f"invalid JSON state record: {path.name}") from exc
        if not isinstance(decoded, dict):
            raise CorruptStateError(f"state record is not an object: {path.name}")
        return decoded

    def list(self, collection: str) -> list[dict[str, Any]]:
        directory = self._safe_path("projects", self.namespace, collection)
        if not directory.exists():
            return []
        self._assert_no_symlink_chain(directory)
        result: list[dict[str, Any]] = []
        for path in sorted(directory.glob("*.json")):
            if path.name.endswith(".json.bak"):
                continue
            result.append(self.read(collection, path.stem))
        return result

    def archive(self, collection: str, record_id: str, archive_id: str) -> Path:
        source = self._record_path(collection, record_id)
        self._reject_symlink(source)
        if not source.is_file():
            raise FileNotFoundError(f"state record not found: {collection}/{record_id}")
        destination = self._safe_path("projects", self.namespace, "archive", archive_id, collection, source.name)
        self._ensure_private_directory(destination.parent)
        self._assert_no_symlink_chain(destination.parent)
        if destination.exists():
            raise StateStoreError(f"archive destination already exists: {destination.name}")
        replace_retry(source, destination)
        backup = source.with_suffix(".json.bak")
        if backup.exists():
            replace_retry(backup, destination.with_suffix(".json.bak"))
        self._sync_directory(destination.parent)
        return destination
