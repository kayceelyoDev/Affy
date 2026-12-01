import asyncio
import subprocess
from pathlib import Path
from typing import Dict, Optional

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.models import Clip
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin, probe_media

logger = structlog.get_logger("catalog_media")

# Guard concurrent proxy transcodes so multiple simultaneous video previews don't OOM the container
_PROXY_SEMAPHORE = asyncio.Semaphore(2)
_THUMB_SEMAPHORE = asyncio.Semaphore(4)


def resolve_clip_path(file_path: str) -> Path:
    p = Path(file_path)
    if p.is_absolute():
        return p
    return (settings.DATA_DIR / p).resolve()


def needs_proxy(codec: Optional[str], is_hdr: bool = False) -> bool:
    c = (codec or "").lower()
    if is_hdr:
        return True
    return c in ("hevc", "h265", "hvc1", "hev1", "av1", "prores")


def _thumb_filename(clip_id: int, src: Path) -> Path:
    try:
        mtime = int(src.stat().st_mtime)
    except OSError:
        mtime = 0
    settings.THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    return settings.THUMBS_DIR / f"{clip_id}_{mtime}.jpg"


def _proxy_filename(clip_id: int, src: Path) -> Path:
    try:
        mtime = int(src.stat().st_mtime)
    except OSError:
        mtime = 0
    settings.PROXIES_DIR.mkdir(parents=True, exist_ok=True)
    return settings.PROXIES_DIR / f"{clip_id}_{mtime}.mp4"


def _build_vf_chain(target_width: int, is_hdr: bool) -> str:
    """
    Builds a video filter chain for thumbnails or web proxies.
    FFmpeg auto-rotates frames using Display Matrix metadata when `-autorotate` is active (default),
    so `scale=target_width:-2` produces the proper portrait aspect ratio cleanly.
    """
    parts = []
    if is_hdr:
        parts.append(
            "zscale=t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        )
    parts.append(f"scale={target_width}:-2:flags=lanczos")
    return ",".join(parts)


def generate_thumbnail_sync(
    clip_path: Path,
    clip_id: int,
    duration: float = 0.0,
    is_hdr: bool = False,
    force: bool = False,
) -> Optional[Path]:
    if not clip_path.exists():
        return None

    out_path = _thumb_filename(clip_id, clip_path)
    if out_path.exists() and out_path.stat().st_size > 0 and not force:
        return out_path

    # Remove older cached thumbnails for this clip id
    if settings.THUMBS_DIR.exists():
        for old in settings.THUMBS_DIR.glob(f"{clip_id}_*.jpg"):
            if old != out_path or force:
                old.unlink(missing_ok=True)

    ffmpeg_bin = get_ffmpeg_bin()
    if duration <= 0:
        try:
            meta = probe_media(clip_path)
            duration = float(meta.get("duration") or 0.0)
            is_hdr = is_hdr or bool(meta.get("is_hdr"))
        except Exception:
            duration = 0.0

    seek_sec = max(0.0, round(duration * 0.35, 2)) if duration > 0.6 else 0.0
    vf = _build_vf_chain(360, is_hdr)

    for ss in ([seek_sec, 0.0] if seek_sec > 0 else [0.0]):
        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-ss",
            f"{ss:.2f}",
            "-i",
            str(clip_path),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-q:v",
            "4",
            str(out_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        if res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            return out_path
        # Retry without tonemapping if zscale failed on an exotic colorspace
        if is_hdr:
            fallback_cmd = [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-ss",
                f"{ss:.2f}",
                "-i",
                str(clip_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=360:-2:flags=lanczos",
                "-q:v",
                "4",
                str(out_path),
            ]
            res2 = subprocess.run(fallback_cmd, capture_output=True, text=True, timeout=25)
            if res2.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
                return out_path

    return None


def generate_proxy_sync(clip_path: Path, clip_id: int, is_hdr: bool = False) -> Optional[Path]:
    if not clip_path.exists():
        return None
    out_path = _proxy_filename(clip_id, clip_path)
    if out_path.exists() and out_path.stat().st_size > 0:
        return out_path

    if settings.PROXIES_DIR.exists():
        for old in settings.PROXIES_DIR.glob(f"{clip_id}_*.mp4"):
            old.unlink(missing_ok=True)

    ffmpeg_bin = get_ffmpeg_bin()
    tmp_path = out_path.with_suffix(".tmp.mp4")
    vf = _build_vf_chain(540, is_hdr)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(clip_path),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(tmp_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if res.returncode != 0 and is_hdr:
        # Fallback if zscale tonemapping fails for non-standard transfer characteristics
        cmd[cmd.index(vf)] = "scale=540:-2:flags=lanczos,format=yuv420p"
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)

    if res.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
        tmp_path.replace(out_path)
        return out_path

    tmp_path.unlink(missing_ok=True)
    return None


async def ensure_thumbnail(clip: Clip, force: bool = False) -> Optional[Path]:
    clip_path = resolve_clip_path(clip.file_path)
    if not clip_path.exists():
        return None
    expected = _thumb_filename(clip.id, clip_path)
    if not force:
        if expected.exists() and expected.stat().st_size > 0:
            clip.thumbnail_path = str(expected)
            return expected
        if clip.thumbnail_path:
            existing = Path(clip.thumbnail_path)
            if existing.exists() and existing.stat().st_size > 0 and existing == expected:
                return existing

    async with _THUMB_SEMAPHORE:
        thumb = await asyncio.to_thread(
            generate_thumbnail_sync,
            clip_path,
            clip.id,
            float(clip.duration_seconds or 0.0),
            bool(clip.is_hdr),
            force,
        )
    if thumb:
        clip.thumbnail_path = str(thumb)
    return thumb


async def ensure_proxy(clip: Clip) -> Optional[Path]:
    clip_path = resolve_clip_path(clip.file_path)
    if not clip_path.exists():
        return None
    if not needs_proxy(clip.codec, bool(clip.is_hdr)):
        return clip_path

    expected = _proxy_filename(clip.id, clip_path)
    if expected.exists() and expected.stat().st_size > 0:
        return expected

    async with _PROXY_SEMAPHORE:
        proxy = await asyncio.to_thread(generate_proxy_sync, clip_path, clip.id, bool(clip.is_hdr))
    return proxy or clip_path


async def backfill_thumbnails(
    db: AsyncSession,
    force: bool = False,
    limit: int = 200,
    account_id: int = 1,
) -> Dict[str, int]:
    acct_id = int(account_id or 1)
    clips = list((await db.execute(select(Clip).where(Clip.account_id == acct_id).order_by(Clip.id))).scalars().all())
    generated = 0
    skipped = 0
    failed = 0

    for clip in clips[:limit]:
        p = resolve_clip_path(clip.file_path)
        if not p.exists():
            failed += 1
            continue
        expected = _thumb_filename(clip.id, p)
        if not force and expected.exists() and clip.thumbnail_path == str(expected):
            skipped += 1
            continue
        thumb = await ensure_thumbnail(clip, force=force)
        if thumb:
            generated += 1
        else:
            failed += 1

    await db.commit()
    return {"generated": generated, "skipped": skipped, "failed": failed}
