import asyncio
import json
import os
import signal
from datetime import datetime
from pathlib import Path
from typing import Optional

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal, engine as db_engine
from backend.app.core.migrations import ensure_schema
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import Clip, PlanSlot, Product, RenderJob
from backend.app.services.account_config import get_publisher_provider, get_setting
from backend.app.services.ai.seo_hooks import ProductSEOService, _heuristic_seo_hook, is_generic_subtitle
from backend.app.services.captions.service import CaptionService
from backend.app.services.render.engine import (
    RenderEngine,
    mark_clips_used,
    parse_render_clip_limit,
    select_non_repeating_clips,
)
from backend.app.services.render.music import music_service
from backend.app.services.render.style_repo import StyleNotFound

logger = structlog.get_logger("worker")


class RenderWorker:
    def __init__(self):
        self.engine = RenderEngine()
        self.session_factory = AsyncSessionLocal
        self.running = True
        self._stop_event: Optional[asyncio.Event] = None

    def request_stop(self, signum: Optional[int] = None, _frame: object = None) -> None:
        logger.info("worker_stop_requested", signal=signum)
        self.running = False
        if self._stop_event is not None:
            self._stop_event.set()

    async def get_next_job(self, db: AsyncSession) -> Optional[RenderJob]:
        stmt = (
            select(RenderJob)
            .where(RenderJob.status == "pending")
            .order_by(RenderJob.created_at.asc())
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()

    async def process_job(self, db: AsyncSession, job: RenderJob):
        acct_id = int(getattr(job, "account_id", 1) or 1)
        logger.info("processing_render_job", job_id=job.id, product_id=job.product_id, style=job.style_id, account_id=acct_id)

        job.status = "rendering"
        job.progress_pct = 15
        await db.commit()

        style_warning = ""
        slot = None

        try:
            # 1. Resolve style cleanly (record fallback warning if missing)
            try:
                spec = self.engine.get_style(job.style_id)
            except StyleNotFound:
                default_style_val = await get_setting(db, "DEFAULT_RENDER_STYLE", account_id=acct_id)
                fallback_id = (default_style_val.strip() if default_style_val else "classic_hook")
                if fallback_id in ("random", "diverse"):
                    fallback_id = "classic_hook"
                try:
                    spec = self.engine.get_style(fallback_id)
                except StyleNotFound:
                    spec = self.engine.get_style("classic_hook")
                style_warning = f"Style '{job.style_id}' not found; fell back to '{spec.id}'. "
                job.style_id = spec.id

            # 2. Gather usable product clips (scoped to account) & rotate unused/least-used unique subset
            clip_stmt = select(Clip).where(
                Clip.product_id == job.product_id,
                Clip.account_id == acct_id,
                Clip.status == "usable",
            )
            clips = (await db.execute(clip_stmt)).scalars().all()

            available_clips = [
                (c, settings.DATA_DIR / c.file_path)
                for c in clips
                if (settings.DATA_DIR / c.file_path).exists()
            ]
            if not available_clips:
                available_clips = [
                    (c, Path(c.file_path))
                    for c in clips
                    if Path(c.file_path).exists()
                ]

            raw_clip_limit = await get_setting(db, "RENDER_CLIPS_PER_VIDEO", account_id=acct_id, follow_link=False)
            clip_limit = parse_render_clip_limit(raw_clip_limit)
            chosen_pairs = select_non_repeating_clips(available_clips, target_count=clip_limit)
            chosen_clips = [c for c, _ in chosen_pairs]
            clip_paths = [p for _, p in chosen_pairs]

            if not clip_paths:
                job.status = "failed"
                job.error_message = "Product has no accessible usable video clips in storage."
                await db.commit()
                return

            mark_clips_used(chosen_clips)
            await db.commit()
            logger.info(
                "worker_stage_clips",
                job_id=job.id,
                total_usable=len(clips),
                selected=len(clip_paths),
                selected_clip_ids=[c.id for c in chosen_clips],
            )

            # 3. Unified music track resolution (syncs from disk if DB empty)
            track = await music_service.resolve_track(db, ref=None, style=spec, account_id=acct_id)
            music_path = music_service.resolve_track_path(track)
            if not music_path:
                job.status = "failed"
                job.error_message = "No background music track available in library"
                await db.commit()
                return

            logger.info("worker_stage_music", job_id=job.id, track_id=track.id, track_title=track.title)
            job.progress_pct = 25
            await db.commit()

            # 4. Resolve title, AI product SEO hook subtitle & waveform peaks
            prod = await db.get(Product, job.product_id)
            if prod and not (job.title or "").strip():
                job.title = prod.name

            slot = await db.get(PlanSlot, job.plan_slot_id) if job.plan_slot_id else None
            seo = None
            if prod:
                recent_subs = list(
                    (
                        await db.execute(
                            select(RenderJob.subtitle)
                            .where(RenderJob.product_id == prod.id, RenderJob.id != job.id)
                            .order_by(RenderJob.id.desc())
                            .limit(6)
                        )
                    )
                    .scalars()
                    .all()
                )
                try:
                    seo = await asyncio.wait_for(
                        ProductSEOService.generate_product_seo_hook(
                            db=db,
                            product=prod,
                            hook_style=slot.hook_style if slot else None,
                            slot_index=slot.slot_index if slot else 0,
                            avoid_subtitles=recent_subs,
                            account_id=acct_id,
                        ),
                        timeout=25.0,
                    )
                except asyncio.TimeoutError:
                    logger.warning("worker_stage_seo_timeout", job_id=job.id, product_id=prod.id)
                    seo = _heuristic_seo_hook(
                        prod,
                        hook_style=slot.hook_style if slot else None,
                        slot_index=slot.slot_index if slot else 0,
                        avoid_subtitles=recent_subs,
                    )
                if is_generic_subtitle(job.subtitle):
                    job.subtitle = seo["hook_subtitle"]
                    if slot and is_generic_subtitle(slot.hook_text):
                        slot.hook_text = job.subtitle
                    await db.commit()

            logger.info("worker_stage_seo", job_id=job.id, source=(seo or {}).get("source"))
            job.progress_pct = 35
            await db.commit()

            parsed_peaks = None
            try:
                raw_peaks = json.loads(track.peaks_json or "[]")
                if isinstance(raw_peaks, list) and len(raw_peaks) >= 8:
                    parsed_peaks = [float(x) for x in raw_peaks]
            except Exception:
                parsed_peaks = None

            tz = await get_account_timezone(db, acct_id)
            today_str = today_str_in_tz(tz)
            out_filename = f"video_{job.product_id}_{job.id}_{os.urandom(3).hex()}.mp4"
            out_dir = settings.DATA_DIR / "renders" / today_str
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / out_filename

            job.progress_pct = 40
            await db.commit()
            logger.info("worker_stage_ffmpeg", job_id=job.id, style=spec.id, clips=len(clip_paths), out_path=str(out_path))

            render_info = await asyncio.wait_for(
                asyncio.to_thread(
                    self.engine.render_video,
                    clip_paths=clip_paths,
                    music_path=music_path,
                    title=job.title,
                    subtitle=job.subtitle,
                    style_id=spec.id,
                    out_path=out_path,
                    product=prod.name if prod else job.title,
                    category=prod.category if prod else "",
                    music_peaks=parsed_peaks,
                ),
                timeout=900,
            )

            job.status = "completed"
            job.progress_pct = 100
            job.output_path = str(out_path)
            job.duration = render_info.get("duration")
            job.completed_at = datetime.utcnow()
            job.log_tail = (
                f"{style_warning}Render succeeded in {render_info.get('attempts', 1)} attempt(s). "
                f"Style: {spec.id}. Music: {track.title} ({round(track.bpm or 0)} BPM). Duration: {job.duration}s."
            )

            if slot:
                slot.status = "rendered"
                slot.render_id = job.id

            from backend.app.models.models import Post
            active_provider = await get_publisher_provider(db, acct_id)
            post_stmt = select(Post).where(Post.render_id == job.id)
            existing_post = (await db.execute(post_stmt)).scalar_one_or_none()
            if existing_post:
                existing_post.media_url = str(out_path)
                existing_post.style_id = spec.id
                if not existing_post.zernio_post_id and not existing_post.buffer_post_id:
                    existing_post.publish_provider = active_provider
                if existing_post.caption:
                    existing_post.caption = CaptionService.strip_fingerprint_prefix(existing_post.caption)
                if existing_post.status not in ("scheduled", "published"):
                    existing_post.status = "ready_to_post"
                if slot:
                    slot.post_id = existing_post.id
            else:
                fp = CaptionService.generate_fingerprint(slot_id=job.plan_slot_id)
                raw_cap = seo["seo_caption"] if seo else f"{job.title} - {job.subtitle}"
                sanitized_cap, _ = CaptionService.filter_banned_claims(
                    CaptionService.strip_fingerprint_prefix(raw_cap)
                )
                new_post = Post(
                    account_id=acct_id,
                    product_id=job.product_id,
                    render_id=job.id,
                    publish_provider=active_provider,
                    caption=sanitized_cap,
                    caption_fingerprint=fp,
                    hook_style=(seo.get("hook_angle") if seo else None) or (slot.hook_style if slot else None) or job.subtitle,
                    style_id=spec.id,
                    media_url=str(out_path),
                    mode="queue",
                    status="ready_to_post",
                    extra_json=json.dumps({
                        "music_track": track.title,
                        "music_bpm": track.bpm,
                        "seo_keywords": seo.get("seo_keywords", []) if seo else [],
                        "seo_source": seo.get("source") if seo else "job",
                    }),
                )
                db.add(new_post)
                await db.flush()
                if slot:
                    slot.post_id = new_post.id

            await db.commit()
            logger.info("render_job_completed", job_id=job.id, duration=job.duration, out_path=str(out_path))
            if slot:
                await self._maybe_notify_render_batch_complete(db, slot)

        except asyncio.TimeoutError:
            err_msg = "Render timed out after 900 seconds."
            logger.error("render_job_timeout", job_id=job.id, timeout_seconds=900)
            job.status = "failed"
            job.error_message = err_msg
            job.log_tail = f"{style_warning}{err_msg}"
            await db.commit()
            if slot:
                await self._maybe_notify_render_batch_complete(db, slot)

        except Exception as e:
            logger.error("render_job_failed", job_id=job.id, error=str(e))
            job.status = "failed"
            job.error_message = str(e)
            job.log_tail = f"{style_warning}Failed with error: {str(e)}"
            await db.commit()
            if slot:
                await self._maybe_notify_render_batch_complete(db, slot)

    async def _maybe_notify_render_batch_complete(self, db: AsyncSession, slot: PlanSlot):
        """Send Telegram + In-App review alert once all queued renders for a daily Plan have finished."""
        try:
            from backend.app.services.notifications.service import notify_plan_render_batch_complete

            await notify_plan_render_batch_complete(db, slot)
        except Exception as exc:
            logger.warning("render_batch_notify_failed", error=str(exc))

    async def _sleep_or_stop(self, seconds: float) -> None:
        if self._stop_event is None:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def run_loop(self, install_signal_handlers: bool = True):
        self._stop_event = asyncio.Event()
        if install_signal_handlers:
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGTERM, signal.SIGINT):
                try:
                    loop.add_signal_handler(sig, self.request_stop, sig)
                except (NotImplementedError, RuntimeError):
                    try:
                        signal.signal(sig, self.request_stop)
                    except Exception:
                        pass

        await ensure_schema(db_engine)
        async with self.session_factory() as db:
            res = await db.execute(
                update(RenderJob)
                .where(RenderJob.status == "rendering")
                .values(status="pending", progress_pct=0)
            )
            await db.commit()
            if res.rowcount:
                logger.info("reset_stale_rendering_jobs", count=res.rowcount)

        logger.info("Render worker started and polling for jobs...")
        while self.running and not self._stop_event.is_set():
            try:
                async with self.session_factory() as db:
                    job = await self.get_next_job(db)
                    if job:
                        await self.process_job(db, job)
                    else:
                        await self._sleep_or_stop(2.0)
            except Exception as e:
                logger.error("worker_loop_error", error=str(e))
                await self._sleep_or_stop(5.0)
        logger.info("Render worker stopped gracefully.")


def main():
    worker = RenderWorker()
    asyncio.run(worker.run_loop())


if __name__ == "__main__":
    main()
