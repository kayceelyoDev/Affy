import asyncio
import io
import json
import os
import random
import re
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal, get_db
from backend.app.core.logging import logger
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import Clip, Plan, PlanSlot, Product, Setting, Track, User
from backend.app.services.account_config import get_setting, set_setting
from backend.app.services.catalog.media import resolve_clip_path
from backend.app.services.render.beat import analyse_beats_safe, plan_cuts
from backend.app.services.render.compiler import layout_text, list_available_fonts, resolve_font_path
from backend.app.services.render.engine import RenderEngine
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin, probe_media
from backend.app.services.render.graphics import ensure_builtin_graphics, list_builtin_assets
from backend.app.services.render.music import music_service
from backend.app.services.render.spec import StyleSpec, validate_style_payload
from backend.app.services.render.style_repo import StyleNotFound, style_repo

router = APIRouter(
    prefix="/api/styles",
    tags=["Styles (Style Studio)"],
    dependencies=[Depends(get_current_user)],
)
engine = RenderEngine()


class PreviewRequest(BaseModel):
    style_id: str
    product_id: Optional[int] = None
    clip_ids: Optional[List[int]] = None
    title: Optional[str] = None
    subtitle: Optional[str] = None
    price: Optional[str] = None
    sample_duration: float = 6.0
    music_track: Optional[str] = None
    quality: str = "draft"  # draft | full
    spec: Optional[Dict[str, Any]] = None


class CreateCustomStyleRequest(BaseModel):
    name: str
    base_style_id: str = "punchy_zoom"


class LayoutRequest(BaseModel):
    spec: Dict[str, Any]
    title: str = "BEST SELLER DEAL"
    subtitle: str = "CHECK YELLOW BASKET"
    product: Optional[str] = None
    category: str = ""
    price: str = "₱199"
    clip_caption: str = ""
    total_duration: float = 15.0


class PlanPreviewRequest(BaseModel):
    spec: Optional[Dict[str, Any]] = None
    style_id: Optional[str] = None
    track_id: Optional[int] = None
    product_id: Optional[int] = None
    clip_ids: Optional[List[int]] = None


class SEOHookRequest(BaseModel):
    product_id: int
    hook_style: Optional[str] = None
    avoid_subtitles: Optional[List[str]] = None


def _cleanup_old_previews(max_age_seconds: int = 7200) -> None:
    try:
        if not settings.PREVIEWS_DIR.exists():
            return
        now = time.time()
        for f in settings.PREVIEWS_DIR.glob("preview_*.mp4"):
            if now - f.stat().st_mtime > max_age_seconds:
                f.unlink(missing_ok=True)
    except Exception:
        pass


def _safe_child(root: Path, filename: str) -> Path:
    clean_name = Path(filename).name
    if not clean_name or clean_name in (".", "..") or clean_name != filename.replace("\\", "/").split("/")[-1]:
        raise HTTPException(status_code=400, detail="Invalid filename")
    root_resolved = root.resolve()
    target = (root_resolved / filename).resolve()
    if not target.is_relative_to(root_resolved):
        raise HTTPException(status_code=400, detail="Path traversal rejected")
    return target


@router.get("/music-tracks")
async def list_music_tracks(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Returns DB-backed music tracks scoped strictly to account_id."""
    rows = await music_service.list_tracks(db, safe_only=False, account_id=account_id)
    result: List[Dict[str, Any]] = []
    for t in rows:
        p = music_service.resolve_track_path(t)
        try:
            size_kb = round(p.stat().st_size / 1024, 1) if p and p.exists() else 0.0
        except OSError:
            size_kb = 0.0
        result.append({
            "id": t.id,
            "account_id": int(getattr(t, "account_id", 1) or 1),
            "filename": t.filename,
            "title": t.title,
            "name": t.title or t.filename,
            "bpm": t.bpm,
            "duration": t.duration,
            "safe_to_use": bool(t.safe_to_use),
            "tags": t.tags,
            "size_kb": size_kb,
            "stream_url": f"/api/music/{t.id}/audio?account_id={account_id}",
        })
    return result


@router.post("/seo-hook")
async def generate_seo_hook_for_product(
    req: SEOHookRequest,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Researches & generates a tailored TikTok SEO hook subtitle and caption for a product."""
    from backend.app.services.ai.seo_hooks import ProductSEOService

    prod = await db.get(Product, req.product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found")
    seo = await ProductSEOService.generate_product_seo_hook(
        db=db,
        product=prod,
        hook_style=req.hook_style,
        avoid_subtitles=req.avoid_subtitles,
    )
    return {
        "ok": True,
        "product_id": prod.id,
        "title": prod.name,
        "subtitle": seo["hook_subtitle"],
        "caption": seo["seo_caption"],
        "keywords": seo.get("seo_keywords", []),
        "hook_angle": seo.get("hook_angle", ""),
        "source": seo.get("source", ""),
    }


@router.get("/music-stream/{filename:path}")
async def stream_music_file(filename: str, account_id: int = Depends(get_active_account_id)):
    """Streams background music audio file safely for Style Studio preview."""
    rel = filename.replace("\\", "/").lstrip("/")
    if ".." in Path(rel).parts:
        raise HTTPException(status_code=400, detail="Invalid filename")
    for root in music_service._scan_roots(account_id):
        if not root.exists():
            continue
        root_resolved = root.resolve()
        target = (root_resolved / rel).resolve()
        if not target.is_relative_to(root_resolved):
            raise HTTPException(status_code=400, detail="Invalid audio path")
        if target.exists() and target.is_file():
            ext = target.suffix.lower()
            mime = "audio/wav" if ext == ".wav" else "audio/mp4" if ext == ".m4a" else "audio/mpeg"
            return FileResponse(target, media_type=mime)
    raise HTTPException(status_code=404, detail=f"Music track '{filename}' not found.")


@router.post("/validate")
async def validate_style_endpoint(body: Dict[str, Any]) -> Dict[str, Any]:
    raw = body.get("spec", body) if isinstance(body, dict) else {}
    return validate_style_payload(raw)


@router.get("/schema")
async def get_style_schema() -> Dict[str, Any]:
    return StyleSpec.model_json_schema()


@router.get("/fonts")
async def list_fonts_endpoint() -> List[Dict[str, str]]:
    return list_available_fonts()


@router.get("/fonts/{filename}")
async def serve_font_file(filename: str):
    for root in (settings.FONTS_DIR, settings.STYLES_ASSETS_DIR / "fonts"):
        if not root.exists():
            continue
        target = _safe_child(root, filename)
        if target.exists() and target.is_file():
            return FileResponse(
                target,
                media_type="font/ttf",
                headers={"Cache-Control": "public, max-age=86400"},
            )
    raise HTTPException(status_code=404, detail="Font not found")


@router.get("/assets")
async def list_style_assets() -> Dict[str, Any]:
    builtins = list_builtin_assets()
    user_assets: List[Dict[str, str]] = []
    if settings.STYLES_ASSETS_DIR.exists():
        for f in sorted(settings.STYLES_ASSETS_DIR.iterdir()):
            if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                user_assets.append({
                    "id": f.name,
                    "slug": f.stem,
                    "label": f.stem.replace("_", " ").title(),
                    "url": f"/api/styles/assets/{f.name}",
                })
    return {"builtin": builtins, "user": user_assets}


@router.get("/assets/builtin/{filename}")
async def serve_builtin_asset(filename: str):
    ensure_builtin_graphics()
    target = _safe_child(settings.STYLES_ASSETS_DIR / "builtin", filename)
    if target.exists() and target.is_file():
        return FileResponse(target, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})
    raise HTTPException(status_code=404, detail="Built-in graphic asset not found")


@router.get("/assets/{filename}")
async def serve_user_asset(filename: str):
    settings.STYLES_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    target = _safe_child(settings.STYLES_ASSETS_DIR, filename)
    if target.exists() and target.is_file():
        return FileResponse(target, headers={"Cache-Control": "public, max-age=3600"})
    raise HTTPException(status_code=404, detail="Graphic asset not found")


@router.post("/assets/upload")
async def upload_style_asset(file: UploadFile = File(...)) -> Dict[str, Any]:
    raw_name = Path(file.filename or "asset.png").name
    ext = Path(raw_name).suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".ttf", ".otf"):
        raise HTTPException(status_code=400, detail="Unsupported asset type. Use PNG, JPG, WebP, TTF, or OTF.")

    clean_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw_name).stem).strip("_") or "asset"
    clean_name = f"{clean_stem}{ext}"
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Asset exceeds 20 MB limit")

    if ext in (".ttf", ".otf"):
        dest_dir = settings.STYLES_ASSETS_DIR / "fonts"
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / clean_name).write_bytes(data)
        return {"ok": True, "kind": "font", "id": f"fonts/{clean_name}", "url": f"/api/styles/fonts/{clean_name}"}

    settings.STYLES_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    (settings.STYLES_ASSETS_DIR / clean_name).write_bytes(data)
    return {"ok": True, "kind": "image", "id": clean_name, "url": f"/api/styles/assets/{clean_name}"}


@router.post("/layout")
async def compute_text_layout(req: LayoutRequest) -> Dict[str, Any]:
    """Exact server-computed Pillow text metrics for WYSIWYG canvas parity."""
    try:
        spec = StyleSpec.model_validate(req.spec)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid style spec: {exc}")

    layers = layout_text(
        spec=spec,
        title=req.title,
        subtitle=req.subtitle,
        product=req.product or req.title,
        category=req.category,
        price=req.price,
        clip_caption=req.clip_caption,
        total_duration=req.total_duration,
    )
    return {"canvas": {"width": spec.canvas.width, "height": spec.canvas.height}, "layers": layers}


@router.post("/plan-preview")
async def preview_cut_plan(
    req: PlanPreviewRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Computes deterministic timeline segments and beat markers for the live timeline strip."""
    if req.spec:
        spec = StyleSpec.model_validate(req.spec)
    elif req.style_id:
        try:
            spec = style_repo.get(req.style_id)
        except StyleNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc))
    else:
        spec = style_repo.get("punchy_zoom")

    # Resolve clips from product / selection or synthetic placeholders
    clips_meta: List[Dict[str, Any]] = []
    if req.clip_ids:
        db_clips = list((await db.execute(select(Clip).where(Clip.id.in_(req.clip_ids)))).scalars().all())
        for c in db_clips:
            clips_meta.append({
                "id": c.id,
                "path": c.filename,
                "dur": max(1.0, float(c.duration_seconds or 4.0)),
                "thumbnail_url": f"/api/catalog/clips/{c.id}/thumbnail",
            })
    elif req.product_id:
        db_clips = list(
            (await db.execute(select(Clip).where(Clip.product_id == req.product_id, Clip.status == "usable")))
            .scalars()
            .all()
        )
        for c in db_clips:
            clips_meta.append({
                "id": c.id,
                "path": c.filename,
                "dur": max(1.0, float(c.duration_seconds or 4.0)),
                "thumbnail_url": f"/api/catalog/clips/{c.id}/thumbnail",
            })

    if not clips_meta:
        clips_meta = [
            {"id": -(i + 1), "path": f"Sample Clip {i + 1}", "dur": 4.5, "thumbnail_url": None}
            for i in range(max(4, spec.clip_rules.min_count))
        ]

    # Resolve track beats
    tempo = 122.0
    music_len = 24.0
    beats = [round(i * (60.0 / tempo), 3) for i in range(int(music_len / (60.0 / tempo)))]
    track_info = None
    parsed_peaks: List[float] = []

    if req.track_id:
        tr = await db.get(Track, req.track_id)
        if tr and int(getattr(tr, "account_id", 1) or 1) == account_id:
            try:
                parsed_beats = json.loads(tr.beats_json or "[]")
            except Exception:
                parsed_beats = []
            if not isinstance(parsed_beats, list) or len(parsed_beats) < 4 or not getattr(tr, "beat_ok", True):
                try:
                    tr = await music_service.reanalyze_track(db, tr)
                    parsed_beats = json.loads(tr.beats_json or "[]")
                except Exception:
                    pass
            tempo = float(tr.bpm or 122.0)
            music_len = float(tr.duration or 24.0)
            if isinstance(parsed_beats, list) and len(parsed_beats) >= 4:
                beats = [float(b) for b in parsed_beats]
            try:
                raw_peaks = json.loads(tr.peaks_json or "[]")
                if isinstance(raw_peaks, list):
                    parsed_peaks = [float(p) for p in raw_peaks]
            except Exception:
                parsed_peaks = []
            track_info = {
                "id": tr.id,
                "title": tr.title,
                "bpm": tempo,
                "duration": music_len,
                "beat_ok": bool(getattr(tr, "beat_ok", True)),
                "stream_url": f"/api/music/{tr.id}/audio",
            }

    t0, cuts, used, bpc = plan_cuts(
        clips=clips_meta,
        beats=beats,
        tempo=tempo,
        music_len=music_len,
        target_seg=spec.clip_rules.target_seg,
        min_dur=spec.clip_rules.min_duration,
        max_dur=spec.clip_rules.max_duration,
        cut_mode=spec.cut_logic.mode,
        fixed_duration=spec.cut_logic.fixed_duration,
        beats_per_cut=spec.cut_logic.beats_per_cut,
        pattern=spec.cut_logic.pattern,
        hook_hold_sec=spec.cut_logic.hook_hold_sec,
        end_hold_sec=spec.cut_logic.end_hold_sec,
        min_count=spec.clip_rules.min_count,
        max_count=spec.clip_rules.max_count,
        clip_order=spec.clip_rules.order,
        max_reuse=1,
        deterministic=True,
        peaks=parsed_peaks or None,
    )

    rel_cuts = [round(c - t0, 3) for c in cuts]
    total_dur = rel_cuts[-1] if rel_cuts else 0.0
    segments = [
        {
            "index": idx,
            "start": rel_cuts[idx],
            "end": rel_cuts[idx + 1],
            "duration": round(rel_cuts[idx + 1] - rel_cuts[idx], 3),
            "clip_id": used[idx].get("id"),
            "clip_name": used[idx].get("path"),
            "thumbnail_url": used[idx].get("thumbnail_url"),
        }
        for idx in range(len(used))
    ]
    abs_end = t0 + total_dur + 0.05
    visible_beats = [
        max(0.0, round(b - t0, 3))
        for b in beats
        if (t0 - 0.02) <= b <= abs_end
    ] if cuts else []
    return {
        "total_duration": round(total_dur, 3),
        "music_offset": round(float(t0), 3),
        "bpm": tempo,
        "beats_per_cut": bpc,
        "beat_markers": visible_beats,
        "segments": segments,
        "track": track_info,
    }


@router.get("/export")
async def export_all_styles_bundle():
    """Exports all styles + custom fonts/assets as a portable ZIP bundle."""
    styles = style_repo.list_all(include_invalid=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for s in styles:
            if s.get("spec"):
                zf.writestr(f"styles/{s['id']}.style.json", json.dumps(s["spec"], indent=2))
        if settings.STYLES_ASSETS_DIR.exists():
            for p in settings.STYLES_ASSETS_DIR.rglob("*"):
                if p.is_file() and "builtin" not in p.parts:
                    rel = p.relative_to(settings.STYLES_ASSETS_DIR)
                    zf.write(p, f"assets/{rel.as_posix()}")
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="affiliate_autopilot_styles_bundle.zip"'},
    )


@router.get("")
async def list_styles(
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> List[Dict[str, Any]]:
    """Lists all available universal styles (built-in core + user overrides + custom styles)."""
    default_style = "punchy_zoom"
    setting_val = await get_setting(db, "DEFAULT_RENDER_STYLE", account_id=account_id)
    if setting_val:
        default_style = setting_val.strip().lower().replace("template:", "")

    items = style_repo.list_all(include_invalid=True)
    for item in items:
        item["is_default"] = item["id"] == default_style
        item["poster_url"] = f"/api/styles/{item['id']}/poster.jpg"
        spec = item.get("spec") or {}
        meta = spec.get("meta") or {}
        item["meta"] = meta
        item["favorite"] = bool(meta.get("favorite", False))
        niches = meta.get("niche") or []
        item["niche"] = niches[0] if isinstance(niches, list) and niches else (niches if isinstance(niches, str) else "universal")
    return items


@router.post("/import")
async def import_style_endpoint(
    request: Request,
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    spec_json: Optional[str] = Form(None),
    conflict_policy: str = Query(default="rename"),
    dry_run: bool = Query(default=False),
) -> Dict[str, Any]:
    """
    Imports one or multiple editing style JSON files or ZIP bundles into data/styles/.
    Supports single JSON object, array of objects, {"styles": [...]}, multipart upload(s), or FormData spec_json.
    """
    if conflict_policy not in ("rename", "overwrite", "skip"):
        conflict_policy = "rename"

    uploaded: List[UploadFile] = []
    if file:
        uploaded.append(file)
    if files:
        uploaded.extend(files)

    raw_items: List[Dict[str, Any]] = []
    if uploaded:
        for up in uploaded:
            fname = up.filename or "imported.style.json"
            content_bytes = await up.read()
            if fname.lower().endswith(".zip"):
                res = await asyncio.to_thread(
                    style_repo.import_zip_bytes,
                    content_bytes,
                    conflict_policy=conflict_policy,
                    dry_run=dry_run,
                )
                return _format_import_response(res)
            text = content_bytes.decode("utf-8-sig", errors="replace").strip().lstrip("\ufeff")
            try:
                parsed = json.loads(text)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid JSON syntax in '{fname}': {exc}")
            _collect_raw_items(parsed, raw_items, default_name=Path(fname).stem.replace(".style", "").replace("_", " ").title())
    else:
        raw_content = spec_json or ""
        if not raw_content:
            try:
                body = await request.json()
                if isinstance(body, dict) and ("spec_json" in body or "spec" in body or "styles" in body):
                    if "conflict_policy" in body and body["conflict_policy"] in ("rename", "overwrite", "skip"):
                        conflict_policy = body["conflict_policy"]
                    if "dry_run" in body:
                        dry_run = bool(body["dry_run"])
                    if "spec_json" in body:
                        val = body["spec_json"]
                        raw_content = json.dumps(val) if isinstance(val, (dict, list)) else str(val)
                    elif "spec" in body:
                        val = body["spec"]
                        raw_content = json.dumps(val) if isinstance(val, (dict, list)) else str(val)
                    elif "styles" in body and isinstance(body["styles"], list):
                        _collect_raw_items(body, raw_items)
                elif isinstance(body, (dict, list)):
                    _collect_raw_items(body, raw_items)
                elif isinstance(body, str):
                    raw_content = body
            except Exception:
                body_bytes = await request.body()
                if body_bytes:
                    raw_content = body_bytes.decode("utf-8-sig", errors="replace").strip()

        if raw_content and not raw_items:
            raw_content = raw_content.strip().lstrip("\ufeff")
            try:
                parsed = json.loads(raw_content)
                if isinstance(parsed, str):
                    parsed = json.loads(parsed)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid JSON syntax: {exc}")
            _collect_raw_items(parsed, raw_items)

    if not raw_items:
        raise HTTPException(status_code=400, detail="No style JSON payload found for import")

    res = style_repo.import_payload(raw_items, conflict_policy=conflict_policy, dry_run=dry_run)
    if not res["ok"] and not dry_run:
        first_err = "Style validation failed"
        if res["reports"] and res["reports"][0].get("errors"):
            first_err = "; ".join(res["reports"][0]["errors"])
        raise HTTPException(status_code=400, detail=first_err)
    return _format_import_response(res)


def _collect_raw_items(parsed: Any, out: List[Dict[str, Any]], default_name: Optional[str] = None) -> None:
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict):
                out.append(item)
    elif isinstance(parsed, dict):
        if "styles" in parsed and isinstance(parsed["styles"], list):
            for item in parsed["styles"]:
                if isinstance(item, dict):
                    out.append(item)
        else:
            d = dict(parsed.get("spec", parsed)) if "spec" in parsed and isinstance(parsed["spec"], dict) else dict(parsed)
            if not d:
                return
            if default_name and not d.get("name"):
                d["name"] = default_name
            out.append(d)


def _format_import_response(res: Dict[str, Any]) -> Dict[str, Any]:
    imported = res.get("imported", [])
    first = imported[0] if imported else None
    out: Dict[str, Any] = {
        "ok": res["ok"],
        "dry_run": res.get("dry_run", False),
        "imported_count": res.get("imported_count", len(imported)),
        "skipped_count": res.get("skipped_count", 0),
        "imported": imported,
        "skipped": res.get("skipped", []),
        "reports": res.get("reports", []),
        "assets_saved": res.get("assets_saved", []),
    }
    if first:
        out["id"] = first["id"]
        out["style"] = {**first, "is_default": False, "poster_url": f"/api/styles/{first['id']}/poster.jpg"}
        out["message"] = f"Imported {len(imported)} style(s) successfully!"
    return out


@router.post("/create-custom")
async def create_custom_style(req: CreateCustomStyleRequest) -> Dict[str, Any]:
    """Creates a new custom style based on an existing style."""
    try:
        orig = style_repo.get(req.base_style_id)
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    slug = re.sub(r"[^a-zA-Z0-9_]", "_", req.name.lower().strip()).strip("_") or "style"
    new_id = f"custom_{slug}_{os.urandom(2).hex()}"
    new_spec = orig.model_copy(update={"id": new_id, "name": req.name})
    style_repo.save(new_spec, to_builtin=False)
    return {
        "ok": True,
        "message": "Custom style created",
        "id": new_id,
        "name": req.name,
        "spec": new_spec.model_dump(),
    }


@router.get("/preview-video/{filename}")
async def get_preview_video(filename: str):
    """Streams preview video rendered by Style Studio."""
    target = _safe_child(settings.PREVIEWS_DIR, filename)
    if target.exists() and target.is_file():
        return FileResponse(str(target), media_type="video/mp4")
    raise HTTPException(status_code=404, detail="Preview video file not found")


@router.post("/preview")
async def render_preview(
    req: PreviewRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Generates a fast 540x960 draft preview (or full 1080x1920) following the style JSON specifications."""
    _cleanup_old_previews()
    clean_id = req.style_id.replace("template:", "").strip().lower()

    spec_override: Optional[StyleSpec] = None
    if req.spec:
        try:
            spec_override = StyleSpec.model_validate(req.spec)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid preview spec: {exc}")
    else:
        try:
            spec_override = style_repo.get(clean_id)
        except StyleNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    clip_paths: List[Path] = []
    title = req.title or "TRENDING AFFILIATE FIND"
    subtitle = req.subtitle or "CHECK YELLOW BASKET"
    product_name = ""
    category = ""

    explicit_clips = False
    if req.clip_ids:
        for cid in req.clip_ids:
            c = await db.get(Clip, cid)
            if c and int(getattr(c, "account_id", 1) or 1) == account_id:
                p = resolve_clip_path(c.file_path)
                if p.exists() and p not in clip_paths:
                    clip_paths.append(p)
        explicit_clips = bool(clip_paths)

    if req.product_id:
        prod = await db.get(Product, req.product_id)
        if prod and int(getattr(prod, "account_id", 1) or 1) == account_id:
            product_name = prod.name
            category = prod.category or ""
            if not req.title:
                title = prod.name
            if not clip_paths:
                from backend.app.services.render.engine import (
                    parse_render_clip_limit,
                    select_non_repeating_clips,
                )

                clips = list(
                    (
                        await db.execute(
                            select(Clip).where(
                                Clip.product_id == prod.id,
                                Clip.account_id == account_id,
                                Clip.status == "usable",
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                available_clips = []
                for c in clips:
                    p = resolve_clip_path(c.file_path)
                    if p.exists():
                        available_clips.append((c, p))
                if available_clips:
                    raw_limit = await get_setting(db, "RENDER_CLIPS_PER_VIDEO", account_id=account_id, follow_link=False)
                    chosen_pairs = select_non_repeating_clips(
                        available_clips,
                        target_count=parse_render_clip_limit(raw_limit),
                    )
                    clip_paths = [p for _, p in chosen_pairs]

    track = await music_service.resolve_track(db, req.music_track, spec_override, account_id=account_id)
    music_path = music_service.resolve_track_path(track)

    draft_mode = (req.quality or "draft").lower() != "full"
    settings.PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    preview_filename = f"preview_{clean_id}_{os.urandom(3).hex()}.mp4"
    preview_out = settings.PREVIEWS_DIR / preview_filename

    def _run_preview_render() -> Dict[str, Any]:
        ffmpeg_bin = get_ffmpeg_bin()
        local_clips = list(clip_paths)
        local_music = music_path
        with tempfile.TemporaryDirectory() as td:
            if not local_clips:
                sample_clip = Path(td) / "sample_clip.mp4"
                subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc2=size=540x960:rate=30", "-t", "6.0",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(sample_clip),
                    ],
                    check=True,
                )
                local_clips = [sample_clip]

            if not local_music:
                sample_music = Path(td) / "sample_music.wav"
                subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
                        "-i", "sine=frequency=440:beep_factor=2", "-t", "8.0",
                        str(sample_music),
                    ],
                    check=True,
                )
                local_music = sample_music

            return engine.render_video(
                clip_paths=local_clips,
                music_path=local_music,
                title=title,
                subtitle=subtitle,
                style_id=clean_id,
                out_path=preview_out,
                min_duration=3.0,
                max_duration=req.sample_duration,
                draft_mode=draft_mode,
                product=product_name or title,
                category=category,
                price=req.price or "",
                spec_override=spec_override,
            )

    try:
        info = await asyncio.to_thread(_run_preview_render)
        return {
            "status": "success",
            "preview_url": f"/api/styles/preview-video/{preview_filename}",
            "duration": info.get("duration", 5.0),
            "segments": info.get("segments", 2),
            "quality": "draft" if draft_mode else "full",
            "music_used": track.title if track else "Synthetic Test Beat",
        }
    except Exception as exc:
        logger.error("Preview render failed", style_id=clean_id, error=str(exc))
        raise HTTPException(status_code=500, detail=f"Preview generation failed: {exc}")


def _generate_style_poster(spec: StyleSpec, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 270, 480
    img = Image.new("RGB", (w, h), (15, 23, 42))
    draw = ImageDraw.Draw(img)

    # Color backdrop reflecting spec color_grade warmth/contrast/saturation
    sat = spec.color_grade.saturation
    warmth = spec.color_grade.warmth
    r1 = max(12, min(220, int(35 + warmth * 60 + sat * 20)))
    g1 = max(18, min(200, int(42 + sat * 15)))
    b1 = max(25, min(230, int(70 - warmth * 40)))
    for y in range(h):
        t = y / h
        cr = int(r1 * (1 - t * 0.55))
        cg = int(g1 * (1 - t * 0.45))
        cb = int(b1 * (1 - t * 0.35))
        draw.line([(0, y), (w, y)], fill=(cr, cg, cb))

    if spec.layout.type == "split_v":
        draw.line([(0, h // 2), (w, h // 2)], fill=(255, 255, 255), width=2)
    elif spec.layout.type == "split_h":
        draw.line([(w // 2, 0), (w // 2, h)], fill=(255, 255, 255), width=2)

    scale = w / float(spec.canvas.width or 1080)
    for tl in spec.text_layers[:3]:
        fpath = resolve_font_path(tl.font_file)
        fsize = max(12, int(tl.max_size * scale * 0.65))
        try:
            font = ImageFont.truetype(fpath, fsize)
        except Exception:
            font = ImageFont.load_default()
        sample = (tl.text or f"{{{tl.name}}}").replace("{title}", spec.name[:16].upper()).replace("{subtitle}", "HOT DEAL").replace("{price}", "199").replace("{cta}", "CHECK BASKET").replace("{product}", spec.name[:14])
        y_px = max(16, min(h - 32, int(tl.position_y * scale)))
        bbox = draw.textbbox((0, 0), sample, font=font)
        tw = bbox[2] - bbox[0]
        x_px = max(8, int((w - tw) / 2))
        if tl.box:
            pad = 6
            draw.rounded_rectangle([x_px - pad, y_px - pad, x_px + tw + pad, y_px + (bbox[3] - bbox[1]) + pad], radius=4, fill=(0, 0, 0))
        draw.text((x_px, y_px), sample, font=font, fill=(255, 255, 255))

    img.save(out_path, format="JPEG", quality=82)
    return out_path


@router.get("/{style_id}/poster.jpg")
async def get_style_poster(style_id: str):
    try:
        spec = style_repo.get(style_id)
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    poster_dir = settings.CACHE_DIR / "posters"
    out_file = poster_dir / f"{spec.id}.jpg"
    if not out_file.exists():
        await asyncio.to_thread(_generate_style_poster, spec, out_file)
    return FileResponse(out_file, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=600"})


@router.get("/{style_id}/export")
async def export_style_endpoint(style_id: str):
    """Downloads the style JSON file directly for offline modification or sharing."""
    try:
        spec = style_repo.get(style_id)
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    content = spec.model_dump_json(indent=2)
    filename = f"{spec.id}.style.json"
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{style_id}")
async def get_style(style_id: str) -> Dict[str, Any]:
    try:
        return style_repo.get(style_id).model_dump()
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{style_id}/set-default")
async def set_default_style_endpoint(
    style_id: str,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> Dict[str, Any]:
    """Sets this style as the DEFAULT_RENDER_STYLE in settings for the active account."""
    try:
        spec = style_repo.get(style_id)
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    clean_id = spec.id
    await set_setting(
        db,
        "DEFAULT_RENDER_STYLE",
        clean_id,
        account_id=account_id,
        description="Default render style",
        detach_link=False,
        commit=False,
    )

    tz = await get_account_timezone(db, account_id)
    today_str = today_str_in_tz(tz)
    plan = (
        await db.execute(
            select(Plan).where(Plan.account_id == account_id, Plan.date == today_str)
        )
    ).scalars().first()
    if plan:
        slots = (await db.execute(select(PlanSlot).where(PlanSlot.plan_id == plan.id))).scalars().all()
        for s in slots:
            if s.status not in ("posted", "published"):
                s.style_id = clean_id
                s.render_id = None
                s.status = "pending"

    await db.commit()
    return {"ok": True, "style_id": clean_id, "message": f"Default style set to {clean_id}"}


@router.put("/{style_id}")
async def update_style_endpoint(style_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Updates a style specification (typography, colors, positions, motion, filters, cut pacing)."""
    clean_id = style_id.lower().replace("template:", "").strip()
    spec_data = body.get("spec") if "spec" in body else body
    if not isinstance(spec_data, dict) or not spec_data:
        raise HTTPException(status_code=400, detail="Missing style spec data")

    spec_data = dict(spec_data)
    spec_data["id"] = clean_id
    try:
        spec = StyleSpec.model_validate(spec_data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid style specification: {exc}")

    style_repo.save(spec, to_builtin=False)
    poster = settings.CACHE_DIR / "posters" / f"{spec.id}.jpg"
    poster.unlink(missing_ok=True)
    return {"ok": True, "id": spec.id, "message": f"Style {spec.id} updated successfully", "spec": spec.model_dump()}


@router.post("")
async def save_style(spec: StyleSpec) -> Dict[str, Any]:
    style_repo.save(spec, to_builtin=False)
    return {"message": "Style saved", "id": spec.id}


@router.post("/{style_id}/reset")
async def reset_style_to_default(style_id: str) -> Dict[str, Any]:
    """Resets a built-in style back to factory default values."""
    try:
        spec = style_repo.reset_to_default(style_id)
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    poster = settings.CACHE_DIR / "posters" / f"{spec.id}.jpg"
    poster.unlink(missing_ok=True)
    return {"ok": True, "id": spec.id, "message": f"Style {spec.id} restored to factory default", "spec": spec.model_dump()}


@router.delete("/{style_id}")
async def delete_custom_style(style_id: str) -> Dict[str, Any]:
    """Deletes a custom user-created style (built-ins cannot be deleted)."""
    try:
        removed = style_repo.delete(style_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not removed:
        raise HTTPException(status_code=404, detail=f"Custom style '{style_id}' not found")
    return {"ok": True, "message": f"Custom style {style_id} deleted"}


@router.post("/{style_id}/duplicate")
async def duplicate_style(style_id: str) -> Dict[str, Any]:
    try:
        orig = style_repo.get(style_id)
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    new_id = f"{orig.id}_copy_{os.urandom(2).hex()}"
    new_spec = orig.model_copy(update={"id": new_id, "name": f"{orig.name} (Copy)"})
    style_repo.save(new_spec, to_builtin=False)
    return {"message": "Style duplicated", "id": new_id, "name": new_spec.name, "spec": new_spec.model_dump()}
