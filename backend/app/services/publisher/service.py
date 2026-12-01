import os
import html
import json
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from backend.app.models.models import APIUsage, Plan, PlanSlot, RenderJob, Post, Product
from backend.app.services.account_config import get_publisher_provider, get_setting
from backend.app.services.captions.service import CaptionService
from backend.app.services.publisher.media_host import (
    CloudinaryMediaHostProvider,
    get_media_host,
    MediaHostProvider,
)
from backend.app.services.publisher.buffer import BufferClient
from backend.app.services.publisher.zernio import ZernioClient
from backend.app.services.vault import vault_service
from backend.app.core.logging import logger
from backend.app.core.timezone import get_account_timezone, today_str_in_tz

MANILA_TZ = ZoneInfo("Asia/Manila")
CREATOR_CENTER_LINK_URL = "https://affiliate.tiktok.com/creator/dashboard"


class YellowBasketAdapter:
    """Extensible hook for Yellow Basket attachment (manual assist today; future TikTok Shop Partner API ready)."""

    mode: str = "manual_assist"

    async def handle_post_published(
        self,
        db: AsyncSession,
        post: Post,
        product: Optional[Product],
        account_id: int,
    ) -> Dict[str, Any]:
        raise NotImplementedError


class ManualYellowBasketAssistAdapter(YellowBasketAdapter):
    """Formats & delivers copy-ready Yellow Basket product ID + caption to Telegram & Post metadata."""

    mode = "manual_assist"

    async def handle_post_published(
        self,
        db: AsyncSession,
        post: Post,
        product: Optional[Product],
        account_id: int,
    ) -> Dict[str, Any]:
        from backend.app.models.models import Account
        from backend.app.services.feature_flags import is_feature_enabled
        from backend.app.services.notifications.templates import format_post_published_yellow_basket

        acct_id = int(account_id or 1)
        product_name = product.name if product else (f"Product #{post.product_id}" if post.product_id else "Product")
        tt_pid = getattr(product, "tiktok_product_id", None) if product else None
        tt_url = getattr(product, "tiktok_product_url", None) if product else None
        enabled = await is_feature_enabled(db, "feature_yellow_basket_assist", acct_id)
        assist_payload = {
            "mode": self.mode,
            "enabled": enabled,
            "product_name": product_name,
            "tiktok_product_id": tt_pid,
            "tiktok_product_url": tt_url,
            "external_link": getattr(post, "external_link", None),
            "tiktok_video_id": getattr(post, "tiktok_video_id", None),
            "creator_center_url": CREATOR_CENTER_LINK_URL,
        }

        if not enabled:
            return assist_payload

        try:
            from backend.app.services.notifications.service import create_notification

            acct = await db.get(Account, acct_id)
            acct_label = (
                f"{acct.name} ({acct.handle})"
                if (acct and acct.handle)
                else (acct.name if acct else f"Account #{acct_id}")
            )
            linked_slot = (
                await db.execute(select(PlanSlot).where(PlanSlot.post_id == post.id).limit(1))
            ).scalar_one_or_none()
            slot_time = linked_slot.scheduled_time if linked_slot else None
            provider = getattr(post, "publish_provider", None) or await get_publisher_provider(db, acct_id)

            tg_html = format_post_published_yellow_basket(
                account_label=acct_label,
                product_name=product_name,
                tiktok_product_id=tt_pid,
                tiktok_product_url=tt_url,
                external_link=getattr(post, "external_link", None),
                tiktok_video_id=getattr(post, "tiktok_video_id", None),
                slot_time=slot_time,
                provider=provider,
            )
            plain_msg = (
                f"Video live for {product_name}."
                + (f" TikTok Product ID: {tt_pid}." if tt_pid else " Set TikTok Product ID on Products page.")
            )
            await create_notification(
                db,
                title=f"Yellow Basket Assist: {product_name}"[:160],
                message=plain_msg,
                level="info",
                category="publish",
                link="/posts",
                send_telegram=(os.getenv("ENVIRONMENT", "").lower() != "testing"),
                telegram_text=tg_html,
                account_id=acct_id,
            )
            await db.commit()
        except Exception as exc:
            logger.warning("yellow_basket_telegram_assist_failed", error=str(exc), post_id=post.id)

        return assist_payload


class PublisherError(Exception):
    pass

class PublisherService:
    def __init__(
        self,
        buffer_client: Optional[BufferClient] = None,
        media_host: Optional[MediaHostProvider] = None,
        zernio_client: Optional[ZernioClient] = None,
        yellow_basket_adapter: Optional[YellowBasketAdapter] = None,
    ):
        self._custom_buffer = buffer_client is not None
        self._custom_media_host = media_host is not None
        self._custom_zernio = zernio_client is not None
        self.buffer_client = buffer_client or BufferClient()
        self.media_host = media_host or get_media_host()
        self.zernio_client = zernio_client or ZernioClient()
        self.yellow_basket_adapter = yellow_basket_adapter or ManualYellowBasketAssistAdapter()

    async def _resolve_runtime_clients(
        self,
        db: AsyncSession,
        account_id: int = 1,
    ) -> tuple[BufferClient, MediaHostProvider, Optional[str]]:
        acct_id = int(account_id or 1)
        buffer_client = self.buffer_client
        media_host = self.media_host

        if not self._custom_buffer:
            vault_token = await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=acct_id)
            if vault_token and vault_token.strip():
                buffer_client = BufferClient(access_token=vault_token.strip(), mock_mode=False)
            elif acct_id > 1:
                buffer_client = BufferClient(access_token="", mock_mode=True)

        channel_val = await get_setting(db, "BUFFER_CHANNEL_ID", account_id=acct_id)
        resolved_channel = channel_val.strip() if (channel_val and channel_val.strip()) else None

        if not self._custom_media_host:
            provider_val = await get_setting(db, "MEDIA_HOST_PROVIDER", account_id=acct_id)
            default_provider = os.getenv("MEDIA_HOST_PROVIDER", "mock") if acct_id == 1 else "mock"
            provider_name = (provider_val.strip().lower() if (provider_val and provider_val.strip()) else default_provider).lower()

            c_name = await vault_service.get_secret(db, "CLOUDINARY_CLOUD_NAME", account_id=acct_id)
            if not c_name:
                cn_val = await get_setting(db, "CLOUDINARY_CLOUD_NAME", account_id=acct_id)
                c_name = cn_val.strip() if (cn_val and cn_val.strip()) else None
            c_key = await vault_service.get_secret(db, "CLOUDINARY_API_KEY", account_id=acct_id)
            c_sec = await vault_service.get_secret(db, "CLOUDINARY_API_SECRET", account_id=acct_id)
            c_url = await vault_service.get_secret(db, "CLOUDINARY_URL", account_id=acct_id)
            if (not c_name or not c_key or not c_sec) and c_url:
                import re
                m = re.match(r"cloudinary://([^:]+):([^@]+)@([^\s/]+)", c_url.strip())
                if m:
                    c_key = c_key or m.group(1)
                    c_sec = c_sec or m.group(2)
                    c_name = c_name or m.group(3)

            c_preset_val = await get_setting(db, "CLOUDINARY_UPLOAD_PRESET", account_id=acct_id)
            c_preset = c_preset_val.strip() if (c_preset_val is not None) else None
            if c_preset is None:
                c_preset = await vault_service.get_secret(db, "CLOUDINARY_UPLOAD_PRESET", account_id=acct_id)
            if c_preset is None:
                c_preset = os.getenv("CLOUDINARY_UPLOAD_PRESET", "tiktok") if acct_id == 1 else "tiktok"

            has_cloudinary_creds = bool(c_name and ((c_key and c_sec) or c_preset))
            if has_cloudinary_creds and provider_name in ("cloudinary", "mock"):
                media_host = CloudinaryMediaHostProvider(
                    cloud_name=c_name,
                    api_key=c_key,
                    api_secret=c_sec,
                    upload_preset=c_preset,
                )
            elif provider_name != "mock":
                media_host = get_media_host(provider_name=provider_name)
            elif acct_id > 1:
                media_host = get_media_host(provider_name="mock")

        return buffer_client, media_host, resolved_channel

    async def _resolve_zernio_runtime(
        self,
        db: AsyncSession,
        account_id: int = 1,
    ) -> tuple[ZernioClient, Optional[str], Dict[str, Any]]:
        acct_id = int(account_id or 1)
        client = self.zernio_client
        if not self._custom_zernio:
            api_key = await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=acct_id)
            if api_key and api_key.strip():
                client = ZernioClient(api_key=api_key.strip(), mock_mode=False)
            elif acct_id > 1:
                client = ZernioClient(api_key="", mock_mode=True)

        target_acct = await get_setting(db, "ZERNIO_ACCOUNT_ID", account_id=acct_id)
        if not target_acct and client.mock_mode:
            target_acct = "acc_zernio_mock_tt1"
        dispatch_mode = (await get_setting(db, "ZERNIO_DISPATCH_MODE", account_id=acct_id) or "app_schedule").strip().lower()
        privacy_level = (await get_setting(db, "ZERNIO_PRIVACY_LEVEL", account_id=acct_id) or "PUBLIC_TO_EVERYONE").strip()

        def _bool_cfg(val: Optional[str], default: bool = True) -> bool:
            if val is None or not str(val).strip():
                return default
            return str(val).strip().lower() in ("true", "1", "yes", "on")

        opts = {
            "dispatch_mode": dispatch_mode if dispatch_mode in ("app_schedule", "zernio_cloud") else "app_schedule",
            "privacy_level": privacy_level,
            "allow_comment": _bool_cfg(await get_setting(db, "ZERNIO_ALLOW_COMMENT", account_id=acct_id), True),
            "allow_duet": _bool_cfg(await get_setting(db, "ZERNIO_ALLOW_DUET", account_id=acct_id), True),
            "allow_stitch": _bool_cfg(await get_setting(db, "ZERNIO_ALLOW_STITCH", account_id=acct_id), True),
        }
        return client, (target_acct.strip() if target_acct else None), opts

    @staticmethod
    def _ensure_video_path(
        video_path: Optional[str],
        existing_post: Optional[Post],
        label: str,
    ) -> str:
        if (not video_path or not os.path.exists(video_path)) and existing_post and existing_post.media_url and os.path.exists(existing_post.media_url):
            video_path = existing_post.media_url
        if not video_path or not os.path.exists(video_path):
            is_demo_or_test = (
                os.getenv("DEMO_MODE", "false").lower() in ("true", "1")
                or "test" in os.getenv("ENVIRONMENT", "").lower()
                or "test" in os.getenv("ENV", "").lower()
            )
            if is_demo_or_test:
                os.makedirs("/tmp/autopilot_vids", exist_ok=True)
                safe_lbl = "".join(c if c.isalnum() else "_" for c in label)[:40]
                video_path = f"/tmp/autopilot_vids/sample_{safe_lbl}.mp4"
                if not os.path.exists(video_path):
                    with open(video_path, "wb") as f:
                        f.write(b"\x00" * 1024)
            else:
                raise PublisherError(f"Cannot publish {label}: rendered video file not found on disk. Please re-run Auto-Edit or Remix.")
        return video_path

    @staticmethod
    def _compute_slot_utc_datetime(
        plan_date: Optional[str],
        scheduled_time: Optional[str],
        tz: Optional[ZoneInfo] = None,
    ) -> datetime:
        active_tz = tz or MANILA_TZ
        now_local = datetime.now(active_tz)
        base_date = now_local.date()
        if plan_date:
            try:
                base_date = datetime.strptime(plan_date.strip(), "%Y-%m-%d").date()
            except Exception:
                pass
        hour, minute = 9, 0
        if scheduled_time and ":" in scheduled_time:
            try:
                parts = scheduled_time.strip().split(":")
                hour, minute = int(parts[0]), int(parts[1])
            except Exception:
                pass
        dt_local = datetime(base_date.year, base_date.month, base_date.day, hour, minute, tzinfo=active_tz)
        return dt_local.astimezone(timezone.utc)

    @staticmethod
    async def _record_api_usage(db: AsyncSession, account_id: int, service: str, count: int = 1) -> None:
        tz = await get_account_timezone(db, account_id)
        today_str = today_str_in_tz(tz)
        row = (
            await db.execute(
                select(APIUsage).where(
                    APIUsage.account_id == account_id,
                    APIUsage.service == service,
                    APIUsage.day == today_str,
                )
            )
        ).scalar_one_or_none()
        if row:
            row.requests_count += count
        else:
            db.add(APIUsage(account_id=account_id, service=service, day=today_str, requests_count=count))

    @staticmethod
    def _merge_extra_json(prev_raw: Optional[str], updates: Dict[str, Any]) -> str:
        try:
            payload = json.loads(prev_raw) if prev_raw else {}
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}
        payload.update(updates)
        return json.dumps(payload)

    async def publish_slot(
        self,
        db: AsyncSession,
        slot_id: int,
        mode: str = "queue",
        channel_id: Optional[str] = None,
        provider_override: Optional[str] = None,
        publish_now_override: Optional[bool] = None,
    ) -> Post:
        """
        Takes an approved and rendered PlanSlot, generates/preserves Taglish caption with anti-repeat fingerprint,
        and publishes via the active provider ('buffer' or 'zernio').
        Idempotent: if already published/scheduled, returns existing Post.
        """
        stmt = select(PlanSlot).where(PlanSlot.id == slot_id)
        slot = (await db.execute(stmt)).scalar_one_or_none()
        if not slot:
            raise PublisherError(f"PlanSlot #{slot_id} not found.")
        acct_id = int(getattr(slot, "account_id", 1) or 1)
        provider = (provider_override or await get_publisher_provider(db, acct_id)).strip().lower()

        # Idempotency check: if already has post_id, retrieve and return if scheduled/published
        existing_post = None
        if slot.post_id:
            p_stmt = select(Post).where(Post.id == slot.post_id)
            existing_post = (await db.execute(p_stmt)).scalar_one_or_none()
            if existing_post and existing_post.status in ("scheduled", "published"):
                logger.info("Slot already published, returning existing post", slot_id=slot_id, post_id=existing_post.id)
                return existing_post

        # Find associated render job
        r_stmt = select(RenderJob).where(RenderJob.plan_slot_id == slot.id).order_by(desc(RenderJob.id))
        job = (await r_stmt.scalar_one_or_none()) if hasattr(r_stmt, "scalar_one_or_none") else (await db.execute(r_stmt)).scalars().first()
        if not job and slot.render_id:
            job = (await db.execute(select(RenderJob).where(RenderJob.id == slot.render_id))).scalar_one_or_none()

        video_path = self._ensure_video_path(job.output_path if job else None, existing_post, f"slot_{slot.id}")

        # Get Product display name
        prod = (await db.execute(select(Product).where(Product.id == slot.product_id))).scalar_one_or_none()
        product_name = prod.name if prod else f"Product {slot.product_id}"

        # Resolve direct caption & fingerprint
        caption_source = "generated_template"
        caption_template = None
        if existing_post and existing_post.caption and existing_post.caption.strip():
            caption = CaptionService.strip_fingerprint_prefix(existing_post.caption)
            caption_source = "seo_or_existing"
            if existing_post.caption_fingerprint and existing_post.caption_fingerprint.strip():
                fingerprint = existing_post.caption_fingerprint.strip()
            else:
                hook_text = slot.hook_text or slot.hook_style or "Super viral find!"
                _, fingerprint, _ = CaptionService.generate_caption_with_meta(
                    product_name=product_name,
                    hook_text=hook_text,
                    slot_id=slot.id,
                )
        else:
            hook_text = slot.hook_text or slot.hook_style or "Super viral find!"
            caption, fingerprint, caption_template = CaptionService.generate_caption_with_meta(
                product_name=product_name,
                hook_text=hook_text,
                slot_id=slot.id,
            )
        caption = CaptionService.strip_fingerprint_prefix(caption)

        extra_updates: Dict[str, Any] = {
            "hook_style": slot.hook_style,
            "slot_type": getattr(slot, "slot_type", None),
            "caption_source": caption_source,
            "provider": provider,
        }
        if caption_template:
            extra_updates["caption_template"] = caption_template

        if provider == "zernio":
            zernio_client, target_account, z_opts = await self._resolve_zernio_runtime(db, acct_id)
            tz = await get_account_timezone(db, acct_id)
            plan_row = await db.get(Plan, slot.plan_id) if slot.plan_id else None
            due_utc = self._compute_slot_utc_datetime(plan_row.date if plan_row else None, slot.scheduled_time, tz=tz)
            if publish_now_override is not None:
                publish_now = bool(publish_now_override)
            elif mode == "now":
                publish_now = True
            elif mode in ("exact", "zernio_cloud"):
                publish_now = False
            else:
                publish_now = z_opts["dispatch_mode"] == "app_schedule"

            hosted_url = await zernio_client.upload_video_file(video_path)
            z_res = await zernio_client.create_tiktok_post(
                account_id=target_account or "",
                caption=caption,
                media_url=hosted_url,
                publish_now=publish_now,
                scheduled_for=None if publish_now else due_utc,
                privacy_level=z_opts["privacy_level"],
                allow_comment=z_opts["allow_comment"],
                allow_duet=z_opts["allow_duet"],
                allow_stitch=z_opts["allow_stitch"],
            )
            playable_url = f"/api/renders/{job.id}/video" if job else hosted_url
            post_status = "published" if publish_now else "scheduled"
            post_mode = "app_schedule" if publish_now else "zernio_cloud"
            ext_link = z_res.get("externalLink")
            tt_vid_id = z_res.get("platformPostId")
            extra_updates["zernio_hosted_url"] = hosted_url

            if existing_post:
                post = existing_post
                post.account_id = acct_id
                post.publish_provider = "zernio"
                post.zernio_post_id = z_res.get("id")
                post.tiktok_video_id = tt_vid_id or post.tiktok_video_id
                post.external_link = ext_link or post.external_link
                post.publish_status_detail = z_res.get("status")
                post.caption = caption
                post.caption_fingerprint = fingerprint
                post.hook_style = slot.hook_style
                post.style_id = slot.style_id or post.style_id
                post.media_url = playable_url
                post.mode = post_mode
                post.scheduled_for = None if publish_now else due_utc.replace(tzinfo=None)
                post.posted_at = datetime.utcnow()
                post.status = post_status
                post.error_message = None
                post.extra_json = self._merge_extra_json(post.extra_json, extra_updates)
            else:
                post = Post(
                    account_id=acct_id,
                    product_id=slot.product_id,
                    render_id=job.id if job else None,
                    publish_provider="zernio",
                    zernio_post_id=z_res.get("id"),
                    tiktok_video_id=tt_vid_id,
                    external_link=ext_link,
                    publish_status_detail=z_res.get("status"),
                    caption=caption,
                    caption_fingerprint=fingerprint,
                    hook_style=slot.hook_style,
                    style_id=slot.style_id,
                    media_url=playable_url,
                    mode=post_mode,
                    scheduled_for=None if publish_now else due_utc.replace(tzinfo=None),
                    posted_at=datetime.utcnow(),
                    status=post_status,
                    extra_json=self._merge_extra_json(None, extra_updates),
                )
                db.add(post)
                await db.flush()

            slot.post_id = post.id
            slot.status = "published"
            await self._record_api_usage(db, acct_id, "zernio", 2)
            await db.commit()
            await db.refresh(post)

            if publish_now:
                await self.yellow_basket_adapter.handle_post_published(db, post, prod, acct_id)

            logger.info("Published slot via Zernio", slot_id=slot_id, post_id=post.id, zernio_post_id=post.zernio_post_id, account_id=acct_id)
            return post

        # Default: Buffer + MediaHost pipeline
        active_buffer, active_host, default_channel_id = await self._resolve_runtime_clients(db, account_id=acct_id)
        media_url = await active_host.upload_video(video_path, public_id=f"autopilot_{slot.id}_{fingerprint[1:-1]}")

        due_at = None
        if mode == "exact":
            now = datetime.now(timezone.utc)
            try:
                parts = slot.scheduled_time.split(":")
                hour, minute = int(parts[0]), int(parts[1])
                target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)
                due_at = target
            except Exception:
                due_at = now + timedelta(hours=2)

        fallback_channel = os.getenv("BUFFER_CHANNEL_ID", "default_channel") if acct_id == 1 else "default_channel"
        target_channel = channel_id or default_channel_id or fallback_channel
        buffer_res = await active_buffer.create_post(
            channel_id=target_channel,
            text=caption,
            media_url=media_url,
            mode=mode,
            due_at=due_at,
        )

        if existing_post:
            post = existing_post
            post.account_id = acct_id
            post.publish_provider = "buffer"
            post.buffer_post_id = buffer_res.get("id")
            post.caption = caption
            post.caption_fingerprint = fingerprint
            post.hook_style = slot.hook_style
            post.style_id = slot.style_id or post.style_id
            post.media_url = media_url
            post.mode = mode
            post.scheduled_for = due_at
            post.posted_at = datetime.utcnow()
            post.status = "scheduled"
            post.extra_json = self._merge_extra_json(post.extra_json, extra_updates)
        else:
            post = Post(
                account_id=acct_id,
                product_id=slot.product_id,
                render_id=job.id if job else None,
                publish_provider="buffer",
                buffer_post_id=buffer_res.get("id"),
                caption=caption,
                caption_fingerprint=fingerprint,
                hook_style=slot.hook_style,
                style_id=slot.style_id,
                media_url=media_url,
                mode=mode,
                scheduled_for=due_at,
                posted_at=datetime.utcnow(),
                status="scheduled",
                extra_json=self._merge_extra_json(None, extra_updates),
            )
            db.add(post)
            await db.flush()

        slot.post_id = post.id
        slot.status = "published"
        await db.commit()
        await db.refresh(post)

        del_val = await get_setting(db, "delete_after_post", account_id=acct_id)
        if del_val and del_val.lower() in ("true", "1"):
            await active_host.delete_video(media_url)
            logger.info("Deleted hosted media asset after scheduling per setting", media_url=media_url, account_id=acct_id)

        logger.info("Published slot successfully", slot_id=slot_id, post_id=post.id, buffer_id=post.buffer_post_id, account_id=acct_id)
        return post

    async def schedule_app_post(
        self,
        db: AsyncSession,
        account_id: int = 1,
        post_id: Optional[int] = None,
        render_id: Optional[int] = None,
        slot_id: Optional[int] = None,
        scheduled_for_iso: Optional[str] = None,
        publish_now: bool = False,
        caption: Optional[str] = None,
    ) -> Post:
        """
        Schedule any rendered video/post for an arbitrary date & time inside Autopilot (or post immediately via Zernio).
        """
        acct_id = int(account_id or 1)
        post: Optional[Post] = None
        if post_id:
            post = (await db.execute(select(Post).where(Post.id == post_id, Post.account_id == acct_id))).scalar_one_or_none()
            if not post:
                raise PublisherError(f"Post #{post_id} not found.")

        job: Optional[RenderJob] = None
        if render_id:
            job = (await db.execute(select(RenderJob).where(RenderJob.id == render_id, RenderJob.account_id == acct_id))).scalar_one_or_none()
        elif post and post.render_id:
            job = (await db.execute(select(RenderJob).where(RenderJob.id == post.render_id))).scalar_one_or_none()
        elif slot_id:
            job = (await db.execute(select(RenderJob).where(RenderJob.plan_slot_id == slot_id).order_by(desc(RenderJob.id)))).scalars().first()

        slot: Optional[PlanSlot] = None
        if slot_id:
            slot = (await db.execute(select(PlanSlot).where(PlanSlot.id == slot_id, PlanSlot.account_id == acct_id))).scalar_one_or_none()
        elif job and job.plan_slot_id:
            slot = await db.get(PlanSlot, job.plan_slot_id)

        product_id = (post.product_id if post else None) or (job.product_id if job else None) or (slot.product_id if slot else None)
        prod = await db.get(Product, product_id) if product_id else None
        product_name = prod.name if prod else f"Product {product_id or 'Custom'}"

        final_caption = (caption or (post.caption if post else "") or "").strip()
        fingerprint = post.caption_fingerprint if post and post.caption_fingerprint else None
        if not final_caption or not fingerprint:
            gen_cap, gen_fp, _ = CaptionService.generate_caption_with_meta(
                product_name=product_name,
                hook_text=(slot.hook_text if slot else None) or (post.hook_style if post else None) or "Viral creator find!",
                slot_id=slot.id if slot else (job.id if job else 1),
            )
            final_caption = final_caption or gen_cap
            fingerprint = fingerprint or gen_fp
        final_caption = CaptionService.strip_fingerprint_prefix(final_caption)

        sched_utc_naive: Optional[datetime] = None
        if scheduled_for_iso:
            tz = await get_account_timezone(db, acct_id)
            raw = scheduled_for_iso.strip().replace("Z", "+00:00")
            try:
                parsed = datetime.fromisoformat(raw)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=tz)
                sched_utc_naive = parsed.astimezone(timezone.utc).replace(tzinfo=None)
            except Exception as exc:
                raise PublisherError(f"Invalid scheduled_for datetime '{scheduled_for_iso}': {exc}") from exc

        if not post:
            post = Post(
                account_id=acct_id,
                product_id=product_id,
                render_id=job.id if job else None,
                publish_provider="zernio",
                caption=final_caption,
                caption_fingerprint=fingerprint,
                hook_style=slot.hook_style if slot else None,
                style_id=(job.style_id if job else None) or (slot.style_id if slot else None),
                media_url=f"/api/renders/{job.id}/video" if job else None,
                mode="app_schedule",
                scheduled_for=sched_utc_naive,
                status="scheduled_app",
                publish_status_detail="Queued in Autopilot scheduler",
                extra_json=self._merge_extra_json(None, {"provider": "zernio", "custom_scheduled": True}),
            )
            db.add(post)
            await db.flush()
        else:
            post.publish_provider = "zernio"
            post.caption = final_caption
            post.caption_fingerprint = fingerprint
            post.mode = "app_schedule"
            post.scheduled_for = sched_utc_naive
            if job and not post.render_id:
                post.render_id = job.id
            if job and not post.media_url:
                post.media_url = f"/api/renders/{job.id}/video"
            if not publish_now:
                post.status = "scheduled_app"
                post.publish_status_detail = "Queued in Autopilot scheduler"
                post.error_message = None

        if slot and not slot.post_id:
            slot.post_id = post.id

        await db.commit()
        await db.refresh(post)

        if publish_now:
            return await self.publish_scheduled_post_now(db, post.id, acct_id)
        return post

    async def publish_scheduled_post_now(self, db: AsyncSession, post_id: int, account_id: int = 1) -> Post:
        """Immediately publishes an existing Post (scheduled_app / ready_to_post / failed) via Zernio."""
        acct_id = int(account_id or 1)
        post = (await db.execute(select(Post).where(Post.id == post_id, Post.account_id == acct_id))).scalar_one_or_none()
        if not post:
            raise PublisherError(f"Post #{post_id} not found.")

        job = await db.get(RenderJob, post.render_id) if post.render_id else None
        if not job:
            slot = (await db.execute(select(PlanSlot).where(PlanSlot.post_id == post.id))).scalar_one_or_none()
            if slot:
                job = (await db.execute(select(RenderJob).where(RenderJob.plan_slot_id == slot.id).order_by(desc(RenderJob.id)))).scalars().first()
        video_path = self._ensure_video_path(job.output_path if job else None, post, f"post_{post.id}")

        prod = await db.get(Product, post.product_id) if post.product_id else None
        caption = CaptionService.strip_fingerprint_prefix(post.caption or (prod.name if prod else "Viral Affiliate Find"))

        zernio_client, target_account, z_opts = await self._resolve_zernio_runtime(db, acct_id)
        hosted_url = await zernio_client.upload_video_file(video_path)
        z_res = await zernio_client.create_tiktok_post(
            account_id=target_account or "",
            caption=caption,
            media_url=hosted_url,
            publish_now=True,
            privacy_level=z_opts["privacy_level"],
            allow_comment=z_opts["allow_comment"],
            allow_duet=z_opts["allow_duet"],
            allow_stitch=z_opts["allow_stitch"],
        )

        post.publish_provider = "zernio"
        post.zernio_post_id = z_res.get("id")
        post.tiktok_video_id = z_res.get("platformPostId") or post.tiktok_video_id
        post.external_link = z_res.get("externalLink") or post.external_link
        post.publish_status_detail = z_res.get("status") or "published"
        post.media_url = f"/api/renders/{job.id}/video" if job else hosted_url
        post.mode = "app_schedule"
        post.posted_at = datetime.utcnow()
        post.status = "published"
        post.error_message = None
        post.extra_json = self._merge_extra_json(post.extra_json, {"provider": "zernio", "zernio_hosted_url": hosted_url})

        linked_slots = (await db.execute(select(PlanSlot).where(PlanSlot.post_id == post.id))).scalars().all()
        for sl in linked_slots:
            sl.status = "published"

        await self._record_api_usage(db, acct_id, "zernio", 2)
        await db.commit()
        await db.refresh(post)

        await self.yellow_basket_adapter.handle_post_published(db, post, prod, acct_id)
        logger.info("Published scheduled post immediately via Zernio", post_id=post.id, zernio_post_id=post.zernio_post_id)
        return post

    async def publish_ready_slots_detailed(
        self,
        db: AsyncSession,
        mode: str = "queue",
        limit: int = 6,
        account_id: int = 1,
        provider_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Push rendered/ready slots using the active publisher ('buffer' or 'zernio'),
        returning both published post summaries and explicit error reasons.
        """
        from sqlalchemy import or_

        acct_id = int(account_id or 1)
        provider = (provider_override or await get_publisher_provider(db, acct_id)).strip().lower()
        stmt = (
            select(PlanSlot)
            .join(Plan, PlanSlot.plan_id == Plan.id)
            .outerjoin(Post, PlanSlot.post_id == Post.id)
            .where(
                PlanSlot.account_id == acct_id,
                PlanSlot.status.in_(["rendered", "approved"]),
                or_(PlanSlot.post_id.is_(None), Post.status == "ready_to_post"),
            )
            .order_by(Plan.date.desc(), PlanSlot.slot_index.asc())
        )

        all_candidates = (await db.execute(stmt)).scalars().all()
        slots = all_candidates[: max(1, int(limit or 6))]

        published_posts: List[Post] = []
        published_items: List[Dict[str, Any]] = []
        errors: List[str] = []

        for s in slots:
            prod = await db.get(Product, s.product_id) if s.product_id else None
            prod_name = prod.name if prod else f"Product #{s.product_id}"
            has_render = s.render_id is not None
            if not has_render:
                r_chk = (
                    await db.execute(
                        select(RenderJob)
                        .where(RenderJob.plan_slot_id == s.id, RenderJob.status == "completed")
                        .limit(1)
                    )
                ).scalar_one_or_none()
                has_render = r_chk is not None
            if not has_render and s.status != "rendered" and os.getenv("DEMO_MODE", "false").lower() not in ("true", "1"):
                continue

            try:
                p = await self.publish_slot(db, s.id, mode=mode, provider_override=provider)
                published_posts.append(p)
                published_items.append({
                    "post_id": p.id,
                    "provider": provider,
                    "buffer_post_id": p.buffer_post_id,
                    "zernio_post_id": p.zernio_post_id,
                    "slot_id": s.id,
                    "product_name": prod_name,
                    "scheduled_time": s.scheduled_time,
                    "mode": p.mode,
                })
                await asyncio.sleep(0.5)
            except Exception as e:
                err_text = f"{prod_name} (slot #{s.slot_index + 1}): {e}"
                logger.error("Failed to publish slot", slot_id=s.id, provider=provider, error=str(e))
                errors.append(err_text)

        return {
            "provider": provider,
            "published_count": len(published_posts),
            "published": published_items,
            "posts": published_posts,
            "errors": errors,
        }

    async def publish_all_rendered_slots(
        self,
        db: AsyncSession,
        mode: str = "queue",
        account_id: int = 1,
    ) -> List[Post]:
        """
        Publishes all pending slots whose status is 'rendered' or 'approved' with an output video.
        """
        res = await self.publish_ready_slots_detailed(db, mode=mode, limit=24, account_id=account_id)
        return res["posts"]

    async def regenerate_caption_for_post(
        self,
        db: AsyncSession,
        post_id: int,
        custom_cta: Optional[str] = None
    ) -> Post:
        """
        Regenerates a new unique Taglish caption and fingerprint for a Post.
        """
        stmt = select(Post).where(Post.id == post_id)
        post = (await db.execute(stmt)).scalar_one_or_none()
        if not post:
            raise PublisherError(f"Post #{post_id} not found.")

        product_name = f"Product {post.product_id}"
        if post.product_id:
            prod_stmt = select(Product).where(Product.id == post.product_id)
            prod = (await db.execute(prod_stmt)).scalar_one_or_none()
            if prod:
                product_name = prod.name

        new_caption, new_fp = CaptionService.generate_caption(
            product_name=product_name,
            hook_text=post.hook_style or "Amazing deal",
            slot_id=post.id,
            custom_cta=custom_cta,
        )

        post.caption = new_caption
        post.caption_fingerprint = new_fp
        await db.commit()
        await db.refresh(post)
        logger.info("Regenerated caption for post", post_id=post_id, fp=new_fp)
        return post
