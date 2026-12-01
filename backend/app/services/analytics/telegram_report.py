import html
import re
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.timezone import get_account_timezone, get_account_timezone_name, now_in_tz
from backend.app.models.models import Account, Order, Product
from backend.app.services.account_config import get_publisher_provider, get_setting
from backend.app.services.analytics.metrics_queries import get_post_performance_data, resolve_date_range
from backend.app.services.notifications.templates import format_account_badge


async def is_telegram_analytics_commands_enabled(db: AsyncSession, account_id: int = 1) -> bool:
    """Default True unless explicitly disabled in Settings."""
    val = await get_setting(db, "TELEGRAM_ANALYTICS_COMMANDS_ENABLED", account_id=account_id, follow_link=False)
    if val is None:
        return True
    return str(val).strip().lower() not in ("false", "0", "no", "off")


async def is_telegram_analytics_auto_update_enabled(db: AsyncSession, account_id: int = 1) -> bool:
    """Default False unless explicitly enabled in Settings."""
    val = await get_setting(db, "TELEGRAM_ANALYTICS_AUTO_UPDATE", account_id=account_id, follow_link=False)
    if val is None:
        return False
    return str(val).strip().lower() in ("true", "1", "yes", "on")


async def get_telegram_analytics_default_range(db: AsyncSession, account_id: int = 1) -> str:
    val = await get_setting(db, "TELEGRAM_ANALYTICS_REPORT_RANGE", account_id=account_id, follow_link=False)
    cleaned = (val or "7d").strip().lower()
    return cleaned if cleaned in ("7d", "14d", "30d", "mtd", "all") else "7d"


def _esc_md(text: str) -> str:
    return re.sub(r"([*_`\[\]])", r"\\\1", text or "")


def _range_label(range_key: str, start_date: Optional[str], end_date: Optional[str]) -> str:
    labels = {
        "7d": "Last 7 Days",
        "14d": "Last 14 Days",
        "30d": "Last 30 Days",
        "mtd": "Month to Date",
        "all": "All Time",
    }
    base = labels.get(range_key, "Last 7 Days")
    if start_date and end_date:
        return f"{base} ({start_date} → {end_date})"
    return base


async def build_telegram_analytics_report(
    db: AsyncSession,
    account_id: int = 1,
    range_key: str = "7d",
    mode: str = "overview",
    fmt: str = "html",
) -> str:
    """
    Build a concise, rich Telegram analytics digest (published video metrics + TikTok affiliate sales)
    in either HTML (recommended for Bot API) or Markdown.
    """
    acct = await db.get(Account, account_id)
    acct_label = acct.name if acct else f"Account #{account_id}"
    if acct and acct.handle:
        acct_label = f"{acct.name} ({acct.handle})"

    provider = await get_publisher_provider(db, account_id)
    provider_label = "Zernio Direct" if provider == "zernio" else "Buffer"
    tz = await get_account_timezone(db, account_id)
    tz_name = await get_account_timezone_name(db, account_id)
    local_now_str = now_in_tz(tz).strftime("%b %d, %I:%M %p")

    perf = await get_post_performance_data(
        db,
        account_id=account_id,
        range_key=range_key,
        period="current",
        sort_by="views",
        sort_dir="desc",
    )
    summary = perf["summary"]
    posts = perf["posts"]
    eff_start, eff_end, _, _ = resolve_date_range(range_key=range_key)
    window_label = _range_label(range_key, eff_start, eff_end)

    # Order metrics for the same date window
    ord_stmt = select(Order, Product.name.label("prod_name")).outerjoin(Product, Order.product_id == Product.id).where(
        Order.account_id == account_id
    )
    if eff_start:
        ord_stmt = ord_stmt.where(Order.order_date >= eff_start)
    if eff_end:
        ord_stmt = ord_stmt.where(Order.order_date <= eff_end)
    order_rows = (await db.execute(ord_stmt)).all()

    active_orders = [o for o, _ in order_rows if o.status_stage not in ("cancelled", "refunded", "unpaid")]
    total_gmv = sum(float(o.gmv or 0.0) for o, _ in order_rows if o.status_stage not in ("cancelled", "refunded"))
    settled_comm = sum(
        float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))
        for o, _ in order_rows
        if o.status_stage == "settled"
    )
    pending_comm = sum(
        float(o.est_commission or 0.0)
        for o, _ in order_rows
        if o.status_stage in ("to_ship", "shipped", "delivered", "unpaid")
    )

    by_prod: dict[str, dict] = {}
    for o, pname in order_rows:
        if o.status_stage in ("cancelled", "refunded"):
            continue
        key = pname or o.product_name_raw or "Unknown Product"
        rec = by_prod.setdefault(key, {"name": key, "orders": 0, "gmv": 0.0})
        rec["orders"] += 1
        rec["gmv"] += float(o.gmv or 0.0)
    top_products = sorted(by_prod.values(), key=lambda x: (x["gmv"], x["orders"]), reverse=True)[:3]

    top_n = 10 if mode == "videos" else 5
    top_posts = posts[:top_n]
    total_views = int(summary.get("total_views") or 0)
    orders_per_1k = round(len(active_orders) / (total_views / 1000.0), 2) if total_views > 0 else None

    if fmt == "html":
        b = lambda s: f"<b>{html.escape(str(s))}</b>"
        c = lambda s: f"<code>{html.escape(str(s))}</code>"
        it = lambda s: f"<i>{html.escape(str(s))}</i>"
        esc = html.escape
    else:
        b = lambda s: f"*{_esc_md(str(s))}*"
        c = lambda s: f"`{str(s).replace('`', '')}`"
        it = lambda s: f"_{_esc_md(str(s))}_"
        esc = _esc_md

    badge = format_account_badge(acct_label) if fmt == "html" else b(acct_label)
    header_title = "🎬 Top Video Performance" if mode == "videos" else "📊 Creator Analytics Pulse"
    views_str = f"{total_views:,}"
    delta_val = summary.get("views_delta_pct")
    delta_suffix = f" ({'+' if delta_val >= 0 else ''}{delta_val}% vs prev)" if delta_val is not None else ""
    eng_str = f"{summary.get('avg_eng_rate', 0):.2f}%"
    watch_str = f"{summary.get('avg_watch_time_sec', 0):.2f}s"
    gmv_str = f"₱{total_gmv:,.2f}"
    settled_str = f"₱{settled_comm:,.2f}"
    pending_str = f"₱{pending_comm:,.2f}"
    o1k_str = f"{orders_per_1k:.2f}" if orders_per_1k is not None else "—"

    lines = [
        f"{b(header_title)} · {badge}",
        f"🗓 {it(window_label)} · 📡 {c(provider_label)}",
        f"🕒 {it(f'{local_now_str} ({tz_name})')}",
        "",
        f"👁 {b('Views & Engagement')} ({summary.get('posts_count', 0)} videos):",
        f"• Views: {c(views_str)}{esc(delta_suffix)}",
        (
            f"• Reactions: {c(summary.get('total_reactions', 0))} | "
            f"Comments: {c(summary.get('total_comments', 0))} | "
            f"Shares: {c(summary.get('total_shares', 0))}"
        ),
        f"• Avg Eng. Rate: {c(eng_str)} | Avg Watch: {c(watch_str)}",
    ]

    if mode != "videos":
        lines.extend([
            "",
            f"💰 {b('Sales & Conversion')}:",
            f"• Orders: {c(len(active_orders))} | GMV: {c(gmv_str)}",
            f"• Settled Comm: {c(settled_str)} | Pending: {c(pending_str)}",
            f"• Orders / 1K Views: {c(o1k_str)}",
        ])

    if top_posts:
        lines.extend(["", f"🏆 {b(f'Top {len(top_posts)} Videos')}:"])
        for p in top_posts:
            cap_preview = (p.get("caption") or p.get("product_name") or f"Post #{p['id']}")[:44].replace("\n", " ")
            if len(p.get("caption") or "") > 44:
                cap_preview += "…"
            ord_part = f" | {p['orders_count']} ord" if p.get("orders_count") else ""
            p_views = f"{p['views']:,} views"
            lines.append(
                f"{p['rank']}. {b(p.get('product_name') or 'Video')} — "
                f"{c(p_views)}, {p['reactions']}♥, {p['eng_rate']:.2f}%{esc(ord_part)}\n"
                f"   {it(cap_preview)} ({esc(p.get('posted_date') or '')})"
            )
    else:
        lines.extend(["", it(f"No tracked videos found via {provider_label} in this window yet.")])

    if mode != "videos" and top_products:
        lines.extend(["", f"📦 {b('Top Products (GMV)')}:"])
        for idx, tp in enumerate(top_products, start=1):
            tp_gmv = f"₱{tp['gmv']:,.2f}"
            lines.append(f"{idx}. {esc(tp['name'])} — {c(tp_gmv)} ({tp['orders']} orders)")

    return "\n".join(lines)
