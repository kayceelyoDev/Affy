import json
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, or_, select, desc, func, update

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.core.timezone import get_account_timezone
from backend.app.models.models import Order, PointEvent, Post, PostMetricDaily, Product, RenderJob, PlanSlot, User
from backend.app.services.account_config import get_publisher_provider
from backend.app.services.publisher.service import PublisherService
from backend.app.services.captions.service import HookLearningEngine
from backend.app.core.logging import logger

router = APIRouter(prefix="/posts", tags=["posts"])
publisher_service = PublisherService()

class PostResponse(BaseModel):
    id: int
    product_id: Optional[int] = None
    product_name: Optional[str] = None
    tiktok_product_id: Optional[str] = None
    render_id: Optional[int] = None
    publish_provider: str = "buffer"
    buffer_post_id: Optional[str] = None
    zernio_post_id: Optional[str] = None
    tiktok_video_id: Optional[str] = None
    publish_status_detail: Optional[str] = None
    external_link: Optional[str] = None
    caption: Optional[str] = None
    caption_fingerprint: Optional[str] = None
    hook_style: Optional[str] = None
    style_id: Optional[str] = None
    music_track: Optional[str] = None
    media_url: Optional[str] = None
    mode: str
    scheduled_for: Optional[datetime] = None
    posted_at: Optional[datetime] = None
    status: str
    error_message: Optional[str] = None
    created_at: datetime


def _resolve_playable_media_url(media_url: Optional[str], render_id: Optional[int]) -> Optional[str]:
    cleaned = (media_url or "").strip()
    if cleaned.startswith(("http://", "https://", "/api/")):
        return cleaned
    if render_id:
        return f"/api/renders/{render_id}/video"
    return media_url


def _extract_music_track(extra_json: Optional[str]) -> Optional[str]:
    if not extra_json:
        return None
    try:
        payload = json.loads(extra_json)
        if isinstance(payload, dict):
            val = payload.get("music_filename") or payload.get("music_track")
            return str(val) if val else None
    except Exception:
        return None
    return None

class PostListResponse(BaseModel):
    posts: List[PostResponse]
    total_count: int
    total_published: int
    total_scheduled: int

class RegenerateCaptionRequest(BaseModel):
    custom_cta: Optional[str] = None

class PublishSlotRequest(BaseModel):
    slot_id: int
    mode: str = "queue" # queue, exact, now
    channel_id: Optional[str] = None
    provider: Optional[str] = None


class ScheduleAppPostRequest(BaseModel):
    post_id: Optional[int] = None
    render_id: Optional[int] = None
    slot_id: Optional[int] = None
    scheduled_for: Optional[str] = None
    publish_now: bool = False
    caption: Optional[str] = None


class ScheduleBatchRequest(BaseModel):
    post_ids: List[int] = []
    render_ids: List[int] = []
    start_at: str
    interval_minutes: int = 120


class UpdatePostRequest(BaseModel):
    caption: Optional[str] = None
    hook_style: Optional[str] = None
    scheduled_for: Optional[str] = None
    status: Optional[str] = None
    external_link: Optional[str] = None
    publish_provider: Optional[str] = None


def _to_post_response(
    p: Post,
    prod_name: Optional[str] = None,
    tiktok_product_id: Optional[str] = None,
    active_provider: str = "buffer",
) -> PostResponse:
    if getattr(p, "zernio_post_id", None):
        eff_provider = "zernio"
    elif p.buffer_post_id:
        eff_provider = "buffer"
    elif p.status in ("ready_to_post", "failed", "scheduled_app"):
        eff_provider = active_provider
    else:
        eff_provider = getattr(p, "publish_provider", None) or active_provider

    return PostResponse(
        id=p.id,
        product_id=p.product_id,
        product_name=prod_name,
        tiktok_product_id=tiktok_product_id,
        render_id=p.render_id,
        publish_provider=eff_provider,
        buffer_post_id=p.buffer_post_id,
        zernio_post_id=getattr(p, "zernio_post_id", None),
        tiktok_video_id=p.tiktok_video_id,
        publish_status_detail=getattr(p, "publish_status_detail", None),
        external_link=p.external_link,
        caption=p.caption,
        caption_fingerprint=p.caption_fingerprint,
        hook_style=p.hook_style,
        style_id=p.style_id,
        music_track=_extract_music_track(p.extra_json),
        media_url=_resolve_playable_media_url(p.media_url, p.render_id),
        mode=p.mode or "queue",
        scheduled_for=p.scheduled_for,
        posted_at=p.posted_at,
        status=p.status,
        error_message=p.error_message,
        created_at=p.created_at,
    )

@router.get("", response_model=PostListResponse)
async def list_posts(
    product_id: Optional[int] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    stmt = select(Post).where(Post.account_id == account_id).order_by(desc(Post.created_at))
    if product_id:
        stmt = stmt.where(Post.product_id == product_id)
    if status_filter:
        stmt = stmt.where(Post.status == status_filter)

    count_stmt = select(func.count(Post.id)).where(Post.account_id == account_id)
    if product_id:
        count_stmt = count_stmt.where(Post.product_id == product_id)
    if status_filter:
        count_stmt = count_stmt.where(Post.status == status_filter)

    total_count = (await db.execute(count_stmt)).scalar() or 0

    pub_count_stmt = select(func.count(Post.id)).where(Post.account_id == account_id, Post.status == "published")
    total_published = (await db.execute(pub_count_stmt)).scalar() or 0

    sched_count_stmt = select(func.count(Post.id)).where(
        Post.account_id == account_id,
        Post.status.in_(["scheduled", "scheduled_app"]),
    )
    total_scheduled = (await db.execute(sched_count_stmt)).scalar() or 0

    posts_records = (await db.execute(stmt.offset(offset).limit(limit))).scalars().all()

    # Pre-fetch product names & TikTok Shop Product IDs
    product_ids = [p.product_id for p in posts_records if p.product_id]
    prod_map: Dict[int, Product] = {}
    if product_ids:
        p_stmt = select(Product).where(Product.id.in_(product_ids), Product.account_id == account_id)
        prods = (await db.execute(p_stmt)).scalars().all()
        prod_map = {p.id: p for p in prods}

    active_provider = await get_publisher_provider(db, account_id)

    results = []
    for p in posts_records:
        prod_obj = prod_map.get(p.product_id) if p.product_id else None
        p_name = prod_obj.name if prod_obj else (f"Product #{p.product_id}" if p.product_id else "Unassigned")
        results.append(
            _to_post_response(
                p,
                prod_name=p_name,
                tiktok_product_id=getattr(prod_obj, "tiktok_product_id", None) if prod_obj else None,
                active_provider=active_provider,
            )
        )

    return PostListResponse(
        posts=results,
        total_count=total_count,
        total_published=total_published,
        total_scheduled=total_scheduled,
    )

@router.get("/hooks/performance")
async def get_hook_leaderboard(
    product_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Returns hook style conversion rate, revenue yield, and multi-armed bandit score."""
    perf = await HookLearningEngine.get_hook_performance(db, product_id, account_id=account_id)
    return {"hooks": perf}

@router.get("/{post_id}", response_model=PostResponse)
async def get_post_detail(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    stmt = select(Post).where(Post.id == post_id, Post.account_id == account_id)
    post = (await db.execute(stmt)).scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    prod_name = None
    tt_pid = None
    if post.product_id:
        p_stmt = select(Product).where(Product.id == post.product_id, Product.account_id == account_id)
        prod = (await db.execute(p_stmt)).scalar_one_or_none()
        prod_name = prod.name if prod else None
        tt_pid = getattr(prod, "tiktok_product_id", None) if prod else None

    return _to_post_response(post, prod_name=prod_name, tiktok_product_id=tt_pid)

@router.post("/publish-all")
async def publish_all_rendered(
    mode: str = "queue",
    provider: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """
    Publishes all rendered slots using the active publisher provider ('buffer' or 'zernio').
    """
    active_provider = (provider or await get_publisher_provider(db, account_id)).strip().lower()
    prov_label = "Zernio" if active_provider == "zernio" else "Buffer"
    try:
        res = await publisher_service.publish_ready_slots_detailed(
            db=db,
            mode=mode,
            limit=24,
            account_id=account_id,
            provider_override=active_provider,
        )
        published_count = res.get("published_count", 0)
        errors = res.get("errors", [])
        if published_count == 0 and errors:
            raise HTTPException(
                status_code=400,
                detail=f"{prov_label} upload failed ({len(errors)} error(s)): {'; '.join(errors[:3])}",
            )
        return {
            "ok": len(errors) == 0,
            "provider": active_provider,
            "message": (
                f"Published {published_count} posts to {prov_label} ({len(errors)} failed)."
                if errors
                else f"Successfully published/scheduled {published_count} posts via {prov_label}."
            ),
            "published_count": published_count,
            "posts": res.get("post_ids", []),
            "errors": errors,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Batch publish failed", error=str(e))
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/publish-slot", response_model=PostResponse)
async def publish_plan_slot(
    req: PublishSlotRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Publishes rendered slot via the account's active publisher ('buffer' or 'zernio')."""
    slot_stmt = select(PlanSlot).where(PlanSlot.id == req.slot_id, PlanSlot.account_id == account_id)
    slot_row = (await db.execute(slot_stmt)).scalar_one_or_none()
    if not slot_row:
        raise HTTPException(status_code=404, detail="Plan slot not found for active account")
    try:
        post = await publisher_service.publish_slot(
            db=db,
            slot_id=req.slot_id,
            mode=req.mode,
            channel_id=req.channel_id,
            provider_override=req.provider,
        )
        return _to_post_response(post)
    except Exception as e:
        logger.error("Publish slot failed", slot_id=req.slot_id, error=str(e))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/schedule-app", response_model=PostResponse)
async def schedule_app_post_endpoint(
    req: ScheduleAppPostRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Schedule any rendered video or post inside Autopilot for flexible date/time dispatch via Zernio, or post now."""
    try:
        post = await publisher_service.schedule_app_post(
            db=db,
            account_id=account_id,
            post_id=req.post_id,
            render_id=req.render_id,
            slot_id=req.slot_id,
            scheduled_for_iso=req.scheduled_for,
            publish_now=req.publish_now,
            caption=req.caption,
        )
        prod = await db.get(Product, post.product_id) if post.product_id else None
        return _to_post_response(
            post,
            prod_name=prod.name if prod else None,
            tiktok_product_id=getattr(prod, "tiktok_product_id", None) if prod else None,
        )
    except Exception as e:
        logger.error("In-app schedule failed", error=str(e))
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/schedule-batch")
async def schedule_batch_posts_endpoint(
    req: ScheduleBatchRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Auto-spread multiple rendered videos or posts across custom intervals inside Autopilot's scheduler."""
    from datetime import timedelta

    tz = await get_account_timezone(db, account_id)
    try:
        raw_start = req.start_at.strip().replace("Z", "+00:00")
        start_dt = datetime.fromisoformat(raw_start)
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=tz)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid start_at datetime: {exc}") from exc

    interval = max(5, int(req.interval_minutes or 120))
    targets: List[tuple[Optional[int], Optional[int]]] = (
        [(pid, None) for pid in req.post_ids] + [(None, rid) for rid in req.render_ids]
    )
    if not targets:
        raise HTTPException(status_code=400, detail="Provide at least one post_id or render_id to schedule.")

    scheduled_items: List[Dict[str, Any]] = []
    for idx, (pid, rid) in enumerate(targets):
        slot_dt = start_dt + timedelta(minutes=interval * idx)
        p = await publisher_service.schedule_app_post(
            db=db,
            account_id=account_id,
            post_id=pid,
            render_id=rid,
            scheduled_for_iso=slot_dt.isoformat(),
            publish_now=False,
        )
        scheduled_items.append({"post_id": p.id, "scheduled_for": p.scheduled_for.isoformat() if p.scheduled_for else None})

    return {"ok": True, "scheduled_count": len(scheduled_items), "items": scheduled_items}


@router.post("/{post_id}/publish-now", response_model=PostResponse)
async def publish_post_now_endpoint(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Immediately publish an existing queued/draft/failed post via Zernio."""
    try:
        post = await publisher_service.publish_scheduled_post_now(db=db, post_id=post_id, account_id=account_id)
        prod = await db.get(Product, post.product_id) if post.product_id else None
        return _to_post_response(
            post,
            prod_name=prod.name if prod else None,
            tiktok_product_id=getattr(prod, "tiktok_product_id", None) if prod else None,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/{post_id}/regenerate-caption", response_model=PostResponse)
async def regenerate_caption(
    post_id: int,
    req: Optional[RegenerateCaptionRequest] = None,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Regenerates a new unique Taglish caption and attribution fingerprint."""
    post_chk = (
        await db.execute(select(Post).where(Post.id == post_id, Post.account_id == account_id))
    ).scalar_one_or_none()
    if not post_chk:
        raise HTTPException(status_code=404, detail="Post not found")
    try:
        cta = req.custom_cta if req else None
        updated_post = await publisher_service.regenerate_caption_for_post(db, post_id, custom_cta=cta)
        return PostResponse(
            id=updated_post.id,
            product_id=updated_post.product_id,
            render_id=updated_post.render_id,
            buffer_post_id=updated_post.buffer_post_id,
            tiktok_video_id=updated_post.tiktok_video_id,
            caption=updated_post.caption,
            caption_fingerprint=updated_post.caption_fingerprint,
            hook_style=updated_post.hook_style,
            style_id=updated_post.style_id,
            media_url=updated_post.media_url,
            mode=updated_post.mode or "queue",
            scheduled_for=updated_post.scheduled_for,
            posted_at=updated_post.posted_at,
            status=updated_post.status,
            created_at=updated_post.created_at,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

@router.patch("/{post_id}", response_model=PostResponse)
async def update_post(
    post_id: int,
    req: UpdatePostRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Update editable fields on an existing post."""
    post = (
        await db.execute(select(Post).where(Post.id == post_id, Post.account_id == account_id))
    ).scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if "caption" in req.model_fields_set:
        post.caption = req.caption
    if "hook_style" in req.model_fields_set:
        post.hook_style = (req.hook_style or "").strip()[:64] or None
    if "external_link" in req.model_fields_set:
        post.external_link = (req.external_link or "").strip()[:512] or None
    if req.status is not None:
        clean_status = req.status.strip().lower()
        if clean_status not in ("draft", "ready_to_post", "scheduled", "scheduled_app", "published", "failed"):
            raise HTTPException(status_code=400, detail=f"Invalid post status '{clean_status}'")
        post.status = clean_status
    if req.publish_provider is not None:
        prov = req.publish_provider.strip().lower()
        if prov not in ("buffer", "zernio"):
            raise HTTPException(status_code=400, detail="publish_provider must be 'buffer' or 'zernio'")
        post.publish_provider = prov
    if "scheduled_for" in req.model_fields_set:
        if not req.scheduled_for:
            post.scheduled_for = None
        else:
            tz = await get_account_timezone(db, account_id)
            try:
                raw_dt = req.scheduled_for.strip().replace("Z", "+00:00")
                parsed_dt = datetime.fromisoformat(raw_dt)
                if parsed_dt.tzinfo is None:
                    parsed_dt = parsed_dt.replace(tzinfo=tz)
                post.scheduled_for = parsed_dt.astimezone(timezone.utc).replace(tzinfo=None)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid scheduled_for datetime: {exc}") from exc

    await db.commit()
    await db.refresh(post)
    prod = await db.get(Product, post.product_id) if post.product_id else None
    return _to_post_response(
        post,
        prod_name=prod.name if prod else None,
        tiktok_product_id=getattr(prod, "tiktok_product_id", None) if prod else None,
    )


@router.delete("/{post_id}")
async def delete_post(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    stmt = select(Post).where(Post.id == post_id, Post.account_id == account_id)
    post = (await db.execute(stmt)).scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    await db.execute(
        update(Order)
        .where(Order.account_id == account_id, Order.matched_post_id == post.id)
        .values(matched_post_id=None)
    )
    await db.execute(
        delete(PostMetricDaily).where(PostMetricDaily.account_id == account_id, PostMetricDaily.post_id == post.id)
    )
    await db.execute(
        delete(PointEvent).where(PointEvent.account_id == account_id, PointEvent.post_id == post.id)
    )

    linked_slots = (
        await db.execute(
            select(PlanSlot).where(PlanSlot.account_id == account_id, PlanSlot.post_id == post.id)
        )
    ).scalars().all()
    for sl in linked_slots:
        sl.post_id = None
        if sl.status in ("posted", "published"):
            sl.status = "rendered" if sl.render_id else "approved"
    await db.delete(post)
    await db.commit()
    return {"ok": True, "message": f"Post #{post_id} deleted."}

@router.post("/clear")
async def clear_all_posts(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    await db.execute(
        update(Order)
        .where(Order.account_id == account_id, Order.matched_post_id.is_not(None))
        .values(matched_post_id=None)
    )
    await db.execute(delete(PostMetricDaily).where(PostMetricDaily.account_id == account_id))
    await db.execute(delete(PointEvent).where(PointEvent.account_id == account_id))

    linked_slots = (
        await db.execute(
            select(PlanSlot).where(
                PlanSlot.account_id == account_id,
                or_(PlanSlot.post_id.is_not(None), PlanSlot.status.in_(["posted", "published"])),
            )
        )
    ).scalars().all()
    for sl in linked_slots:
        sl.post_id = None
        if sl.status in ("posted", "published"):
            sl.status = "rendered" if sl.render_id else "approved"
    await db.execute(delete(Post).where(Post.account_id == account_id))
    await db.commit()
    return {"ok": True, "message": "All posts cleared."}
