import json
import mimetypes
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.models.models import Track, User
from backend.app.services.account_config import account_music_root, get_setting, set_setting
from backend.app.services.render.music import music_service
from backend.app.services.vault import vault_service

router = APIRouter(
    prefix="/api/music",
    tags=["Music Library"],
    dependencies=[Depends(get_current_user)],
)


class DownloadTrackRequest(BaseModel):
    url: str
    title: Optional[str] = None
    safe_to_use: bool = False


class UpdateTrackRequest(BaseModel):
    title: Optional[str] = None
    safe_to_use: Optional[bool] = None
    tags: Optional[str] = None
    favorite: Optional[bool] = None
    license_note: Optional[str] = None


class BulkTrackRequest(BaseModel):
    track_ids: List[int]
    action: str  # mark_safe | mark_caution | favorite | unfavorite | delete
    delete_files: bool = False


class MusicSourceConfigRequest(BaseModel):
    drive_music_folder_id: str = ""


def _serialize_track(t: Track) -> Dict[str, Any]:
    peaks: List[float] = []
    if t.peaks_json:
        try:
            peaks = json.loads(t.peaks_json)
        except Exception:
            peaks = []
    acct_id = int(getattr(t, "account_id", 1) or 1)
    return {
        "id": t.id,
        "account_id": acct_id,
        "title": t.title,
        "filename": t.filename,
        "duration": t.duration,
        "bpm": t.bpm,
        "beats_count": t.beats_count,
        "beat_ok": getattr(t, "beat_ok", True),
        "tags": t.tags,
        "safe_to_use": t.safe_to_use,
        "source_url": t.source_url,
        "license_note": t.license_note,
        "source_kind": getattr(t, "source_kind", "disk"),
        "status": getattr(t, "status", "ready"),
        "error_message": getattr(t, "error_message", None),
        "favorite": bool(getattr(t, "favorite", False)),
        "use_count": int(getattr(t, "use_count", 0) or 0),
        "peaks": peaks,
        "stream_url": f"/api/music/{t.id}/audio?account_id={acct_id}",
        "created_at": t.created_at.isoformat() if t.created_at else "",
    }


@router.get("")
async def list_tracks(
    safe_only: bool = False,
    favorites_only: bool = False,
    q: Optional[str] = Query(default=None),
    sort: str = Query(default="newest"),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    tracks = await music_service.list_tracks(
        db,
        safe_only=safe_only,
        favorites_only=favorites_only,
        q=q,
        sort=sort,
        account_id=account_id,
    )
    return [_serialize_track(t) for t in tracks]


@router.post("/sync")
async def sync_music_library(
    force_reanalyze: bool = False,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    return await music_service.sync_from_disk(db, force_reanalyze=force_reanalyze, account_id=account_id)


@router.get("/sync/status")
async def get_sync_status(account_id: int = Depends(get_active_account_id)) -> Dict[str, Any]:
    return music_service.get_sync_status(account_id=account_id)


@router.get("/settings/tiktok-audio")
async def get_tiktok_audio_setting(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    enabled = await music_service.is_tiktok_audio_enabled(db, account_id=account_id)
    return {"enabled": bool(enabled), "account_id": account_id}


@router.post("/settings/tiktok-audio")
async def set_tiktok_audio_setting(
    enabled: bool = Query(...),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    await set_setting(
        db,
        "ENABLE_TIKTOK_AUDIO",
        "true" if enabled else "false",
        account_id=account_id,
        actor=current_user.username,
        detach_link=False,
    )
    return {"ok": True, "enabled": bool(enabled), "account_id": account_id}


@router.get("/settings/source")
async def get_music_source_settings(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    raw_fid = (await get_setting(db, "GOOGLE_DRIVE_MUSIC_FOLDER_ID", account_id=account_id, follow_link=False) or "").strip()
    sa_token = await vault_service.get_secret(db, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=account_id)
    return {
        "account_id": account_id,
        "local_music_dir": f"data/{account_music_root(account_id)}",
        "drive_music_folder_id": raw_fid,
        "drive_credential_connected": bool(sa_token),
    }


@router.put("/settings/source")
async def update_music_source_settings(
    req: MusicSourceConfigRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    raw = (req.drive_music_folder_id or "").strip()
    if raw:
        m = re.search(r"folders/([a-zA-Z0-9_-]+)", raw)
        clean_id = m.group(1) if m else raw
    else:
        clean_id = ""
    await set_setting(
        db,
        "GOOGLE_DRIVE_MUSIC_FOLDER_ID",
        clean_id,
        account_id=account_id,
        description="Account-exclusive Google Drive music/sounds folder ID",
        actor=current_user.username,
        detach_link=False,
    )
    sa_token = await vault_service.get_secret(db, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=account_id)
    return {
        "ok": True,
        "account_id": account_id,
        "local_music_dir": f"data/{account_music_root(account_id)}",
        "drive_music_folder_id": clean_id,
        "drive_credential_connected": bool(sa_token),
    }


@router.post("/upload")
async def upload_track(
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    title: Optional[str] = Form(None),
    safe_to_use: bool = Form(True),
    tags: Optional[str] = Form(None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    uploads: List[UploadFile] = []
    if files:
        uploads.extend(files)
    if file:
        uploads.append(file)
    if not uploads:
        raise HTTPException(status_code=400, detail="No audio file provided")

    created: List[Track] = []
    for up in uploads:
        track_title = (title if len(uploads) == 1 and title else None) or Path(up.filename or "upload").stem
        suffix = Path(up.filename or "audio.mp3").suffix or ".mp3"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            shutil.copyfileobj(up.file, tmp)
            tmp_path = Path(tmp.name)
        try:
            track = await music_service.register_audio_file(
                db=db,
                source_path=tmp_path,
                title=track_title,
                safe_to_use=safe_to_use,
                tags=tags or "manual_upload",
                source_kind="upload",
                account_id=account_id,
            )
            created.append(track)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    first = created[0]
    return {
        "message": f"{len(created)} track(s) processed and added to library",
        "track": _serialize_track(first),
        "tracks": [_serialize_track(t) for t in created],
    }


async def _handle_download_track(
    req: DownloadTrackRequest,
    account_id: int,
    db: AsyncSession,
) -> Dict[str, Any]:
    try:
        track = await music_service.download_track_from_url(
            db=db,
            url=req.url,
            title=req.title,
            safe_to_use=req.safe_to_use,
            account_id=account_id,
        )
        return {
            "message": "Track downloaded and analyzed",
            "track": _serialize_track(track),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Download failed: {str(e)}")


@router.post("/download")
async def download_track(
    req: DownloadTrackRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Downloads audio from TikTok or social URL with yt-dlp."""
    return await _handle_download_track(req, account_id, db)


@router.post("/download-url")
async def download_track_alias(
    req: DownloadTrackRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Alias for /api/music/download used by Music Library URL importer."""
    return await _handle_download_track(req, account_id, db)


@router.patch("/{track_id}")
async def update_track(
    track_id: int,
    req: UpdateTrackRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    track = await db.get(Track, track_id)
    if not track or int(getattr(track, "account_id", 1) or 1) != account_id:
        raise HTTPException(status_code=404, detail="Track not found")
    if req.title is not None and req.title.strip():
        track.title = req.title.strip()
    if req.safe_to_use is not None:
        track.safe_to_use = req.safe_to_use
    if req.tags is not None:
        track.tags = req.tags
    if req.favorite is not None:
        track.favorite = req.favorite
    if req.license_note is not None:
        track.license_note = req.license_note
    await db.commit()
    await db.refresh(track)
    return {"ok": True, "track": _serialize_track(track)}


@router.post("/bulk")
async def bulk_track_action(
    req: BulkTrackRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    updated = 0
    acct_music_root = music_service.music_dir_for_account(account_id).resolve()
    for tid in req.track_ids:
        track = await db.get(Track, tid)
        if not track or int(getattr(track, "account_id", 1) or 1) != account_id:
            continue
        if req.action == "mark_safe":
            track.safe_to_use = True
            updated += 1
        elif req.action == "mark_caution":
            track.safe_to_use = False
            updated += 1
        elif req.action == "favorite":
            track.favorite = True
            updated += 1
        elif req.action == "unfavorite":
            track.favorite = False
            updated += 1
        elif req.action == "delete":
            if req.delete_files:
                p = music_service.resolve_track_path(track)
                if p and p.exists() and p.resolve().is_relative_to(acct_music_root):
                    p.unlink(missing_ok=True)
            await db.delete(track)
            updated += 1
    await db.commit()
    return {"ok": True, "updated": updated}


@router.delete("/{track_id}")
async def delete_track(
    track_id: int,
    delete_file: bool = Query(default=False),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    track = await db.get(Track, track_id)
    if not track or int(getattr(track, "account_id", 1) or 1) != account_id:
        raise HTTPException(status_code=404, detail="Track not found")
    if delete_file:
        p = music_service.resolve_track_path(track)
        acct_music_root = music_service.music_dir_for_account(account_id).resolve()
        if p and p.exists() and p.resolve().is_relative_to(acct_music_root):
            p.unlink(missing_ok=True)
    await db.delete(track)
    await db.commit()
    return {"ok": True, "deleted_id": track_id}


@router.post("/{track_id}/analyze")
async def analyze_track_beats(
    track_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Re-runs BPM, beat timestamp, and waveform peak extraction on an existing track."""
    track = await db.get(Track, track_id)
    if not track or int(getattr(track, "account_id", 1) or 1) != account_id:
        raise HTTPException(status_code=404, detail="Track not found")
    try:
        updated = await music_service.reanalyze_track(db, track)
        return {"ok": True, "track": _serialize_track(updated)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{track_id}/peaks")
async def get_track_peaks(
    track_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    track = await db.get(Track, track_id)
    if not track or int(getattr(track, "account_id", 1) or 1) != account_id:
        raise HTTPException(status_code=404, detail="Track not found")
    peaks = json.loads(track.peaks_json) if track.peaks_json else []
    return {"id": track.id, "peaks": peaks, "duration": track.duration, "bpm": track.bpm}


@router.get("/{track_id}/audio")
async def stream_audio(
    track_id: int,
    request: Request,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    track = await db.get(Track, track_id)
    if not track or int(getattr(track, "account_id", 1) or 1) != account_id:
        raise HTTPException(status_code=404, detail="Audio track not found")
    p = music_service.resolve_track_path(track)
    if not p or not p.exists():
        raise HTTPException(status_code=404, detail="Audio file missing on disk")
    if track.storage_path != str(p):
        track.storage_path = str(p)
        await db.commit()

    mime, _ = mimetypes.guess_type(str(p))
    media_type = mime or "audio/mpeg"
    file_size = p.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(p, media_type=media_type)

    try:
        byte_range = range_header.replace("bytes=", "").split("-")
        start = int(byte_range[0]) if byte_range[0] else 0
        end = int(byte_range[1]) if len(byte_range) > 1 and byte_range[1] else file_size - 1
        end = min(end, file_size - 1)
        chunk_length = max(0, (end - start) + 1)
    except Exception:
        return FileResponse(p, media_type=media_type)

    def iter_chunk():
        with open(p, "rb") as f:
            f.seek(start)
            remaining = chunk_length
            while remaining > 0:
                chunk = f.read(min(remaining, 64 * 1024))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(chunk_length),
    }
    return StreamingResponse(iter_chunk(), status_code=206, headers=headers, media_type=media_type)
