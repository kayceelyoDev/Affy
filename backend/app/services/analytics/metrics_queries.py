import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.timezone import get_account_timezone, get_account_timezone_name, now_in_tz
from backend.app.models.models import Order, Post, PostMetricDaily, Product, RenderJob
from backend.app.services.account_config import get_publisher_provider

MANILA_TZ = ZoneInfo("Asia/Manila")


def _to_local_dt(dt: Optional[datetime], tz: ZoneInfo = MANILA_TZ) -> Optional[datetime]:
    if not dt:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).astimezone(tz)
    return dt.astimezone(tz)


def _to_manila_dt(dt: Optional[datetime]) -> Optional[datetime]:
    return _to_local_dt(dt, MANILA_TZ)


def _post_local_date(post: Post, tz: ZoneInfo = MANILA_TZ) -> str:
    dt = _to_local_dt(post.posted_at or post.created_at, tz)
    return dt.strftime("%Y-%m-%d") if dt else datetime.now(tz).strftime("%Y-%m-%d")


def _post_manila_date(post: Post) -> str:
    return _post_local_date(post, MANILA_TZ)


def _effective_post_provider(post: Post, account_provider: str) -> str:
    if getattr(post, "zernio_post_id", None):
        return "zernio"
    if post.buffer_post_id:
        return "buffer"
    if (post.status or "") in ("ready_to_post", "failed", "scheduled_app"):
        return account_provider
    return getattr(post, "publish_provider", None) or account_provider


def _effective_metric_source(post: Post, row: Optional[PostMetricDaily]) -> Optional[str]:
    if row is None:
        return None
    if getattr(post, "zernio_post_id", None) and row.source == "buffer":
        return "zernio"
    return row.source


def _post_local_iso(post: Post, tz: ZoneInfo = MANILA_TZ) -> Optional[str]:
    dt = _to_local_dt(post.posted_at or post.created_at, tz)
    return dt.isoformat() if dt else None


def _post_manila_iso(post: Post) -> Optional[str]:
    return _post_local_iso(post, MANILA_TZ)


def build_cloudinary_poster_url(media_url: Optional[str]) -> Optional[str]:
    """Derive a fast JPEG frame thumbnail URL from a Cloudinary video URL."""
    url = (media_url or "").strip()
    if not url or "res.cloudinary.com" not in url or "/video/upload/" not in url:
        return None
    # Insert lightweight frame extraction transform if not already transformed
    if "/video/upload/so_" not in url:
        url = url.replace("/video/upload/", "/video/upload/so_1,w_320,h_480,c_fill,q_auto,f_jpg/", 1)
    url = re.sub(r"\.(mp4|mov|webm|mkv)(\?.*)?$", r".jpg\2", url, flags=re.IGNORECASE)
    return url


def _resolve_playable_urls(post: Post) -> Tuple[Optional[str], Optional[str]]:
    cleaned = (post.media_url or "").strip()
    local_url = f"/api/renders/{post.render_id}/video" if post.render_id else None
    if cleaned.startswith(("http://", "https://", "/api/")):
        return cleaned, local_url
    if local_url:
        return local_url, None
    return (cleaned or None), None


def _parse_iso_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    try:
        return date.fromisoformat(val.strip()[:10])
    except Exception:
        return None


def resolve_date_range(
    range_key: Optional[str] = "7d",
    period: str = "current",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    tz: ZoneInfo = MANILA_TZ,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """
    Resolve active (start_date, end_date) and comparison (prev_start, prev_end)
    YYYY-MM-DD bounds in the configured timezone.
    """
    clean_period = (period or "current").strip().lower()
    if start_date or end_date:
        s_dt = _parse_iso_date(start_date)
        e_dt = _parse_iso_date(end_date)
        if s_dt and e_dt:
            if e_dt < s_dt:
                s_dt, e_dt = e_dt, s_dt
            span = (e_dt - s_dt).days + 1
            p_end = s_dt - timedelta(days=1)
            p_start = p_end - timedelta(days=span - 1)
            if clean_period == "previous":
                return p_start.isoformat(), p_end.isoformat(), None, None
            return s_dt.isoformat(), e_dt.isoformat(), p_start.isoformat(), p_end.isoformat()
        return start_date, end_date, None, None

    key = (range_key or "7d").strip().lower()
    if key == "all":
        return None, None, None, None

    today = now_in_tz(tz).date()
    if key == "today":
        cur_start = today
        cur_end = today
    elif key == "yesterday":
        cur_start = today - timedelta(days=1)
        cur_end = cur_start
    elif key == "14d":
        cur_start = today - timedelta(days=13)
        cur_end = today
    elif key == "30d":
        cur_start = today - timedelta(days=29)
        cur_end = today
    elif key == "90d":
        cur_start = today - timedelta(days=89)
        cur_end = today
    elif key == "mtd":
        cur_start = today.replace(day=1)
        cur_end = today
    else:
        cur_start = today - timedelta(days=6)
        cur_end = today

    span_days = (cur_end - cur_start).days + 1
    prev_end = cur_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=span_days - 1)

    if clean_period == "previous":
        return prev_start.isoformat(), prev_end.isoformat(), None, None
    return cur_start.isoformat(), cur_end.isoformat(), prev_start.isoformat(), prev_end.isoformat()


def _human_date_window(start_str: Optional[str], end_str: Optional[str]) -> str:
    if not start_str or not end_str:
        return "All Time"
    s = _parse_iso_date(start_str)
    e = _parse_iso_date(end_str)
    if not s or not e:
        return f"{start_str} – {end_str}"
    if s == e:
        return s.strftime("%b %d, %Y")
    if s.year == e.year:
        return f"{s.strftime('%b %d')} – {e.strftime('%b %d, %Y')}"
    return f"{s.strftime('%b %d, %Y')} – {e.strftime('%b %d, %Y')}"


def _human_range_title(range_key: Optional[str]) -> str:
    key = (range_key or "7d").strip().lower()
    return {
        "today": "Today",
        "yesterday": "Yesterday",
        "7d": "Last 7 Days",
        "14d": "Last 14 Days",
        "30d": "Last 30 Days",
        "90d": "Last 90 Days",
        "mtd": "Month to Date",
        "all": "All Time",
    }.get(key, "Custom Range")


async def get_latest_metrics_per_post(
    db: AsyncSession,
    account_id: int,
    end_date: Optional[str] = None,
    post_ids: Optional[List[int]] = None,
) -> Dict[int, PostMetricDaily]:
    """
    Return the latest cumulative PostMetricDaily snapshot per post_id
    (optionally bounded by date <= end_date), avoiding snapshot double-counting.
    """
    if post_ids is not None and len(post_ids) == 0:
        return {}

    stmt = select(PostMetricDaily).where(PostMetricDaily.account_id == account_id)
    if end_date:
        stmt = stmt.where(PostMetricDaily.date <= end_date)
    if post_ids is not None:
        stmt = stmt.where(PostMetricDaily.post_id.in_(post_ids))
    stmt = stmt.order_by(PostMetricDaily.date.asc(), PostMetricDaily.id.asc())

    rows = (await db.execute(stmt)).scalars().all()
    latest: Dict[int, PostMetricDaily] = {}
    for r in rows:
        latest[r.post_id] = r
    return latest


def _extract_metrics_dict(
    latest_row: Optional[PostMetricDaily],
    baseline_row: Optional[PostMetricDaily],
) -> Dict[str, Any]:
    views = int(getattr(latest_row, "views", 0) or 0) if latest_row else 0
    reactions = int(getattr(latest_row, "likes", 0) or 0) if latest_row else 0
    comments = int(getattr(latest_row, "comments", 0) or 0) if latest_row else 0
    shares = int(getattr(latest_row, "shares", 0) or 0) if latest_row else 0
    reach = int(getattr(latest_row, "reach", 0) or 0) if latest_row else 0
    watch_time_min = getattr(latest_row, "watch_time_min", None) if latest_row else None
    avg_watch_time_sec = getattr(latest_row, "avg_watch_time_sec", None) if latest_row else None
    raw_eng = getattr(latest_row, "engagement_rate", None) if latest_row else None

    if raw_eng is not None and float(raw_eng) > 0:
        eng_rate = round(float(raw_eng), 2)
    elif views > 0 and (reactions + comments + shares) > 0:
        eng_rate = round(((reactions + comments + shares) / float(views)) * 100.0, 2)
    else:
        eng_rate = 0.0

    baseline_views = int(getattr(baseline_row, "views", 0) or 0) if baseline_row else 0
    views_gain = max(0, views - baseline_views) if baseline_row else views

    return {
        "views": views,
        "views_period_gain": views_gain,
        "reactions": reactions,
        "comments": comments,
        "shares": shares,
        "reach": reach,
        "eng_rate": eng_rate,
        "watch_time_min": round(float(watch_time_min), 2) if watch_time_min is not None else None,
        "avg_watch_time_sec": round(float(avg_watch_time_sec), 2) if avg_watch_time_sec is not None else None,
    }


def _compute_summary(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    total_views = sum(int(it.get("views") or 0) for it in items)
    total_views_gain = sum(int(it.get("views_period_gain") or 0) for it in items)
    total_reactions = sum(int(it.get("reactions") or 0) for it in items)
    total_comments = sum(int(it.get("comments") or 0) for it in items)
    total_shares = sum(int(it.get("shares") or 0) for it in items)
    total_orders = sum(int(it.get("orders_count") or 0) for it in items)
    total_gmv = round(sum(float(it.get("gmv") or 0.0) for it in items), 2)

    watch_mins = [float(it["watch_time_min"]) for it in items if it.get("watch_time_min") is not None]
    avg_watches = [
        float(it["avg_watch_time_sec"])
        for it in items
        if it.get("avg_watch_time_sec") is not None and float(it["avg_watch_time_sec"]) > 0
    ]
    eng_rates = [float(it["eng_rate"]) for it in items if int(it.get("views") or 0) > 0]

    if total_views > 0 and (total_reactions + total_comments + total_shares) > 0:
        avg_eng_rate = round(((total_reactions + total_comments + total_shares) / float(total_views)) * 100.0, 2)
    elif eng_rates:
        avg_eng_rate = round(sum(eng_rates) / len(eng_rates), 2)
    else:
        avg_eng_rate = 0.0

    return {
        "posts_count": len(items),
        "total_views": total_views,
        "total_views_gained": total_views_gain,
        "total_reactions": total_reactions,
        "total_comments": total_comments,
        "total_shares": total_shares,
        "avg_eng_rate": avg_eng_rate,
        "total_watch_time_min": round(sum(watch_mins), 2) if watch_mins else 0.0,
        "avg_watch_time_sec": round(sum(avg_watches) / len(avg_watches), 2) if avg_watches else 0.0,
        "total_orders": total_orders,
        "total_gmv": total_gmv,
    }


def _pct_delta(curr: float, prev: float) -> Optional[float]:
    if prev <= 0:
        return None
    return round(((curr - prev) / prev) * 100.0, 1)


async def get_post_performance_data(
    db: AsyncSession,
    account_id: int,
    range_key: str = "7d",
    period: str = "current",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    sort_by: str = "views",
    sort_dir: str = "desc",
    search: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build provider-aware per-post performance payload with playable video URLs,
    frame poster thumbnails, daily view history, clear period comparison labels, and order attribution.
    """
    tz = await get_account_timezone(db, account_id)
    tz_name = await get_account_timezone_name(db, account_id)
    provider = await get_publisher_provider(db, account_id)
    today_str = now_in_tz(tz).strftime("%Y-%m-%d")

    eff_start, eff_end, prev_start, prev_end = resolve_date_range(
        range_key=range_key,
        period=period,
        start_date=start_date,
        end_date=end_date,
        tz=tz,
    )

    posts_rows = (
        await db.execute(
            select(Post, Product.name.label("product_name"), RenderJob.duration.label("render_duration"))
            .outerjoin(Product, Post.product_id == Product.id)
            .outerjoin(RenderJob, Post.render_id == RenderJob.id)
            .where(Post.account_id == account_id)
            .order_by(Post.id.desc())
        )
    ).all()

    last_sync_dt = max(
        (post.metrics_updated_at for post, _, _ in posts_rows if post.metrics_updated_at is not None),
        default=None,
    )

    all_metrics = (
        await db.execute(
            select(PostMetricDaily)
            .where(PostMetricDaily.account_id == account_id)
            .order_by(PostMetricDaily.date.asc(), PostMetricDaily.id.asc())
        )
    ).scalars().all()

    metrics_by_post: Dict[int, List[PostMetricDaily]] = {}
    for m in all_metrics:
        metrics_by_post.setdefault(m.post_id, []).append(m)

    orders = (
        await db.execute(select(Order).where(Order.account_id == account_id))
    ).scalars().all()

    orders_by_post_id: Dict[int, List[Order]] = {}
    orders_by_content_id: Dict[str, List[Order]] = {}
    for o in orders:
        if o.status_stage in ("cancelled", "refunded"):
            continue
        if o.matched_post_id:
            orders_by_post_id.setdefault(o.matched_post_id, []).append(o)
        if o.content_id:
            orders_by_content_id.setdefault(str(o.content_id).strip(), []).append(o)

    def _build_items_for_window(w_start: Optional[str], w_end: Optional[str]) -> List[Dict[str, Any]]:
        built: List[Dict[str, Any]] = []
        needle = (search or "").strip().lower()

        for post, prod_name, render_dur in posts_rows:
            post_history = metrics_by_post.get(post.id, [])
            if (post.status or "") == "ready_to_post" and not post_history:
                continue
            p_date = _post_local_date(post, tz)
            if w_start and p_date < w_start:
                continue
            if w_end and p_date > w_end:
                continue

            in_bound_rows = [r for r in post_history if (not w_end or r.date <= w_end)]
            latest_row = in_bound_rows[-1] if in_bound_rows else (post_history[-1] if not w_end and post_history else None)
            baseline_row = None
            if w_start:
                before_rows = [r for r in post_history if r.date < w_start]
                baseline_row = before_rows[-1] if before_rows else None

            m_dict = _extract_metrics_dict(latest_row, baseline_row)

            # Compute today's views gained specifically for quick Today tags
            today_snaps = [r for r in post_history if r.date == today_str]
            before_today_snaps = [r for r in post_history if r.date < today_str]
            if today_snaps:
                t_views = int(today_snaps[-1].views or 0)
                prev_views = int(before_today_snaps[-1].views or 0) if before_today_snaps else 0
                views_gained_today = max(0, t_views - prev_views) if before_today_snaps else t_views
            else:
                views_gained_today = 0

            # Attribution from matched_post_id or TikTok video ID
            matched_orders_map: Dict[int, Order] = {}
            for o in orders_by_post_id.get(post.id, []):
                matched_orders_map[o.id] = o
            for tid in (post.tiktok_item_id, post.tiktok_video_id):
                if tid and str(tid).strip() in orders_by_content_id:
                    for o in orders_by_content_id[str(tid).strip()]:
                        matched_orders_map[o.id] = o

            attr_orders = list(matched_orders_map.values())
            attr_gmv = round(sum(float(o.gmv or 0.0) for o in attr_orders), 2)
            attr_comm = round(
                sum(
                    float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))
                    for o in attr_orders
                ),
                2,
            )

            playable_url, fallback_url = _resolve_playable_urls(post)
            poster_url = build_cloudinary_poster_url(post.media_url)

            by_day: Dict[str, PostMetricDaily] = {}
            for r in post_history:
                by_day[r.date] = r
            daily_history = [
                {
                    "date": d_row.date,
                    "views": int(d_row.views or 0),
                    "reactions": int(d_row.likes or 0),
                    "comments": int(d_row.comments or 0),
                    "shares": int(d_row.shares or 0),
                }
                for d_row in sorted(by_day.values(), key=lambda x: x.date)
            ]

            resolved_prod_name = prod_name or (f"Product #{post.product_id}" if post.product_id else "Unassigned")
            caption_txt = (post.caption or "").strip()

            if needle:
                haystack = " ".join([
                    caption_txt,
                    resolved_prod_name,
                    post.hook_style or "",
                    post.style_id or "",
                ]).lower()
                if needle not in haystack:
                    continue

            built.append(
                {
                    "id": post.id,
                    "product_id": post.product_id,
                    "product_name": resolved_prod_name,
                    "render_id": post.render_id,
                    "publish_provider": _effective_post_provider(post, provider),
                    "metric_source": _effective_metric_source(post, latest_row),
                    "buffer_post_id": post.buffer_post_id,
                    "zernio_post_id": post.zernio_post_id,
                    "tiktok_item_id": post.tiktok_item_id or post.tiktok_video_id,
                    "external_link": post.external_link,
                    "caption": caption_txt,
                    "hook_style": post.hook_style or "Classic Hook",
                    "style_id": post.style_id,
                    "status": post.status,
                    "posted_date": p_date,
                    "posted_at": _post_local_iso(post, tz),
                    "metrics_updated_at": post.metrics_updated_at.isoformat() if post.metrics_updated_at else None,
                    "duration": round(float(render_dur), 1) if render_dur else None,
                    "playable_url": playable_url,
                    "fallback_video_url": fallback_url,
                    "poster_url": poster_url,
                    "views": m_dict["views"],
                    "views_period_gain": m_dict["views_period_gain"],
                    "views_gained_today": views_gained_today,
                    "reactions": m_dict["reactions"],
                    "comments": m_dict["comments"],
                    "shares": m_dict["shares"],
                    "reach": m_dict["reach"],
                    "eng_rate": m_dict["eng_rate"],
                    "watch_time_min": m_dict["watch_time_min"],
                    "avg_watch_time_sec": m_dict["avg_watch_time_sec"],
                    "orders_count": len(attr_orders),
                    "gmv": attr_gmv,
                    "commission": attr_comm,
                    "daily_history": daily_history,
                }
            )
        return built

    items = _build_items_for_window(eff_start, eff_end)
    summary = _compute_summary(items)

    previous_summary: Optional[Dict[str, Any]] = None
    if prev_start and prev_end:
        prev_items = _build_items_for_window(prev_start, prev_end)
        previous_summary = _compute_summary(prev_items)
        summary["views_delta_pct"] = _pct_delta(summary["total_views"], previous_summary["total_views"])
        summary["reactions_delta_pct"] = _pct_delta(summary["total_reactions"], previous_summary["total_reactions"])
        summary["eng_rate_delta"] = round(summary["avg_eng_rate"] - previous_summary["avg_eng_rate"], 2)
    else:
        summary["views_delta_pct"] = None
        summary["reactions_delta_pct"] = None
        summary["eng_rate_delta"] = None

    valid_sort_keys = {
        "views",
        "reactions",
        "comments",
        "shares",
        "eng_rate",
        "avg_watch_time_sec",
        "watch_time_min",
        "orders_count",
        "gmv",
        "posted_date",
    }
    s_key = sort_by if sort_by in valid_sort_keys else "views"
    reverse = (sort_dir or "desc").strip().lower() != "asc"

    def _sort_val(item: Dict[str, Any]):
        v = item.get(s_key)
        if s_key == "posted_date":
            return (v or "", item.get("posted_at") or "", item["id"])
        return (float(v or 0), int(item.get("views") or 0), item["id"])

    items.sort(key=_sort_val, reverse=reverse)
    for idx, it in enumerate(items, start=1):
        it["rank"] = idx

    win_title = "Custom Range" if (start_date or end_date) else _human_range_title(range_key)
    window_label = (
        f"{win_title} · {_human_date_window(eff_start, eff_end)}"
        if (eff_start and eff_end)
        else "All Time"
    )
    comparison_label = (
        f"Prior Period ({_human_date_window(prev_start, prev_end)})"
        if (prev_start and prev_end)
        else None
    )

    return {
        "account_id": account_id,
        "provider": provider,
        "timezone": tz_name,
        "live_sync_supported": provider == "zernio",
        "last_metrics_sync_at": last_sync_dt.isoformat() if last_sync_dt else None,
        "window_label": window_label,
        "comparison_label": comparison_label,
        "range": range_key,
        "period": period,
        "start_date": eff_start,
        "end_date": eff_end,
        "previous_start_date": prev_start,
        "previous_end_date": prev_end,
        "total_posts": len(items),
        "summary": summary,
        "previous_summary": previous_summary,
        "posts": items,
    }


async def get_today_video_analytics(db: AsyncSession, account_id: int) -> Dict[str, Any]:
    """
    Build real-time Today's Video Pulse: posts published today in account local timezone,
    all new views gained today across today's + older posts, yesterday comparison, and today's sales.
    """
    tz = await get_account_timezone(db, account_id)
    tz_name = await get_account_timezone_name(db, account_id)
    provider = await get_publisher_provider(db, account_id)
    today_date = now_in_tz(tz).date()
    today_str = today_date.isoformat()
    yesterday_str = (today_date - timedelta(days=1)).isoformat()

    posts_rows = (
        await db.execute(
            select(Post, Product.name.label("product_name"), RenderJob.duration.label("render_duration"))
            .outerjoin(Product, Post.product_id == Product.id)
            .outerjoin(RenderJob, Post.render_id == RenderJob.id)
            .where(Post.account_id == account_id)
            .order_by(Post.id.desc())
        )
    ).all()

    all_metrics = (
        await db.execute(
            select(PostMetricDaily)
            .where(PostMetricDaily.account_id == account_id)
            .order_by(PostMetricDaily.date.asc(), PostMetricDaily.id.asc())
        )
    ).scalars().all()
    metrics_by_post: Dict[int, List[PostMetricDaily]] = {}
    for m in all_metrics:
        metrics_by_post.setdefault(m.post_id, []).append(m)

    orders = (
        await db.execute(select(Order).where(Order.account_id == account_id))
    ).scalars().all()

    orders_by_post_id: Dict[int, List[Order]] = {}
    orders_by_content_id: Dict[str, List[Order]] = {}
    orders_today = 0
    gmv_today = 0.0
    est_commission_today = 0.0
    for o in orders:
        if o.status_stage in ("cancelled", "refunded"):
            continue
        if o.matched_post_id:
            orders_by_post_id.setdefault(o.matched_post_id, []).append(o)
        if o.content_id:
            orders_by_content_id.setdefault(str(o.content_id).strip(), []).append(o)
        o_date = o.order_date or (_to_local_dt(o.created_at, tz).strftime("%Y-%m-%d") if o.created_at else None)
        if o_date == today_str:
            orders_today += 1
            gmv_today += float(o.gmv or 0.0)
            est_commission_today += float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))

    last_synced_at = max(
        (p.metrics_updated_at for p, _, _ in posts_rows if p.metrics_updated_at is not None),
        default=None,
    )

    todays_posts: List[Dict[str, Any]] = []
    active_movers_today: List[Dict[str, Any]] = []
    all_views_gained_today = 0
    yesterday_views_gained = 0
    likes_gained_total = 0
    comments_gained_total = 0
    shares_gained_total = 0

    for post, prod_name, render_dur in posts_rows:
        p_dt = _to_local_dt(post.posted_at or post.created_at, tz)
        p_date = p_dt.strftime("%Y-%m-%d") if p_dt else today_str
        p_time_local = p_dt.strftime("%I:%M %p").lstrip("0") if p_dt else "—"
        history = metrics_by_post.get(post.id, [])

        snap_today = next((r for r in reversed(history) if r.date == today_str), None)
        before_today = [r for r in history if r.date < today_str]
        prev_today_snap = before_today[-1] if before_today else None

        snap_yest = next((r for r in reversed(history) if r.date == yesterday_str), None)
        before_yest = [r for r in history if r.date < yesterday_str]
        prev_yest_snap = before_yest[-1] if before_yest else None

        latest_snap = history[-1] if history else None

        if snap_today:
            prev_v = int(prev_today_snap.views or 0) if prev_today_snap else 0
            prev_l = int(prev_today_snap.likes or 0) if prev_today_snap else 0
            prev_c = int(prev_today_snap.comments or 0) if prev_today_snap else 0
            prev_s = int(prev_today_snap.shares or 0) if prev_today_snap else 0
            v_gain_today = max(0, int(snap_today.views or 0) - prev_v) if prev_today_snap else int(snap_today.views or 0)
            l_gain_today = max(0, int(snap_today.likes or 0) - prev_l) if prev_today_snap else int(snap_today.likes or 0)
            c_gain_today = max(0, int(snap_today.comments or 0) - prev_c) if prev_today_snap else int(snap_today.comments or 0)
            s_gain_today = max(0, int(snap_today.shares or 0) - prev_s) if prev_today_snap else int(snap_today.shares or 0)
        else:
            v_gain_today = l_gain_today = c_gain_today = s_gain_today = 0

        if snap_yest:
            py_v = int(prev_yest_snap.views or 0) if prev_yest_snap else 0
            v_gain_yest = max(0, int(snap_yest.views or 0) - py_v) if prev_yest_snap else int(snap_yest.views or 0)
        else:
            v_gain_yest = 0

        all_views_gained_today += v_gain_today
        yesterday_views_gained += v_gain_yest
        likes_gained_total += l_gain_today
        comments_gained_total += c_gain_today
        shares_gained_total += s_gain_today

        matched_orders_map: Dict[int, Order] = {}
        for o in orders_by_post_id.get(post.id, []):
            matched_orders_map[o.id] = o
        for tid in (post.tiktok_item_id, post.tiktok_video_id):
            if tid and str(tid).strip() in orders_by_content_id:
                for o in orders_by_content_id[str(tid).strip()]:
                    matched_orders_map[o.id] = o
        attr_orders = list(matched_orders_map.values())
        attr_gmv = round(sum(float(o.gmv or 0.0) for o in attr_orders), 2)
        attr_comm = round(
            sum(
                float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))
                for o in attr_orders
            ),
            2,
        )

        m_dict = _extract_metrics_dict(snap_today or latest_snap, prev_today_snap)
        playable_url, fallback_url = _resolve_playable_urls(post)
        poster_url = build_cloudinary_poster_url(post.media_url)
        resolved_prod_name = prod_name or (f"Product #{post.product_id}" if post.product_id else "Unassigned")

        by_day: Dict[str, PostMetricDaily] = {}
        for r in history:
            by_day[r.date] = r
        daily_history = [
            {
                "date": d_row.date,
                "views": int(d_row.views or 0),
                "reactions": int(d_row.likes or 0),
                "comments": int(d_row.comments or 0),
                "shares": int(d_row.shares or 0),
            }
            for d_row in sorted(by_day.values(), key=lambda x: x.date)
        ]

        is_published_or_scheduled = (
            (post.status or "") in ("published", "scheduled")
            or post.posted_at is not None
            or bool(getattr(post, "zernio_post_id", None))
            or bool(post.buffer_post_id)
        )

        item = {
            "id": post.id,
            "product_id": post.product_id,
            "product_name": resolved_prod_name,
            "render_id": post.render_id,
            "publish_provider": _effective_post_provider(post, provider),
            "metric_source": _effective_metric_source(post, snap_today or latest_snap),
            "external_link": post.external_link,
            "caption": (post.caption or "").strip(),
            "hook_style": post.hook_style or "Classic Hook",
            "style_id": post.style_id,
            "status": post.status,
            "posted_date": p_date,
            "posted_time_local": p_time_local,
            "posted_at": _post_local_iso(post, tz),
            "metrics_updated_at": post.metrics_updated_at.isoformat() if post.metrics_updated_at else None,
            "duration": round(float(render_dur), 1) if render_dur else None,
            "playable_url": playable_url,
            "fallback_video_url": fallback_url,
            "poster_url": poster_url,
            "views": m_dict["views"],
            "views_gained_today": v_gain_today,
            "reactions": m_dict["reactions"],
            "comments": m_dict["comments"],
            "shares": m_dict["shares"],
            "eng_rate": m_dict["eng_rate"],
            "avg_watch_time_sec": m_dict["avg_watch_time_sec"],
            "watch_time_min": m_dict["watch_time_min"],
            "orders_count": len(attr_orders),
            "gmv": attr_gmv,
            "commission": attr_comm,
            "waiting_for_telemetry": bool(is_published_or_scheduled and (latest_snap is None or int(latest_snap.views or 0) == 0)),
            "daily_history": daily_history,
        }

        if p_date == today_str and is_published_or_scheduled:
            todays_posts.append(item)
        elif v_gain_today > 0:
            active_movers_today.append(item)

    todays_posts.sort(key=lambda x: (int(x.get("views") or 0), x.get("posted_at") or "", x["id"]), reverse=True)
    for idx, it in enumerate(todays_posts, start=1):
        it["rank"] = idx

    active_movers_today.sort(key=lambda x: (int(x.get("views_gained_today") or 0), int(x.get("views") or 0)), reverse=True)
    active_movers_today = active_movers_today[:15]
    for idx, it in enumerate(active_movers_today, start=1):
        it["rank"] = idx

    todays_posts_views = sum(int(p.get("views") or 0) for p in todays_posts)
    avg_eng_today = (
        round(((likes_gained_total + comments_gained_total + shares_gained_total) / float(all_views_gained_today)) * 100.0, 2)
        if all_views_gained_today > 0
        else 0.0
    )

    return {
        "account_id": account_id,
        "date": today_str,
        "yesterday_date": yesterday_str,
        "timezone": tz_name,
        "provider": provider,
        "live_sync_supported": provider == "zernio",
        "auto_sync_interval_minutes": 15 if provider == "zernio" else None,
        "last_synced_at": last_synced_at.isoformat() if last_synced_at else None,
        "summary": {
            "posts_published_today": len(todays_posts),
            "todays_posts_views": todays_posts_views,
            "all_posts_views_gained_today": all_views_gained_today,
            "likes_today": likes_gained_total,
            "comments_today": comments_gained_total,
            "shares_today": shares_gained_total,
            "avg_eng_rate": avg_eng_today,
            "orders_today": orders_today,
            "gmv_today": round(gmv_today, 2),
            "est_commission_today": round(est_commission_today, 2),
            "yesterday_views_gained": yesterday_views_gained,
            "views_delta_pct": _pct_delta(all_views_gained_today, yesterday_views_gained),
        },
        "todays_posts": todays_posts,
        "active_movers_today": active_movers_today,
    }
