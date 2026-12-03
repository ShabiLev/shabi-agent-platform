"""Safe output-path handling: approved root only, no traversal/symlink/junction escapes, atomic writes."""
from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import unicodedata
import zipfile
from pathlib import Path

from .types import ArtifactError
from shabi_platform.fsutil import replace_retry

RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)), "CONIN$", "CONOUT$",
            *(f"COM{c}" for c in "¹²³"), *(f"LPT{c}" for c in "¹²³")}
_BAD_CHARS = re.compile(r'[\x00-\x1f<>:"|?*\\]')
MAX_COMPONENT, MAX_DEPTH, MAX_REL = 100, 4, 200


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_link_or_junction(p: Path) -> bool:
    try:
        st = os.lstat(p)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def validate_relative_name(name: str) -> list[str]:
    """Return the components of a safe relative artifact name or raise ArtifactError."""
    if not isinstance(name, str) or not name.strip():
        raise ArtifactError("output name is empty")
    if len(name) > MAX_REL:
        raise ArtifactError("output name too long")
    if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name) or name.startswith("~"):
        raise ArtifactError(f"absolute or drive-qualified output name rejected: {name!r}")
    if "\\" in name:
        raise ArtifactError("backslashes are not allowed in output names; use '/'")
    parts = name.split("/")
    if len(parts) > MAX_DEPTH:
        raise ArtifactError("output name nested too deeply")
    for part in parts:
        if part in ("", ".", ".."):
            raise ArtifactError(f"path traversal or empty component rejected: {name!r}")
        if _BAD_CHARS.search(part):
            raise ArtifactError(f"illegal character in output name component {part!r} (includes ':' / alternate data streams)")
        if part != part.strip() or part.endswith("."):
            raise ArtifactError(f"trailing dot/space or surrounding whitespace in {part!r}")
        if len(part) > MAX_COMPONENT:
            raise ArtifactError("output name component too long")
        norm = unicodedata.normalize("NFKC", part)  # COM¹/²/³, LPT¹/²/³, fullwidth forms fold to ASCII device names
        if norm != part and (_BAD_CHARS.search(norm) or "/" in norm or norm.startswith(".")):
            raise ArtifactError(f"compatibility characters normalise to an unsafe name: {part!r}")
        if norm.split(".")[0].rstrip(" ").upper() in RESERVED or part.split(".")[0].upper() in RESERVED:
            raise ArtifactError(f"reserved Windows device name rejected: {part!r}")
        if part.startswith("."):
            raise ArtifactError(f"hidden/dot-prefixed names rejected: {part!r}")
    return parts


def resolve_output(root, name: str, *, create_root: bool = True) -> Path:
    """Resolve ``name`` under ``root``. Rejects traversal and any link/junction on the path inside the root."""
    parts = validate_relative_name(name)
    root = Path(root)
    if create_root:
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        raise ArtifactError(f"output root does not exist: {root}")
    real_root = Path(os.path.realpath(root))
    cur = root
    for part in parts[:-1]:
        cur = cur / part
        if is_link_or_junction(cur):
            raise ArtifactError(f"symlink/junction in output path rejected: {cur}")
        if cur.exists() and not cur.is_dir():
            raise ArtifactError(f"path component is not a directory: {cur}")
    target = cur / parts[-1]
    if is_link_or_junction(target):
        raise ArtifactError(f"output target is a symlink/junction: {target}")
    real_parent = Path(os.path.realpath(target.parent))
    try:
        real_parent.relative_to(real_root)
    except ValueError:
        raise ArtifactError(f"output path escapes the approved root: {name!r}") from None
    return target


def write_atomic(path: Path, data: bytes, *, overwrite: bool = False) -> None:
    """Write via a temp file in the same directory then replace. Without ``overwrite`` an existing file is never touched."""
    path = Path(path)
    if is_link_or_junction(path):
        raise ArtifactError(f"refusing to write through a link: {path}")
    if path.exists() and not overwrite:
        raise ArtifactError(f"file exists and overwrite was not requested: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        if overwrite:
            replace_retry(tmp, path)
        else:
            try:
                os.link(tmp, path)  # atomic create-if-absent
            except FileExistsError:
                raise ArtifactError(f"file exists and overwrite was not requested: {path}") from None
            except OSError:
                if path.exists():
                    raise ArtifactError(f"file exists and overwrite was not requested: {path}") from None
                replace_retry(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


FIXED_ZIP_TIME = (2000, 1, 1, 0, 0, 0)


def normalize_zip(data: bytes) -> bytes:
    """Rewrite an OOXML zip with fixed timestamps so identical inputs give identical bytes."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for info in src.infolist():
            zi = zipfile.ZipInfo(info.filename, FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            z.writestr(zi, src.read(info.filename))
    return out.getvalue()
