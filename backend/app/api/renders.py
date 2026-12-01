import asyncio
import json
import os
import random
import re
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import RenderJob, Product, Clip, PlanSlot, Plan, Post, User
from backend.app.services.account_config import get_publisher_provider, get_setting
from backend.app.services.catalog.media import resolve_clip_path
from backend.app.services.render.engine import RenderEngine
from backend.app.services.render.music import music_service
from backend.app.services.render.style_repo import STYLE_ALIASES, StyleNotFound, style_repo

router = APIRouter(
    prefix="/api/renders",
    tags=["Renders & Video Queue"],
    dependencies=[Depends(get_current_user)],
)
engine = RenderEngine()

class StartRenderRequest(BaseModel):
    product_id: int
    plan_slot_id: Optional[int] = None
    style_id: str = "classic_hook"
    title: str
    subtitle: str = ""

class AutoEditRequest(BaseModel):
    slot_id: Optional[int] = None
    product_id: Optional[int] = None
    force: bool = False
    style_id: Optional[str] = None  # "classic_hook", "clean_showcase", "promo_pop", "punchy_zoom", "smooth_flow", "random", "default"

class RemixRequest(BaseModel):
    job_id: Optional[int] = None
    post_id: Optional[int] = None
    product_id: Optional[int] = None
    style_id: Optional[str] = None
    music_track: Optional[str] = None
    title: Optional[str] = None
    subtitle: Optional[str] = None
    clip_ids: Optional[List[int]] = None

def _get_rotatable_style_ids() -> List[str]:
    all_styles = style_repo.list_all(include_invalid=False)
    rotatable = [
        s["id"]
        for s in all_styles
        if (s.get("spec") or {}).get("meta", {}).get("auto_rotate", True)
    ]
    return rotatable or [s["id"] for s in all_styles] or ["classic_hook"]


async def resolve_render_style(
    requested_style: Optional[str],
    slot_style: Optional[str],
    db: AsyncSession,
    slot_index: int = 0,
    account_id: int = 1,
) -> str:
    """
    Resolves the exact style ID via StyleRepository:
    1. Explicit request style_id (or 'random'/'diverse' from rotatable catalog).
    2. Slot-level custom style override.
    3. Global DEFAULT_RENDER_STYLE setting in DB.
    """
    available = [s["id"] for s in style_repo.list_all(include_invalid=False)]
    rotatable = _get_rotatable_style_ids()

    if requested_style and requested_style not in ("default", ""):
        clean_req = STYLE_ALIASES.get(requested_style.strip().lower().replace("template:", ""), requested_style.strip().lower().replace("template:", ""))
        if clean_req in ("random", "diverse"):
            return random.choice(rotatable)
        if clean_req in available:
            return clean_req
        return clean_req

    setting_val = await get_setting(db, "DEFAULT_RENDER_STYLE", account_id=int(account_id or 1))
    default_setting = setting_val.strip().lower().replace("template:", "") if setting_val else "classic_hook"
    default_setting = STYLE_ALIASES.get(default_setting, default_setting)

    if slot_style and slot_style not in ("default", "random", "style_1_classic_hook", ""):
        clean_slot = STYLE_ALIASES.get(slot_style.strip().lower().replace("template:", ""), slot_style.strip().lower().replace("template:", ""))
        if clean_slot in available:
            return clean_slot
        return clean_slot

    if default_setting in ("random", "diverse"):
        return rotatable[slot_index % len(rotatable)]

    return default_setting

def _extract_music_from_log(log_tail: Optional[str]) -> Optional[str]:
    if not log_tail:
        return None
    m = re.search(r"Music:\s*([^\n(]+)", log_tail)
    if not m:
        return None
    val = m.group(1).strip().rstrip(".")
    return val or None


@router.get("")
async def list_renders(
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> List[Dict[str, Any]]:
    stmt = (
        select(RenderJob)
        .where(RenderJob.account_id == account_id)
        .order_by(RenderJob.id.desc())
        .limit(50)
    )
    jobs = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": j.id,
            "product_id": j.product_id,
            "plan_slot_id": j.plan_slot_id,
            "style_id": j.style_id,
            "music_track": _extract_music_from_log(j.log_tail),
            "title": j.title,
            "subtitle": j.subtitle,
            "status": j.status,
            "progress_pct": j.progress_pct,
            "duration": j.duration,
            "output_path": j.output_path,
            "error_message": j.error_message,
            "created_at": j.created_at.isoformat(),
        }
        for j in jobs
    ]

@router.post("/start")
async def start_render(
    req: StartRenderRequest,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> Dict[str, Any]:
    # Check product and clips
    prod = await db.get(Product, req.product_id)
    if not prod or int(prod.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Product not found")

    clip_stmt = select(Clip).where(
        Clip.product_id == prod.id,
        Clip.account_id == account_id,
        Clip.status == "usable",
    )
    clips = (await db.execute(clip_stmt)).scalars().all()
    if len(clips) < 2:
        raise HTTPException(status_code=400, detail="Product needs at least 2 usable clips to render")

    # Create render job
    job = RenderJob(
        account_id=account_id,
        product_id=prod.id,
        plan_slot_id=req.plan_slot_id,
        style_id=req.style_id,
        title=req.title,
        subtitle=req.subtitle,
        status="pending",
        clips_count=len(clips),
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    # If linked to a plan slot, update slot
    if req.plan_slot_id:
        slot = await db.get(PlanSlot, req.plan_slot_id)
        if slot and int(slot.account_id or 1) == int(account_id):
            slot.render_id = job.id
            slot.status = "rendering"
            await db.commit()

    return {"message": "Render job queued", "job_id": job.id}

@router.post("/auto-edit")
async def trigger_auto_edit(
    req: Optional[AutoEditRequest] = None,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> Dict[str, Any]:
    """
    Workflow 3 (Auto-edit v4.0) trigger:
    Finds plan slots needing video renders, verifies raw video clips, and queues
    FFmpeg render jobs with Anton font typography, beat cuts, and loudness normalization.
    """
    acct_id = int(account_id) if isinstance(account_id, int) else 1

    # Single Product Direct Render (e.g. from Clip Library)
    if req and req.product_id and not req.slot_id:
        prod = await db.get(Product, req.product_id)
        if not prod or int(prod.account_id or 1) != acct_id:
            raise HTTPException(status_code=404, detail=f"Product #{req.product_id} not found")
        clip_stmt = select(Clip).where(
            Clip.product_id == prod.id,
            Clip.account_id == acct_id,
            Clip.status == "usable",
        )
        clips = (await db.execute(clip_stmt)).scalars().all()
        if not clips:
            raise HTTPException(status_code=400, detail=f"Product '{prod.name}' has no usable video clips in catalog.")

        chosen_style = await resolve_render_style(req.style_id, None, db, slot_index=0, account_id=acct_id)
        from backend.app.services.ai.seo_hooks import ProductSEOService

        recent_subs = list(
            (await db.execute(
                select(RenderJob.subtitle)
                .where(RenderJob.product_id == prod.id, RenderJob.account_id == acct_id)
                .order_by(RenderJob.id.desc())
                .limit(6)
            ))
            .scalars()
            .all()
        )
        seo = await ProductSEOService.generate_product_seo_hook(
            db,
            prod,
            avoid_subtitles=recent_subs,
            account_id=acct_id,
        )
        job = RenderJob(
            account_id=acct_id,
            product_id=prod.id,
            style_id=chosen_style,
            title=prod.name,
            subtitle=seo["hook_subtitle"],
            status="pending",
            clips_count=len(clips),
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
        return {
            "ok": True,
            "message": f"Queued FFmpeg render job #{job.id} for product '{prod.name}' with style '{chosen_style}'.",
            "queued_job_ids": [job.id],
            "job_id": job.id,
            "style_id": chosen_style,
        }

    target_slots: List[PlanSlot] = []
    plan = None

    if req and req.slot_id:
        slot = await db.get(PlanSlot, req.slot_id)
        if not slot or int(slot.account_id or 1) != acct_id:
            raise HTTPException(status_code=404, detail=f"Slot #{req.slot_id} not found")
        target_slots.append(slot)
    else:
        tz = await get_account_timezone(db, acct_id)
        today_str = today_str_in_tz(tz)
        plan_stmt = select(Plan).where(Plan.account_id == acct_id, Plan.date == today_str)
        plan = (await db.execute(plan_stmt)).scalars().first()
        if not plan:
            from backend.app.services.planner.service import DailyPlannerService
            planner = DailyPlannerService()
            await planner.generate_daily_plan(
                db,
                date_str=today_str,
                dry_run=False,
                auto_approve=True,
                account_id=acct_id,
            )
            plan = (await db.execute(plan_stmt)).scalars().first()

        if plan:
            slots_stmt = (
                select(PlanSlot)
                .where(PlanSlot.plan_id == plan.id)
                .order_by(PlanSlot.slot_index.asc())
            )
            all_slots = (await db.execute(slots_stmt)).scalars().all()
            healed = False
            for s in all_slots:
                if s.status in ("posted", "published"):
                    linked_post = await db.get(Post, s.post_id) if s.post_id else None
                    if linked_post is None:
                        s.post_id = None
                        s.status = "rendered" if s.render_id else "approved"
                        healed = True
                if req and req.force:
                    target_slots.append(s)
                elif s.status in ("pending", "approved") and not s.render_id:
                    target_slots.append(s)
            if healed:
                await db.commit()

    if not target_slots and plan:
        # If all slots were rendered earlier, allow re-rendering unposted slots with requested/default style
        slots_stmt = select(PlanSlot).where(PlanSlot.plan_id == plan.id).order_by(PlanSlot.slot_index.asc())
        all_slots = (await db.execute(slots_stmt)).scalars().all()
        for s in all_slots:
            if s.status not in ("posted", "published", "rendering"):
                target_slots.append(s)

    if not target_slots:
        return {"ok": True, "message": "All slots are already rendered or queued.", "queued_job_ids": []}

    # Find active products if any slot has no product assigned
    prod_stmt = select(Product).where(Product.account_id == acct_id, Product.active == True)
    active_prods = list((await db.execute(prod_stmt)).scalars().all())

    queued_jobs = []
    skipped_reasons = []

    for slot in target_slots:
        prod_id = slot.product_id
        if not prod_id and active_prods:
            prod_id = active_prods[0].id
            slot.product_id = prod_id

        if not prod_id:
            skipped_reasons.append(f"Slot #{slot.slot_index + 1}: No product assigned.")
            continue

        prod = await db.get(Product, prod_id)
        if not prod or int(prod.account_id or 1) != acct_id:
            skipped_reasons.append(f"Slot #{slot.slot_index + 1}: Product #{prod_id} not found.")
            continue

        # Check existing clips
        clip_stmt = select(Clip).where(
            Clip.product_id == prod.id,
            Clip.account_id == acct_id,
            Clip.status == "usable",
        )
        clips = (await db.execute(clip_stmt)).scalars().all()

        chosen_style = await resolve_render_style(
            requested_style=req.style_id if req else None,
            slot_style=slot.style_id,
            db=db,
            slot_index=slot.slot_index,
            account_id=acct_id,
        )
        slot.style_id = chosen_style

        from backend.app.services.ai.seo_hooks import ProductSEOService, is_generic_subtitle

        recent_subs = list(
            (await db.execute(
                select(RenderJob.subtitle)
                .where(RenderJob.product_id == prod.id, RenderJob.account_id == acct_id)
                .order_by(RenderJob.id.desc())
                .limit(6)
            ))
            .scalars()
            .all()
        )
        resolved_sub = slot.hook_text if (slot.hook_text and not is_generic_subtitle(slot.hook_text)) else None
        if not resolved_sub:
            seo = await ProductSEOService.generate_product_seo_hook(
                db,
                prod,
                hook_style=slot.hook_style,
                slot_index=slot.slot_index,
                avoid_subtitles=recent_subs,
                account_id=acct_id,
            )
            resolved_sub = seo["hook_subtitle"]
            slot.hook_text = resolved_sub

        job = RenderJob(
            account_id=acct_id,
            product_id=prod.id,
            plan_slot_id=slot.id,
            style_id=chosen_style,
            title=prod.name,
            subtitle=resolved_sub,
            status="pending",
            clips_count=len(clips) or 1,
        )
        db.add(job)
        await db.flush()

        slot.render_id = job.id
        slot.status = "rendering"
        queued_jobs.append(job.id)

    await db.commit()

    return {
        "ok": True,
        "message": f"Successfully queued {len(queued_jobs)} FFmpeg render jobs.",
        "queued_job_ids": queued_jobs,
        "skipped": skipped_reasons,
    }

@router.post("/{job_id}/retry")
async def retry_render_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    job = await db.get(RenderJob, job_id)
    if not job or int(job.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Render job not found")
    job.status = "pending"
    job.error_message = None
    job.progress_pct = 0
    await db.commit()
    return {"ok": True, "message": f"Job #{job_id} requeued for rendering."}

@router.get("/{job_id}")
async def get_render_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    job = await db.get(RenderJob, job_id)
    if not job or int(job.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Render job not found")
    return {
        "id": job.id,
        "product_id": job.product_id,
        "style_id": job.style_id,
        "status": job.status,
        "progress_pct": job.progress_pct,
        "duration": job.duration,
        "error_message": job.error_message,
        "log_tail": job.log_tail,
    }

@router.delete("/{job_id}")
async def delete_render_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> Dict[str, Any]:
    job = await db.get(RenderJob, job_id)
    if not job or int(job.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Render job not found")

    slots = (
        await db.execute(
            select(PlanSlot).where(
                PlanSlot.account_id == account_id,
                PlanSlot.render_id == job.id,
            )
        )
    ).scalars().all()
    for sl in slots:
        sl.render_id = None
        if sl.status in ("rendering", "rendered"):
            sl.status = "approved"

    posts = (
        await db.execute(
            select(Post).where(
                Post.account_id == account_id,
                Post.render_id == job.id,
            )
        )
    ).scalars().all()
    for p in posts:
        p.render_id = None

    if job.output_path:
        try:
            out_file = Path(job.output_path)
            if out_file.exists() and out_file.is_file():
                out_file.unlink(missing_ok=True)
        except Exception:
            pass

    await db.delete(job)
    await db.commit()
    return {"ok": True, "deleted_job_id": job_id}

@router.get("/{job_id}/video")
async def stream_rendered_video(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    from backend.app.models.models import Post

    job = await db.get(RenderJob, job_id)
    if not job or int(job.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Render job not found")
    video_path = Path(job.output_path) if job.output_path else None
    if not video_path or not video_path.exists():
        post = (
            await db.execute(
                select(Post).where(Post.render_id == job_id, Post.account_id == account_id)
            )
        ).scalar_one_or_none()
        if post and post.media_url and Path(post.media_url).exists():
            video_path = Path(post.media_url)
    if not video_path or not video_path.exists():
        raise HTTPException(status_code=404, detail="Rendered video not found")
    return FileResponse(str(video_path), media_type="video/mp4")

@router.post("/remix")
async def remix_render_endpoint(
    req: RemixRequest,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
) -> Dict[str, Any]:
    """
    Rerenders / remixes a video live with customized style/template, music track, or hooks.
    Updates the RenderJob and linked Post records with the new output video file.
    """
    from backend.app.models.models import Post

    job = None
    post = None

    if req.job_id:
        job = await db.get(RenderJob, req.job_id)
        if job and int(job.account_id or 1) != int(account_id):
            raise HTTPException(status_code=404, detail="Render job not found")
        if job:
            post_stmt = select(Post).where(Post.render_id == job.id, Post.account_id == account_id)
            post = (await db.execute(post_stmt)).scalar_one_or_none()

    if not job and req.post_id:
        post = await db.get(Post, req.post_id)
        if post and int(post.account_id or 1) != int(account_id):
            raise HTTPException(status_code=404, detail="Post not found")
        if post and post.render_id:
            job = await db.get(RenderJob, post.render_id)

    prod_id = req.product_id or (job.product_id if job else (post.product_id if post else None))
    if not prod_id:
        raise HTTPException(status_code=400, detail="Cannot remix without a valid product ID")

    prod = await db.get(Product, prod_id)
    if not prod or int(prod.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Product not found")

    # 1. Resolve clips
    from backend.app.services.render.engine import (
        mark_clips_used,
        parse_render_clip_limit,
        select_non_repeating_clips,
    )

    explicit_clips = False
    clip_paths = []
    chosen_clips = []
    if req.clip_ids:
        for cid in req.clip_ids:
            c = await db.get(Clip, cid)
            if c and int(getattr(c, "account_id", 1) or 1) == int(account_id):
                target = resolve_clip_path(c.file_path)
                if target.exists() and target not in clip_paths:
                    clip_paths.append(target)
                    chosen_clips.append(c)
        explicit_clips = bool(clip_paths)

    if not clip_paths:
        clip_stmt = select(Clip).where(
            Clip.product_id == prod.id,
            Clip.account_id == account_id,
            Clip.status == "usable",
        )
        clips = (await db.execute(clip_stmt)).scalars().all()
        available_clips = []
        for c in clips:
            target = resolve_clip_path(c.file_path)
            if target.exists():
                available_clips.append((c, target))
        if available_clips:
            raw_clip_limit = await get_setting(db, "RENDER_CLIPS_PER_VIDEO", account_id=account_id, follow_link=False)
            clip_limit = parse_render_clip_limit(raw_clip_limit)
            chosen_pairs = select_non_repeating_clips(available_clips, target_count=clip_limit)
            chosen_clips = [c for c, _ in chosen_pairs]
            clip_paths = [p for _, p in chosen_pairs]

    if not clip_paths:
        raise HTTPException(status_code=400, detail="No usable video clips found for this product")

    if chosen_clips:
        mark_clips_used(chosen_clips)

    # 2. Resolve style & template via StyleRepository
    chosen_style = req.style_id or (job.style_id if job else (post.style_id if post else "punchy_zoom"))
    chosen_style = STYLE_ALIASES.get(chosen_style.replace("template:", "").strip().lower(), chosen_style.replace("template:", "").strip().lower())
    try:
        style_spec = style_repo.get(chosen_style)
        chosen_style = style_spec.id
    except StyleNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    # 3. Resolve music via MusicService
    track = await music_service.resolve_track(db, req.music_track, style_spec, account_id=account_id)
    music_path = music_service.resolve_track_path(track)
    if not music_path:
        raise HTTPException(status_code=400, detail="No music tracks available. Sync or upload music first.")

    # 4. Resolve Title & Subtitle (use AI SEO hook when subtitle is empty/generic)
    from backend.app.services.ai.seo_hooks import ProductSEOService, is_generic_subtitle

    title = req.title or (job.title if job else prod.name)
    raw_sub = req.subtitle if req.subtitle is not None else (job.subtitle if job else "")
    if is_generic_subtitle(raw_sub):
        seo = await ProductSEOService.generate_product_seo_hook(db, prod, account_id=account_id)
        subtitle = seo["hook_subtitle"]
    else:
        subtitle = raw_sub

    # 5. Output path
    tz = await get_account_timezone(db, account_id)
    jid = job.id if job else os.urandom(3).hex()
    out_filename = f"remix_{prod.id}_{jid}_{os.urandom(2).hex()}.mp4"
    data_root = Path(os.getenv("DATA_DIR", "/app/data"))
    out_dir = data_root / "renders" / today_str_in_tz(tz)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / out_filename

    # 6. Render off event loop
    try:
        render_info = await asyncio.to_thread(
            engine.render_video,
            clip_paths=clip_paths,
            music_path=music_path,
            title=title,
            subtitle=subtitle,
            style_id=chosen_style,
            out_path=out_path,
            product=prod.name,
            category=prod.category or "",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Render remix failed: {str(e)}")

    dur = render_info.get("duration", 5.0)

    music_label = track.title if track else (music_path.name if music_path else "")
    music_bpm = round((track.bpm if track else 0) or 0)
    remix_log = (
        f"Render succeeded in remix mode. Style: {chosen_style}. "
        f"Music: {music_label} ({music_bpm} BPM). Duration: {dur}s."
    )

    # 7. Update Job
    if not job:
        job = RenderJob(
            account_id=account_id,
            product_id=prod.id,
            style_id=chosen_style,
            title=title,
            subtitle=subtitle,
            status="completed",
            progress_pct=100,
            duration=dur,
            output_path=str(out_path),
            clips_count=len(clip_paths),
            log_tail=remix_log,
            completed_at=datetime.utcnow(),
        )
        db.add(job)
        await db.flush()
    else:
        job.style_id = chosen_style
        job.title = title
        job.subtitle = subtitle
        job.output_path = str(out_path)
        job.duration = dur
        job.status = "completed"
        job.progress_pct = 100
        job.log_tail = remix_log
        job.completed_at = datetime.utcnow()
        job.error_message = None

    # 8. Update Post
    music_meta = {
        "music_track": music_label,
        "music_filename": music_path.name if music_path else "",
        "music_bpm": track.bpm if track else None,
    }
    if post:
        post.media_url = str(out_path)
        post.style_id = chosen_style
        if not (post.caption or "").strip():
            post.caption = f"{title} - {subtitle}"
        post.hook_style = subtitle
        post.render_id = job.id
        try:
            existing_extra = json.loads(post.extra_json) if post.extra_json else {}
            if not isinstance(existing_extra, dict):
                existing_extra = {}
        except Exception:
            existing_extra = {}
        existing_extra.update(music_meta)
        post.extra_json = json.dumps(existing_extra)
    elif req.post_id:
        active_provider = await get_publisher_provider(db, account_id)
        new_post = Post(
            account_id=account_id,
            product_id=prod.id,
            render_id=job.id,
            publish_provider=active_provider,
            caption=f"{title} - {subtitle}",
            hook_style=subtitle,
            style_id=chosen_style,
            media_url=str(out_path),
            mode="queue",
            status="ready_to_post",
            extra_json=json.dumps(music_meta),
        )
        db.add(new_post)
        await db.flush()
        post = new_post

    await db.commit()

    return {
        "ok": True,
        "message": "Video successfully remixed and updated",
        "job_id": job.id,
        "post_id": post.id if post else None,
        "preview_url": f"/api/renders/{job.id}/video?v={int(datetime.utcnow().timestamp())}",
        "duration": dur,
        "title": title,
        "subtitle": subtitle,
        "style_id": chosen_style,
        "music_track": music_path.name if music_path else "",
    }
