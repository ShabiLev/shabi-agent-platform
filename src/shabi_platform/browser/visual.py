"""Visual regression with reviewed baselines. A mismatch FAILS; baselines change only via the explicit, reasoned update call."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MANIFEST = "baseline.json"
MANIFEST_HMAC = "baseline.json.hmac"  # local attestation sidecar (per-user key); do NOT commit it


class BaselineError(Exception):
    pass


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _is_link(p: Path) -> bool:
    isj = getattr(os.path, "isjunction", None)
    return p.is_symlink() or bool(isj and isj(p))


def _atomic_write(dest: Path, data: bytes) -> None:
    """temp file in the same directory + ``os.replace`` after a link check: a planted symlink at ``dest`` is replaced by
    a regular file (never followed), so the write cannot be redirected to another path."""
    if _is_link(dest):
        raise BaselineError(f"refusing to write through a symbolic link/junction: {dest.name}")
    fd, tmp = tempfile.mkstemp(prefix=".bl-", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def default_actor() -> str:
    return os.environ.get("USERNAME") or os.environ.get("USER") or os.environ.get("LOGNAME") or "unknown-user"


def check_reviewer(reviewer: Any, actor: str | None, confirm: bool) -> None:
    """The reviewer must be a different identity from the invoking actor label, OR the actor explicitly passes ``confirm``
    (recorded in the history). This is a governance label check, not authentication."""
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise BaselineError("a baseline update needs --reviewer")
    who = (actor if isinstance(actor, str) and actor.strip() else default_actor()).strip()
    if reviewer.strip().casefold() == who.casefold() and not confirm:
        raise BaselineError(f"reviewer {reviewer.strip()!r} is the same identity as the invoking actor; use a different reviewer, "
                            "or pass --confirm to record an explicit self-review acknowledgement")


def _manifest_hmac(raw: bytes) -> str:
    from ..execution import keys
    return hmac.new(keys.user_key("baseline"), raw, hashlib.sha256).hexdigest()


def non_blank(png: Path, min_colors: int = 2) -> dict[str, Any]:
    """A screenshot is 'blank' when it has fewer than ``min_colors`` distinct colours."""
    from PIL import Image
    with Image.open(png) as im:
        colors = im.convert("RGB").getcolors(maxcolors=1_000_000)
    n = len(colors) if colors is not None else 1_000_000
    return {"distinct_colors": n, "non_blank": n >= min_colors}


def compare(actual: Path, baseline: Path, *, tolerance: int = 8, threshold: float = 0.001, diff_out: Path | None = None) -> dict[str, Any]:
    """Pixel comparison. ``threshold`` = max fraction of differing pixels; ``tolerance`` = per-channel allowance (anti-aliasing noise)."""
    from PIL import Image, ImageChops
    with Image.open(actual) as a, Image.open(baseline) as b:
        a, b = a.convert("RGBA"), b.convert("RGBA")
        if a.size != b.size:
            return {"status": "FAIL", "reason": f"size mismatch: actual {a.size} vs baseline {b.size}", "diff_fraction": 1.0}
        diff = ImageChops.difference(a, b)
        r, g, b_, al = diff.split()
        worst = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b_, al))  # per-pixel max channel difference
        n = sum(worst.histogram()[tolerance + 1:])
        total = a.size[0] * a.size[1]
        frac = n / total
        res = {"status": "PASS" if frac <= threshold else "FAIL", "diff_pixels": n, "diff_fraction": round(frac, 6), "threshold": threshold, "tolerance": tolerance}
        if res["status"] == "FAIL":
            res["reason"] = f"{frac:.4%} of pixels differ (limit {threshold:.4%})"
            if diff_out is not None:
                mask = diff.convert("L").point(lambda v: 255 if v > tolerance else 0)
                out = Image.merge("RGBA", (mask, Image.new("L", a.size, 0), Image.new("L", a.size, 0), mask.point(lambda v: 255 if v else 0)))
                composite = Image.alpha_composite(a, out)
                diff_out.parent.mkdir(parents=True, exist_ok=True)
                composite.save(diff_out)
                res["diff_image"] = diff_out.name
        return res


def baseline_dir(root: Path, scenario_id: str) -> Path:
    return Path(root) / scenario_id


def read_manifest(d: Path) -> dict | None:
    p = d / MANIFEST
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def check_baseline(d: Path, key: str) -> tuple[Path | None, str | None]:
    """Return (path, None) for a reviewed, untampered baseline, else (None, reason)."""
    png = d / f"{key}.png"
    if _is_link(png) or _is_link(d / MANIFEST):
        return None, f"BASELINE_TAMPERED: {key}.png or baseline.json is a symbolic link/junction"
    sidecar = d / MANIFEST_HMAC
    if sidecar.is_file() and (d / MANIFEST).is_file():
        try:
            ok = hmac.compare_digest(sidecar.read_text(encoding="ascii").strip(), _manifest_hmac((d / MANIFEST).read_bytes()))
        except (OSError, ValueError):
            ok = False
        if not ok:
            return None, "BASELINE_TAMPERED: baseline.json does not match its local HMAC attestation (edited, or written by another user's key; delete baseline.json.hmac only after re-reviewing)"
    man = read_manifest(d)
    if man is None:
        return None, "BASELINE_NOT_REVIEWED: no baseline.json manifest; run 'shabi browser baseline' with a reason after reviewing the screenshots"
    if not png.is_file():
        return None, f"BASELINE_MISSING: no reviewed baseline for {key!r}"
    ent = (man.get("files") or {}).get(f"{key}.png")
    if not ent or ent.get("sha256") != _sha(png):
        return None, f"BASELINE_TAMPERED: {key}.png does not match the reviewed checksum in baseline.json"
    return png, None


def write_baselines(d: Path, shots: dict[str, Path], *, reason: str, reviewer: str, scenario_sha: str, versions: dict,
                    actor: str | None = None, confirm: bool = False) -> dict:
    """The ONLY function that creates/changes baselines. Requires an explicit reason and a reviewer who is not the
    invoking actor (or an explicit recorded ``confirm``); files are written atomically; the manifest gets a local HMAC."""
    if not isinstance(reason, str) or len(reason.strip()) < 10:
        raise BaselineError("a baseline update needs --reason (at least 10 characters) explaining why the visual change is accepted")
    who = (actor if isinstance(actor, str) and actor.strip() else default_actor()).strip()
    check_reviewer(reviewer, who, confirm)
    if _is_link(d) or _is_link(d.parent):
        raise BaselineError("refusing a baseline directory that is a symbolic link/junction")
    d.mkdir(parents=True, exist_ok=True)
    for src in shots.values():
        if _is_link(Path(src)):
            raise BaselineError("refusing to read a screenshot through a symbolic link")
    man = read_manifest(d) or {"schema": "shabi-browser-baseline/1", "files": {}, "history": []}
    for key, src in shots.items():
        data = Path(src).read_bytes()
        _atomic_write(d / f"{key}.png", data)
        man["files"][f"{key}.png"] = {"sha256": hashlib.sha256(data).hexdigest()}
    man["history"].append({"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "reason": reason.strip(), "reviewer": reviewer.strip(),
                           "actor": who, "self_review_confirmed": bool(confirm and reviewer.strip().casefold() == who.casefold()),
                           "scenario_sha256": scenario_sha, "keys": sorted(shots), "versions": versions})
    raw = (json.dumps(man, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write(d / MANIFEST, raw)
    try:
        _atomic_write(d / MANIFEST_HMAC, _manifest_hmac(raw).encode("ascii"))
    except Exception:  # key store unavailable: the manifest is still checksummed, only the local attestation is missing
        try:
            (d / MANIFEST_HMAC).unlink()
        except OSError:
            pass
    return man
