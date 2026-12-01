import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.core.database import get_db
from backend.app.core.timezone import get_account_timezone, get_account_timezone_name, now_in_tz
from backend.app.models.models import (
    Extraction,
    Order,
    OrderEvent,
    Post,
    PostMetricDaily,
    Product,
    Run,
    RunLog,
    Scorecard,
    Upload,
)
from backend.app.services.account_config import get_publisher_provider
from backend.app.services.analytics.metrics_queries import (
    _post_local_date,
    _post_manila_date,
    get_latest_metrics_per_post,
    get_post_performance_data,
    get_today_video_analytics,
    resolve_date_range,
)
from backend.app.services.analytics.scoring import run_product_scoring
from backend.app.services.analytics.telegram_report import build_telegram_analytics_report
from backend.app.services.notifications.service import send_telegram_message

router = APIRouter(prefix="/api/analytics", tags=["Analytics & Scoring"])
MANILA_TZ = ZoneInfo("Asia/Manila")


class TelegramAnalyticsSendRequest(BaseModel):
    range: str = "7d"
    mode: str = "overview"


def _order_filters(start_date: Optional[str], end_date: Optional[str]):
    filters = []
    if start_date:
        filters.append(Order.order_date >= start_date)
    if end_date:
        filters.append(Order.order_date <= end_date)
    return filters


@router.get("/overview")
async def get_analytics_overview(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    range: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Overall creator metrics, provider awareness, conversion efficiency, cashflow & today pulse."""
    tz = await get_account_timezone(db, account_id)
    tz_name = await get_account_timezone_name(db, account_id)
    provider = await get_publisher_provider(db, account_id)

    eff_start = start_date
    eff_end = end_date
    if (range or start_date or end_date) and (range or "").strip().lower() != "all":
        eff_start, eff_end, _, _ = resolve_date_range(
            range_key=range or "all",
            start_date=start_date,
            end_date=end_date,
            tz=tz,
        )

    orders_stmt = select(Order).where(Order.account_id == account_id)
    filters = _order_filters(eff_start, eff_end)
    if filters:
        orders_stmt = orders_stmt.where(and_(*filters))
    orders = list((await db.execute(orders_stmt)).scalars().all())

    active_orders = [o for o in orders if o.status_stage not in ("cancelled", "refunded", "unpaid")]
    total_orders = len(active_orders)
    cancelled_orders = len([o for o in orders if o.status_stage in ("cancelled", "refunded")])
    unpaid_orders = len([o for o in orders if o.status_stage == "unpaid"])
    settled_orders = len([o for o in orders if o.status_stage == "settled"])
    shop_ads_orders = len([o for o in orders if o.is_shop_ads])
    total_with_cancelled = total_orders + cancelled_orders
    cancel_rate = (cancelled_orders / total_with_cancelled) if total_with_cancelled > 0 else 0.0

    total_gmv = sum(o.gmv for o in orders if o.status_stage not in ("cancelled", "refunded"))
    settled_payouts = sum(
        (o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))
        for o in orders
        if o.status_stage == "settled"
    )
    settling_soon = sum(o.est_commission or 0.0 for o in orders if o.status_stage in ("shipped", "delivered"))
    unsettled_pending = sum(o.est_commission or 0.0 for o in orders if o.status_stage in ("to_ship", "unpaid"))
    risk_adjusted_pending = (settling_soon + unsettled_pending) * (1.0 - cancel_rate)

    all_posts = list((await db.execute(select(Post).where(Post.account_id == account_id))).scalars().all())
    if eff_start or eff_end:
        window_posts = [
            p
            for p in all_posts
            if (not eff_start or _post_local_date(p, tz) >= eff_start)
            and (not eff_end or _post_local_date(p, tz) <= eff_end)
        ]
    else:
        window_posts = all_posts

    total_videos = len(window_posts)
    window_post_ids = [p.id for p in window_posts]
    latest_metrics = await get_latest_metrics_per_post(
        db,
        account_id=account_id,
        end_date=eff_end,
        post_ids=window_post_ids,
    )

    total_views = sum(int(m.views or 0) for m in latest_metrics.values())
    total_reactions = sum(int(m.likes or 0) for m in latest_metrics.values())
    total_comments = sum(int(m.comments or 0) for m in latest_metrics.values())
    total_shares = sum(int(m.shares or 0) for m in latest_metrics.values())
    watch_mins = [float(m.watch_time_min) for m in latest_metrics.values() if m.watch_time_min is not None]
    avg_watches = [
        float(m.avg_watch_time_sec)
        for m in latest_metrics.values()
        if m.avg_watch_time_sec is not None and float(m.avg_watch_time_sec) > 0
    ]
    if total_views > 0 and (total_reactions + total_comments + total_shares) > 0:
        avg_eng_rate = round(((total_reactions + total_comments + total_shares) / float(total_views)) * 100.0, 2)
    else:
        rates = [
            float(m.engagement_rate)
            for m in latest_metrics.values()
            if m.engagement_rate is not None and float(m.engagement_rate) > 0
        ]
        avg_eng_rate = round(sum(rates) / len(rates), 2) if rates else 0.0

    # Zero-fake rule: never fabricate orders_per_1000_views or commission_per_video when denominator is 0
    orders_per_1k = round(total_orders / (total_views / 1000.0), 2) if total_views > 0 else None
    comm_per_video = round(settled_payouts / total_videos, 2) if total_videos > 0 else None

    order_dates = [o.order_date for o in orders if o.order_date]
    first_order_date = min(order_dates) if order_dates else None
    last_order_date = max(order_dates) if order_dates else None

    # Data freshness timestamps
    last_xlsx = (
        await db.execute(
            select(Upload.completed_at)
            .where(
                Upload.account_id == account_id,
                Upload.file_type == "spreadsheet_orders",
                Upload.status == "completed",
            )
            .order_by(Upload.completed_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last_shot = (
        await db.execute(
            select(Upload.completed_at)
            .where(
                Upload.account_id == account_id,
                Upload.file_type == "image_orders",
                Upload.status.in_(("completed", "review_required")),
            )
            .order_by(Upload.completed_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last_buffer = (
        await db.execute(
            select(Post.metrics_updated_at)
            .where(Post.account_id == account_id, Post.metrics_updated_at.is_not(None))
            .order_by(Post.metrics_updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    pending_reviews = (
        await db.execute(
            select(func.count(Extraction.id)).where(
                Extraction.account_id == account_id,
                Extraction.review_status == "pending_review",
            )
        )
    ).scalar() or 0

    today_pulse_full = await get_today_video_analytics(db, account_id=account_id)

    return {
        "account_id": account_id,
        "provider": provider,
        "live_sync_supported": provider == "zernio",
        "timezone": tz_name,
        "range": range or "all",
        "start_date": eff_start,
        "end_date": eff_end,
        "total_views": int(total_views),
        "total_reactions": int(total_reactions),
        "total_comments": int(total_comments),
        "total_shares": int(total_shares),
        "avg_eng_rate": avg_eng_rate,
        "total_watch_time_min": round(sum(watch_mins), 2) if watch_mins else 0.0,
        "avg_watch_time_sec": round(sum(avg_watches) / len(avg_watches), 2) if avg_watches else 0.0,
        "total_videos": int(total_videos),
        "total_orders": total_orders,
        "all_orders_count": len(orders),
        "settled_orders": settled_orders,
        "unpaid_orders": unpaid_orders,
        "cancelled_orders": cancelled_orders,
        "shop_ads_orders": shop_ads_orders,
        "total_gmv": round(total_gmv, 2),
        "orders_per_1000_views": orders_per_1k,
        "commission_per_video": comm_per_video,
        "cancel_rate_pct": round(cancel_rate * 100, 2),
        "cashflow": {
            "settled": round(settled_payouts, 2),
            "settling_soon": round(settling_soon, 2),
            "pending_raw": round(settling_soon + unsettled_pending, 2),
            "risk_adjusted_pending": round(risk_adjusted_pending, 2),
        },
        "today_pulse": {
            "date": today_pulse_full["date"],
            "posts_published_today": today_pulse_full["summary"]["posts_published_today"],
            "todays_posts_views": today_pulse_full["summary"]["todays_posts_views"],
            "all_posts_views_gained_today": today_pulse_full["summary"]["all_posts_views_gained_today"],
            "orders_today": today_pulse_full["summary"]["orders_today"],
            "gmv_today": today_pulse_full["summary"]["gmv_today"],
            "last_synced_at": today_pulse_full["last_synced_at"],
        },
        "freshness": {
            "first_order_date": first_order_date,
            "last_order_date": last_order_date,
            "last_xlsx_at": last_xlsx.isoformat() if last_xlsx else None,
            "last_screenshot_at": last_shot.isoformat() if last_shot else None,
            "last_metrics_sync_at": last_buffer.isoformat() if last_buffer else None,
            "last_buffer_sync_at": last_buffer.isoformat() if last_buffer else None,
            "pending_reviews": int(pending_reviews),
        },
    }


@router.get("/today")
async def get_analytics_today(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Real-time Today's Video Pulse: today's posts, views gained today, active movers, and today's orders."""
    return await get_today_video_analytics(db, account_id=account_id)


@router.get("/posts")
async def get_analytics_posts(
    range: str = Query(default="7d"),
    period: str = Query(default="current"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    sort_by: str = Query(default="views"),
    sort_dir: str = Query(default="desc"),
    search: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Provider-aware per-video performance leaderboard with playable URLs, engagement, watch time, and daily deltas."""
    return await get_post_performance_data(
        db,
        account_id=account_id,
        range_key=range,
        period=period,
        start_date=start_date,
        end_date=end_date,
        sort_by=sort_by,
        sort_dir=sort_dir,
        search=search,
    )


async def _run_provider_metrics_sync(account_id: int, db: AsyncSession) -> Dict[str, Any]:
    from backend.app.services.scheduler import app_scheduler

    provider = await get_publisher_provider(db, account_id)
    run_id = await app_scheduler.execute_job(
        "metrics_sync",
        trigger_type="manual_analytics",
        account_id=account_id,
    )
    run_row = await db.get(Run, run_id)
    last_log = (
        await db.execute(
            select(RunLog.message)
            .where(RunLog.run_id == run_id)
            .order_by(RunLog.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    ok = bool(run_row and run_row.status == "completed")
    prov_label = "Zernio" if provider == "zernio" else "Buffer"
    msg = (
        (run_row.error_message if (run_row and not ok and run_row.error_message) else None)
        or last_log
        or f"{prov_label} sync completed."
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    return {
        "ok": True,
        "provider": provider,
        "run_id": run_id,
        "status": run_row.status if run_row else "completed",
        "synced_at": datetime.utcnow().isoformat() + "Z",
        "message": msg,
    }


@router.post("/sync")
async def trigger_provider_metrics_sync(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Trigger an immediate Zernio or Buffer metrics sync based on the account's active publisher provider."""
    return await _run_provider_metrics_sync(account_id=account_id, db=db)


@router.post("/sync-buffer")
async def trigger_buffer_metrics_sync(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Backwards-compatible alias for triggering provider-aware video metrics sync."""
    return await _run_provider_metrics_sync(account_id=account_id, db=db)


@router.post("/telegram/send")
async def send_analytics_to_telegram(
    req: TelegramAnalyticsSendRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Send an on-demand analytics digest (Buffer views + affiliate sales) to configured Telegram chat(s)."""
    clean_range = (req.range or "7d").strip().lower()
    clean_mode = (req.mode or "overview").strip().lower()
    if clean_mode not in ("overview", "videos"):
        clean_mode = "overview"

    html_msg = await build_telegram_analytics_report(
        db,
        account_id=account_id,
        range_key=clean_range,
        mode=clean_mode,
        fmt="html",
    )
    res = await send_telegram_message(db, html_msg, parse_mode="HTML", account_id=account_id)
    if not res.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.get("error") or "Failed to deliver analytics digest to Telegram.",
        )
    return {
        "ok": True,
        "message": f"Analytics digest sent to Telegram chat(s): {', '.join(res.get('targets', []))}",
        "targets": res.get("targets", []),
    }


@router.get("/timeseries")
async def get_analytics_timeseries(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    range: Optional[str] = Query(default=None),
    days: int = Query(default=60, ge=1, le=365),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Real daily time-series grouped by Order.order_date and PostMetricDaily.date."""
    tz = await get_account_timezone(db, account_id)
    eff_start = start_date
    eff_end = end_date
    if (range or start_date or end_date) and (range or "").strip().lower() != "all":
        eff_start, eff_end, _, _ = resolve_date_range(
            range_key=range or "all",
            start_date=start_date,
            end_date=end_date,
            tz=tz,
        )

    stmt = select(Order).where(Order.account_id == account_id)
    filters = _order_filters(eff_start, eff_end)
    if filters:
        stmt = stmt.where(and_(*filters))
    orders = (await db.execute(stmt)).scalars().all()

    buckets: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "date": "",
            "orders": 0,
            "settled_orders": 0,
            "gmv": 0.0,
            "est_commission": 0.0,
            "actual_commission": 0.0,
            "shop_ads_gmv": 0.0,
            "organic_gmv": 0.0,
            "views": 0,
            "reactions": 0,
        }
    )

    for o in orders:
        d = o.order_date or (o.created_at.strftime("%Y-%m-%d") if o.created_at else None)
        if not d:
            continue
        b = buckets[d]
        b["date"] = d
        if o.status_stage not in ("cancelled", "refunded"):
            b["orders"] += 1
            b["gmv"] += float(o.gmv or 0.0)
            b["est_commission"] += float(o.est_commission or 0.0)
            if o.is_shop_ads:
                b["shop_ads_gmv"] += float(o.gmv or 0.0)
            else:
                b["organic_gmv"] += float(o.gmv or 0.0)
        if o.status_stage == "settled":
            b["settled_orders"] += 1
            b["actual_commission"] += float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))

    m_stmt = (
        select(PostMetricDaily)
        .where(PostMetricDaily.account_id == account_id)
        .order_by(PostMetricDaily.date.asc(), PostMetricDaily.id.asc())
    )
    m_rows = (await db.execute(m_stmt)).scalars().all()
    dedup_post_day: Dict[tuple, PostMetricDaily] = {}
    for m in m_rows:
        if eff_start and m.date < eff_start:
            continue
        if eff_end and m.date > eff_end:
            continue
        dedup_post_day[(m.post_id, m.date)] = m

    for (_, m_date), m in dedup_post_day.items():
        b = buckets[m_date]
        b["date"] = m_date
        b["views"] += int(m.views or 0)
        b["reactions"] += int(m.likes or 0)

    sorted_series = sorted(buckets.values(), key=lambda x: x["date"])
    if start_date or end_date or (range or "").strip().lower() == "all":
        series = sorted_series
    else:
        series = sorted_series[-days:]
    for row in series:
        row["gmv"] = round(row["gmv"], 2)
        row["est_commission"] = round(row["est_commission"], 2)
        row["actual_commission"] = round(row["actual_commission"], 2)
        row["shop_ads_gmv"] = round(row["shop_ads_gmv"], 2)
        row["organic_gmv"] = round(row["organic_gmv"], 2)

    return {"account_id": account_id, "series": series}


@router.get("/breakdowns")
async def get_analytics_breakdowns(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    range: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Breakdowns by Order Type (Affiliate vs Shop Ads), Top Products, Shops, and TikTok Videos."""
    tz = await get_account_timezone(db, account_id)
    eff_start = start_date
    eff_end = end_date
    if (range or start_date or end_date) and (range or "").strip().lower() != "all":
        eff_start, eff_end, _, _ = resolve_date_range(
            range_key=range or "all",
            start_date=start_date,
            end_date=end_date,
            tz=tz,
        )

    stmt = (
        select(Order, Product.name.label("catalog_name"))
        .outerjoin(Product, Order.product_id == Product.id)
        .where(Order.account_id == account_id)
    )
    filters = _order_filters(eff_start, eff_end)
    if filters:
        stmt = stmt.where(and_(*filters))
    rows = (await db.execute(stmt)).all()

    by_type: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"order_type": "", "orders": 0, "gmv": 0.0, "est_commission": 0.0, "actual_commission": 0.0}
    )
    by_product: Dict[str, Dict[str, Any]] = {}
    by_shop: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"shop_name": "", "orders": 0, "gmv": 0.0, "commission": 0.0}
    )
    by_video: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "content_id": "",
            "content_type": "Video",
            "matched_post_id": None,
            "orders": 0,
            "gmv": 0.0,
            "commission": 0.0,
        }
    )

    for o, cat_name in rows:
        if o.status_stage in ("cancelled", "refunded"):
            continue
        comm = o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0)

        otype = o.order_type or ("Shop ads order" if o.is_shop_ads else "Affiliate order")
        t_rec = by_type[otype]
        t_rec["order_type"] = otype
        t_rec["orders"] += 1
        t_rec["gmv"] += o.gmv or 0.0
        t_rec["est_commission"] += o.est_commission or 0.0
        t_rec["actual_commission"] += o.actual_commission or 0.0

        p_key = f"pid:{o.product_id}" if o.product_id else f"raw:{(o.product_id_tiktok or o.product_name_raw)[:60]}"
        if p_key not in by_product:
            by_product[p_key] = {
                "product_id": o.product_id,
                "product_id_tiktok": o.product_id_tiktok,
                "name": cat_name or o.product_name_raw,
                "linked": o.product_id is not None,
                "orders": 0,
                "quantity": 0,
                "gmv": 0.0,
                "est_commission": 0.0,
                "actual_commission": 0.0,
            }
        p_rec = by_product[p_key]
        p_rec["orders"] += 1
        p_rec["quantity"] += o.quantity or 1
        p_rec["gmv"] += o.gmv or 0.0
        p_rec["est_commission"] += o.est_commission or 0.0
        p_rec["actual_commission"] += o.actual_commission or 0.0

        sname = o.shop_name or "Unknown Shop"
        s_rec = by_shop[sname]
        s_rec["shop_name"] = sname
        s_rec["orders"] += 1
        s_rec["gmv"] += o.gmv or 0.0
        s_rec["commission"] += comm

        if o.content_id:
            v_rec = by_video[o.content_id]
            v_rec["content_id"] = o.content_id
            v_rec["content_type"] = o.content_type or "Video"
            v_rec["matched_post_id"] = v_rec["matched_post_id"] or o.matched_post_id
            v_rec["orders"] += 1
            v_rec["gmv"] += o.gmv or 0.0
            v_rec["commission"] += comm

    products_list = sorted(by_product.values(), key=lambda x: (x["gmv"], x["orders"]), reverse=True)
    shops_list = sorted(by_shop.values(), key=lambda x: x["gmv"], reverse=True)
    videos_list = sorted(by_video.values(), key=lambda x: x["gmv"], reverse=True)

    for lst in (list(by_type.values()), products_list, shops_list, videos_list):
        for r in lst:
            for k in ("gmv", "est_commission", "actual_commission", "commission"):
                if k in r:
                    r[k] = round(r[k], 2)

    return {
        "by_order_type": list(by_type.values()),
        "by_product": products_list[:20],
        "by_shop": shops_list[:15],
        "by_video": videos_list[:20],
    }


@router.get("/reconciliation")
async def get_order_reconciliation(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Audit view: order sources, unlinked orders, settle-date shifts, and recent stage changes."""
    orders = (await db.execute(select(Order).where(Order.account_id == account_id))).scalars().all()
    by_source: Dict[str, int] = defaultdict(int)
    by_stage: Dict[str, int] = defaultdict(int)
    unlinked_count = 0
    date_shifts = 0

    for o in orders:
        by_source[o.source or "unknown"] += 1
        by_stage[o.status_stage or "unknown"] += 1
        if not o.product_id:
            unlinked_count += 1
        if (o.settle_date_changes or 0) > 0:
            date_shifts += 1

    recent_events = (
        await db.execute(
            select(OrderEvent)
            .where(OrderEvent.account_id == account_id)
            .order_by(OrderEvent.created_at.desc())
            .limit(30)
        )
    ).scalars().all()

    return {
        "account_id": account_id,
        "total_orders": len(orders),
        "by_source": dict(by_source),
        "by_stage": dict(by_stage),
        "unlinked_products_count": unlinked_count,
        "settle_date_shifts_count": date_shifts,
        "recent_events": [
            {
                "id": e.id,
                "order_id": e.order_id,
                "source": e.source,
                "old_stage": e.old_stage,
                "new_stage": e.new_stage,
                "old_actual_commission": e.old_actual_commission,
                "new_actual_commission": e.new_actual_commission,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in recent_events
        ],
    }


@router.get("/upload-status")
async def get_upload_freshness_status(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Check whether today's daily screenshot and this week's Monday XLSX export are uploaded."""
    tz = await get_account_timezone(db, account_id)
    tz_name = await get_account_timezone_name(db, account_id)
    now_local = now_in_tz(tz)
    today_start_utc = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(
        ZoneInfo("UTC")
    ).replace(tzinfo=None)
    monday_local = now_local - timedelta(days=now_local.weekday())
    week_start_utc = monday_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(
        ZoneInfo("UTC")
    ).replace(tzinfo=None)

    daily_shots = (
        await db.execute(
            select(func.count(Upload.id)).where(
                Upload.account_id == account_id,
                Upload.created_at >= today_start_utc,
                Upload.file_type == "image_orders",
                Upload.status.in_(("completed", "review_required")),
            )
        )
    ).scalar() or 0

    weekly_xlsx = (
        await db.execute(
            select(func.count(Upload.id)).where(
                Upload.account_id == account_id,
                Upload.created_at >= week_start_utc,
                Upload.file_type == "spreadsheet_orders",
                Upload.status == "completed",
            )
        )
    ).scalar() or 0

    last_shot_dt = (
        await db.execute(
            select(func.max(Upload.created_at)).where(
                Upload.account_id == account_id,
                Upload.file_type == "image_orders",
                Upload.status.in_(("completed", "review_required")),
            )
        )
    ).scalar()
    last_xlsx_dt = (
        await db.execute(
            select(func.max(Upload.created_at)).where(
                Upload.account_id == account_id,
                Upload.file_type == "spreadsheet_orders",
                Upload.status == "completed",
            )
        )
    ).scalar()

    return {
        "account_id": account_id,
        "timezone": tz_name,
        "manila_now": now_local.isoformat(),
        "daily_screenshots_today": int(daily_shots),
        "daily_screenshot_due": int(daily_shots) == 0,
        "last_screenshot_at": last_shot_dt.isoformat() if last_shot_dt else None,
        "daily_schedule_target": f"23:55 {tz_name}",
        "weekly_xlsx_this_week": int(weekly_xlsx),
        "weekly_xlsx_due": int(weekly_xlsx) == 0,
        "last_xlsx_at": last_xlsx_dt.isoformat() if last_xlsx_dt else None,
        "weekly_schedule_target": f"Monday 00:05 {tz_name}",
    }


@router.get("/scorecards")
async def list_scorecards(
    period: Optional[str] = None,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Scorecard, Product.name.label("product_name"))
        .join(Product, Scorecard.product_id == Product.id)
        .where(Scorecard.account_id == account_id)
    )
    if period:
        stmt = stmt.where(Scorecard.period == period)
    stmt = stmt.order_by(Scorecard.score.desc())

    rows = (await db.execute(stmt)).all()
    items = []
    for sc, p_name in rows:
        comp = {}
        if sc.components_json:
            try:
                comp = json.loads(sc.components_json)
            except Exception:
                pass
        items.append(
            {
                "id": sc.id,
                "period": sc.period,
                "product_id": sc.product_id,
                "product_name": p_name,
                "score": sc.score,
                "tier": sc.tier,
                "trend": sc.trend,
                "profile_version": sc.profile_version,
                "explanation": sc.explanation,
                "components": comp,
                "created_at": sc.created_at.isoformat() if sc.created_at else None,
            }
        )
    return {"scorecards": items}


@router.post("/scorecards/run")
async def run_scoring_job(
    period: str = "weekly",
    profile_version: str = "v1",
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Trigger Sunday Strategy Engine scoring run for all active products."""
    cards = await run_product_scoring(db, period=period, profile_version=profile_version, account_id=account_id)
    return {"status": "completed", "account_id": account_id, "scorecards_generated": len(cards)}


@router.get("/styles")
async def get_styles_performance(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Aggregated performance metrics grouped by hook style (deduplicated per post)."""
    posts = (await db.execute(select(Post).where(Post.account_id == account_id))).scalars().all()
    latest_metrics = await get_latest_metrics_per_post(db, account_id=account_id)

    grouped: Dict[str, Dict[str, Any]] = {}
    for p in posts:
        hook_name = p.hook_style or "Classic Hook"
        rec = grouped.setdefault(
            hook_name,
            {"hook_style": hook_name, "videos_count": 0, "total_views": 0, "total_reactions": 0},
        )
        rec["videos_count"] += 1
        m = latest_metrics.get(p.id)
        if m:
            rec["total_views"] += int(m.views or 0)
            rec["total_reactions"] += int(m.likes or 0)

    styles = []
    for rec in grouped.values():
        count = rec["videos_count"]
        tot_views = rec["total_views"]
        tot_react = rec["total_reactions"]
        styles.append(
            {
                "hook_style": rec["hook_style"],
                "videos_count": count,
                "total_views": tot_views,
                "total_reactions": tot_react,
                "avg_views_per_video": round(tot_views / max(1, count), 1),
                "avg_eng_rate": round((tot_react / float(tot_views)) * 100.0, 2) if tot_views > 0 else 0.0,
            }
        )
    styles.sort(key=lambda x: x["avg_views_per_video"], reverse=True)
    return {"styles": styles}


@router.get("/points")
async def get_points_leaderboard(
    as_of_date: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Time-decayed product & hook points leaderboard backing daily plan allocation."""
    from backend.app.services.analytics.points import get_product_points_leaderboard

    return await get_product_points_leaderboard(db, account_id=account_id, as_of_date=as_of_date)


@router.post("/points/evaluate")
async def evaluate_points_now(
    as_of_date: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Idempotently backfill order-to-post links, grade matured posts into point_events, and return leaderboard."""
    from backend.app.services.analytics.points import (
        evaluate_post_points,
        get_product_points_leaderboard,
    )
    from backend.app.services.ingest.product_linker import backfill_order_post_links

    attribution = await backfill_order_post_links(db, account_id=account_id)
    await db.commit()
    eval_res = await evaluate_post_points(db, account_id=account_id, as_of_date=as_of_date)
    board = await get_product_points_leaderboard(db, account_id=account_id, as_of_date=as_of_date)
    return {
        "attribution": attribution,
        "evaluation": eval_res,
        "leaderboard": board,
    }
