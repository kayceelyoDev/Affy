import os
import re
from pathlib import Path
from typing import Optional, List
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from backend.app.core.database import get_db
from backend.app.core.logging import logger
from backend.app.models.models import Product, Clip, Alias, ClipTag, ClipCaption, User
from backend.app.services.catalog.service import catalog_service, normalize_title, probe_video_file
from backend.app.services.catalog.media import (
    ensure_thumbnail,
    ensure_proxy,
    backfill_thumbnails,
    resolve_clip_path,
    needs_proxy,
)
from backend.app.services.render.ffmpeg_utils import compute_file_hash
from backend.app.services.storage.local import LocalStorageProvider
from backend.app.services.account_config import account_clips_root
from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user

router = APIRouter(prefix="/catalog", tags=["catalog"])
local_storage = LocalStorageProvider()

class ProductItem(BaseModel):
    id: int
    name: str
    category: str
    folder_path: str
    commission_rate: float
    margin_rate: float
    target_demographic: Optional[str] = None
    active: bool
    tiktok_product_id: Optional[str] = None
    tiktok_product_url: Optional[str] = None
    clip_count: int = 0
    usable_duration: float = 0.0

class ProductDetail(ProductItem):
    hook_ideas: Optional[str] = None
    clips: List[dict] = []
    aliases: List[dict] = []

class CreateProductRequest(BaseModel):
    name: str
    category: str = "General"
    commission_rate: float = 0.15
    margin_rate: float = 0.35
    target_demographic: Optional[str] = None
    tiktok_product_id: Optional[str] = None
    tiktok_product_url: Optional[str] = None

class UpdateProductRequest(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    commission_rate: Optional[float] = None
    margin_rate: Optional[float] = None
    target_demographic: Optional[str] = None
    active: Optional[bool] = None
    hook_ideas: Optional[str] = None
    tiktok_product_id: Optional[str] = None
    tiktok_product_url: Optional[str] = None

@router.get("/products", response_model=List[ProductItem])
async def list_products(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = select(Product).where(Product.account_id == account_id).order_by(Product.name)
    products = (await db.execute(stmt)).scalars().all()

    results: List[ProductItem] = []
    for p in products:
        # Calculate clip stats
        clip_stats_stmt = select(
            func.count(Clip.id),
            func.coalesce(func.sum(Clip.duration_seconds), 0.0)
        ).where(Clip.product_id == p.id, Clip.status == "usable")
        row = (await db.execute(clip_stats_stmt)).one()
        clip_count, usable_dur = row

        results.append(ProductItem(
            id=p.id,
            name=p.name,
            category=p.category,
            folder_path=p.folder_path,
            commission_rate=p.commission_rate,
            margin_rate=p.margin_rate,
            target_demographic=p.target_demographic,
            active=p.active,
            tiktok_product_id=getattr(p, "tiktok_product_id", None),
            tiktok_product_url=getattr(p, "tiktok_product_url", None),
            clip_count=clip_count,
            usable_duration=round(usable_dur, 1),
        ))
    return results

@router.get("/products/{product_id}", response_model=ProductDetail)
async def get_product(
    product_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = select(Product).where(Product.id == product_id, Product.account_id == account_id)
    p = (await db.execute(stmt)).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    clips_stmt = select(Clip).where(Clip.product_id == product_id)
    clips = (await db.execute(clips_stmt)).scalars().all()

    aliases_stmt = select(Alias).where(Alias.product_id == product_id, Alias.account_id == account_id)
    aliases = (await db.execute(aliases_stmt)).scalars().all()

    usable_dur = sum(c.duration_seconds for c in clips if c.status == "usable")

    return ProductDetail(
        id=p.id,
        name=p.name,
        category=p.category,
        folder_path=p.folder_path,
        commission_rate=p.commission_rate,
        margin_rate=p.margin_rate,
        target_demographic=p.target_demographic,
        active=p.active,
        tiktok_product_id=getattr(p, "tiktok_product_id", None),
        tiktok_product_url=getattr(p, "tiktok_product_url", None),
        clip_count=len(clips),
        usable_duration=round(usable_dur, 1),
        hook_ideas=p.hook_ideas,
        clips=[{"id": c.id, "filename": c.filename, "duration": c.duration_seconds, "status": c.status} for c in clips],
        aliases=[{"id": a.id, "raw_alias": a.raw_alias, "confidence": a.confidence, "status": a.status} for a in aliases],
    )

@router.post("/products")
async def create_product(
    req: CreateProductRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    folder_path = f"{account_clips_root(account_id)}/{req.category}/{req.name.replace(' ', '_')}"
    # Create folder on storage
    full_path = local_storage._resolve_safe(folder_path)
    full_path.mkdir(parents=True, exist_ok=True)

    product = Product(
        account_id=account_id,
        name=req.name,
        category=req.category,
        folder_path=folder_path,
        commission_rate=req.commission_rate,
        margin_rate=req.margin_rate,
        target_demographic=req.target_demographic,
        tiktok_product_id=(req.tiktok_product_id or "").strip() or None,
        tiktok_product_url=(req.tiktok_product_url or "").strip() or None,
        active=True,
    )
    db.add(product)
    await db.commit()
    await db.refresh(product)
    return product

@router.put("/products/{product_id}")
async def update_product(
    product_id: int,
    req: UpdateProductRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = select(Product).where(Product.id == product_id, Product.account_id == account_id)
    p = (await db.execute(stmt)).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    if req.name and req.name != p.name:
        p = await catalog_service.rename_product(db, product_id, req.name, local_storage, account_id=account_id)

    if req.category is not None:
        p.category = req.category
    if req.commission_rate is not None:
        p.commission_rate = req.commission_rate
    if req.margin_rate is not None:
        p.margin_rate = req.margin_rate
    if req.target_demographic is not None:
        p.target_demographic = req.target_demographic
    if req.active is not None:
        p.active = req.active
    if req.hook_ideas is not None:
        p.hook_ideas = req.hook_ideas
    if req.tiktok_product_id is not None:
        p.tiktok_product_id = req.tiktok_product_id.strip() or None
    if req.tiktok_product_url is not None:
        p.tiktok_product_url = req.tiktok_product_url.strip() or None

    await db.commit()
    return p

@router.delete("/products/{product_id}")
async def delete_product(
    product_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    try:
        deleted = await catalog_service.delete_product(db, product_id, account_id=account_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
        return {"ok": True, "deleted_id": product_id}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

class CreateAliasRequest(BaseModel):
    raw_alias: str
    product_id: Optional[int] = None
    confidence: float = 1.0
    status: Optional[str] = None


class UpdateAliasRequest(BaseModel):
    raw_alias: Optional[str] = None
    product_id: Optional[int] = None
    confidence: Optional[float] = None
    status: Optional[str] = None


@router.get("/aliases")
async def list_aliases(
    status_filter: Optional[str] = Query(default=None, description="Filter by status e.g. pending_review, linked"),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = select(Alias).where(Alias.account_id == account_id)
    if status_filter:
        stmt = stmt.where(Alias.status == status_filter)
    stmt = stmt.order_by(Alias.created_at.desc())
    aliases = (await db.execute(stmt)).scalars().all()
    return aliases


@router.post("/aliases")
async def create_alias(
    req: CreateAliasRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    clean_raw = (req.raw_alias or "").strip()
    if not clean_raw:
        raise HTTPException(status_code=400, detail="raw_alias is required")

    dup = (
        await db.execute(select(Alias).where(Alias.account_id == account_id, Alias.raw_alias == clean_raw))
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=400, detail=f"Alias '{clean_raw}' already exists for this account.")

    if req.product_id is not None:
        prod = (
            await db.execute(select(Product).where(Product.id == req.product_id, Product.account_id == account_id))
        ).scalar_one_or_none()
        if not prod:
            raise HTTPException(status_code=404, detail="Product not found")

    alias_status = (req.status or ("linked" if req.product_id is not None else "pending_review")).strip()
    alias = Alias(
        account_id=account_id,
        product_id=req.product_id,
        raw_alias=clean_raw[:255],
        normalized_alias=(normalize_title(clean_raw) or clean_raw.lower())[:255],
        confidence=float(req.confidence if req.confidence is not None else 1.0),
        status=alias_status[:32],
    )
    db.add(alias)
    await db.commit()
    await db.refresh(alias)
    return alias


@router.patch("/aliases/{alias_id}")
async def update_alias(
    alias_id: int,
    req: UpdateAliasRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    alias = (
        await db.execute(select(Alias).where(Alias.id == alias_id, Alias.account_id == account_id))
    ).scalar_one_or_none()
    if not alias:
        raise HTTPException(status_code=404, detail="Alias not found")

    if req.raw_alias is not None:
        clean_raw = req.raw_alias.strip()
        if not clean_raw:
            raise HTTPException(status_code=400, detail="raw_alias cannot be empty")
        if clean_raw != alias.raw_alias:
            dup = (
                await db.execute(
                    select(Alias).where(
                        Alias.account_id == account_id,
                        Alias.raw_alias == clean_raw,
                        Alias.id != alias_id,
                    )
                )
            ).scalar_one_or_none()
            if dup:
                raise HTTPException(status_code=400, detail=f"Alias '{clean_raw}' already exists.")
        alias.raw_alias = clean_raw[:255]
        alias.normalized_alias = (normalize_title(clean_raw) or clean_raw.lower())[:255]

    if "product_id" in req.model_fields_set:
        if req.product_id is not None:
            prod = (
                await db.execute(
                    select(Product).where(Product.id == req.product_id, Product.account_id == account_id)
                )
            ).scalar_one_or_none()
            if not prod:
                raise HTTPException(status_code=404, detail="Product not found")
        alias.product_id = req.product_id
        if req.status is None:
            alias.status = "linked" if req.product_id is not None else "pending_review"

    if req.confidence is not None:
        alias.confidence = float(req.confidence)
    if req.status is not None:
        alias.status = req.status.strip()[:32]

    await db.commit()
    await db.refresh(alias)
    return alias


@router.delete("/aliases/{alias_id}")
async def delete_alias(
    alias_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    alias = (
        await db.execute(select(Alias).where(Alias.id == alias_id, Alias.account_id == account_id))
    ).scalar_one_or_none()
    if not alias:
        raise HTTPException(status_code=404, detail="Alias not found")
    await db.delete(alias)
    await db.commit()
    return {"ok": True, "deleted_id": alias_id}


@router.post("/aliases/{alias_id}/link")
async def link_alias_to_product(
    alias_id: int,
    product_id: int = Query(...),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    alias_stmt = select(Alias).where(Alias.id == alias_id, Alias.account_id == account_id)
    alias = (await db.execute(alias_stmt)).scalar_one_or_none()
    if not alias:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alias not found")

    prod_stmt = select(Product).where(Product.id == product_id, Product.account_id == account_id)
    prod = (await db.execute(prod_stmt)).scalar_one_or_none()
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    alias.product_id = product_id
    alias.status = "linked"
    alias.confidence = 1.0
    await db.commit()
    return {"ok": True, "alias_id": alias.id, "linked_to": prod.name}

class ClipPatchRequest(BaseModel):
    status: Optional[str] = None
    favorite: Optional[bool] = None
    tags: Optional[List[str]] = None
    product_id: Optional[int] = None
    filename: Optional[str] = None


class ClipCaptionRequest(BaseModel):
    caption_text: str
    language: str = "en"


class ClipBulkRequest(BaseModel):
    clip_ids: List[int]
    action: str  # set_status | delete | favorite | unfavorite
    status: Optional[str] = None


def _stream_video_range(file_path: Path, request: Request):
    file_size = file_path.stat().st_size
    range_header = request.headers.get("range")
    if not range_header or not range_header.startswith("bytes="):
        return FileResponse(file_path, media_type="video/mp4")

    parts = range_header.replace("bytes=", "", 1).split("-")
    start = int(parts[0]) if parts[0] else 0
    end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
    start = max(0, min(start, file_size - 1))
    end = max(start, min(end, file_size - 1))
    chunk_length = (end - start) + 1

    def iter_chunk():
        with open(file_path, "rb") as f:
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
    return StreamingResponse(iter_chunk(), status_code=206, headers=headers, media_type="video/mp4")


async def _captions_map(db: AsyncSession, clip_ids: List[int]) -> dict[int, str]:
    if not clip_ids:
        return {}
    stmt = (
        select(ClipCaption)
        .where(ClipCaption.clip_id.in_(clip_ids))
        .order_by(ClipCaption.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    out: dict[int, str] = {}
    for r in rows:
        out.setdefault(r.clip_id, r.caption_text)
    return out


def _serialize_clip(c: Clip, captions_by_clip: dict[int, str], product_name: Optional[str] = None) -> dict:
    tag_list = [t.tag for t in (c.tags or [])]
    is_portrait = (c.height or 0) >= (c.width or 0)
    return {
        "id": c.id,
        "product_id": c.product_id,
        "product_name": product_name,
        "filename": c.filename,
        "file_path": c.file_path,
        "size_bytes": c.size_bytes,
        "duration": c.duration_seconds,
        "width": c.width,
        "height": c.height,
        "rotation": c.rotation or 0,
        "resolution": f"{c.width}x{c.height}",
        "is_portrait": is_portrait,
        "fps": c.fps,
        "codec": c.codec,
        "is_hdr": bool(c.is_hdr),
        "needs_proxy": needs_proxy(c.codec, bool(c.is_hdr)),
        "has_audio": bool(c.has_audio),
        "is_silent": bool(c.is_silent),
        "status": c.status,
        "favorite": bool(c.favorite),
        "use_count": c.use_count or 0,
        "last_used_at": c.last_used_at.isoformat() if c.last_used_at else None,
        "caption_cache": captions_by_clip.get(c.id),
        "tags": ", ".join(tag_list),
        "tag_list": tag_list,
        "thumbnail_url": f"/api/catalog/clips/{c.id}/thumbnail",
        "stream_url": f"/api/catalog/clips/{c.id}/stream",
        "has_thumbnail": bool(c.thumbnail_path and Path(c.thumbnail_path).exists()),
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.get("/clips")
async def list_clips(
    product_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    codec: Optional[str] = Query(default=None),
    hdr_only: bool = Query(default=False),
    portrait_only: bool = Query(default=False),
    favorites_only: bool = Query(default=False),
    q: Optional[str] = Query(default=None),
    sort: str = Query(default="newest"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = (
        select(Clip)
        .where(Clip.account_id == account_id)
        .options(selectinload(Clip.tags), selectinload(Clip.product))
    )
    if product_id is not None:
        stmt = stmt.where(Clip.product_id == product_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(Clip.status == status_filter)
    if codec and codec != "all":
        stmt = stmt.where(func.lower(Clip.codec) == codec.lower())
    if hdr_only:
        stmt = stmt.where(Clip.is_hdr.is_(True))
    if portrait_only:
        stmt = stmt.where(Clip.height >= Clip.width)
    if favorites_only:
        stmt = stmt.where(Clip.favorite.is_(True))
    if q:
        like_q = f"%{q.strip()}%"
        stmt = stmt.where(Clip.filename.ilike(like_q))

    if sort == "longest":
        stmt = stmt.order_by(Clip.duration_seconds.desc())
    elif sort == "shortest":
        stmt = stmt.order_by(Clip.duration_seconds.asc())
    elif sort == "most_used":
        stmt = stmt.order_by(Clip.use_count.desc(), Clip.id.desc())
    elif sort == "name":
        stmt = stmt.order_by(Clip.filename.asc())
    else:
        stmt = stmt.order_by(Clip.created_at.desc(), Clip.id.desc())

    all_matching = list((await db.execute(stmt)).scalars().all())
    total = len(all_matching)
    page = all_matching[offset: offset + limit]
    caps = await _captions_map(db, [c.id for c in page])
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [
            _serialize_clip(c, caps, product_name=c.product.name if c.product else None)
            for c in page
        ],
    }


@router.get("/clips/duplicates")
async def get_duplicate_clips(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    groups = await catalog_service.find_duplicate_clips(db, account_id=account_id)
    return {"groups": groups, "duplicate_count": sum(len(g["duplicates"]) for g in groups)}


@router.post("/clips/duplicates/resolve")
async def resolve_duplicate_clips(
    delete_files: bool = Query(default=True),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    report = await catalog_service.resolve_duplicate_clips(db, delete_files=delete_files, account_id=account_id)
    return {"ok": True, **report}


@router.post("/clips/bulk")
async def bulk_update_clips(
    req: ClipBulkRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if not req.clip_ids:
        return {"ok": True, "affected": 0}
    clips = list(
        (await db.execute(select(Clip).where(Clip.account_id == account_id, Clip.id.in_(req.clip_ids)))).scalars().all()
    )
    affected = 0
    for c in clips:
        if req.action == "delete":
            try:
                p = resolve_clip_path(c.file_path)
                if p.exists():
                    p.unlink(missing_ok=True)
            except Exception as exc:
                logger.warning("Failed removing clip file during bulk delete", path=c.file_path, error=str(exc))
            await db.delete(c)
            affected += 1
        elif req.action == "set_status" and req.status in ("usable", "excluded", "archived"):
            c.status = req.status
            affected += 1
        elif req.action == "favorite":
            c.favorite = True
            affected += 1
        elif req.action == "unfavorite":
            c.favorite = False
            affected += 1
    await db.commit()
    return {"ok": True, "affected": affected}


@router.post("/thumbnails/backfill")
async def backfill_clip_thumbnails(
    force: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=1000),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    report = await backfill_thumbnails(db, force=force, limit=limit, account_id=account_id)
    return {"ok": True, **report}


@router.get("/clips/{clip_id}/thumbnail")
async def get_clip_thumbnail(
    clip_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    clip = (await db.execute(select(Clip).where(Clip.id == clip_id, Clip.account_id == account_id))).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")

    thumb = await ensure_thumbnail(clip)
    if not thumb or not thumb.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail unavailable")
    await db.commit()
    return FileResponse(
        thumb,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.post("/clips/{clip_id}/thumbnail/regenerate")
async def regenerate_clip_thumbnail(
    clip_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    clip = (await db.execute(select(Clip).where(Clip.id == clip_id, Clip.account_id == account_id))).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")
    thumb = await ensure_thumbnail(clip, force=True)
    if not thumb:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Could not generate thumbnail")
    await db.commit()
    return {"ok": True, "thumbnail_url": f"/api/catalog/clips/{clip.id}/thumbnail"}


@router.get("/clips/{clip_id}/stream")
async def stream_clip_video(
    clip_id: int,
    request: Request,
    original: bool = Query(default=False),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    clip = (await db.execute(select(Clip).where(Clip.id == clip_id, Clip.account_id == account_id))).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")

    if original:
        media_path = resolve_clip_path(clip.file_path)
    else:
        media_path = await ensure_proxy(clip)

    if not media_path or not media_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip media file not found on disk")
    return _stream_video_range(media_path, request)


@router.get("/clips/{clip_id}")
async def get_clip_detail(
    clip_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = (
        select(Clip)
        .where(Clip.id == clip_id, Clip.account_id == account_id)
        .options(selectinload(Clip.tags), selectinload(Clip.product))
    )
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")
    caps = await _captions_map(db, [clip.id])
    return _serialize_clip(clip, caps, product_name=clip.product.name if clip.product else None)


@router.patch("/clips/{clip_id}")
async def update_clip(
    clip_id: int,
    req: ClipPatchRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = (
        select(Clip)
        .where(Clip.id == clip_id, Clip.account_id == account_id)
        .options(selectinload(Clip.tags), selectinload(Clip.product))
    )
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")

    if req.status is not None:
        if req.status not in ("usable", "excluded", "archived", "damaged"):
            raise HTTPException(status_code=400, detail="Invalid clip status")
        clip.status = req.status
    if req.favorite is not None:
        clip.favorite = req.favorite
    if req.product_id is not None and req.product_id != clip.product_id:
        target_prod = (
            await db.execute(select(Product).where(Product.id == req.product_id, Product.account_id == account_id))
        ).scalar_one_or_none()
        if not target_prod:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target product not found")
        clip.product_id = target_prod.id
    if req.filename is not None and req.filename.strip():
        clean_name = re.sub(r"[^\w\.-]", "_", req.filename.strip())[:128]
        if not clean_name:
            raise HTTPException(status_code=400, detail="Invalid clip filename")
        if clean_name != clip.filename:
            try:
                old_disk = resolve_clip_path(clip.file_path)
                new_disk = old_disk.with_name(clean_name)
                if old_disk.exists() and not new_disk.exists():
                    old_disk.rename(new_disk)
                    rel_parent = str(Path(clip.file_path).parent).replace("\\", "/")
                    new_rel = f"{rel_parent}/{clean_name}" if rel_parent != "." else clean_name
                    existing_fp = (
                        await db.execute(select(Clip.id).where(Clip.file_path == new_rel, Clip.id != clip.id))
                    ).scalar_one_or_none()
                    if not existing_fp:
                        clip.file_path = new_rel
            except Exception as exc:
                logger.warning("Clip disk rename skipped during PATCH", clip_id=clip.id, error=str(exc))
            clip.filename = clean_name
    if req.tags is not None:
        clip.tags.clear()
        await db.flush()
        for t in dict.fromkeys(x.strip() for x in req.tags if x and x.strip()):
            clip.tags.append(ClipTag(clip_id=clip.id, tag=t[:64]))

    await db.commit()
    await db.refresh(clip)
    stmt_reloaded = (
        select(Clip)
        .where(Clip.id == clip.id)
        .options(selectinload(Clip.tags), selectinload(Clip.product))
    )
    clip = (await db.execute(stmt_reloaded)).scalar_one()
    caps = await _captions_map(db, [clip.id])
    return _serialize_clip(clip, caps, product_name=clip.product.name if clip.product else None)


@router.get("/clips/{clip_id}/caption")
async def get_clip_caption(
    clip_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    clip = (await db.execute(select(Clip).where(Clip.id == clip_id, Clip.account_id == account_id))).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")
    cap = (
        await db.execute(
            select(ClipCaption)
            .where(ClipCaption.clip_id == clip_id)
            .order_by(ClipCaption.created_at.desc())
        )
    ).scalar_one_or_none()
    return {
        "clip_id": clip_id,
        "caption_text": cap.caption_text if cap else "",
        "language": cap.language if cap else "en",
    }


@router.put("/clips/{clip_id}/caption")
async def upsert_clip_caption(
    clip_id: int,
    req: ClipCaptionRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    clip = (await db.execute(select(Clip).where(Clip.id == clip_id, Clip.account_id == account_id))).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")

    existing = (
        await db.execute(
            select(ClipCaption)
            .where(ClipCaption.clip_id == clip_id)
            .order_by(ClipCaption.created_at.desc())
        )
    ).scalar_one_or_none()

    if existing:
        existing.caption_text = req.caption_text[:255]
        existing.language = req.language[:16]
        existing.model_used = "manual"
    else:
        existing = ClipCaption(
            clip_id=clip_id,
            product_id=clip.product_id,
            language=req.language[:16],
            caption_text=req.caption_text[:255],
            model_used="manual",
        )
        db.add(existing)
    await db.commit()
    return {"ok": True, "clip_id": clip_id, "caption_text": existing.caption_text, "language": existing.language}


@router.get("/products/{product_id}/clips")
async def list_product_clips(
    product_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = (
        select(Clip)
        .where(Clip.product_id == product_id, Clip.account_id == account_id)
        .options(selectinload(Clip.tags), selectinload(Clip.product))
        .order_by(Clip.created_at.desc())
    )
    clips = list((await db.execute(stmt)).scalars().all())
    caps = await _captions_map(db, [c.id for c in clips])
    return [_serialize_clip(c, caps, product_name=c.product.name if c.product else None) for c in clips]

@router.post("/products/{product_id}/clips/upload")
async def upload_product_clip(
    product_id: int,
    file: UploadFile = File(...),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = select(Product).where(Product.id == product_id, Product.account_id == account_id)
    product = (await db.execute(stmt)).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    filename = file.filename or "clip.mp4"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in [".mp4", ".mov", ".mkv", ".webm"]:
        raise HTTPException(status_code=400, detail="Invalid video format. Supported: .mp4, .mov, .mkv, .webm")

    # Destination directory inside storage
    dest_dir = local_storage._resolve_safe(product.folder_path)
    dest_dir.mkdir(parents=True, exist_ok=True)

    clean_filename = re.sub(r"[^\w\.-]", "_", filename)
    dest_file = dest_dir / clean_filename
    rel_path = f"{product.folder_path}/{clean_filename}"

    # Save to disk
    with open(dest_file, "wb") as f_out:
        while chunk := await file.read(1024 * 1024):
            f_out.write(chunk)

    file_size = dest_file.stat().st_size

    # Probe metadata & compute SHA-1 hash
    meta = probe_video_file(str(dest_file))
    fhash = compute_file_hash(dest_file)

    # Upsert Clip record
    clip_stmt = select(Clip).where(Clip.file_path == rel_path)
    clip = (await db.execute(clip_stmt)).scalar_one_or_none()
    if not clip:
        clip = Clip(
            account_id=account_id,
            product_id=product.id,
            file_path=rel_path,
            filename=clean_filename,
            size_bytes=file_size,
            duration_seconds=meta.get("duration", 5.0),
            width=meta.get("width", 1080),
            height=meta.get("height", 1920),
            rotation=meta.get("rotation", 0),
            fps=meta.get("fps", 30.0),
            codec=meta.get("codec", "h264"),
            is_hdr=meta.get("is_hdr", False),
            has_audio=meta.get("has_audio", True),
            is_silent=meta.get("is_silent", False),
            content_hash=fhash,
            status="usable",
        )
        db.add(clip)
    else:
        clip.account_id = account_id
        clip.size_bytes = file_size
        clip.duration_seconds = meta.get("duration", 5.0)
        clip.width = meta.get("width", 1080)
        clip.height = meta.get("height", 1920)
        clip.rotation = meta.get("rotation", 0)
        clip.fps = meta.get("fps", 30.0)
        clip.codec = meta.get("codec", "h264")
        clip.is_hdr = meta.get("is_hdr", False)
        clip.has_audio = meta.get("has_audio", True)
        clip.is_silent = meta.get("is_silent", False)
        clip.content_hash = fhash
        clip.status = "usable"

    await db.commit()
    await db.refresh(clip)
    if file_size > 1024:
        await ensure_thumbnail(clip, force=True)
        await db.commit()

    return {
        "ok": True,
        "id": clip.id,
        "product_id": clip.product_id,
        "filename": clip.filename,
        "duration": clip.duration_seconds,
        "resolution": f"{clip.width}x{clip.height}",
        "rotation": clip.rotation,
        "fps": clip.fps,
        "codec": clip.codec,
        "is_hdr": clip.is_hdr,
        "status": clip.status,
        "thumbnail_url": f"/api/catalog/clips/{clip.id}/thumbnail",
        "stream_url": f"/api/catalog/clips/{clip.id}/stream",
    }

@router.post("/rescan")
async def rescan_catalog_clips(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    count = await catalog_service.scan_clips_directory(db, local_storage, account_id=account_id)
    return {"ok": True, "account_id": account_id, "registered_clips": count}

@router.delete("/clips/{clip_id}")
async def delete_clip(
    clip_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    stmt = select(Clip).where(Clip.id == clip_id, Clip.account_id == account_id)
    clip = (await db.execute(stmt)).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found")

    try:
        file_on_disk = resolve_clip_path(clip.file_path)
        if file_on_disk.exists():
            file_on_disk.unlink()
    except Exception as e:
        logger.warning("Could not delete physical clip file", path=clip.file_path, error=str(e))

    await db.delete(clip)
    await db.commit()
    return {"ok": True, "message": f"Clip #{clip_id} deleted"}
