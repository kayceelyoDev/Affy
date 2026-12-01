"""Cohesive HTML Telegram message templates for Affiliate Autopilot."""

from __future__ import annotations

import html
import re
from typing import Any, Dict, List, Optional


CREATOR_CENTER_LINK_URL = "https://affiliate.tiktok.com/creator/dashboard"


def esc(val: Any) -> str:
    """Safely HTML-escape any dynamic or database-backed value for Telegram HTML mode."""
    if val is None:
        return ""
    return html.escape(str(val), quote=True)


def format_account_badge(account_label: str) -> str:
    """Format workspace label as `<b>Workspace Name</b> (@handle)` or `<b>Workspace Name</b>`."""
    raw = (account_label or "Main Account").strip()
    m = re.match(r"^(.*?)\s+\((@[^)]+)\)$", raw)
    if m:
        return f"<b>{esc(m.group(1).strip())}</b> ({esc(m.group(2).strip())})"
    return f"<b>{esc(raw)}</b>"


def _currency_symbol(currency: str) -> str:
    code = (currency or "PHP").strip().upper()
    return {
        "PHP": "₱",
        "USD": "$",
        "EUR": "€",
        "GBP": "£",
        "SGD": "S$",
        "MYR": "RM",
        "IDR": "Rp",
        "THB": "฿",
        "VND": "₫",
    }.get(code, f"{code} ")


def _money(val: Optional[float], currency: str = "PHP") -> str:
    sym = _currency_symbol(currency)
    num = float(val or 0.0)
    return f"{sym}{num:,.2f}"


def _provider_display(provider: str) -> str:
    p = (provider or "buffer").strip().lower()
    if p in ("zernio", "late", "getlate"):
        return "Zernio Direct"
    return "Buffer"


def format_nightly_recap(
    account_label: str,
    tz_label: str,
    today_str: str,
    orders_today: int,
    gmv_today: float,
    est_comm_today: float,
    orders_7d: int,
    gmv_7d: float,
    est_comm_7d: float,
    views_today: int = 0,
    top_product: Optional[str] = None,
    pending_slots: int = 0,
    withdrawn_7d: Optional[float] = None,
    currency: str = "PHP",
) -> str:
    """Build the nightly end-of-day sales, views, and pipeline recap message."""
    badge = format_account_badge(account_label)
    lines = [
        f"🌙 <b>Nightly Sales &amp; Pipeline Recap</b> · {badge}",
        f"🗓 <code>{esc(today_str)}</code> · 🕒 <i>{esc(tz_label)}</i>",
        "",
        "📊 <b>Today's Performance</b>",
        f"• Orders: <code>{int(orders_today):,}</code> | GMV: <code>{esc(_money(gmv_today, currency))}</code>",
        f"• Est. Commission: <code>{esc(_money(est_comm_today, currency))}</code>",
    ]
    if views_today and int(views_today) > 0:
        lines.append(f"• Video Views Today: <code>{int(views_today):,}</code>")
    if top_product:
        lines.append(f"• Top Product: <b>{esc(top_product)}</b>")

    lines.extend([
        "",
        "📈 <b>7-Day Rolling Window</b>",
        f"• Orders: <code>{int(orders_7d):,}</code> | GMV: <code>{esc(_money(gmv_7d, currency))}</code>",
        f"• Commission (7d): <code>{esc(_money(est_comm_7d, currency))}</code>",
    ])
    if withdrawn_7d is not None:
        lines.append(f"• Withdrawn (7d): <code>{esc(_money(withdrawn_7d, currency))}</code>")

    lines.extend([
        "",
        "⚙️ <b>Pipeline Status</b>",
        f"• Pending Approval Slots: <code>{int(pending_slots)}</code>",
    ])
    if pending_slots > 0:
        lines.append("👉 Review &amp; approve slots with <code>/plan</code> before rendering.")
    else:
        lines.append("👉 Drop any late-evening order screenshots here or run <code>/analytics</code>.")
    return "\n".join(lines)


def format_weekly_executive_report(
    account_label: str,
    tz_label: str,
    window_label: str,
    orders_7d: int,
    gmv_7d: float,
    est_comm_7d: float,
    prev_gmv_7d: Optional[float] = None,
    views_7d: int = 0,
    top_products: Optional[List[Dict[str, Any]]] = None,
    top_hooks: Optional[List[Dict[str, Any]]] = None,
    withdrawn_7d: Optional[float] = None,
    currency: str = "PHP",
) -> str:
    """Build the Sunday weekly executive GMV, views, product, and hook report."""
    badge = format_account_badge(account_label)
    delta_str = ""
    if prev_gmv_7d is not None and float(prev_gmv_7d) > 0:
        pct = ((float(gmv_7d) - float(prev_gmv_7d)) / float(prev_gmv_7d)) * 100.0
        sign = "+" if pct >= 0 else ""
        delta_str = f" ({sign}{pct:.1f}% vs prev 7d)"

    lines = [
        f"📈 <b>Weekly Executive Report</b> · {badge}",
        f"🗓 {esc(window_label)} · 🕒 <i>{esc(tz_label)}</i>",
        "",
        "💰 <b>7-Day Business Summary</b>",
        f"• Orders: <code>{int(orders_7d):,}</code> | GMV: <code>{esc(_money(gmv_7d, currency))}</code>{esc(delta_str)}",
        f"• Commission: <code>{esc(_money(est_comm_7d, currency))}</code>",
        f"• Total Views: <code>{int(views_7d):,}</code>",
    ]
    if withdrawn_7d is not None:
        lines.append(f"• Payouts Logged: <code>{esc(_money(withdrawn_7d, currency))}</code>")

    if top_products:
        lines.extend(["", "🏆 <b>Top Products</b>"])
        for idx, tp in enumerate(top_products[:5], start=1):
            pname = tp.get("name") or tp.get("product_name") or "Product"
            gmv_val = float(tp.get("gmv") or 0.0)
            ord_val = int(tp.get("orders") or tp.get("orders_count") or 0)
            tier = tp.get("tier")
            score = tp.get("score")
            meta_parts = [f"<code>{esc(_money(gmv_val, currency))}</code>"]
            if ord_val:
                meta_parts.append(f"{ord_val} ord")
            if tier:
                meta_parts.append(esc(tier))
            elif score is not None:
                meta_parts.append(f"score {float(score):.1f}")
            lines.append(f"{idx}. <b>{esc(pname)}</b> — " + " · ".join(meta_parts))

    if top_hooks:
        lines.extend(["", "🎣 <b>Top Performing Hooks</b>"])
        for idx, hk in enumerate(top_hooks[:5], start=1):
            hname = hk.get("hook_style") or hk.get("name") or hk.get("hook") or "Hook"
            h_views = hk.get("views")
            h_pts = hk.get("points") if hk.get("points") is not None else hk.get("score")
            h_orders = hk.get("orders")
            parts: List[str] = []
            if h_pts is not None:
                parts.append(f"<code>{float(h_pts):+.1f} pts</code>")
            if h_views is not None:
                parts.append(f"{int(h_views):,} views")
            if h_orders is not None:
                parts.append(f"{int(h_orders)} ord")
            suffix = (" — " + " · ".join(parts)) if parts else ""
            lines.append(f"{idx}. <b>{esc(hname)}</b>{suffix}")

    lines.extend([
        "",
        "👉 Run <code>/export full</code> for a full Excel workbook or open <b>Analytics</b> in the web app.",
    ])
    return "\n".join(lines)


def format_daily_plan_ready(
    account_label: str,
    tz_label: str,
    date_str: str,
    slots: List[Dict[str, Any]],
    discovery_reason: str = "",
    low_clip_products: Optional[List[str]] = None,
) -> str:
    """Build daily planner summary with slot lineup, strategy mix, and optional low-clip warnings."""
    badge = format_account_badge(account_label)
    lines = [
        f"📅 <b>Daily Upload Plan Ready</b> · {badge}",
        f"🗓 <code>{esc(date_str)}</code> · 🕒 <i>{esc(tz_label)}</i> · <b>{len(slots)}</b> slot(s)",
    ]
    if discovery_reason:
        lines.append(f"🧠 <i>{esc(discovery_reason)}</i>")
    lines.append("")

    for s in slots[:15]:
        stype = s.get("slot_type")
        tier_icon = "🏆" if stype == "winner" else ("🔭" if stype == "discovery" else "⚙️")
        status = str(s.get("status") or "pending")
        st_icon = "✅" if status == "published" else ("🎬" if status == "rendered" else ("👍" if status == "approved" else "⏳"))
        time_str = s.get("scheduled_time") or "--:--"
        pname = s.get("product_name") or f"Product #{s.get('product_id')}"
        pts_snap = s.get("points_snapshot")
        pts_txt = f" (<code>{float(pts_snap):+.1f} pts</code>)" if pts_snap is not None else ""
        hook_txt = s.get("hook_style") or s.get("hook_text") or "Classic Hook"
        lock_txt = " 🔒" if s.get("locked") else ""
        lines.append(
            f"{st_icon} <code>{esc(time_str)}</code> {tier_icon} <b>{esc(pname)}</b>{pts_txt}{lock_txt}\n"
            f"   └ Hook: <i>{esc(hook_txt)}</i> · Status: <code>{esc(status)}</code>"
        )

    if low_clip_products:
        lines.extend([
            "",
            "⚠️ <b>Low Clip Inventory (&lt;4 usable B-roll clips)</b>",
            "• " + ", ".join(f"<b>{esc(p)}</b>" for p in low_clip_products[:8]),
        ])

    lines.extend([
        "",
        "👉 Use <code>/plan</code> to approve/regenerate or preview slots in <b>Daily Planner</b>.",
    ])
    return "\n".join(lines)


def format_render_batch_complete(
    account_label: str,
    date_str: str,
    rendered: List[Dict[str, Any]],
    failed: List[Dict[str, Any]],
    provider: str = "zernio",
    dispatch_mode: str = "app_schedule",
) -> str:
    """Build provider-aware render batch completion alert with slot times and failure reasons."""
    badge = format_account_badge(account_label)
    prov_clean = (provider or "buffer").strip().lower()
    prov_label = _provider_display(prov_clean)
    ok_count = len(rendered or [])
    fail_count = len(failed or [])

    lines = [
        f"🎬 <b>Videos Ready for Review</b> · {badge}",
        f"🗓 <code>{esc(date_str)}</code> · 📡 Publisher: <code>{esc(prov_label)}</code>",
        f"• Completed: <code>{ok_count}</code>" + (f" | Failed: <code>{fail_count}</code>" if fail_count else ""),
    ]

    if rendered:
        lines.append("")
        for item in rendered[:12]:
            pname = item.get("product_name") or item.get("title") or "Video"
            style = item.get("style_id") or "default"
            dur_val = item.get("duration")
            dur = f"{float(dur_val):.1f}s" if dur_val else "ready"
            stime = item.get("scheduled_time")
            time_prefix = f"<code>{esc(stime)}</code> " if stime else ""
            lines.append(f"• {time_prefix}<b>{esc(pname)}</b> — {esc(style)} (<code>{esc(dur)}</code>)")

    if failed:
        lines.extend(["", "⚠️ <b>Render Failures</b>"])
        for item in failed[:6]:
            pname = item.get("product_name") or item.get("title") or f"Slot #{item.get('slot_index', '?')}"
            reason = item.get("error") or item.get("reason") or item.get("error_message") or "Render failed"
            stime = item.get("scheduled_time")
            time_prefix = f"<code>{esc(stime)}</code> " if stime else ""
            lines.append(f"• {time_prefix}<b>{esc(pname)}</b>: <code>{esc(str(reason)[:160])}</code>")

    if prov_clean == "zernio":
        if (dispatch_mode or "app_schedule").strip().lower() == "zernio_cloud":
            next_step = "👉 Review or remix them in <b>Videos</b> before Zernio Cloud publishes them on schedule."
        else:
            next_step = "👉 Review or remix them in <b>Videos</b> before Autopilot dispatches them via Zernio at each slot time."
    else:
        next_step = "👉 Review or remix them in <b>Videos</b> before Buffer publishes them on your queue schedule."

    lines.extend(["", next_step])
    return "\n".join(lines)


def format_post_published_yellow_basket(
    account_label: str,
    product_name: str,
    tiktok_product_id: Optional[str] = None,
    tiktok_product_url: Optional[str] = None,
    external_link: Optional[str] = None,
    tiktok_video_id: Optional[str] = None,
    slot_time: Optional[str] = None,
    provider: str = "zernio",
) -> str:
    """Build copy-ready Yellow Basket Assist notification right after a post goes live."""
    badge = format_account_badge(account_label)
    prov_label = _provider_display(provider)
    meta_parts = [f"📡 <code>{esc(prov_label)}</code>"]
    if slot_time:
        meta_parts.append(f"⏰ Slot <code>{esc(slot_time)}</code>")

    lines = [
        f"🛒 <b>Yellow Basket Assist — Video Live</b> · {badge}",
        " · ".join(meta_parts),
        "",
        f"• <b>Product:</b> {esc(product_name)}",
    ]
    if tiktok_product_id:
        lines.append(f"• <b>TikTok Product ID (tap to copy):</b> <code>{esc(tiktok_product_id)}</code>")
    else:
        lines.append("• <b>TikTok Product ID:</b> <i>Not set — add it on the Products page</i>")

    if tiktok_product_url:
        lines.append(f"• <b>Product URL:</b> {esc(tiktok_product_url)}")
    if external_link:
        lines.append(f"• <b>Live TikTok Video:</b> <a href=\"{esc(external_link)}\">Open Video</a>")
    if tiktok_video_id:
        lines.append(f"• <b>TikTok Video ID:</b> <code>{esc(tiktok_video_id)}</code>")

    lines.extend([
        f"• <b>Attach Product:</b> <a href=\"{CREATOR_CENTER_LINK_URL}\">Open Creator Center → Link Products</a>",
        "",
        "👉 Copy the Product ID above and link your Yellow Basket on TikTok.",
    ])
    return "\n".join(lines)


def format_batch_publish_summary(
    account_label: str,
    provider: str,
    published_items: List[Dict[str, Any]],
    errors: List[str],
    dispatch_mode: str = "app_schedule",
) -> str:
    """Build provider-aware batch publishing summary."""
    badge = format_account_badge(account_label)
    prov_clean = (provider or "buffer").strip().lower()
    prov_label = _provider_display(prov_clean)
    pub_count = len(published_items or [])

    lines = [
        f"🚀 <b>{esc(prov_label)} Publish Update</b> · {badge}",
        f"• Dispatched: <code>{pub_count}</code> video(s)" + (f" | Errors: <code>{len(errors)}</code>" if errors else ""),
    ]
    if prov_clean == "zernio":
        lines.append(f"• Dispatch Mode: <code>{esc(dispatch_mode)}</code>")

    if published_items:
        lines.append("")
        for item in published_items[:12]:
            pname = item.get("product_name") or f"Post #{item.get('post_id', '?')}"
            stime = item.get("scheduled_time")
            ext_id = item.get("zernio_post_id") or item.get("buffer_post_id") or item.get("post_id")
            time_txt = f"<code>{esc(stime)}</code> " if stime else ""
            lines.append(f"• {time_txt}<b>{esc(pname)}</b> (ID: <code>{esc(ext_id)}</code>)")

    if errors:
        lines.extend(["", "⚠️ <b>Errors</b>"])
        for err in errors[:5]:
            lines.append(f"• <code>{esc(str(err)[:200])}</code>")

    lines.extend(["", "👉 Open <b>Posts &amp; Captions</b> or run <code>/analytics</code> to track performance."])
    return "\n".join(lines)


def format_dispatcher_alert(
    account_label: str,
    title: str,
    lines: List[str],
    errors: Optional[List[str]] = None,
) -> str:
    """Build structured alert for the Zernio auto-post & pre-publish auto-edit dispatcher."""
    badge = format_account_badge(account_label)
    out = [f"⚡ <b>{esc(title)}</b> · {badge}"]
    if lines:
        out.append("")
        for line in lines:
            out.append(f"• {esc(line)}")
    if errors:
        out.extend(["", "⚠️ <b>Issues</b>"])
        for err in errors[:5]:
            out.append(f"• <code>{esc(str(err)[:200])}</code>")
    return "\n".join(out)


def format_withdrawal_logged(
    account_label: str,
    amount: float,
    currency: str,
    channel: str,
    withdrawal_date: str,
    reference_no: Optional[str] = None,
    notes: Optional[str] = None,
    settled_commission: Optional[float] = None,
    total_withdrawn: Optional[float] = None,
) -> str:
    """Build confirmation message after logging a creator payout/withdrawal."""
    badge = format_account_badge(account_label)
    lines = [
        f"💸 <b>Withdrawal Recorded</b> · {badge}",
        "",
        f"• <b>Amount:</b> <code>{esc(_money(amount, currency))}</code>",
        f"• <b>Channel:</b> <code>{esc((channel or 'gcash').upper())}</code>",
        f"• <b>Date:</b> <code>{esc(withdrawal_date)}</code>",
    ]
    if reference_no:
        lines.append(f"• <b>Reference:</b> <code>{esc(reference_no)}</code>")
    if notes:
        lines.append(f"• <b>Notes:</b> <i>{esc(notes)}</i>")

    if settled_commission is not None or total_withdrawn is not None:
        lines.extend(["", "📒 <b>Ledger Snapshot</b>"])
        if settled_commission is not None:
            lines.append(f"• Settled Commission: <code>{esc(_money(settled_commission, currency))}</code>")
        if total_withdrawn is not None:
            lines.append(f"• Total Withdrawn: <code>{esc(_money(total_withdrawn, currency))}</code>")
        if settled_commission is not None and total_withdrawn is not None:
            remaining = float(settled_commission) - float(total_withdrawn)
            lines.append(f"• Remaining Unwithdrawn: <code>{esc(_money(remaining, currency))}</code>")

    lines.extend(["", "👉 View full ledger in <b>Withdrawals</b> or export with <code>/export withdrawals</code>."])
    return "\n".join(lines)


def format_upload_reminder(
    account_label: str,
    acct_id: int,
    tz_label: str,
    kind: str,
    already_uploaded: bool,
    upload_count: int = 0,
    period_label: str = "",
) -> str:
    """Build daily screenshot or weekly XLSX upload reminder / check-in message."""
    badge = format_account_badge(account_label)
    is_weekly = "weekly" in (kind or "").lower() or "xlsx" in (kind or "").lower()
    title = "Weekly XLSX Sales Check-In" if is_weekly else "Daily Screenshot Check-In"
    period_suffix = f" ({esc(period_label)})" if period_label else ""

    if already_uploaded:
        noun = "XLSX report(s)" if is_weekly else "order upload(s)"
        return "\n".join([
            f"✅ <b>{title} (OK)</b> · {badge}",
            f"🕒 <i>{esc(tz_label)}</i>{period_suffix} · Account <code>#{int(acct_id)}</code>",
            "",
            f"• Recorded <code>{int(upload_count)}</code> {noun} — data is up to date.",
            "👉 Run <code>/sales</code> or <code>/plan</code> to review tonight's lineup.",
        ])

    if is_weekly:
        return "\n".join([
            f"📊 <b>Weekly XLSX Export Due</b> · {badge}",
            f"🕒 <i>{esc(tz_label)}</i>{period_suffix} · Account <code>#{int(acct_id)}</code>",
            "",
            "• No official TikTok Affiliate Orders <code>.xlsx</code> report was uploaded yet for this period.",
            "👉 Export from <b>TikTok Shop Creator Center</b> and drop the <code>.xlsx</code> file right here in Telegram or in Web <b>Data Upload</b>.",
        ])

    return "\n".join([
        f"📸 <b>Daily Screenshot Upload Reminder</b> · {badge}",
        f"🕒 <i>{esc(tz_label)}</i>{period_suffix} · Account <code>#{int(acct_id)}</code>",
        "",
        "• No TikTok affiliate order screenshots have been uploaded today.",
        "👉 Drop today's screenshots right here in Telegram (albums supported) or upload them in Web <b>Data Upload</b>.",
    ])


def format_schedule_failure(
    account_label: str,
    job_name: str,
    error_text: str,
) -> str:
    """Build failure alert when a scheduled automation job fails."""
    badge = format_account_badge(account_label)
    return "\n".join([
        f"🚨 <b>Schedule Failed</b> · {badge}",
        f"• <b>Job:</b> <code>{esc(job_name)}</code>",
        f"• <b>Error:</b> <code>{esc((error_text or 'Unknown failure')[:600])}</code>",
        "",
        f"👉 Inspect <b>Runs &amp; Logs</b> in the web app or retry via <code>/run {esc(job_name)}</code>.",
    ])


def format_low_clip_alert(
    account_label: str,
    products: List[Dict[str, Any]],
) -> str:
    """Build catalog alert listing active products with fewer than 4 usable B-roll clips."""
    badge = format_account_badge(account_label)
    lines = [
        f"⚠️ <b>Low Clip Inventory Warning</b> · {badge}",
        f"• <b>{len(products)}</b> active product(s) have fewer than 4 usable B-roll clips:",
        "",
    ]
    for p in products[:12]:
        name = p.get("name") or p.get("product_name") or f"Product #{p.get('id', '?')}"
        count = int(p.get("usable_clips") if p.get("usable_clips") is not None else (p.get("clip_count") or 0))
        lines.append(f"• <b>{esc(name)}</b> — <code>{count}</code> usable clip(s)")

    lines.extend([
        "",
        "👉 Add clips in Google Drive or upload footage on the <b>Products &amp; Clips</b> page to keep renders fresh.",
    ])
    return "\n".join(lines)


def format_export_caption(
    account_label: str,
    dataset: str,
    fmt: str,
    row_count: int,
    date_range: str = "All Time",
) -> str:
    """Build concise caption for exported CSV/XLSX documents sent to Telegram."""
    badge = format_account_badge(account_label)
    return "\n".join([
        f"📊 <b>Export Ready</b> · {badge}",
        f"• <b>Dataset:</b> <code>{esc(dataset)}</code> ({esc((fmt or 'xlsx').upper())})",
        f"• <b>Rows:</b> <code>{int(row_count):,}</code>",
        f"• <b>Range:</b> <i>{esc(date_range or 'All Time')}</i>",
    ])
