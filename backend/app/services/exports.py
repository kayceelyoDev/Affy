"""Dataset builders, CSV/XLSX renderers, and Google Sheets sync service."""

import csv
import io
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.timezone import get_account_timezone
from backend.app.models.models import Clip, Order, Post, PostMetricDaily, Product, Withdrawal
from backend.app.services.account_config import get_setting
from backend.app.services.analytics.metrics_queries import get_latest_metrics_per_post
from backend.app.services.storage.drive_api import get_drive_access_token
from backend.app.services.vault import vault_service

SUPPORTED_EXPORT_DATASETS = ("orders", "analytics", "products", "posts", "withdrawals", "full_workbook")


def _extract_spreadsheet_id(raw: Optional[str]) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", cleaned)
    return m.group(1) if m else cleaned


def _parse_google_credentials(raw_sa: Optional[str]) -> Dict[str, Any]:
    if not raw_sa or not raw_sa.strip():
        raise ValueError(
            "Google credentials (GOOGLE_DRIVE_SERVICE_ACCOUNT) are not configured for this account."
        )
    text = raw_sa.strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except Exception as exc:
            raise ValueError(f"Could not parse Google credentials JSON: {exc}") from exc
    return {"private_key": text}


def _sanitize_sheet_title(title: str) -> str:
    cleaned = re.sub(r"[\[\]:*?/\\]", "-", (title or "Sheet1").strip())
    return (cleaned[:31] if cleaned else "Sheet1")


async def _build_orders_dataset(
    db: AsyncSession,
    account_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    filters = [Order.account_id == account_id]
    if start_date:
        filters.append(Order.order_date >= start_date)
    if end_date:
        filters.append(Order.order_date <= end_date)

    stmt = (
        select(Order, Product.name.label("product_name"))
        .outerjoin(Product, Order.product_id == Product.id)
        .where(and_(*filters))
        .order_by(Order.order_date.desc().nulls_last(), Order.created_at.desc())
    )
    rows_db = (await db.execute(stmt)).all()

    columns = [
        "Order ID",
        "Order Date",
        "Status",
        "Product",
        "Shop",
        "Order Type",
        "Quantity",
        "Price",
        "GMV",
        "Commission Rate",
        "Est. Commission",
        "Actual Commission",
        "Est. Settle Date",
        "Source",
    ]
    rows: List[List[Any]] = []
    total_gmv = 0.0
    total_est = 0.0
    total_settled = 0.0

    for o, prod_name in rows_db:
        is_cancelled = o.status_stage in ("cancelled", "refunded")
        if not is_cancelled:
            total_gmv += float(o.gmv or 0.0)
            total_est += float(o.est_commission or 0.0)
        if o.status_stage == "settled":
            total_settled += float(
                o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0)
            )
        rows.append(
            [
                o.order_id,
                o.order_date or "",
                o.status_stage,
                prod_name or o.product_name_raw,
                o.shop_name or "",
                o.order_type or ("Shop ads order" if o.is_shop_ads else "Affiliate order"),
                int(o.quantity or 1),
                round(float(o.price or 0.0), 2),
                round(float(o.gmv or 0.0), 2),
                round(float(o.commission_rate or 0.0), 4),
                round(float(o.est_commission or 0.0), 2) if o.est_commission is not None else "",
                round(float(o.actual_commission), 2) if o.actual_commission is not None else "",
                o.settle_date_est or "",
                o.source or "",
            ]
        )

    return {
        "title": "Orders",
        "columns": columns,
        "rows": rows,
        "summary": {
            "count": len(rows),
            "total_gmv": round(total_gmv, 2),
            "total_est_commission": round(total_est, 2),
            "total_settled_commission": round(total_settled, 2),
        },
    }


async def _build_analytics_dataset(
    db: AsyncSession,
    account_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    filters = [Order.account_id == account_id]
    if start_date:
        filters.append(Order.order_date >= start_date)
    if end_date:
        filters.append(Order.order_date <= end_date)
    orders = (await db.execute(select(Order).where(and_(*filters)))).scalars().all()

    buckets: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "date": "",
            "orders": 0,
            "settled_orders": 0,
            "gmv": 0.0,
            "shop_ads_gmv": 0.0,
            "organic_gmv": 0.0,
            "est_commission": 0.0,
            "actual_commission": 0.0,
            "views": 0,
            "likes": 0,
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
            b["actual_commission"] += float(
                o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0)
            )

    m_stmt = (
        select(PostMetricDaily)
        .where(PostMetricDaily.account_id == account_id)
        .order_by(PostMetricDaily.date.asc(), PostMetricDaily.id.asc())
    )
    dedup_post_day: Dict[tuple, PostMetricDaily] = {}
    for m in (await db.execute(m_stmt)).scalars().all():
        if start_date and m.date < start_date:
            continue
        if end_date and m.date > end_date:
            continue
        dedup_post_day[(m.post_id, m.date)] = m

    for (_, m_date), m in dedup_post_day.items():
        b = buckets[m_date]
        b["date"] = m_date
        b["views"] += int(m.views or 0)
        b["likes"] += int(m.likes or 0)

    columns = [
        "Date",
        "Orders",
        "Settled Orders",
        "GMV",
        "Shop Ads GMV",
        "Organic GMV",
        "Est. Commission",
        "Actual Commission",
        "Views",
        "Likes",
    ]
    sorted_days = sorted(buckets.values(), key=lambda x: x["date"])
    rows: List[List[Any]] = []
    tot_orders = 0
    tot_gmv = 0.0
    tot_comm = 0.0
    tot_views = 0

    for item in sorted_days:
        tot_orders += int(item["orders"])
        tot_gmv += float(item["gmv"])
        tot_comm += float(item["actual_commission"])
        tot_views += int(item["views"])
        rows.append(
            [
                item["date"],
                int(item["orders"]),
                int(item["settled_orders"]),
                round(item["gmv"], 2),
                round(item["shop_ads_gmv"], 2),
                round(item["organic_gmv"], 2),
                round(item["est_commission"], 2),
                round(item["actual_commission"], 2),
                int(item["views"]),
                int(item["likes"]),
            ]
        )

    return {
        "title": "Analytics",
        "columns": columns,
        "rows": rows,
        "summary": {
            "days": len(rows),
            "total_orders": tot_orders,
            "total_gmv": round(tot_gmv, 2),
            "total_actual_commission": round(tot_comm, 2),
            "total_views": tot_views,
        },
    }


async def _build_products_dataset(
    db: AsyncSession,
    account_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    products = (
        await db.execute(select(Product).where(Product.account_id == account_id).order_by(Product.name.asc()))
    ).scalars().all()

    clip_counts_rows = (
        await db.execute(
            select(Clip.product_id, func.count(Clip.id))
            .where(Clip.account_id == account_id, Clip.status == "usable")
            .group_by(Clip.product_id)
        )
    ).all()
    clip_counts = {int(pid): int(cnt) for pid, cnt in clip_counts_rows if pid is not None}

    order_filters = [Order.account_id == account_id]
    if start_date:
        order_filters.append(Order.order_date >= start_date)
    if end_date:
        order_filters.append(Order.order_date <= end_date)
    orders = (await db.execute(select(Order).where(and_(*order_filters)))).scalars().all()

    stats_by_prod: Dict[int, Dict[str, Any]] = defaultdict(
        lambda: {"orders": 0, "gmv": 0.0, "est_comm": 0.0, "settled_comm": 0.0}
    )
    for o in orders:
        if not o.product_id or o.status_stage in ("cancelled", "refunded"):
            continue
        st = stats_by_prod[o.product_id]
        st["orders"] += 1
        st["gmv"] += float(o.gmv or 0.0)
        st["est_comm"] += float(o.est_commission or 0.0)
        if o.status_stage == "settled":
            st["settled_comm"] += float(
                o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0)
            )

    columns = [
        "Product ID",
        "Name",
        "Category",
        "Active",
        "Commission Rate",
        "Margin Rate",
        "TikTok Product ID",
        "Usable Clips",
        "Orders",
        "GMV",
        "Est. Commission",
        "Settled Commission",
    ]
    rows: List[List[Any]] = []
    total_gmv = 0.0
    active_count = 0

    for p in products:
        if p.active:
            active_count += 1
        st = stats_by_prod.get(p.id, {"orders": 0, "gmv": 0.0, "est_comm": 0.0, "settled_comm": 0.0})
        total_gmv += st["gmv"]
        rows.append(
            [
                p.id,
                p.name,
                p.category,
                "Yes" if p.active else "No",
                round(float(p.commission_rate or 0.0), 4),
                round(float(p.margin_rate or 0.0), 4),
                p.tiktok_product_id or "",
                clip_counts.get(p.id, 0),
                int(st["orders"]),
                round(st["gmv"], 2),
                round(st["est_comm"], 2),
                round(st["settled_comm"], 2),
            ]
        )

    return {
        "title": "Products",
        "columns": columns,
        "rows": rows,
        "summary": {
            "count": len(rows),
            "active_count": active_count,
            "total_gmv": round(total_gmv, 2),
        },
    }


async def _build_posts_dataset(
    db: AsyncSession,
    account_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    tz = await get_account_timezone(db, account_id)
    posts = (
        await db.execute(select(Post).where(Post.account_id == account_id).order_by(Post.created_at.desc()))
    ).scalars().all()

    prod_ids = [p.product_id for p in posts if p.product_id]
    prod_map: Dict[int, str] = {}
    if prod_ids:
        prods = (
            await db.execute(select(Product).where(Product.account_id == account_id, Product.id.in_(prod_ids)))
        ).scalars().all()
        prod_map = {p.id: p.name for p in prods}

    def _local_dt_str(dt: Optional[datetime]) -> Tuple[str, str]:
        if not dt:
            return "", ""
        aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
        local = aware.astimezone(tz)
        return local.strftime("%Y-%m-%d"), local.strftime("%Y-%m-%d %H:%M")

    filtered_posts: List[Post] = []
    for p in posts:
        ref_dt = p.posted_at or p.scheduled_for or p.created_at
        d_str, _ = _local_dt_str(ref_dt)
        if start_date and d_str and d_str < start_date:
            continue
        if end_date and d_str and d_str > end_date:
            continue
        filtered_posts.append(p)

    latest_metrics = await get_latest_metrics_per_post(
        db,
        account_id=account_id,
        end_date=end_date,
        post_ids=[p.id for p in filtered_posts],
    )

    columns = [
        "Post ID",
        "Status",
        "Provider",
        "Product",
        "Hook Style",
        "Style ID",
        "Scheduled For",
        "Posted At",
        "Views",
        "Likes",
        "Comments",
        "Shares",
        "Engagement %",
        "Caption",
        "External Link",
    ]
    rows: List[List[Any]] = []
    published_count = 0
    total_views = 0

    for p in filtered_posts:
        if p.status == "published":
            published_count += 1
        m = latest_metrics.get(p.id)
        views = int(m.views or 0) if m else 0
        likes = int(m.likes or 0) if m else 0
        comments = int(m.comments or 0) if m else 0
        shares = int(m.shares or 0) if m else 0
        eng_pct = (
            round(float(m.engagement_rate), 2)
            if (m and m.engagement_rate is not None)
            else (round(((likes + comments + shares) / float(views)) * 100.0, 2) if views > 0 else 0.0)
        )
        total_views += views
        _, sched_str = _local_dt_str(p.scheduled_for)
        _, posted_str = _local_dt_str(p.posted_at)
        rows.append(
            [
                p.id,
                p.status,
                p.publish_provider or "buffer",
                prod_map.get(p.product_id, "") if p.product_id else "",
                p.hook_style or "",
                p.style_id or "",
                sched_str,
                posted_str,
                views,
                likes,
                comments,
                shares,
                eng_pct,
                p.caption or "",
                p.external_link or "",
            ]
        )

    return {
        "title": "Posts",
        "columns": columns,
        "rows": rows,
        "summary": {
            "count": len(rows),
            "published_count": published_count,
            "total_views": total_views,
        },
    }


async def _build_withdrawals_dataset(
    db: AsyncSession,
    account_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    filters = [Withdrawal.account_id == account_id]
    if start_date:
        filters.append(Withdrawal.withdrawal_date >= start_date)
    if end_date:
        filters.append(Withdrawal.withdrawal_date <= end_date)
    rows_db = (
        await db.execute(
            select(Withdrawal)
            .where(and_(*filters))
            .order_by(Withdrawal.withdrawal_date.desc(), Withdrawal.id.desc())
        )
    ).scalars().all()

    columns = [
        "ID",
        "Date",
        "Channel",
        "Amount",
        "Currency",
        "Status",
        "Reference No",
        "Source",
        "Notes",
    ]
    rows: List[List[Any]] = []
    total_withdrawn = 0.0
    for w in rows_db:
        if w.status != "cancelled":
            total_withdrawn += float(w.amount or 0.0)
        rows.append(
            [
                w.id,
                w.withdrawal_date,
                w.channel,
                round(float(w.amount or 0.0), 2),
                w.currency,
                w.status,
                w.reference_no or "",
                w.source,
                w.notes or "",
            ]
        )

    return {
        "title": "Withdrawals",
        "columns": columns,
        "rows": rows,
        "summary": {
            "count": len(rows),
            "total_withdrawn": round(total_withdrawn, 2),
        },
    }


async def build_dataset_rows(
    db: AsyncSession,
    account_id: int,
    dataset: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Build exportable tabular rows (or multi-sheet dict for full_workbook) for a dataset."""
    acct_id = int(account_id or 1)
    ds = (dataset or "").strip().lower()
    if ds == "orders":
        return await _build_orders_dataset(db, acct_id, start_date=start_date, end_date=end_date)
    if ds == "analytics":
        return await _build_analytics_dataset(db, acct_id, start_date=start_date, end_date=end_date)
    if ds == "products":
        return await _build_products_dataset(db, acct_id, start_date=start_date, end_date=end_date)
    if ds == "posts":
        return await _build_posts_dataset(db, acct_id, start_date=start_date, end_date=end_date)
    if ds == "withdrawals":
        return await _build_withdrawals_dataset(db, acct_id, start_date=start_date, end_date=end_date)
    if ds == "full_workbook":
        orders_d = await _build_orders_dataset(db, acct_id, start_date=start_date, end_date=end_date)
        analytics_d = await _build_analytics_dataset(db, acct_id, start_date=start_date, end_date=end_date)
        products_d = await _build_products_dataset(db, acct_id, start_date=start_date, end_date=end_date)
        posts_d = await _build_posts_dataset(db, acct_id, start_date=start_date, end_date=end_date)
        withdrawals_d = await _build_withdrawals_dataset(db, acct_id, start_date=start_date, end_date=end_date)
        sheets: Dict[str, Tuple[List[str], List[List[Any]]]] = {
            "Orders": (orders_d["columns"], orders_d["rows"]),
            "Analytics": (analytics_d["columns"], analytics_d["rows"]),
            "Products": (products_d["columns"], products_d["rows"]),
            "Posts": (posts_d["columns"], posts_d["rows"]),
            "Withdrawals": (withdrawals_d["columns"], withdrawals_d["rows"]),
        }
        return {
            "title": "Affiliate Autopilot Full Workbook",
            "columns": orders_d["columns"],
            "rows": orders_d["rows"],
            "sheets": sheets,
            "summary": {
                "orders_count": orders_d["summary"]["count"],
                "total_gmv": orders_d["summary"]["total_gmv"],
                "products_count": products_d["summary"]["count"],
                "posts_count": posts_d["summary"]["count"],
                "withdrawals_count": withdrawals_d["summary"]["count"],
                "total_withdrawn": withdrawals_d["summary"]["total_withdrawn"],
            },
        }
    raise ValueError(f"Unsupported export dataset '{dataset}'. Supported: {', '.join(SUPPORTED_EXPORT_DATASETS)}")


def render_csv_bytes(columns: List[str], rows: List[List[Any]]) -> bytes:
    """Serialize tabular columns and rows into UTF-8 CSV bytes."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8-sig")


def render_xlsx_bytes(sheets: Dict[str, Tuple[List[str], List[List[Any]]]]) -> bytes:
    """Render one or more named sheets into styled XLSX workbook bytes."""
    wb = Workbook()
    default_ws = wb.active
    first = True

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    header_align = Alignment(horizontal="left", vertical="center")

    for raw_name, (columns, rows) in sheets.items():
        title = _sanitize_sheet_title(raw_name)
        if first:
            ws = default_ws
            ws.title = title
            first = False
        else:
            ws = wb.create_sheet(title=title)

        ws.append(columns)
        for col_idx in range(1, len(columns) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align

        for row in rows:
            ws.append(["" if v is None else v for v in row])

        ws.freeze_panes = "A2"

        for col_idx, col_name in enumerate(columns, start=1):
            max_len = len(str(col_name or ""))
            for row in rows[:500]:
                if col_idx - 1 < len(row):
                    val_len = len(str(row[col_idx - 1] or ""))
                    if val_len > max_len:
                        max_len = val_len
            ws.column_dimensions[get_column_letter(col_idx)].width = max(12, min(max_len + 4, 48))

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def push_to_google_sheets(
    db: AsyncSession,
    account_id: int,
    dataset: str,
    spreadsheet_id: Optional[str] = None,
    sheet_name: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Push an export dataset (or full workbook) directly into Google Sheets via Sheets API v4."""
    acct_id = int(account_id or 1)
    raw_sa = await vault_service.get_secret(db, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=acct_id)
    sa_info = _parse_google_credentials(raw_sa)

    resolved_sid = _extract_spreadsheet_id(spreadsheet_id)
    if not resolved_sid:
        cfg_sid = await get_setting(db, "GOOGLE_SHEETS_SPREADSHEET_ID", account_id=acct_id)
        resolved_sid = _extract_spreadsheet_id(cfg_sid)
    if not resolved_sid:
        raise ValueError(
            "Google Spreadsheet ID is required. Provide spreadsheet_id or save GOOGLE_SHEETS_SPREADSHEET_ID in Settings."
        )

    ds_payload = await build_dataset_rows(
        db,
        account_id=acct_id,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
    )
    if "sheets" in ds_payload and isinstance(ds_payload["sheets"], dict):
        target_sheets: Dict[str, Tuple[List[str], List[List[Any]]]] = {}
        for tab, pair in ds_payload["sheets"].items():
            tab_title = f"{sheet_name.strip()} - {tab}" if (sheet_name and sheet_name.strip()) else tab
            target_sheets[_sanitize_sheet_title(tab_title)] = pair
    else:
        tab_title = _sanitize_sheet_title(sheet_name or ds_payload.get("title") or dataset.title())
        target_sheets = {tab_title: (ds_payload["columns"], ds_payload["rows"])}

    token = await get_drive_access_token(
        sa_info,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive.file",
        ],
    )
    headers = {"Authorization": f"Bearer {token}"}

    sheets_updated: List[str] = []
    rows_written = 0

    async with httpx.AsyncClient(timeout=30.0) as client:
        meta_res = await client.get(
            f"https://sheets.googleapis.com/v4/spreadsheets/{resolved_sid}?fields=sheets.properties.title",
            headers=headers,
        )
        if meta_res.status_code != 200:
            raise ValueError(
                f"Unable to access Google Spreadsheet '{resolved_sid}' (HTTP {meta_res.status_code}): {meta_res.text}"
            )

        existing_tabs = {
            (sh.get("properties") or {}).get("title")
            for sh in (meta_res.json().get("sheets") or [])
        }
        missing_tabs = [t for t in target_sheets.keys() if t not in existing_tabs]
        if missing_tabs:
            add_res = await client.post(
                f"https://sheets.googleapis.com/v4/spreadsheets/{resolved_sid}:batchUpdate",
                headers=headers,
                json={
                    "requests": [
                        {"addSheet": {"properties": {"title": tab_title}}}
                        for tab_title in missing_tabs
                    ]
                },
            )
            if add_res.status_code != 200:
                raise RuntimeError(f"Failed creating sheet tab(s): {add_res.text}")

        for tab_title, (cols, rows) in target_sheets.items():
            encoded_range = quote(f"'{tab_title}'!A:ZZ", safe="")
            clear_res = await client.post(
                f"https://sheets.googleapis.com/v4/spreadsheets/{resolved_sid}/values/{encoded_range}:clear",
                headers=headers,
                json={},
            )
            if clear_res.status_code not in (200, 204):
                raise RuntimeError(f"Failed clearing sheet '{tab_title}': {clear_res.text}")

            values = [cols] + [[("" if v is None else v) for v in r] for r in rows]
            write_range = quote(f"'{tab_title}'!A1", safe="")
            put_res = await client.put(
                f"https://sheets.googleapis.com/v4/spreadsheets/{resolved_sid}/values/{write_range}",
                params={"valueInputOption": "USER_ENTERED"},
                headers=headers,
                json={
                    "range": f"'{tab_title}'!A1",
                    "majorDimension": "ROWS",
                    "values": values,
                },
            )
            if put_res.status_code != 200:
                raise RuntimeError(f"Failed writing to sheet '{tab_title}': {put_res.text}")

            sheets_updated.append(tab_title)
            rows_written += len(rows)

    return {
        "ok": True,
        "account_id": acct_id,
        "dataset": dataset,
        "spreadsheet_id": resolved_sid,
        "sheets_updated": sheets_updated,
        "rows_written": rows_written,
    }
