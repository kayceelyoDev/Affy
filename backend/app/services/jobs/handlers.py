import asyncio
import json
import os
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal
from backend.app.core.timezone import get_account_timezone, now_in_tz, today_str_in_tz
from backend.app.models.models import (
    APIUsage,
    Account,
    Clip,
    Notification,
    Order,
    Plan,
    PlanSlot,
    PointEvent,
    Post,
    PostMetricDaily,
    Product,
    RenderJob,
    Upload,
    Withdrawal,
)
from backend.app.services.account_config import get_publisher_provider, get_setting
from backend.app.services.ai.gateway import AIGateway
from backend.app.services.analytics.scoring import run_product_scoring
from backend.app.services.analytics.sources import BufferMetricSource, ZernioMetricSource
from backend.app.services.catalog.service import CatalogService
from backend.app.services.feature_flags import is_feature_enabled
from backend.app.services.ingest.pipeline import IngestPipeline
from backend.app.services.ingest.product_linker import (
    backfill_order_post_links,
    link_order_to_post,
    link_order_to_product,
)
from backend.app.services.job_queue import job_queue
from backend.app.services.notifications import templates
from backend.app.services.notifications.service import create_notification, send_telegram_message
from backend.app.services.planner.service import DailyPlannerService, parse_custom_slot_times
from backend.app.services.publisher.buffer import BufferClient
from backend.app.services.publisher.service import PublisherService
from backend.app.services.scheduler import resolve_safe_mode_settings
from backend.app.services.storage.sync import storage_sync_service
from backend.app.services.vault import vault_service


def _as_naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize an aware or naive UTC datetime into a naive UTC datetime for safe SQLite comparison."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _parse_slot_local_dt(date_str: str, hhmm: Optional[str], tz: Any) -> Optional[datetime]:
    """Parse YYYY-MM-DD + HH:MM into a timezone-aware local datetime."""
    if not date_str or not hhmm:
        return None
    try:
        y, mo, d = (int(part) for part in date_str.strip().split("-", 2))
        hh_str, mm_str = hhmm.strip().split(":", 1)
        return datetime(y, mo, d, int(hh_str), int(mm_str), 0, tzinfo=tz)
    except Exception:
        return None


async def _should_notify(settings_dict: Dict[str, Any], default: bool = False) -> bool:
    return bool(settings_dict.get("notify_telegram", default))


def _get_account_id(job_settings: Dict[str, Any]) -> int:
    return int((job_settings or {}).get("_account_id", 1) or 1)


async def _account_label(db: AsyncSession, acct_id: int) -> str:
    acct = await db.get(Account, int(acct_id or 1))
    if not acct:
        return f"Account #{acct_id}"
    handle = (acct.handle or "").strip()
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"
    return f"{acct.name} ({handle})" if handle else acct.name


async def _get_currency(db: AsyncSession, acct_id: int) -> str:
    val = await get_setting(db, "CURRENCY", account_id=acct_id)
    return (val or "PHP").strip().upper() or "PHP"


async def _get_low_clip_products(
    db: AsyncSession,
    acct_id: int,
    min_clips: int = 4,
) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(Product.id, Product.name, func.count(Clip.id))
            .outerjoin(
                Clip,
                and_(
                    Clip.product_id == Product.id,
                    Clip.account_id == acct_id,
                    Clip.status == "usable",
                ),
            )
            .where(Product.account_id == acct_id, Product.active == True)
            .group_by(Product.id, Product.name)
            .having(func.count(Clip.id) < min_clips)
            .order_by(func.count(Clip.id).asc(), Product.name.asc())
        )
    ).all()
    return [
        {"id": int(pid), "name": pname, "usable_clips": int(cnt or 0)}
        for pid, pname, cnt in rows
    ]


async def handle_nightly_orders_sync(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Reconcile unlinked orders to products/posts, process any inbox files, and refresh SalesDaily."""
    acct_id = _get_account_id(job_settings)
    reconciled_products = 0
    reconciled_posts = 0
    processed_pending_uploads = 0

    async with AsyncSessionLocal() as db:
        # 1. Process any pending uploads first
        pending_ids = list(
            (await db.execute(select(Upload.id).where(Upload.account_id == acct_id, Upload.status == "pending"))).scalars().all()
        )
        if pending_ids:
            gw = await AIGateway.from_db(db, account_id=acct_id)
            pipeline = IngestPipeline(gw, CatalogService(), account_id=acct_id)
            res = await pipeline.process_batch_uploads(db, pending_ids)
            processed_pending_uploads = res.get("processed_uploads", 0)
            await job_queue.log(
                run_id,
                f"Processed {processed_pending_uploads} queued uploads (orders upserted: {res.get('orders_upserted', 0)}).",
            )

        # 2. Link orders missing product_id, matched_post_id, or attribution_method
        backfill_stats = await backfill_order_post_links(db, account_id=acct_id)
        reconciled_products = backfill_stats["reconciled_products"]
        reconciled_posts = backfill_stats["reconciled_posts"]

        # 3. Rebuild SalesDaily for last lookback_days
        tz = await get_account_timezone(db, acct_id)
        now_local = now_in_tz(tz)
        lookback = max(1, int(job_settings.get("lookback_days", 14) or 14))
        lookback_start = (now_local.date() - timedelta(days=lookback - 1)).strftime("%Y-%m-%d")
        pipeline_helper = IngestPipeline(AIGateway(fake_provider=True), CatalogService(), account_id=acct_id)
        distinct_dates = list(
            (
                await db.execute(
                    select(Order.order_date)
                    .where(
                        Order.account_id == acct_id,
                        Order.order_date.is_not(None),
                        Order.order_date >= lookback_start,
                    )
                    .distinct()
                    .order_by(Order.order_date.desc())
                    .limit(max(lookback, 30))
                )
            )
            .scalars()
            .all()
        )
        for d in distinct_dates:
            await pipeline_helper._update_sales_daily(db, d, account_id=acct_id)

        await db.commit()

        summary_msg = (
            f"Orders sync finished: {processed_pending_uploads} upload(s) processed, "
            f"{reconciled_products} product links added, {reconciled_posts} post attribution links added, "
            f"{len(distinct_dates)} date buckets reconciled."
        )
        await job_queue.log(run_id, summary_msg)

        if await _should_notify(job_settings, default=True):
            await create_notification(
                db,
                title="Nightly Orders Sync Complete",
                message=summary_msg,
                level="success",
                category="schedule",
                link="/orders",
                send_telegram=True,
                telegram_text=f"📦 <b>Nightly Orders Sync</b>\n{summary_msg}",
                account_id=acct_id,
            )
            await db.commit()

    return {
        "processed_pending_uploads": processed_pending_uploads,
        "reconciled_products": reconciled_products,
        "reconciled_posts": reconciled_posts,
    }


async def handle_nightly_reminder(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Send end-of-day GMV, commission pulse, and pending slot reminder via Notification + Telegram."""
    acct_id = _get_account_id(job_settings)

    async with AsyncSessionLocal() as db:
        tz = await get_account_timezone(db, acct_id)
        tz_name = tz.key
        now_local = now_in_tz(tz)
        today_str = now_local.strftime("%Y-%m-%d")
        start_7d_str = (now_local.date() - timedelta(days=6)).strftime("%Y-%m-%d")
        account_label = await _account_label(db, acct_id)
        currency = await _get_currency(db, acct_id)

        row_today = (
            await db.execute(
                select(
                    func.count(Order.id),
                    func.coalesce(func.sum(Order.gmv), 0.0),
                    func.coalesce(func.sum(Order.actual_commission), 0.0),
                    func.coalesce(func.sum(Order.est_commission), 0.0),
                ).where(
                    Order.account_id == acct_id,
                    Order.order_date == today_str,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
            )
        ).one()

        row_7d = (
            await db.execute(
                select(
                    func.count(Order.id),
                    func.coalesce(func.sum(Order.gmv), 0.0),
                    func.coalesce(
                        func.sum(func.coalesce(Order.actual_commission, Order.est_commission, 0.0)),
                        0.0,
                    ),
                ).where(
                    Order.account_id == acct_id,
                    Order.order_date >= start_7d_str,
                    Order.order_date <= today_str,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
            )
        ).one()

        views_today = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(PostMetricDaily.views), 0)).where(
                        PostMetricDaily.account_id == acct_id,
                        PostMetricDaily.date == today_str,
                    )
                )
            ).scalar()
            or 0
        )

        top_prod_row = (
            await db.execute(
                select(Product.name, func.coalesce(func.sum(Order.gmv), 0.0).label("gmv_sum"))
                .join(Product, Order.product_id == Product.id)
                .where(
                    Order.account_id == acct_id,
                    Order.order_date == today_str,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
                .group_by(Product.id, Product.name)
                .order_by(func.coalesce(func.sum(Order.gmv), 0.0).desc())
                .limit(1)
            )
        ).first()
        top_product = top_prod_row[0] if top_prod_row else None

        pending_slots = 0
        if job_settings.get("include_pending_slots", True):
            plan = (
                await db.execute(select(Plan).where(Plan.account_id == acct_id, Plan.date == today_str))
            ).scalar_one_or_none()
            if plan:
                pending_slots = (
                    await db.execute(
                        select(func.count(PlanSlot.id)).where(
                            PlanSlot.plan_id == plan.id, PlanSlot.status == "pending"
                        )
                    )
                ).scalar() or 0

        withdrawn_7d: Optional[float] = None
        if await is_feature_enabled(db, "feature_withdrawal_tracker", acct_id):
            withdrawn_7d = float(
                (
                    await db.execute(
                        select(func.coalesce(func.sum(Withdrawal.amount), 0.0)).where(
                            Withdrawal.account_id == acct_id,
                            Withdrawal.withdrawal_date >= start_7d_str,
                            Withdrawal.withdrawal_date <= today_str,
                            Withdrawal.status != "cancelled",
                        )
                    )
                ).scalar()
                or 0.0
            )

        orders_today = int(row_today[0] or 0)
        gmv_today = float(row_today[1] or 0.0)
        est_comm_today = float(row_today[3] or 0.0)
        orders_7d = int(row_7d[0] or 0)
        gmv_7d = float(row_7d[1] or 0.0)
        est_comm_7d = float(row_7d[2] or 0.0)

        text_plain = (
            f"Today ({today_str}): {orders_today} orders, {currency} {gmv_today:,.2f} GMV, "
            f"{currency} {est_comm_today:,.2f} Est. Comm, {views_today:,} views. "
            f"Last 7d: {orders_7d} orders, {currency} {gmv_7d:,.2f} GMV, {currency} {est_comm_7d:,.2f} Comm."
        )
        tg_msg = templates.format_nightly_recap(
            account_label=account_label,
            tz_label=tz_name,
            today_str=today_str,
            orders_today=orders_today,
            gmv_today=gmv_today,
            est_comm_today=est_comm_today,
            orders_7d=orders_7d,
            gmv_7d=gmv_7d,
            est_comm_7d=est_comm_7d,
            views_today=views_today,
            top_product=top_product,
            pending_slots=int(pending_slots),
            withdrawn_7d=withdrawn_7d,
            currency=currency,
        )
        await job_queue.log(run_id, text_plain)

        await create_notification(
            db,
            title="Nightly Sales Pulse",
            message=text_plain,
            level="info",
            category="reminder",
            link="/analytics",
            send_telegram=await _should_notify(job_settings, default=True),
            telegram_text=tg_msg,
            account_id=acct_id,
        )
        await db.commit()

    return {"today_orders": orders_today, "today_gmv": gmv_today, "views_today": views_today}


async def handle_upload_reminder_daily(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """23:55 daily reminder to drop today's TikTok affiliate order screenshots if none uploaded today."""
    acct_id = _get_account_id(job_settings)

    async with AsyncSessionLocal() as db:
        tz = await get_account_timezone(db, acct_id)
        tz_name = tz.key
        now_local = now_in_tz(tz)
        today_str = now_local.strftime("%Y-%m-%d")
        today_start_utc = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(
            timezone.utc
        ).replace(tzinfo=None)
        account_label = await _account_label(db, acct_id)

        recent_count = (
            await db.execute(
                select(func.count(Upload.id)).where(
                    Upload.account_id == acct_id,
                    Upload.created_at >= today_start_utc,
                    Upload.file_type.in_(["image_orders", "spreadsheet_orders", "spreadsheet_sales"]),
                    Upload.status.in_(["completed", "review_required", "processing"]),
                )
            )
        ).scalar() or 0

        if recent_count > 0 and not job_settings.get("always_remind", False):
            if job_settings.get("_manual_trigger"):
                msg = f"Daily Check-In ({account_label}): {recent_count} upload(s) already recorded today ({today_str})."
                tg_msg = templates.format_upload_reminder(
                    account_label=account_label,
                    acct_id=acct_id,
                    tz_label=tz_name,
                    kind="daily",
                    already_uploaded=True,
                    upload_count=int(recent_count),
                    period_label=today_str,
                )
                tg_msg += f"\n💡 Switch Telegram workspace: <code>/account {acct_id}</code>"
                await job_queue.log(run_id, msg)
                await create_notification(
                    db,
                    title="Daily Screenshot Check-In (OK)",
                    message=msg,
                    level="success",
                    category="reminder",
                    link="/upload",
                    send_telegram=await _should_notify(job_settings, default=True),
                    telegram_text=tg_msg,
                    account_id=acct_id,
                )
                await db.commit()
                return {"reminded": True, "uploads_today": int(recent_count)}
            msg = f"Daily upload already recorded today ({recent_count} file(s)); reminder skipped."
            await job_queue.log(run_id, msg)
            return {"reminded": False, "uploads_today": int(recent_count)}

        msg = (
            f"Daily Check-In ({account_label}, {today_str}): No TikTok order screenshots uploaded today. "
            f"Drop screenshots in Telegram (/account {acct_id}) or Data Upload."
        )
        tg_msg = templates.format_upload_reminder(
            account_label=account_label,
            acct_id=acct_id,
            tz_label=tz_name,
            kind="daily",
            already_uploaded=False,
            upload_count=0,
            period_label=today_str,
        )
        tg_msg += f"\n💡 Switch Telegram workspace: <code>/account {acct_id}</code>"
        await job_queue.log(run_id, msg)
        await create_notification(
            db,
            title="Daily Screenshot Upload Reminder",
            message=msg,
            level="warn",
            category="reminder",
            link="/upload",
            send_telegram=await _should_notify(job_settings, default=True),
            telegram_text=tg_msg,
            account_id=acct_id,
        )
        await db.commit()
        return {"reminded": True, "uploads_today": 0}


async def handle_upload_reminder_weekly_xlsx(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Monday reminder to export & upload previous week's TikTok Affiliate Orders XLSX report."""
    acct_id = _get_account_id(job_settings)

    async with AsyncSessionLocal() as db:
        tz = await get_account_timezone(db, acct_id)
        tz_name = tz.key
        now_local = now_in_tz(tz)
        window_start_utc = (now_local - timedelta(hours=12)).astimezone(timezone.utc).replace(tzinfo=None)
        last_mon = now_local.date() - timedelta(days=now_local.weekday() + 7)
        last_sun = last_mon + timedelta(days=6)
        week_range = f"{last_mon.strftime('%Y-%m-%d')} to {last_sun.strftime('%Y-%m-%d')}"
        account_label = await _account_label(db, acct_id)

        xlsx_count = (
            await db.execute(
                select(func.count(Upload.id)).where(
                    Upload.account_id == acct_id,
                    Upload.created_at >= window_start_utc,
                    Upload.file_type == "spreadsheet_orders",
                    Upload.status == "completed",
                )
            )
        ).scalar() or 0

        if xlsx_count > 0 and not job_settings.get("always_remind", False):
            if job_settings.get("_manual_trigger"):
                msg = f"Weekly XLSX Check-In ({account_label}, {week_range}): {xlsx_count} XLSX report(s) uploaded in the last 12 hours."
                tg_msg = templates.format_upload_reminder(
                    account_label=account_label,
                    acct_id=acct_id,
                    tz_label=tz_name,
                    kind="weekly_xlsx",
                    already_uploaded=True,
                    upload_count=int(xlsx_count),
                    period_label=week_range,
                )
                tg_msg += f"\n💡 Switch Telegram workspace: <code>/account {acct_id}</code>"
                await job_queue.log(run_id, msg)
                await create_notification(
                    db,
                    title="Weekly XLSX Export Check-In (OK)",
                    message=msg,
                    level="success",
                    category="reminder",
                    link="/upload",
                    send_telegram=await _should_notify(job_settings, default=True),
                    telegram_text=tg_msg,
                    account_id=acct_id,
                )
                await db.commit()
                return {"reminded": True, "recent_xlsx": int(xlsx_count)}
            msg = f"Weekly XLSX export already uploaded in the last 12 hours ({xlsx_count} file(s))."
            await job_queue.log(run_id, msg)
            return {"reminded": False, "recent_xlsx": int(xlsx_count)}

        msg = (
            f"Weekly Report Due ({account_label}, {week_range}): Export last week's Affiliate Orders (.xlsx) from "
            f"TikTok Shop Creator Center and drop it in Telegram (/account {acct_id}) or Data Upload."
        )
        tg_msg = templates.format_upload_reminder(
            account_label=account_label,
            acct_id=acct_id,
            tz_label=tz_name,
            kind="weekly_xlsx",
            already_uploaded=False,
            upload_count=0,
            period_label=week_range,
        )
        tg_msg += f"\n💡 Switch Telegram workspace: <code>/account {acct_id}</code>"
        await job_queue.log(run_id, msg)
        await create_notification(
            db,
            title="Monday Weekly XLSX Sales Export Due",
            message=msg,
            level="warn",
            category="reminder",
            link="/upload",
            send_telegram=await _should_notify(job_settings, default=True),
            telegram_text=tg_msg,
            account_id=acct_id,
        )
        await db.commit()
        return {"reminded": True, "recent_xlsx": 0}


async def handle_ingest_check(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Scan inbox directory and pending DB uploads and process batches."""
    acct_id = _get_account_id(job_settings)
    inbox_dir = Path(settings.DATA_DIR) / ("inbox" if acct_id == 1 else f"accounts/{acct_id}/inbox")
    inbox_dir.mkdir(parents=True, exist_ok=True)
    batch_limit = int(job_settings.get("batch_limit", 50) or 50)

    async with AsyncSessionLocal() as db:
        gw = await AIGateway.from_db(db, account_id=acct_id)
        pipeline = IngestPipeline(gw, CatalogService(), account_id=acct_id)

        ingested_from_inbox = 0
        for p in sorted(inbox_dir.iterdir()):
            if not p.is_file() or p.name.startswith("."):
                continue
            try:
                content = p.read_bytes()
                if not content:
                    continue
                rec, is_new = await pipeline.ingest_file(
                    db,
                    p.name,
                    content,
                    source_channel="inbox",
                    account_id=acct_id,
                )
                if is_new or rec.status == "pending":
                    ingested_from_inbox += 1
                processed_dir = inbox_dir / ".processed"
                processed_dir.mkdir(exist_ok=True)
                shutil.move(str(p), str(processed_dir / p.name))
            except Exception as exc:
                await job_queue.log(run_id, f"Inbox file '{p.name}' skipped: {exc}", level="WARN")

        # Recover any stale in-flight uploads whose worker crashed before completion (>15 min old)
        stale_cutoff = datetime.utcnow() - timedelta(minutes=15)
        stale_uploads = (
            await db.execute(
                select(Upload).where(
                    Upload.account_id == acct_id,
                    Upload.status.in_(["claimed", "processing"]),
                    Upload.completed_at.is_(None),
                    Upload.created_at < stale_cutoff,
                )
            )
        ).scalars().all()
        for su in stale_uploads:
            su.status = "pending"
        if stale_uploads:
            await db.commit()

        # Grace window for web/telegram uploads so sequential batch downloads finish without a race
        from sqlalchemy import or_

        recent_cutoff = datetime.utcnow() - timedelta(seconds=30)
        pending_ids = list(
            (
                await db.execute(
                    select(Upload.id)
                    .where(
                        Upload.account_id == acct_id,
                        Upload.status == "pending",
                        or_(
                            Upload.source_channel == "inbox",
                            Upload.created_at <= recent_cutoff,
                        ),
                    )
                    .limit(batch_limit)
                )
            )
            .scalars()
            .all()
        )
        summary = await pipeline.process_batch_uploads(db, pending_ids)

        msg = (
            f"Ingest check completed: {ingested_from_inbox} file(s) pulled from inbox, "
            f"{summary.get('processed_uploads', 0)} upload(s) processed, "
            f"{summary.get('orders_upserted', 0)} orders reconciled."
        )
        await job_queue.log(run_id, msg)

        if summary.get("orders_upserted", 0) > 0 and await _should_notify(job_settings, default=False):
            await create_notification(
                db,
                title="Ingest Check Imported Orders",
                message=msg,
                level="success",
                category="ingest",
                link="/upload",
                send_telegram=True,
                account_id=acct_id,
            )
            await db.commit()

        return summary


async def handle_daily_planner(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Refresh fresh metrics/attribution/points, then generate today's 6-slot points-based plan."""
    from backend.app.services.analytics.points import evaluate_post_points

    acct_id = _get_account_id(job_settings)

    # Best-effort lightweight metrics sync if stale (> 2h) and Buffer or Zernio token is configured
    try:
        async with AsyncSessionLocal() as db:
            buf_tok = await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=acct_id)
            zer_tok = await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=acct_id)
            if (buf_tok and buf_tok.strip()) or (zer_tok and zer_tok.strip()):
                latest_upd = (
                    await db.execute(
                        select(func.max(Post.metrics_updated_at)).where(Post.account_id == acct_id)
                    )
                ).scalar_one_or_none()
                cutoff_2h = datetime.utcnow() - timedelta(hours=2)
                latest_upd_naive = _as_naive_utc(latest_upd)
                if latest_upd_naive is None or latest_upd_naive < cutoff_2h:
                    await handle_metrics_sync(run_id, {"_account_id": acct_id, "lookback_days": 14, "notify_telegram": False})
    except Exception as exc:
        await job_queue.log(run_id, f"Pre-planner metrics refresh skipped ({exc})", level="WARN")

    async with AsyncSessionLocal() as db:
        tz = await get_account_timezone(db, acct_id)
        tz_name = tz.key
        today_str = today_str_in_tz(tz)
        account_label = await _account_label(db, acct_id)

        try:
            await backfill_order_post_links(db, account_id=acct_id)
            await db.commit()
            eval_summary = await evaluate_post_points(db, account_id=acct_id)
            await job_queue.log(
                run_id,
                f"Points evaluated before planning: {eval_summary.get('matured_posts', 0)} matured post(s), "
                f"{eval_summary.get('events_upserted', 0)} event(s) updated.",
            )
        except Exception as exc:
            await job_queue.log(run_id, f"Pre-planner points eval warning ({exc})", level="WARN")

        slots_setting = await get_setting(db, "PLANNER_SLOTS_PER_DAY", account_id=acct_id)
        custom_times_raw = await get_setting(db, "PLANNER_SLOT_TIMES", account_id=acct_id)
        disc_setting = await get_setting(db, "PLANNER_DISCOVERY_MIN", account_id=acct_id)
        slots_count = (
            int(float(slots_setting))
            if slots_setting
            else (None if parse_custom_slot_times(custom_times_raw) else int(job_settings.get("slots_per_day", 6) or 6))
        )
        discovery_slots = (
            int(float(disc_setting))
            if disc_setting is not None
            else int(job_settings.get("discovery_slots", 2) if job_settings.get("discovery_slots") is not None else 2)
        )
        avoid_consecutive = bool(job_settings.get("avoid_consecutive_days", True))
        auto_approve = bool(job_settings.get("auto_approve", True))

        planner = DailyPlannerService()
        res = await planner.generate_daily_plan(
            db,
            date_str=today_str,
            auto_approve=auto_approve,
            slots_per_day=slots_count,
            discovery_slots=discovery_slots,
            avoid_consecutive_days=avoid_consecutive,
            account_id=acct_id,
        )
        slots = res.get("slots") or []
        disc_note = res.get("discovery_reason") or ""

        low_clip_names: Optional[List[str]] = None
        if await is_feature_enabled(db, "feature_low_clip_alerts", acct_id):
            low_clips = await _get_low_clip_products(db, acct_id, min_clips=4)
            if low_clips:
                low_clip_names = [p["name"] for p in low_clips]

        await job_queue.log(
            run_id,
            f"Daily plan ready for {today_str}: {res.get('slots_count', 0)} slots (status={res.get('status')}).",
        )
        if await _should_notify(job_settings, default=True):
            tg_msg = templates.format_daily_plan_ready(
                account_label=account_label,
                tz_label=tz_name,
                date_str=today_str,
                slots=slots,
                discovery_reason=disc_note,
                low_clip_products=low_clip_names,
            )
            await create_notification(
                db,
                title=f"Today's Plan Ready ({today_str})",
                message=f"{res.get('slots_count', 0)} slots planned (status: {res.get('status', 'approved')}). Next step: auto-render videos.",
                level="info",
                category="schedule",
                link="/planner",
                send_telegram=True,
                telegram_text=tg_msg,
                account_id=acct_id,
            )
            await db.commit()
        return res


async def handle_video_render_pipeline(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Queue FFmpeg render jobs for today's planned PlanSlots; worker notifies once renders finish."""
    from backend.app.api.renders import AutoEditRequest, trigger_auto_edit

    acct_id = _get_account_id(job_settings)
    max_renders = min(15, max(1, int(job_settings.get("max_renders_per_run", 15) or 15)))
    style_override = job_settings.get("default_style_id")
    auto_approve_drafts = bool(job_settings.get("auto_approve_draft_slots", True))
    queued_total: List[int] = []
    already_rendered_items: List[Dict[str, Any]] = []

    async with AsyncSessionLocal() as db:
        tz = await get_account_timezone(db, acct_id)
        today_str = today_str_in_tz(tz)

        plan = (
            await db.execute(select(Plan).where(Plan.account_id == acct_id, Plan.date == today_str))
        ).scalar_one_or_none()
        if not plan:
            await job_queue.log(run_id, f"No plan found for {today_str}; run Daily Planner first.")
            return {"queued": 0}

        # Heal orphaned published slots (e.g., stale post references)
        all_plan_slots = (
            await db.execute(
                select(PlanSlot).where(PlanSlot.plan_id == plan.id).order_by(PlanSlot.slot_index.asc())
            )
        ).scalars().all()
        healed = False
        for sl in all_plan_slots:
            if sl.status in ("posted", "published"):
                linked_post = await db.get(Post, sl.post_id) if sl.post_id else None
                if linked_post is None:
                    sl.post_id = None
                    sl.status = "rendered" if sl.render_id else "approved"
                    healed = True
        if healed:
            await db.commit()

        # Legacy schedule rows often store max_renders_per_run=6; allow custom plans up to 15 slots
        if len(all_plan_slots) > max_renders and max_renders <= 6:
            max_renders = min(15, len(all_plan_slots))

        if auto_approve_drafts:
            draft_slots = (
                await db.execute(
                    select(PlanSlot).where(PlanSlot.plan_id == plan.id, PlanSlot.status == "pending")
                )
            ).scalars().all()
            if draft_slots:
                for ds in draft_slots:
                    ds.status = "approved"
                plan.status = "approved"
                await db.commit()

        slots = (
            await db.execute(
                select(PlanSlot)
                .where(PlanSlot.plan_id == plan.id, PlanSlot.status.in_(["approved", "rendered"]))
                .order_by(PlanSlot.slot_index.asc())
                .limit(max_renders)
            )
        ).scalars().all()

        if not slots:
            await job_queue.log(run_id, f"No approved slots found to render for {today_str}.")
            return {"queued": 0}

        is_manual = bool(job_settings.get("_manual_trigger"))
        safe_mode, grace_minutes, _ = await resolve_safe_mode_settings(db, acct_id, job_settings)
        window_start = now_in_tz(tz) - timedelta(minutes=grace_minutes, seconds=30)
        skipped_missed = 0

        for slot in slots:
            if safe_mode and not is_manual:
                slot_dt = _parse_slot_local_dt(today_str, slot.scheduled_time, tz)
                if slot_dt is not None and slot_dt < window_start:
                    skipped_missed += 1
                    continue
            if slot.status == "rendered" and slot.render_id:
                prod = await db.get(Product, slot.product_id) if slot.product_id else None
                rjob = await db.get(RenderJob, slot.render_id)
                already_rendered_items.append({
                    "product_name": prod.name if prod else f"Slot #{slot.slot_index + 1}",
                    "style_id": (rjob.style_id if rjob else slot.style_id) or "default",
                    "duration": rjob.duration if rjob else None,
                    "scheduled_time": slot.scheduled_time,
                })
                continue
            try:
                res = await trigger_auto_edit(
                    req=AutoEditRequest(
                        slot_id=slot.id,
                        style_id=style_override if style_override and style_override != "default" else None,
                    ),
                    db=db,
                    account_id=acct_id,
                )
                for jid in res.get("queued_job_ids", []):
                    queued_total.append(jid)
            except Exception as exc:
                await job_queue.log(run_id, f"Slot #{slot.id} render queue skipped: {exc}", level="WARN")

        if skipped_missed:
            await job_queue.log(
                run_id,
                f"Safe Mode skipped rendering {skipped_missed} already-passed slot(s) for {today_str} (buffer: {grace_minutes}m).",
            )
        if queued_total:
            msg = (
                f"Queued {len(queued_total)} video render job(s) for {today_str}. "
                "You will receive a review message once all renders finish."
            )
            await job_queue.log(run_id, msg)
        elif already_rendered_items:
            msg = f"All {len(already_rendered_items)} planned video(s) for {today_str} are already rendered and ready to review."
            await job_queue.log(run_id, msg)
            if await _should_notify(job_settings, default=True):
                account_label = await _account_label(db, acct_id)
                provider = await get_publisher_provider(db, acct_id)
                dispatch_mode = (await get_setting(db, "ZERNIO_DISPATCH_MODE", account_id=acct_id) or "app_schedule").strip().lower()
                tg_text = templates.format_render_batch_complete(
                    account_label=account_label,
                    date_str=today_str,
                    rendered=already_rendered_items,
                    failed=[],
                    provider=provider,
                    dispatch_mode=dispatch_mode,
                )
                await create_notification(
                    db,
                    title=f"Videos Ready for Review ({today_str})",
                    message=msg,
                    level="success",
                    category="schedule",
                    link="/videos",
                    send_telegram=True,
                    telegram_text=tg_text,
                    account_id=acct_id,
                )
                await db.commit()
    return {"queued": len(queued_total), "job_ids": queued_total, "already_rendered": len(already_rendered_items)}


async def handle_buffer_poster_sync(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Upload rendered videos to Buffer Queue OR queue/publish them for Zernio depending on account provider."""
    acct_id = _get_account_id(job_settings)
    mode = str(job_settings.get("publish_mode", "queue") or "queue")
    batch_limit = int(job_settings.get("batch_limit", 15) or 15)
    is_manual = bool(job_settings.get("_manual_trigger"))

    async with AsyncSessionLocal() as db:
        paused_val = await get_setting(db, "posting_paused", account_id=acct_id)
        if paused_val and str(paused_val).lower() == "true":
            msg = "Automated publishing is PAUSED (posting_paused=true); skipped publisher sync."
            await job_queue.log(run_id, msg)
            return {"paused": True, "published_count": 0}

        provider = await get_publisher_provider(db, acct_id)
        publisher = PublisherService()
        should_notify = await _should_notify(job_settings, default=True)
        account_label = await _account_label(db, acct_id)

        if provider == "zernio":
            dispatch_mode = (await get_setting(db, "ZERNIO_DISPATCH_MODE", account_id=acct_id) or "app_schedule").strip().lower()
            if dispatch_mode == "zernio_cloud" or is_manual:
                res = await publisher.publish_ready_slots_detailed(
                    db,
                    mode="exact" if dispatch_mode == "zernio_cloud" else "now",
                    limit=batch_limit,
                    account_id=acct_id,
                    provider_override="zernio",
                )
                pub_count = res.get("published_count", 0)
                published_items = res.get("published") or []
                errors = res.get("errors") or []
                msg = f"Zernio sync processed {pub_count} video(s) ({dispatch_mode})."
                if errors:
                    msg += f" {len(errors)} failed: {'; '.join(errors[:2])}"
                await job_queue.log(run_id, msg, level="WARN" if errors else "INFO")
                if should_notify and (pub_count > 0 or errors or is_manual):
                    tg_text = templates.format_batch_publish_summary(
                        account_label=account_label,
                        provider="zernio",
                        published_items=published_items,
                        errors=errors,
                        dispatch_mode=dispatch_mode,
                    )
                    await create_notification(
                        db,
                        title="Zernio Publish Update" if not errors else "Zernio Publish Warning",
                        message=msg,
                        level="warn" if errors else ("success" if pub_count > 0 else "info"),
                        category="schedule",
                        link="/videos",
                        send_telegram=True,
                        telegram_text=tg_text,
                        account_id=acct_id,
                    )
                    await db.commit()
                return {
                    "provider": "zernio",
                    "published_count": pub_count,
                    "post_ids": [p["post_id"] for p in published_items],
                    "errors": errors,
                }

            # app_schedule batch: queue today's rendered slots in Autopilot scheduler for exact-time dispatch
            from sqlalchemy import or_
            tz = await get_account_timezone(db, acct_id)
            today_str = today_str_in_tz(tz)
            cand_filters = [
                PlanSlot.account_id == acct_id,
                PlanSlot.status.in_(["rendered", "approved"]),
                or_(PlanSlot.post_id.is_(None), Post.status == "ready_to_post"),
            ]
            if not is_manual:
                cand_filters.append(Plan.date >= today_str)
            candidates = (
                await db.execute(
                    select(PlanSlot, Plan.date)
                    .join(Plan, PlanSlot.plan_id == Plan.id)
                    .outerjoin(Post, PlanSlot.post_id == Post.id)
                    .where(*cand_filters)
                    .order_by(Plan.date.desc(), PlanSlot.slot_index.asc())
                    .limit(batch_limit)
                )
            ).all()
            queued_ids: List[int] = []
            queued_items: List[Dict[str, Any]] = []
            errors: List[str] = []
            safe_mode, grace_minutes, _ = await resolve_safe_mode_settings(db, acct_id, job_settings)
            missed_cutoff_utc = datetime.utcnow() - timedelta(minutes=grace_minutes, seconds=30)
            skipped_missed_queue = 0
            for sl, p_date in candidates:
                has_render = sl.render_id is not None or (
                    await db.execute(select(RenderJob.id).where(RenderJob.plan_slot_id == sl.id, RenderJob.status == "completed").limit(1))
                ).scalar_one_or_none() is not None
                if not has_render and sl.status != "rendered":
                    continue
                try:
                    due_utc = publisher._compute_slot_utc_datetime(p_date, sl.scheduled_time, tz=tz)
                    due_utc_naive = _as_naive_utc(due_utc)
                    if safe_mode and not is_manual and due_utc_naive is not None and due_utc_naive < missed_cutoff_utc:
                        skipped_missed_queue += 1
                        continue
                    p = await publisher.schedule_app_post(
                        db,
                        account_id=acct_id,
                        post_id=sl.post_id,
                        render_id=sl.render_id,
                        slot_id=sl.id,
                        scheduled_for_iso=due_utc.isoformat(),
                        publish_now=False,
                    )
                    queued_ids.append(p.id)
                    prod = await db.get(Product, sl.product_id) if sl.product_id else None
                    queued_items.append({
                        "post_id": p.id,
                        "product_name": prod.name if prod else f"Slot #{sl.slot_index + 1}",
                        "scheduled_time": sl.scheduled_time,
                    })
                except Exception as exc:
                    errors.append(f"Slot #{sl.id}: {exc}")

            msg = f"Queued {len(queued_ids)} video(s) in Autopilot In-App Schedule for Zernio dispatch."
            if skipped_missed_queue:
                msg += f" Skipped {skipped_missed_queue} expired slot(s) (Safe Mode {grace_minutes}m buffer)."
            if errors:
                msg += f" {len(errors)} failed: {'; '.join(errors[:2])}"
            await job_queue.log(run_id, msg, level="WARN" if errors else "INFO")
            if should_notify and (queued_ids or errors or is_manual):
                tg_text = templates.format_batch_publish_summary(
                    account_label=account_label,
                    provider="zernio",
                    published_items=queued_items,
                    errors=errors,
                    dispatch_mode=dispatch_mode,
                )
                await create_notification(
                    db,
                    title="Zernio In-App Schedule Queued" if not errors else "Zernio Schedule Warning",
                    message=msg,
                    level="warn" if errors else ("success" if queued_ids else "info"),
                    category="schedule",
                    link="/posts",
                    send_telegram=True,
                    telegram_text=tg_text,
                    account_id=acct_id,
                )
                await db.commit()
            return {"provider": "zernio", "queued_count": len(queued_ids), "post_ids": queued_ids, "published_count": 0, "errors": errors}

        res = await publisher.publish_ready_slots_detailed(
            db,
            mode=mode,
            limit=batch_limit,
            account_id=acct_id,
            provider_override="buffer",
        )
        pub_count = res.get("published_count", 0)
        published_items = res.get("published") or []
        errors = res.get("errors") or []
        payload = {
            "provider": "buffer",
            "published_count": pub_count,
            "post_ids": [p["post_id"] for p in published_items],
            "published": published_items,
            "errors": errors,
        }

        if pub_count > 0:
            msg = f"Uploaded {pub_count} video(s) to Buffer ({mode} mode). Buffer will handle the posting schedule."
            if errors:
                msg += f" {len(errors)} skipped/failed: {'; '.join(errors[:2])}"
            notif_level = "warn" if errors else "success"
        elif errors:
            msg = f"Buffer upload failed ({len(errors)} error(s)): {'; '.join(errors[:3])}"
            notif_level = "error"
        else:
            msg = "Buffer upload ran: 0 new rendered videos waiting in queue."
            notif_level = "info"

        await job_queue.log(run_id, msg, level="WARN" if errors else "INFO")

        if should_notify and (pub_count > 0 or errors or is_manual):
            tg_text = templates.format_batch_publish_summary(
                account_label=account_label,
                provider="buffer",
                published_items=published_items,
                errors=errors,
            )
            await create_notification(
                db,
                title="Buffer Queue Upload Update" if not errors else "Buffer Upload Warning",
                message=msg,
                level=notif_level,
                category="schedule",
                link="/videos",
                send_telegram=True,
                telegram_text=tg_text,
                account_id=acct_id,
            )
            await db.commit()
        return payload


async def handle_app_slot_dispatcher(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """
    In-App Zernio Auto-Post Dispatcher (runs every 2 min):
    Dispatches due scheduled_app Posts and due today's rendered PlanSlots via Zernio (publishNow=True).
    Clean no-op for accounts using Buffer.
    """
    acct_id = _get_account_id(job_settings)
    max_per_tick = max(1, int(job_settings.get("max_posts_per_tick", 3) or 3))
    daily_cap = max(1, int(job_settings.get("daily_post_cap", 15) or 15))

    async with AsyncSessionLocal() as db:
        provider = await get_publisher_provider(db, acct_id)
        if provider != "zernio":
            return {"skipped": True, "reason": "provider_is_buffer", "published_count": 0}

        paused_val = await get_setting(db, "posting_paused", account_id=acct_id)
        if paused_val and str(paused_val).lower() == "true":
            await job_queue.log(run_id, "In-app dispatcher paused (posting_paused=true).")
            return {"paused": True, "published_count": 0}

        tz = await get_account_timezone(db, acct_id)
        account_label = await _account_label(db, acct_id)

        cutoff_24h = datetime.utcnow() - timedelta(hours=24)
        recent_pub_count = (
            await db.execute(
                select(func.count(Post.id)).where(
                    Post.account_id == acct_id,
                    Post.publish_provider == "zernio",
                    Post.status == "published",
                    Post.posted_at >= cutoff_24h,
                )
            )
        ).scalar() or 0
        if recent_pub_count >= daily_cap:
            msg = f"Daily Zernio TikTok cap reached ({recent_pub_count}/{daily_cap} in 24h); waiting."
            await job_queue.log(run_id, msg, level="WARN")
            recent_cap_notif = (
                await db.execute(
                    select(Notification.id)
                    .where(
                        Notification.account_id == acct_id,
                        Notification.title == "Daily Zernio Post Cap Reached",
                        Notification.created_at >= datetime.utcnow() - timedelta(hours=4),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not recent_cap_notif and await _should_notify(job_settings, default=True):
                tg_html = templates.format_dispatcher_alert(
                    account_label=account_label,
                    title="Daily Zernio Post Cap Reached",
                    lines=[
                        f"Reached {recent_pub_count}/{daily_cap} published posts in the rolling 24h window.",
                        "Remaining due slots are paused until capacity frees up.",
                    ],
                )
                await create_notification(
                    db,
                    title="Daily Zernio Post Cap Reached",
                    message=msg,
                    level="warn",
                    category="schedule",
                    link="/posts",
                    send_telegram=True,
                    telegram_text=tg_html,
                    account_id=acct_id,
                )
                await db.commit()
            return {"capped": True, "published_count": 0}

        remaining_budget = min(max_per_tick, daily_cap - recent_pub_count)
        publisher = PublisherService()
        now_utc = datetime.utcnow()
        now_local = now_in_tz(tz)
        today_str = now_local.strftime("%Y-%m-%d")
        is_manual = bool(job_settings.get("_manual_trigger"))
        safe_mode, grace_minutes, min_spacing_minutes = await resolve_safe_mode_settings(db, acct_id, job_settings)
        grace_delta = timedelta(minutes=grace_minutes, seconds=30)

        dispatched_ids: List[int] = []
        auto_edited_slot_ids: List[int] = []
        skipped_missed_slot_ids: List[int] = []
        skipped_missed_post_ids: List[int] = []
        skipped_labels: List[str] = []
        spacing_deferred = False
        errors: List[str] = []

        dispatch_mode = (await get_setting(db, "ZERNIO_DISPATCH_MODE", account_id=acct_id) or "app_schedule").strip().lower()
        auto_edit_upcoming = bool(job_settings.get("auto_edit_upcoming_slots", True))
        auto_edit_flag = await is_feature_enabled(db, "feature_auto_edit_lead", acct_id)
        lead_minutes = max(0, int(job_settings.get("auto_edit_lead_minutes", 30) or 30))

        # 0. Time-based Auto-Edit: skip expired slots and pre-render only upcoming slots inside window
        if auto_edit_upcoming and auto_edit_flag and dispatch_mode != "zernio_cloud":
            from backend.app.api.renders import AutoEditRequest, trigger_auto_edit

            window_start = now_local - grace_delta
            window_end = now_local + timedelta(minutes=lead_minutes)

            upcoming_unrendered = (
                await db.execute(
                    select(PlanSlot)
                    .join(Plan, PlanSlot.plan_id == Plan.id)
                    .where(
                        PlanSlot.account_id == acct_id,
                        Plan.date == today_str,
                        PlanSlot.status.in_(["pending", "approved"]),
                        PlanSlot.render_id.is_(None),
                    )
                    .order_by(PlanSlot.scheduled_time.asc(), PlanSlot.slot_index.asc())
                )
            ).scalars().all()

            for sl in upcoming_unrendered:
                slot_dt = _parse_slot_local_dt(today_str, sl.scheduled_time, tz)
                if slot_dt is None:
                    continue
                if safe_mode and not is_manual and slot_dt < window_start:
                    sl.status = "skipped"
                    skipped_missed_slot_ids.append(sl.id)
                    skipped_labels.append(f"Slot #{sl.slot_index + 1} ({sl.scheduled_time})")
                    continue
                if slot_dt > window_end:
                    continue
                if len(auto_edited_slot_ids) >= max_per_tick:
                    continue
                existing_job = (
                    await db.execute(
                        select(RenderJob.id)
                        .where(
                            RenderJob.plan_slot_id == sl.id,
                            RenderJob.status.in_(["pending", "rendering", "processing", "completed"]),
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if existing_job is not None:
                    continue
                try:
                    if sl.status == "pending":
                        sl.status = "approved"
                        await db.commit()
                    res = await trigger_auto_edit(
                        req=AutoEditRequest(slot_id=sl.id),
                        db=db,
                        account_id=acct_id,
                    )
                    if res.get("queued_job_ids"):
                        auto_edited_slot_ids.append(sl.id)
                except Exception as exc:
                    errors.append(f"Auto-edit Slot #{sl.id}: {exc}")

        last_posted_at = (
            await db.execute(
                select(Post.posted_at)
                .where(
                    Post.account_id == acct_id,
                    Post.publish_provider == "zernio",
                    Post.status == "published",
                    Post.posted_at.is_not(None),
                )
                .order_by(Post.posted_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        def _can_publish_with_spacing(cur_utc: datetime) -> bool:
            if not safe_mode or is_manual or min_spacing_minutes <= 0:
                return True
            last_naive = _as_naive_utc(last_posted_at)
            cur_naive = _as_naive_utc(cur_utc)
            if last_naive is not None and cur_naive is not None and (cur_naive - last_naive) < timedelta(minutes=min_spacing_minutes):
                return False
            return True

        # 1. Due custom-scheduled Posts (status == 'scheduled_app' and scheduled_for <= now)
        due_posts = (
            await db.execute(
                select(Post)
                .where(
                    Post.account_id == acct_id,
                    Post.status == "scheduled_app",
                    Post.scheduled_for.is_not(None),
                    Post.scheduled_for <= now_utc,
                )
                .order_by(Post.scheduled_for.asc(), Post.id.asc())
            )
        ).scalars().all()

        expired_before_utc = now_utc - grace_delta
        for p in due_posts:
            p_sched_naive = _as_naive_utc(p.scheduled_for)
            if safe_mode and not is_manual and p_sched_naive is not None and p_sched_naive < expired_before_utc:
                p.status = "skipped"
                p.publish_status_detail = "missed_window_skipped"
                p.error_message = f"Skipped by Safe Mode: scheduled time passed more than {grace_minutes}m ago."
                linked_slots = (
                    await db.execute(
                        select(PlanSlot).where(
                            PlanSlot.account_id == acct_id,
                            PlanSlot.post_id == p.id,
                            PlanSlot.status.notin_(["posted", "published"]),
                        )
                    )
                ).scalars().all()
                for ls in linked_slots:
                    ls.status = "skipped"
                skipped_missed_post_ids.append(p.id)
                skipped_labels.append(f"Post #{p.id}")
                continue

            if len(dispatched_ids) >= remaining_budget:
                continue
            cur_now = datetime.utcnow()
            if not _can_publish_with_spacing(cur_now):
                spacing_deferred = True
                continue
            try:
                published_p = await publisher.publish_scheduled_post_now(db, p.id, account_id=acct_id)
                dispatched_ids.append(published_p.id)
                last_posted_at = published_p.posted_at or datetime.utcnow()
            except Exception as exc:
                p.status = "failed"
                p.error_message = str(exc)[:500]
                p.publish_status_detail = "dispatch_failed"
                await db.commit()
                errors.append(f"Post #{p.id}: {exc}")

        # 2. Due today's rendered PlanSlots when ZERNIO_DISPATCH_MODE != 'zernio_cloud'
        slots_left = remaining_budget - len(dispatched_ids)
        if dispatch_mode != "zernio_cloud":
            from sqlalchemy import or_

            due_slots = (
                await db.execute(
                    select(PlanSlot)
                    .join(Plan, PlanSlot.plan_id == Plan.id)
                    .outerjoin(Post, PlanSlot.post_id == Post.id)
                    .where(
                        PlanSlot.account_id == acct_id,
                        Plan.date == today_str,
                        PlanSlot.status.in_(["rendered", "approved"]),
                        or_(PlanSlot.post_id.is_(None), Post.status == "ready_to_post"),
                    )
                    .order_by(PlanSlot.scheduled_time.asc(), PlanSlot.slot_index.asc())
                )
            ).scalars().all()

            window_start_pub = now_local - grace_delta
            for sl in due_slots:
                slot_dt = _parse_slot_local_dt(today_str, sl.scheduled_time, tz)
                if slot_dt is None or slot_dt > now_local:
                    continue
                if safe_mode and not is_manual and slot_dt < window_start_pub:
                    sl.status = "skipped"
                    if sl.id not in skipped_missed_slot_ids:
                        skipped_missed_slot_ids.append(sl.id)
                        skipped_labels.append(f"Slot #{sl.slot_index + 1} ({sl.scheduled_time})")
                    continue
                if slots_left <= 0:
                    continue

                has_render = sl.render_id is not None or (
                    await db.execute(select(RenderJob.id).where(RenderJob.plan_slot_id == sl.id, RenderJob.status == "completed").limit(1))
                ).scalar_one_or_none() is not None
                if not has_render and sl.status != "rendered" and os.getenv("DEMO_MODE", "false").lower() not in ("true", "1"):
                    continue
                cur_now = datetime.utcnow()
                if not _can_publish_with_spacing(cur_now):
                    spacing_deferred = True
                    continue
                try:
                    published_p = await publisher.publish_slot(
                        db,
                        sl.id,
                        mode="now",
                        provider_override="zernio",
                        publish_now_override=True,
                    )
                    dispatched_ids.append(published_p.id)
                    last_posted_at = published_p.posted_at or datetime.utcnow()
                    slots_left -= 1
                except Exception as exc:
                    errors.append(f"Slot #{sl.id}: {exc}")

        if skipped_missed_slot_ids or skipped_missed_post_ids:
            await db.commit()
            skip_summary = (
                f"Safe Mode skipped {len(skipped_missed_slot_ids)} expired slot(s) and "
                f"{len(skipped_missed_post_ids)} expired scheduled post(s) (buffer: {grace_minutes}m): "
                f"{', '.join(skipped_labels[:6])}"
            )
            await job_queue.log(run_id, skip_summary, level="WARN")
            if await _should_notify(job_settings, default=True):
                tg_html = templates.format_dispatcher_alert(
                    account_label=account_label,
                    title="Safe Mode Skipped Missed Slot(s)",
                    lines=[
                        f"Skipped {len(skipped_missed_slot_ids)} slot(s) and {len(skipped_missed_post_ids)} post(s) whose scheduled time passed more than {grace_minutes}m ago.",
                        f"Skipped: {', '.join(skipped_labels[:6])}{'...' if len(skipped_labels) > 6 else ''}",
                        "Automation will resume automatically at the next upcoming time slot.",
                    ],
                )
                await create_notification(
                    db,
                    title="Safe Mode Skipped Missed Slot(s)",
                    message=skip_summary,
                    level="warn",
                    category="schedule",
                    link="/planner",
                    send_telegram=(settings.ENVIRONMENT != "testing"),
                    telegram_text=tg_html,
                    account_id=acct_id,
                )
                await db.commit()

        if spacing_deferred:
            await job_queue.log(
                run_id,
                f"Anti-burst spacing guard deferred additional post(s) (min spacing: {min_spacing_minutes}m).",
            )

        if dispatched_ids or auto_edited_slot_ids or errors:
            parts = []
            if auto_edited_slot_ids:
                parts.append(f"queued {len(auto_edited_slot_ids)} upcoming slot(s) for FFmpeg auto-edit")
            if dispatched_ids:
                parts.append(f"posted {len(dispatched_ids)} video(s) to TikTok via Zernio")
            summary = "In-app dispatcher " + (", ".join(parts) if parts else "finished") + (f" ({len(errors)} error(s))" if errors else ".")
            await job_queue.log(run_id, summary, level="WARN" if errors else "INFO")
            if errors and await _should_notify(job_settings, default=True):
                alert_lines = []
                if auto_edited_slot_ids:
                    alert_lines.append(f"Queued {len(auto_edited_slot_ids)} upcoming slot(s) for auto-edit.")
                if dispatched_ids:
                    alert_lines.append(f"Dispatched {len(dispatched_ids)} video(s) via Zernio.")
                tg_html = templates.format_dispatcher_alert(
                    account_label=account_label,
                    title="Zernio Auto-Post Dispatcher Issues",
                    lines=alert_lines,
                    errors=errors,
                )
                await create_notification(
                    db,
                    title="Auto-Post Dispatcher Warning",
                    message=summary,
                    level="warn",
                    category="schedule",
                    link="/posts",
                    send_telegram=True,
                    telegram_text=tg_html,
                    account_id=acct_id,
                )
                await db.commit()
        return {
            "provider": "zernio",
            "published_count": len(dispatched_ids),
            "post_ids": dispatched_ids,
            "auto_edited_slots": auto_edited_slot_ids,
            "skipped_missed_slots": skipped_missed_slot_ids,
            "skipped_missed_posts": skipped_missed_post_ids,
            "spacing_deferred": spacing_deferred,
            "errors": errors,
        }


async def _upsert_post_metric(
    db: AsyncSession,
    acct_id: int,
    post: Post,
    today_str: str,
    m: Dict[str, Any],
    source_name: str,
    existing_tiktok_video_ids: set,
) -> None:
    existing_m = (
        await db.execute(
            select(PostMetricDaily).where(
                PostMetricDaily.account_id == acct_id,
                PostMetricDaily.post_id == post.id,
                PostMetricDaily.date == today_str,
            )
        )
    ).scalar_one_or_none()
    if existing_m:
        existing_m.views = m.get("views", existing_m.views)
        existing_m.likes = m.get("likes", existing_m.likes)
        existing_m.comments = m.get("comments", existing_m.comments)
        existing_m.shares = m.get("shares", existing_m.shares)
        if m.get("reach") is not None:
            existing_m.reach = m.get("reach")
        if m.get("engagement_rate") is not None:
            existing_m.engagement_rate = m.get("engagement_rate")
        if m.get("watch_time_min") is not None:
            existing_m.watch_time_min = m.get("watch_time_min")
        if m.get("avg_watch_time_sec") is not None:
            existing_m.avg_watch_time_sec = m.get("avg_watch_time_sec")
        existing_m.source = source_name
    else:
        db.add(
            PostMetricDaily(
                account_id=acct_id,
                post_id=post.id,
                date=today_str,
                views=m.get("views", 0),
                likes=m.get("likes", 0),
                comments=m.get("comments", 0),
                shares=m.get("shares", 0),
                reach=m.get("reach"),
                engagement_rate=m.get("engagement_rate"),
                watch_time_min=m.get("watch_time_min"),
                avg_watch_time_sec=m.get("avg_watch_time_sec"),
                source=source_name,
            )
        )

    if m.get("external_link"):
        ext_link = str(m["external_link"]).strip()
        post.external_link = ext_link
        vid_match = re.search(r"/video/(\d+)", ext_link)
        if vid_match:
            vid_id = vid_match.group(1)
            post.tiktok_item_id = vid_id
            if not post.tiktok_video_id and vid_id not in existing_tiktok_video_ids:
                post.tiktok_video_id = vid_id
                existing_tiktok_video_ids.add(vid_id)

    if m.get("platform_post_id"):
        vid_id = str(m["platform_post_id"]).strip()
        post.tiktok_item_id = post.tiktok_item_id or vid_id
        if not post.tiktok_video_id and vid_id not in existing_tiktok_video_ids:
            post.tiktok_video_id = vid_id
            existing_tiktok_video_ids.add(vid_id)

    if m.get("sent_at"):
        try:
            sent_dt = datetime.fromisoformat(str(m["sent_at"]).replace("Z", "+00:00"))
            if sent_dt.tzinfo is not None:
                sent_dt = sent_dt.astimezone(timezone.utc).replace(tzinfo=None)
            post.posted_at = sent_dt
        except Exception:
            pass

    if m.get("buffer_status") == "sent":
        post.status = "published"

    post.metrics_updated_at = datetime.utcnow()


async def _sync_buffer_metrics_for_account(
    db: AsyncSession,
    run_id: str,
    acct_id: int,
    cutoff: datetime,
    today_str: str,
    buf_token: str,
    existing_tiktok_video_ids: set,
    raise_on_error: bool = True,
) -> tuple[int, int]:
    posts = (
        await db.execute(
            select(Post).where(
                Post.account_id == acct_id,
                Post.buffer_post_id.is_not(None),
                Post.created_at >= cutoff,
            )
        )
    ).scalars().all()
    post_ids = [p.buffer_post_id for p in posts if p.buffer_post_id]
    if not post_ids:
        return 0, 0

    source = BufferMetricSource(api_key=buf_token.strip(), quota_remaining=100)
    metrics_map = await source.fetch_metrics(post_ids)
    if source.last_error:
        msg = f"Buffer metrics API error: {source.last_error}"
        await job_queue.log(run_id, msg, level="ERROR" if raise_on_error else "WARN")
        if raise_on_error:
            raise RuntimeError(msg)
        return len(post_ids), 0

    usage_row = (
        await db.execute(
            select(APIUsage).where(APIUsage.account_id == acct_id, APIUsage.service == "buffer", APIUsage.day == today_str)
        )
    ).scalar_one_or_none()
    if usage_row:
        usage_row.requests_count += max(1, len(post_ids))
    else:
        db.add(APIUsage(account_id=acct_id, service="buffer", day=today_str, requests_count=max(1, len(post_ids))))

    updated = 0
    for p in posts:
        if p.buffer_post_id and p.buffer_post_id in metrics_map:
            await _upsert_post_metric(db, acct_id, p, today_str, metrics_map[p.buffer_post_id], "buffer", existing_tiktok_video_ids)
            updated += 1
    return len(post_ids), updated


async def _sync_zernio_metrics_for_account(
    db: AsyncSession,
    run_id: str,
    acct_id: int,
    cutoff: datetime,
    today_str: str,
    zer_token: str,
    existing_tiktok_video_ids: set,
    raise_on_error: bool = True,
) -> tuple[int, int]:
    from sqlalchemy import or_

    z_posts = (
        await db.execute(
            select(Post).where(
                Post.account_id == acct_id,
                Post.created_at >= cutoff,
                or_(
                    Post.zernio_post_id.is_not(None),
                    Post.publish_provider == "zernio",
                    Post.tiktok_video_id.is_not(None),
                    Post.status == "published",
                ),
            )
        )
    ).scalars().all()
    z_ids_set: List[str] = []
    seen_ids = set()
    for p in z_posts:
        for candidate in (p.zernio_post_id, p.tiktok_video_id, p.tiktok_item_id):
            if candidate and str(candidate).strip() and str(candidate).strip() not in seen_ids:
                clean = str(candidate).strip()
                seen_ids.add(clean)
                z_ids_set.append(clean)
    if not z_ids_set:
        return 0, 0

    z_source = ZernioMetricSource(api_key=zer_token.strip())
    z_map = await z_source.fetch_metrics(z_ids_set)
    if z_source.last_error:
        msg = f"Zernio metrics API error: {z_source.last_error}"
        await job_queue.log(run_id, msg, level="ERROR" if raise_on_error else "WARN")
        if raise_on_error:
            raise RuntimeError(msg)
        return len(z_posts), 0

    usage_row = (
        await db.execute(
            select(APIUsage).where(APIUsage.account_id == acct_id, APIUsage.service == "zernio", APIUsage.day == today_str)
        )
    ).scalar_one_or_none()
    if usage_row:
        usage_row.requests_count += 1
    else:
        db.add(APIUsage(account_id=acct_id, service="zernio", day=today_str, requests_count=1))

    updated = 0
    for p in z_posts:
        matched_payload = None
        for key_candidate in (p.zernio_post_id, p.tiktok_video_id, p.tiktok_item_id):
            if key_candidate and str(key_candidate).strip() in z_map:
                matched_payload = z_map[str(key_candidate).strip()]
                break
        if matched_payload:
            await _upsert_post_metric(db, acct_id, p, today_str, matched_payload, "zernio", existing_tiktok_video_ids)
            updated += 1
    return len(z_posts), updated


async def handle_metrics_sync(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch real post metrics using the account's active provider (Zernio or Buffer) and update PostMetricDaily."""
    acct_id = _get_account_id(job_settings)
    lookback = int(job_settings.get("lookback_days", 14) or 14)
    cutoff = datetime.utcnow() - timedelta(days=lookback)
    include_legacy_buffer = bool(job_settings.get("include_legacy_buffer", False))

    async with AsyncSessionLocal() as db:
        provider = await get_publisher_provider(db, acct_id)
        tz = await get_account_timezone(db, acct_id)
        today_str = today_str_in_tz(tz)
        buf_token = await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=acct_id)
        zer_token = await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=acct_id)
        has_buf = bool(buf_token and buf_token.strip())
        has_zer = bool(zer_token and zer_token.strip())

        if provider == "zernio":
            if not has_zer:
                msg = "ZERNIO_API_KEY is not configured in Secrets Vault; Zernio metrics sync skipped."
                await job_queue.log(run_id, msg, level="WARN")
                return {"provider": "zernio", "checked": 0, "updated": 0, "skipped": True, "reason": "no_token"}
        else:
            if not has_buf:
                msg = "BUFFER_ACCESS_TOKEN is not configured in Secrets Vault; Buffer metrics sync skipped."
                await job_queue.log(run_id, msg, level="WARN")
                return {"provider": "buffer", "checked": 0, "updated": 0, "skipped": True, "reason": "no_token"}

        existing_tiktok_video_ids = set(
            (await db.execute(select(Post.tiktok_video_id).where(Post.tiktok_video_id.is_not(None)))).scalars().all()
        )

        checked_total = 0
        updated = 0

        if provider == "zernio":
            z_checked, z_updated = await _sync_zernio_metrics_for_account(
                db, run_id, acct_id, cutoff, today_str, zer_token or "", existing_tiktok_video_ids, raise_on_error=True
            )
            checked_total += z_checked
            updated += z_updated
            if include_legacy_buffer and has_buf:
                b_checked, b_updated = await _sync_buffer_metrics_for_account(
                    db, run_id, acct_id, cutoff, today_str, buf_token or "", existing_tiktok_video_ids, raise_on_error=False
                )
                checked_total += b_checked
                updated += b_updated
        else:
            b_checked, b_updated = await _sync_buffer_metrics_for_account(
                db, run_id, acct_id, cutoff, today_str, buf_token or "", existing_tiktok_video_ids, raise_on_error=True
            )
            checked_total += b_checked
            updated += b_updated

        await db.commit()
        prov_label = "Zernio" if provider == "zernio" else "Buffer"
        msg = f"{prov_label} sync checked {checked_total} post(s), updated {updated} metric row(s)."
        await job_queue.log(run_id, msg)

        from backend.app.services.analytics.telegram_report import (
            build_telegram_analytics_report,
            get_telegram_analytics_default_range,
            is_telegram_analytics_auto_update_enabled,
        )

        auto_tg = await is_telegram_analytics_auto_update_enabled(db, account_id=acct_id)
        if auto_tg or bool(job_settings.get("notify_telegram", False)):
            rep_range = str(job_settings.get("range") or await get_telegram_analytics_default_range(db, account_id=acct_id))
            tg_html = await build_telegram_analytics_report(
                db,
                account_id=acct_id,
                range_key=rep_range,
                mode="overview",
                fmt="html",
            )
            await create_notification(
                db,
                title=f"Analytics Digest ({rep_range.upper()})",
                message=msg,
                level="info",
                category="analytics",
                link="/analytics",
                send_telegram=True,
                telegram_text=tg_html,
                account_id=acct_id,
            )
            await db.commit()
            await job_queue.log(run_id, f"Dispatched automatic Telegram analytics digest (range={rep_range}).")

        return {
            "provider": provider,
            "checked": checked_total,
            "updated": updated,
            "synced_at": datetime.utcnow().isoformat() + "Z",
        }


async def handle_zernio_live_metrics_sync(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """15-minute live view/engagement sync for Zernio accounts only; clean no-op for Buffer accounts."""
    acct_id = _get_account_id(job_settings)
    async with AsyncSessionLocal() as db:
        provider = await get_publisher_provider(db, acct_id)
        if provider != "zernio":
            return {"skipped": True, "reason": "provider_is_buffer", "checked": 0, "updated": 0}

    live_settings = {
        **job_settings,
        "lookback_days": int(job_settings.get("lookback_days", 3) or 3),
        "notify_telegram": False,
        "include_legacy_buffer": False,
    }
    return await handle_metrics_sync(run_id, live_settings)


async def handle_drive_sync(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Run Google Drive + local catalog footage sync."""
    acct_id = _get_account_id(job_settings)
    res = await storage_sync_service.sync_now(account_id=acct_id)
    msg = f"Storage/Drive sync finished: {json.dumps(res)[:300]}"
    await job_queue.log(run_id, msg)
    return res


async def handle_weekly_report(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Recompute product scorecards and build weekly executive GMV, views, hook & backup report."""
    acct_id = _get_account_id(job_settings)
    lookback = max(1, int(job_settings.get("lookback_days", 7) or 7))

    async with AsyncSessionLocal() as db:
        tz = await get_account_timezone(db, acct_id)
        tz_name = tz.key
        now_local = now_in_tz(tz)
        today_str = now_local.strftime("%Y-%m-%d")
        start_date = (now_local.date() - timedelta(days=lookback - 1)).strftime("%Y-%m-%d")
        prev_start_date = (now_local.date() - timedelta(days=lookback * 2 - 1)).strftime("%Y-%m-%d")
        prev_end_date = (now_local.date() - timedelta(days=lookback)).strftime("%Y-%m-%d")
        account_label = await _account_label(db, acct_id)
        currency = await _get_currency(db, acct_id)

        scorecards = await run_product_scoring(db, period="weekly", profile_version="v1", account_id=acct_id)
        sc_by_pid = {sc.product_id: sc for sc in scorecards}

        stats_row = (
            await db.execute(
                select(
                    func.count(Order.id),
                    func.coalesce(func.sum(Order.gmv), 0.0),
                    func.coalesce(
                        func.sum(func.coalesce(Order.actual_commission, Order.est_commission, 0.0)),
                        0.0,
                    ),
                ).where(
                    Order.account_id == acct_id,
                    Order.order_date >= start_date,
                    Order.order_date <= today_str,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
            )
        ).one()

        prev_gmv = float(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Order.gmv), 0.0)).where(
                        Order.account_id == acct_id,
                        Order.order_date >= prev_start_date,
                        Order.order_date <= prev_end_date,
                        Order.status_stage.notin_(["cancelled", "refunded"]),
                    )
                )
            ).scalar()
            or 0.0
        )

        views_7d = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(PostMetricDaily.views), 0)).where(
                        PostMetricDaily.account_id == acct_id,
                        PostMetricDaily.date >= start_date,
                        PostMetricDaily.date <= today_str,
                    )
                )
            ).scalar()
            or 0
        )

        prod_order_rows = (
            await db.execute(
                select(
                    Order.product_id,
                    Product.name,
                    func.count(Order.id),
                    func.coalesce(func.sum(Order.gmv), 0.0),
                )
                .join(Product, Order.product_id == Product.id)
                .where(
                    Order.account_id == acct_id,
                    Order.order_date >= start_date,
                    Order.order_date <= today_str,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
                .group_by(Order.product_id, Product.name)
                .order_by(func.coalesce(func.sum(Order.gmv), 0.0).desc())
                .limit(5)
            )
        ).all()

        top_products: List[Dict[str, Any]] = []
        seen_pids = set()
        for pid, pname, ord_cnt, gmv_sum in prod_order_rows:
            sc = sc_by_pid.get(pid)
            top_products.append({
                "name": pname,
                "gmv": float(gmv_sum or 0.0),
                "orders": int(ord_cnt or 0),
                "tier": sc.tier if sc else None,
                "score": float(sc.score) if sc else None,
            })
            seen_pids.add(pid)

        if len(top_products) < 5:
            for sc in sorted(scorecards, key=lambda s: s.score, reverse=True):
                if sc.product_id in seen_pids:
                    continue
                p = await db.get(Product, sc.product_id)
                if p:
                    top_products.append({
                        "name": p.name,
                        "gmv": 0.0,
                        "orders": 0,
                        "tier": sc.tier,
                        "score": float(sc.score),
                    })
                    seen_pids.add(sc.product_id)
                if len(top_products) >= 5:
                    break

        # Top hook styles aggregated across views, orders, and points in the window
        hook_map: Dict[str, Dict[str, Any]] = {}
        hook_view_rows = (
            await db.execute(
                select(Post.hook_style, func.coalesce(func.sum(PostMetricDaily.views), 0))
                .join(Post, PostMetricDaily.post_id == Post.id)
                .where(
                    Post.account_id == acct_id,
                    Post.hook_style.is_not(None),
                    PostMetricDaily.date >= start_date,
                    PostMetricDaily.date <= today_str,
                )
                .group_by(Post.hook_style)
            )
        ).all()
        for h_style, v_sum in hook_view_rows:
            if h_style:
                entry = hook_map.setdefault(h_style, {"hook_style": h_style, "views": 0, "orders": 0, "points": None})
                entry["views"] = int(v_sum or 0)

        hook_order_rows = (
            await db.execute(
                select(Post.hook_style, func.count(Order.id))
                .join(Post, Order.matched_post_id == Post.id)
                .where(
                    Order.account_id == acct_id,
                    Order.order_date >= start_date,
                    Order.order_date <= today_str,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                    Post.hook_style.is_not(None),
                )
                .group_by(Post.hook_style)
            )
        ).all()
        for h_style, o_cnt in hook_order_rows:
            if h_style:
                entry = hook_map.setdefault(h_style, {"hook_style": h_style, "views": 0, "orders": 0, "points": None})
                entry["orders"] = int(o_cnt or 0)

        hook_pt_rows = (
            await db.execute(
                select(PointEvent.hook_style, func.coalesce(func.sum(PointEvent.points), 0.0))
                .where(
                    PointEvent.account_id == acct_id,
                    PointEvent.hook_style.is_not(None),
                    PointEvent.event_date >= start_date,
                    PointEvent.event_date <= today_str,
                )
                .group_by(PointEvent.hook_style)
            )
        ).all()
        for h_style, pts_sum in hook_pt_rows:
            if h_style:
                entry = hook_map.setdefault(h_style, {"hook_style": h_style, "views": 0, "orders": 0, "points": 0.0})
                entry["points"] = float(pts_sum or 0.0)

        top_hooks = sorted(
            hook_map.values(),
            key=lambda x: (int(x.get("orders") or 0), float(x.get("points") or 0.0), int(x.get("views") or 0)),
            reverse=True,
        )[:5]

        withdrawn_7d: Optional[float] = None
        if await is_feature_enabled(db, "feature_withdrawal_tracker", acct_id):
            withdrawn_7d = float(
                (
                    await db.execute(
                        select(func.coalesce(func.sum(Withdrawal.amount), 0.0)).where(
                            Withdrawal.account_id == acct_id,
                            Withdrawal.withdrawal_date >= start_date,
                            Withdrawal.withdrawal_date <= today_str,
                            Withdrawal.status != "cancelled",
                        )
                    )
                ).scalar()
                or 0.0
            )

        orders_7d = int(stats_row[0] or 0)
        gmv_7d = float(stats_row[1] or 0.0)
        comm_7d = float(stats_row[2] or 0.0)
        window_label = f"{start_date} → {today_str}"

        plain_msg = (
            f"Weekly Report ({start_date}..{today_str}): {orders_7d} orders, "
            f"{currency} {gmv_7d:,.2f} GMV, {currency} {comm_7d:,.2f} commission, {views_7d:,} views. "
            f"Scorecards refreshed: {len(scorecards)} products."
        )
        tg_msg = templates.format_weekly_executive_report(
            account_label=account_label,
            tz_label=tz_name,
            window_label=window_label,
            orders_7d=orders_7d,
            gmv_7d=gmv_7d,
            est_comm_7d=comm_7d,
            prev_gmv_7d=prev_gmv if prev_gmv > 0 else None,
            views_7d=views_7d,
            top_products=top_products,
            top_hooks=top_hooks,
            withdrawn_7d=withdrawn_7d,
            currency=currency,
        )
        await job_queue.log(run_id, plain_msg)
        should_send_tg = await _should_notify(job_settings, default=True)
        await create_notification(
            db,
            title="Weekly Strategy & GMV Report Ready",
            message=plain_msg,
            level="success",
            category="schedule",
            link="/analytics",
            send_telegram=should_send_tg,
            telegram_text=tg_msg,
            account_id=acct_id,
        )

        if await is_feature_enabled(db, "feature_auto_backups", acct_id):
            try:
                from backend.app.services.backups import create_account_backup

                await create_account_backup(
                    db,
                    acct_id,
                    label=f"Weekly Auto Snapshot ({today_str})",
                    scope="full",
                    created_by="weekly_report",
                )
                await job_queue.log(run_id, f"Created weekly automatic backup snapshot for {today_str}.")
            except Exception as bkp_exc:
                await job_queue.log(run_id, f"Weekly auto backup warning: {bkp_exc}", level="WARN")

        if await is_feature_enabled(db, "feature_low_clip_alerts", acct_id):
            low_clips = await _get_low_clip_products(db, acct_id, min_clips=4)
            if low_clips:
                low_tg = templates.format_low_clip_alert(account_label, low_clips)
                await create_notification(
                    db,
                    title=f"Low Clip Inventory ({len(low_clips)} Product(s))",
                    message=f"{len(low_clips)} active product(s) have fewer than 4 usable B-roll clips.",
                    level="warn",
                    category="catalog",
                    link="/products",
                    send_telegram=should_send_tg,
                    telegram_text=low_tg,
                    account_id=acct_id,
                )

        await db.commit()
        return {"scorecards": len(scorecards), "orders": orders_7d, "gmv": gmv_7d, "views": views_7d}


async def handle_media_cleanup(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Remove stale preview/temp files older than retention_days."""
    retention_days = int(job_settings.get("retention_days", 14) or 14)
    clean_preview_cache = bool(job_settings.get("clean_preview_cache", True))
    dry_run = bool(job_settings.get("dry_run", False))
    cutoff_ts = time.time() - (retention_days * 86400)
    removed = 0
    bytes_freed = 0

    subdirs = ["tmp"]
    if clean_preview_cache:
        subdirs.insert(0, "previews")

    for sub in subdirs:
        target = Path(settings.DATA_DIR) / sub
        if not target.exists():
            continue
        for f in target.rglob("*"):
            if not f.is_file():
                continue
            try:
                st = f.stat()
                if st.st_mtime < cutoff_ts:
                    bytes_freed += st.st_size
                    if not dry_run:
                        f.unlink()
                    removed += 1
            except Exception:
                pass

    msg = f"Media cleanup {'(dry-run) ' if dry_run else ''}found/removed {removed} expired files ({bytes_freed / (1024*1024):.2f} MB)."
    await job_queue.log(run_id, msg)
    return {"removed": removed, "bytes_freed": bytes_freed, "dry_run": dry_run, "clean_preview_cache": clean_preview_cache}


async def handle_ytdlp_update(run_id: str, job_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Verify yt-dlp installation & check updates cleanly without blocking."""
    ytdlp_path = shutil.which("yt-dlp")
    if not ytdlp_path:
        msg = "yt-dlp binary not present in API container PATH; skipping update."
        await job_queue.log(run_id, msg, level="WARN")
        return {"present": False}

    try:
        proc = await asyncio.create_subprocess_exec(
            ytdlp_path,
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        ver = out.decode("utf-8", errors="ignore").strip()
        await job_queue.log(run_id, f"yt-dlp verified active: version {ver}")
        return {"present": True, "version": ver}
    except Exception as exc:
        await job_queue.log(run_id, f"yt-dlp check error: {exc}", level="WARN")
        return {"present": True, "error": str(exc)}


BUILTIN_JOB_HANDLERS = {
    "nightly_orders_sync": handle_nightly_orders_sync,
    "nightly_reminder": handle_nightly_reminder,
    "upload_reminder_daily": handle_upload_reminder_daily,
    "upload_reminder_weekly_xlsx": handle_upload_reminder_weekly_xlsx,
    "ingest_check": handle_ingest_check,
    "daily_planner": handle_daily_planner,
    "video_render_pipeline": handle_video_render_pipeline,
    "buffer_poster_sync": handle_buffer_poster_sync,
    "app_slot_dispatcher": handle_app_slot_dispatcher,
    "metrics_sync": handle_metrics_sync,
    "zernio_live_metrics_sync": handle_zernio_live_metrics_sync,
    "drive_sync": handle_drive_sync,
    "weekly_report": handle_weekly_report,
    "media_cleanup": handle_media_cleanup,
    "ytdlp_update": handle_ytdlp_update,
}
