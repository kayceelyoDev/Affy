import asyncio
import json
import os
import random
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlparse

import numpy as np
import soundfile as sf
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.models import Track
from backend.app.services.render.beat import analyse_beats_safe
from backend.app.services.render.ffmpeg_utils import compute_file_hash, get_ffmpeg_bin

logger = structlog.get_logger("music_service")

AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
ALLOWED_DOWNLOAD_HOSTS = {
    "tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "music.youtube.com",
    "instagram.com",
    "facebook.com",
    "fb.watch",
    "soundcloud.com",
}


def sanitize_slug(raw: str, max_len: int = 40) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip().lower()).strip("_-")
    return (cleaned or "track")[:max_len]


def clean_track_title(stem: str) -> str:
    s = stem.strip()
    m = re.match(r"^downloadsv2\s*\((\d+)\)$", s, flags=re.IGNORECASE)
    if m:
        return f"Viral Beat V2 #{m.group(1)}"
    if s.lower() == "downloadsv2":
        return "Viral Beat V2"
    m = re.match(r"^download\s*\((\d+)\)$", s, flags=re.IGNORECASE)
    if m:
        return f"Affiliate Sound #{m.group(1)}"
    if s.lower() == "download":
        return "Affiliate Sound #0"
    s = re.sub(r"[_-]+", " ", s).strip()
    return s.title() if s.islower() else s


def validate_download_url(url: str) -> str:
    u = (url or "").strip()
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL must start with http:// or https://")
    host = parsed.hostname.lower().removeprefix("www.")
    if not any(host == allowed or host.endswith("." + allowed) for allowed in ALLOWED_DOWNLOAD_HOSTS):
        raise ValueError(f"Unsupported host '{host}'. Allowed: TikTok, YouTube, Instagram, Facebook, SoundCloud.")
    return u


def compute_waveform_peaks(audio_path: Path, bins: int = 96) -> List[float]:
    """Computes normalized 0..1 amplitude peak bars for UI waveform rendering."""
    try:
        data, _ = sf.read(str(audio_path), dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = np.mean(data, axis=1)
        n = len(data)
        if n == 0:
            return [0.2] * bins
        step = max(1, n // bins)
        peaks = []
        for i in range(bins):
            start = i * step
            end = min(n, start + step)
            if start >= n:
                peaks.append(0.1)
            else:
                peaks.append(float(np.max(np.abs(data[start:end]))))
        max_p = max(peaks) or 1.0
        return [round(min(1.0, p / max_p), 3) for p in peaks]
    except Exception:
        # Fallback via ffmpeg raw s16le pipe if soundfile cannot decode (e.g. m4a/aac)
        try:
            ffmpeg_bin = get_ffmpeg_bin()
            r = subprocess.run(
                [ffmpeg_bin, "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                capture_output=True,
                timeout=15,
            )
            if r.returncode == 0 and r.stdout:
                arr = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
                n = len(arr)
                step = max(1, n // bins)
                peaks = [float(np.max(np.abs(arr[i * step:min(n, (i + 1) * step)]))) if i * step < n else 0.1 for i in range(bins)]
                max_p = max(peaks) or 1.0
                return [round(min(1.0, p / max_p), 3) for p in peaks]
        except Exception:
            pass
        return [0.35] * bins


def _analyze_audio_sync(path: Path) -> Dict[str, Any]:
    tempo, beats, duration, beat_ok = analyse_beats_safe(path)
    peaks = compute_waveform_peaks(path, bins=96)
    return {
        "duration": round(duration, 2),
        "bpm": round(tempo, 1),
        "beats_count": len(beats),
        "beats_json": json.dumps([round(float(b), 3) for b in beats[:400]]),
        "peaks_json": json.dumps(peaks),
        "beat_ok": beat_ok,
    }


class MusicService:
    def __init__(self, music_dir: Optional[Path] = None):
        self.music_dir = music_dir or settings.MUSIC_DIR
        self.music_dir.mkdir(parents=True, exist_ok=True)
        self._sync_status: Dict[str, Any] = {"running": False, "last_report": None}
        self._sync_status_by_account: Dict[int, Dict[str, Any]] = {}

    def get_sync_status(self, account_id: int = 1) -> Dict[str, Any]:
        acct = int(account_id or 1)
        return self._sync_status_by_account.get(acct, {"running": False, "last_report": None})

    def music_dir_for_account(self, account_id: int = 1) -> Path:
        acct = int(account_id or 1)
        if self.music_dir == settings.MUSIC_DIR:
            target = settings.MUSIC_DIR if acct == 1 else (settings.DATA_DIR / "accounts" / str(acct) / "music")
        else:
            target = self.music_dir if acct == 1 else (self.music_dir / f"account_{acct}")
        target.mkdir(parents=True, exist_ok=True)
        return target

    @property
    def enable_tiktok_audio(self) -> bool:
        return os.environ.get("ENABLE_TIKTOK_AUDIO", "true").lower() in ("true", "1", "yes")

    @enable_tiktok_audio.setter
    def enable_tiktok_audio(self, val: bool) -> None:
        os.environ["ENABLE_TIKTOK_AUDIO"] = "true" if val else "false"

    async def is_tiktok_audio_enabled(
        self,
        db: Optional[AsyncSession] = None,
        account_id: int = 1,
    ) -> bool:
        if db is not None:
            from backend.app.services.account_config import get_setting

            raw = await get_setting(db, "ENABLE_TIKTOK_AUDIO", account_id=int(account_id or 1), follow_link=False)
            if raw is not None and raw.strip() != "":
                return raw.strip().lower() in ("true", "1", "yes")
        return self.enable_tiktok_audio

    def _scan_roots(self, account_id: int = 1) -> List[Path]:
        acct = int(account_id or 1)
        roots = [self.music_dir_for_account(acct)]
        # Include legacy music folder only for Account #1 using default MUSIC_DIR
        if acct == 1 and self.music_dir == settings.MUSIC_DIR:
            legacy = settings.BASE_DIR / "legacy_private" / "video-editor" / "music"
            if legacy.exists():
                roots.append(legacy)
        return roots

    def resolve_track_path(self, track: Optional[Track]) -> Optional[Path]:
        """Resolves an on-disk audio file scoped strictly to the track's account."""
        if not track:
            return None
        acct_id = int(getattr(track, "account_id", 1) or 1)
        acct_dir = self.music_dir_for_account(acct_id)

        if track.storage_path:
            p = Path(track.storage_path)
            if p.exists() and p.is_file():
                return p
            # Handle stored Windows UNC/backslash paths when running on Linux
            win_base = track.storage_path.replace("\\", "/").rsplit("/", 1)[-1]
            if win_base:
                cand = acct_dir / win_base
                if cand.exists() and cand.is_file():
                    return cand
        if track.filename:
            fn = Path(track.filename.replace("\\", "/")).name
            for root in self._scan_roots(acct_id):
                cand = root / fn
                if cand.exists() and cand.is_file():
                    return cand
        return None

    def normalize_audio(self, in_path: Path, out_path: Path, target_lufs: float = -14.0) -> None:
        """Extracts audio, trims leading silence, and applies EBU R128 loudness normalization."""
        ffmpeg_bin = get_ffmpeg_bin()
        cmd = [
            ffmpeg_bin, "-y", "-v", "error", "-i", str(in_path),
            "-vn", "-af",
            f"silenceremove=start_periods=1:start_duration=0.1:start_threshold=-50dB,loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
            "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)

    async def register_audio_file(
        self,
        db: AsyncSession,
        source_path: Path,
        title: str,
        source_url: Optional[str] = None,
        safe_to_use: bool = True,
        tags: Optional[str] = None,
        license_note: Optional[str] = None,
        source_kind: str = "upload",
        account_id: int = 1,
    ) -> Track:
        """Processes an uploaded/downloaded audio file into the account's isolated music folder."""
        acct_id = int(account_id or 1)
        target_dir = self.music_dir_for_account(acct_id)
        slug = sanitize_slug(title)
        filename = f"{slug}_{os.urandom(4).hex()}.mp3"
        dest_path = (target_dir / filename).resolve()
        music_root = target_dir.resolve()
        if music_root not in dest_path.parents:
            raise ValueError("Invalid destination filename")

        await asyncio.to_thread(self.normalize_audio, source_path, dest_path)
        file_hash = await asyncio.to_thread(compute_file_hash, dest_path)
        meta = await asyncio.to_thread(_analyze_audio_sync, dest_path)

        track = Track(
            account_id=acct_id,
            title=title.strip() or clean_track_title(Path(filename).stem),
            filename=filename,
            storage_path=str(dest_path),
            duration=meta["duration"],
            bpm=meta["bpm"],
            beats_count=meta["beats_count"],
            beats_json=meta["beats_json"],
            peaks_json=meta["peaks_json"],
            beat_ok=meta["beat_ok"],
            content_hash=file_hash,
            source_kind=source_kind,
            status="ready",
            tags=tags or "tiktok,trending",
            safe_to_use=safe_to_use,
            source_url=source_url,
            license_note=license_note or "Royalty-free or creator audio",
        )
        db.add(track)
        await db.commit()
        await db.refresh(track)
        return track

    async def reanalyze_track(self, db: AsyncSession, track: Track) -> Track:
        """Runs fresh beat/BPM/waveform extraction on an existing track's audio file."""
        tp = self.resolve_track_path(track)
        if not tp or not tp.exists():
            raise FileNotFoundError(f"Audio file missing on disk for track {track.id}")
        meta = await asyncio.to_thread(_analyze_audio_sync, tp)
        track.storage_path = str(tp)
        track.duration = meta["duration"]
        track.bpm = meta["bpm"]
        track.beats_count = meta["beats_count"]
        track.beats_json = meta["beats_json"]
        track.peaks_json = meta["peaks_json"]
        track.beat_ok = meta["beat_ok"]
        await db.commit()
        await db.refresh(track)
        return track

    async def _sync_drive_music_for_account(self, db: AsyncSession, acct_id: int) -> int:
        """Download any missing audio files from this account's own Google Drive music folder."""
        from backend.app.services.account_config import get_setting
        from backend.app.services.storage.drive_api import download_file_from_drive, list_drive_audio_files
        from backend.app.services.vault import vault_service

        sa_token = await vault_service.get_secret(db, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=acct_id)
        raw_fid = await get_setting(db, "GOOGLE_DRIVE_MUSIC_FOLDER_ID", account_id=acct_id, follow_link=False)
        if not sa_token or not raw_fid or not raw_fid.strip():
            return 0

        m = re.search(r"folders/([a-zA-Z0-9_-]+)", raw_fid)
        folder_id = m.group(1) if m else raw_fid.strip()
        if not folder_id:
            return 0

        downloaded = 0
        try:
            sa_info = json.loads(sa_token)
            audio_files = await list_drive_audio_files(sa_info, folder_id)
            dest_dir = self.music_dir_for_account(acct_id)
            for af in audio_files:
                fname = Path(str(af.get("name") or "")).name
                fid = af.get("id")
                if not fname or not fid:
                    continue
                if Path(fname).suffix.lower() not in AUDIO_EXTENSIONS:
                    continue
                dest = dest_dir / fname
                if not dest.exists():
                    try:
                        await download_file_from_drive(sa_info, fid, dest)
                        downloaded += 1
                    except Exception as dl_exc:
                        logger.warning("drive_music_download_failed", account_id=acct_id, file=fname, error=str(dl_exc))
        except Exception as exc:
            logger.warning("drive_music_sync_failed", account_id=acct_id, error=str(exc))
        return downloaded

    async def sync_from_disk(
        self,
        db: AsyncSession,
        force_reanalyze: bool = False,
        account_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Scans account_id's music directories (and optional account Drive music folder) and ensures
        every audio file on disk is registered in `tracks` scoped to account_id.
        """
        acct_id = int(account_id or 1)
        status_obj = self._sync_status_by_account.setdefault(acct_id, {"running": False, "last_report": None})
        status_obj["running"] = True
        self._sync_status["running"] = True

        imported = 0
        skipped_duplicates = 0
        repaired = 0
        drive_downloaded = 0
        errors: List[str] = []

        try:
            drive_downloaded = await self._sync_drive_music_for_account(db, acct_id)

            existing_rows = list(
                (await db.execute(select(Track).where(Track.account_id == acct_id))).scalars().all()
            )
            by_hash: Dict[str, Track] = {t.content_hash: t for t in existing_rows if t.content_hash}
            by_path: Dict[str, Track] = {}

            # Backfill missing hashes/peaks & repair cross-OS storage paths on pre-existing DB rows
            for t in existing_rows:
                tp = self.resolve_track_path(t)
                if tp and tp.exists():
                    resolved_str = str(tp.resolve())
                    by_path[resolved_str] = t
                    changed = False
                    if t.storage_path != str(tp) and not Path(t.storage_path or "").exists():
                        t.storage_path = str(tp)
                        changed = True
                    if not t.content_hash:
                        t.content_hash = await asyncio.to_thread(compute_file_hash, tp)
                        by_hash[t.content_hash] = t
                        changed = True
                    if force_reanalyze or not t.peaks_json or not t.beats_json:
                        try:
                            meta = await asyncio.to_thread(_analyze_audio_sync, tp)
                            t.duration = meta["duration"]
                            t.bpm = meta["bpm"]
                            t.beats_count = meta["beats_count"]
                            t.beats_json = meta["beats_json"]
                            t.peaks_json = meta["peaks_json"]
                            t.beat_ok = meta["beat_ok"]
                            t.status = "ready"
                            t.error_message = None
                            changed = True
                        except Exception as exc:
                            t.status = "failed"
                            t.error_message = str(exc)
                            changed = True
                    if changed:
                        repaired += 1

            # Discover files on disk for this account only
            for root in self._scan_roots(acct_id):
                if not root.exists():
                    continue
                for f in sorted(root.iterdir()):
                    if not f.is_file() or f.suffix.lower() not in AUDIO_EXTENSIONS:
                        continue
                    resolved = str(f.resolve())
                    if resolved in by_path:
                        continue
                    try:
                        fhash = await asyncio.to_thread(compute_file_hash, f)
                        if fhash in by_hash:
                            existing = by_hash[fhash]
                            if not Path(existing.storage_path or "").exists():
                                existing.storage_path = str(f)
                                existing.filename = f.name
                                by_path[resolved] = existing
                                repaired += 1
                            else:
                                skipped_duplicates += 1
                            continue

                        meta = await asyncio.to_thread(_analyze_audio_sync, f)
                        track = Track(
                            account_id=acct_id,
                            title=clean_track_title(f.stem),
                            filename=f.name,
                            storage_path=str(f),
                            duration=meta["duration"],
                            bpm=meta["bpm"],
                            beats_count=meta["beats_count"],
                            beats_json=meta["beats_json"],
                            peaks_json=meta["peaks_json"],
                            beat_ok=meta["beat_ok"],
                            content_hash=fhash,
                            source_kind="disk",
                            status="ready",
                            tags="imported,disk",
                            safe_to_use=settings.MUSIC_IMPORT_SAFE_DEFAULT,
                            license_note="Imported from music folder (review commercial license)",
                        )
                        db.add(track)
                        await db.flush()
                        by_hash[fhash] = track
                        by_path[resolved] = track
                        imported += 1
                    except Exception as exc:
                        errors.append(f"{f.name}: {exc}")
                        logger.warning("music_sync_file_failed", account_id=acct_id, file=str(f), error=str(exc))

            await db.commit()
            report = {
                "ok": True,
                "account_id": acct_id,
                "imported": imported,
                "repaired": repaired,
                "drive_downloaded": drive_downloaded,
                "skipped_duplicates": skipped_duplicates,
                "errors": errors,
                "total_tracks": len(by_path),
                "synced_at": datetime.utcnow().isoformat(),
            }
            status_obj["last_report"] = report
            self._sync_status["last_report"] = report
            return report
        finally:
            status_obj["running"] = False
            self._sync_status["running"] = False

    async def download_track_from_url(
        self,
        db: AsyncSession,
        url: str,
        title: Optional[str] = None,
        safe_to_use: bool = False,
        account_id: int = 1,
    ) -> Track:
        """Downloads audio using yt-dlp if enabled for this account."""
        acct_id = int(account_id or 1)
        if not await self.is_tiktok_audio_enabled(db, account_id=acct_id):
            raise PermissionError("TikTok audio downloader is disabled for this account. Enable external URLs in Music Library.")

        safe_url = validate_download_url(url)

        def _run_ytdlp(td_str: str) -> Path:
            temp_out = Path(td_str) / "audio.%(ext)s"
            cmd = [
                "yt-dlp",
                "--no-playlist",
                "--no-exec",
                "-x",
                "--audio-format", "mp3",
                "-o", str(temp_out),
                "--",
                safe_url,
            ]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if r.returncode != 0:
                raise RuntimeError(f"yt-dlp download failed: {r.stderr[-400:]}")
            files = list(Path(td_str).glob("audio.*"))
            if not files:
                raise RuntimeError("No audio file extracted by yt-dlp")
            return files[0]

        with tempfile.TemporaryDirectory() as td:
            downloaded_file = await asyncio.to_thread(_run_ytdlp, td)
            track_title = title or f"Track {safe_url.rstrip('/').split('/')[-1][:24]}"
            return await self.register_audio_file(
                db=db,
                source_path=downloaded_file,
                title=track_title,
                source_url=safe_url,
                safe_to_use=safe_to_use,
                tags="tiktok_download",
                license_note="Downloaded TikTok audio (caution: potential commercial copyright)",
                source_kind="download",
                account_id=acct_id,
            )

    async def list_tracks(
        self,
        db: AsyncSession,
        safe_only: bool = False,
        q: Optional[str] = None,
        sort: str = "newest",
        favorites_only: bool = False,
        account_id: int = 1,
    ) -> List[Track]:
        acct_id = int(account_id or 1)
        stmt = select(Track).where(Track.account_id == acct_id)
        if safe_only:
            stmt = stmt.where(Track.safe_to_use == True)
        if favorites_only:
            stmt = stmt.where(Track.favorite == True)
        if q:
            like_q = f"%{q.strip()}%"
            stmt = stmt.where((Track.title.ilike(like_q)) | (Track.filename.ilike(like_q)) | (Track.tags.ilike(like_q)))

        if sort == "bpm":
            stmt = stmt.order_by(Track.bpm.asc(), Track.id.desc())
        elif sort == "duration":
            stmt = stmt.order_by(Track.duration.desc(), Track.id.desc())
        elif sort == "most_used":
            stmt = stmt.order_by(Track.use_count.desc(), Track.id.desc())
        elif sort == "title":
            stmt = stmt.order_by(Track.title.asc())
        else:
            stmt = stmt.order_by(Track.favorite.desc(), Track.id.desc())

        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def resolve_track(
        self,
        db: AsyncSession,
        ref: Optional[Union[int, str]] = None,
        style: Optional[Any] = None,
        account_id: int = 1,
    ) -> Optional[Track]:
        """
        Single unified track resolver used by Style Studio preview, Video Remix, and Render Worker.
        Strictly scoped to account_id. Automatically syncs from disk if this account's library is empty.
        """
        acct_id = int(account_id or 1)
        tracks = await self.list_tracks(db, account_id=acct_id)
        if not tracks:
            await self.sync_from_disk(db, account_id=acct_id)
            tracks = await self.list_tracks(db, account_id=acct_id)

        ready = []
        for t in tracks:
            if t.status != "ready":
                continue
            rp = self.resolve_track_path(t)
            if rp:
                if t.storage_path != str(rp):
                    t.storage_path = str(rp)
                ready.append(t)
        if not ready:
            return None

        # 1. Explicit numeric ID
        if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
            tid = int(ref)
            match = next((t for t in ready if t.id == tid), None)
            if match:
                return await self._mark_used(db, match)

        # 2. Explicit filename or title
        if isinstance(ref, str) and ref.strip() and ref.strip().lower() != "random":
            r = ref.strip()
            r_stem = Path(r).stem.lower()
            match = next(
                (
                    t for t in ready
                    if t.filename == r or t.title == r or Path(t.filename).stem.lower() == r_stem
                ),
                None,
            )
            if match:
                return await self._mark_used(db, match)

        # 3. Style-level music_selection rules
        ms = getattr(style, "music_selection", None) if style else None
        mode = getattr(ms, "mode", "any") if ms else "any"
        if ms and mode == "fixed" and getattr(ms, "track_id", None):
            match = next((t for t in ready if t.id == ms.track_id), None)
            if match:
                return await self._mark_used(db, match)

        pool = list(ready)
        safe_only = bool(getattr(ms, "safe_only", False)) if ms else False
        if safe_only:
            safe_pool = [t for t in pool if t.safe_to_use]
            if safe_pool:
                pool = safe_pool

        if mode in ("tag", "any") and ms:
            bpm_range = getattr(ms, "bpm_range", None)
            if bpm_range and len(bpm_range) == 2:
                lo, hi = float(bpm_range[0]), float(bpm_range[1])
                bpm_pool = [t for t in pool if lo <= float(t.bpm) <= hi]
                if bpm_pool:
                    pool = bpm_pool

            req_tags = [tg.lower().strip() for tg in (getattr(ms, "tags", None) or []) if tg.strip()]
            if req_tags:
                tag_pool = [t for t in pool if t.tags and any(tg in t.tags.lower() for tg in req_tags)]
                if tag_pool:
                    pool = tag_pool

        # Random variety across the library with mild bias toward least-used tracks
        min_use = min((t.use_count or 0) for t in pool)
        fresh_pool = [t for t in pool if (t.use_count or 0) <= min_use + 1] or pool
        chosen = random.choice(fresh_pool)
        return await self._mark_used(db, chosen)

    async def _mark_used(self, db: AsyncSession, track: Track) -> Track:
        track.use_count = (track.use_count or 0) + 1
        track.last_used_at = datetime.utcnow()
        await db.commit()
        return track


music_service = MusicService()
