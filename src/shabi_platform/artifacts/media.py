"""Optional generative-media workflow (Part II section 22): an interface plus a NOT_CONNECTED provider only.

No OpenMontage (or any media provider) is installed or called. Credentials, copyright/licensing and external-provider data policy must be
evaluated and authorized before any real provider is added. A media claim is valid only when a real file exists and validates."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .types import NOT_CONNECTED, NOT_VERIFIED, PASS, lib_version

MEDIA_KINDS = ("image", "video")


@dataclass
class MediaRequest:
    kind: str
    prompt: str
    purpose: str = ""


@dataclass
class MediaResult:
    status: str
    path: str | None = None
    checksum: str | None = None
    message: str = ""

    @property
    def claimable(self) -> bool:
        """True only when a file exists AND passed validation."""
        return self.status == PASS and bool(self.path)


class MediaProvider(Protocol):
    name: str

    def available(self) -> bool: ...

    def generate(self, request: MediaRequest, out_dir: Path) -> MediaResult: ...


class NotConnectedProvider:
    """Default provider: never produces anything and says so."""
    name = "not-connected"

    def available(self) -> bool:
        return False

    def generate(self, request: MediaRequest, out_dir: Path) -> MediaResult:
        return MediaResult(NOT_CONNECTED, None, None,
                           "NOT_CONNECTED: no media provider is configured; no image/video was produced. Evaluate credentials, licensing and data policy before connecting one.")


_PROVIDERS: dict[str, MediaProvider] = {"not-connected": NotConnectedProvider()}


def get_provider(name: str = "not-connected") -> MediaProvider:
    if name not in _PROVIDERS:
        raise KeyError(f"unknown media provider {name!r}; registered: {', '.join(_PROVIDERS)}")
    return _PROVIDERS[name]


def validate_media_file(path, kind: str) -> MediaResult:
    """Validate a media file that someone claims exists. Images are fully decoded (Pillow); video gets only a container-signature sniff."""
    p = Path(path)
    if kind not in MEDIA_KINDS:
        return MediaResult(NOT_VERIFIED, str(p), None, f"unsupported media kind {kind!r}")
    if not p.is_file() or p.stat().st_size == 0:
        return MediaResult("FAIL", str(p), None, "media file missing or empty; no media claim is allowed")
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    if kind == "image":
        if lib_version("PIL") is None:
            return MediaResult("NOT_AVAILABLE", str(p), digest, "Pillow not installed; image could not be decoded")
        from PIL import Image
        try:
            with Image.open(p) as im:
                im.verify()
            with Image.open(p) as im:
                w, h = im.size
                im.load()
        except Exception as exc:
            return MediaResult("FAIL", str(p), digest, f"image does not decode: {type(exc).__name__}")
        if w < 1 or h < 1:
            return MediaResult("FAIL", str(p), digest, "image has no pixels")
        return MediaResult(PASS, str(p), digest, f"image decodes ({w}x{h})")
    head = p.read_bytes()[:16]
    if head[4:8] == b"ftyp" or head[:4] == b"\x1a\x45\xdf\xa3":
        return MediaResult(NOT_VERIFIED, str(p), digest, "video container signature recognised but not decoded; playback/frames NOT_VERIFIED, so no video claim is allowed")
    return MediaResult("FAIL", str(p), digest, "not a recognised video container")
