import html
import io
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.app.core.logging import logger
from backend.app.services.ai.schemas import ExtractedOrderItem
from backend.app.services.ingest.validators import normalize_stage


def _clean_text(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    text = str(val).strip()
    if text.lower() in ("nan", "none", "null", "-", "--", "n/a", ""):
        return ""
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_id(val: Any) -> str:
    text = _clean_text(val)
    if not text:
        return ""
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    # Handle scientific notation if float slipped through
    if re.match(r"^\d+(\.\d+)?[eE]\+\d+$", text):
        try:
            text = str(int(float(text)))
        except Exception:
            pass
    return re.sub(r"[^0-9A-Za-z_-]", "", text)


def _clean_float(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    text = _clean_text(val)
    if not text:
        return default
    cleaned = re.sub(r"[₱$€£,\s]", "", text)
    if cleaned.endswith("%"):
        try:
            return float(cleaned[:-1]) / 100.0
        except ValueError:
            return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _clean_int(val: Any, default: int = 1) -> int:
    f = _clean_float(val, default=None)
    if f is None:
        return default
    return int(round(f))


def _clean_rate(val: Any) -> Optional[float]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    text = _clean_text(val)
    if not text:
        return None
    has_pct = "%" in text
    cleaned = re.sub(r"[%,\s]", "", text)
    try:
        num = float(cleaned)
        if num == 0.0:
            return 0.0
        if has_pct or num > 1.0:
            return round(num / 100.0, 6)
        return round(num, 6)
    except ValueError:
        return None


def _parse_date_str(val: Any) -> Optional[str]:
    """Parse TikTok DD/MM/YYYY HH:MM:SS or ISO dates to YYYY-MM-DD."""
    text = _clean_text(val)
    if not text:
        return None
    # Fast regex for DD/MM/YYYY HH:MM:SS or DD/MM/YYYY
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$", text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    try:
        parsed = pd.to_datetime(text, dayfirst=True, errors="coerce")
        if pd.notna(parsed):
            return parsed.strftime("%Y-%m-%d")
    except Exception:
        pass
    return None


def _normalize_header_map(columns: List[Any]) -> Dict[str, str]:
    """Map normalized lowercase header -> exact column name."""
    mapping: Dict[str, str] = {}
    for col in columns:
        norm = re.sub(r"\s+", " ", str(col).strip().lower())
        if norm and norm not in mapping:
            mapping[norm] = str(col)
    return mapping


def _get_col(row: pd.Series, col_map: Dict[str, str], *candidates: str) -> Any:
    for cand in candidates:
        key = cand.lower()
        if key in col_map:
            return row.get(col_map[key])
    return None


def _load_dataframe(file_bytes: bytes, filename: str) -> pd.DataFrame:
    ext = os.path.splitext(filename)[1].lower()
    if ext in (".xlsx", ".xls", ".xlsm"):
        return pd.read_excel(io.BytesIO(file_bytes), dtype=str)
    if ext == ".csv":
        return pd.read_csv(io.BytesIO(file_bytes), dtype=str)
    raise ValueError(f"Unsupported spreadsheet extension: {ext}")


def parse_orders_spreadsheet_detailed(
    file_bytes: bytes, filename: str
) -> Tuple[List[ExtractedOrderItem], Dict[str, Any]]:
    """
    Parse official 48-column TikTok Shop Affiliate XLSX exports as well as legacy CSVs.
    Returns (extracted_items, parse_report).
    """
    try:
        df = _load_dataframe(file_bytes, filename)
    except Exception as exc:
        logger.error("spreadsheet_read_error", error=str(exc), filename=filename)
        raise ValueError(f"Failed to read spreadsheet '{filename}': {exc}") from exc

    if df.empty:
        return [], {
            "total_rows": 0,
            "parsed_orders": 0,
            "skipped_rows": 0,
            "warnings": ["Spreadsheet contains 0 rows."],
            "schema_mode": "empty",
        }

    col_map = _normalize_header_map(list(df.columns))
    is_tiktok_48 = (
        "order id" in col_map
        and (
            "order settlement status" in col_map
            or "est. standard commission" in col_map
            or "total final earned amount" in col_map
        )
    )

    items: List[ExtractedOrderItem] = []
    skipped = 0
    warnings: List[str] = []
    min_date: Optional[str] = None
    max_date: Optional[str] = None
    settled_count = 0
    shop_ads_count = 0

    for idx, row in df.iterrows():
        raw_oid = _get_col(row, col_map, "order id", "order_id", "id")
        order_id = _clean_id(raw_oid)
        if not order_id or len(order_id) < 6:
            skipped += 1
            continue

        product_name_raw = _clean_text(_get_col(row, col_map, "product name", "product_name_raw", "product", "item name"))
        if not product_name_raw:
            skipped += 1
            warnings.append(f"Row {idx + 2}: missing product name for order {order_id}")
            continue

        status_raw = _clean_text(
            _get_col(row, col_map, "order settlement status", "order status", "status_stage", "status")
        )
        status_stage = normalize_stage(status_raw) if status_raw else "unpaid"

        price = _clean_float(_get_col(row, col_map, "price", "unit price"), 0.0) or 0.0
        items_sold = _clean_int(_get_col(row, col_map, "items sold", "quantity", "qty"), 1)
        items_refunded = _clean_int(_get_col(row, col_map, "items refunded"), 0)
        net_qty = max(0, items_sold - items_refunded)
        quantity = net_qty if net_qty > 0 else max(1, items_sold)
        if items_sold > 0 and net_qty == 0 and status_stage not in ("cancelled", "refunded"):
            status_stage = "refunded"

        gmv_raw = _clean_float(_get_col(row, col_map, "gmv", "gross merchandise value"), None)
        est_base = _clean_float(_get_col(row, col_map, "est. commission base"), None)
        actual_base = _clean_float(_get_col(row, col_map, "actual commission base"), None)
        gmv = gmv_raw if gmv_raw is not None else (est_base if est_base is not None else round(price * quantity, 2))

        order_type = _clean_text(_get_col(row, col_map, "order type")) or None
        content_type = _clean_text(_get_col(row, col_map, "content type")) or None
        content_id = _clean_id(_get_col(row, col_map, "content id")) or None
        sku_id = _clean_id(_get_col(row, col_map, "sku id", "sku_id")) or None
        product_id_tiktok = _clean_id(_get_col(row, col_map, "product id")) or None
        shop_name = _clean_text(_get_col(row, col_map, "shop name")) or None

        # Rates & commission components
        std_rate = _clean_rate(_get_col(row, col_map, "standard", "commission rate", "commission_rate", "rate"))
        ads_rate = _clean_rate(_get_col(row, col_map, "shop ads"))
        bonus_rate = _clean_rate(_get_col(row, col_map, "tiktok bonus"))
        partner_rate = _clean_rate(_get_col(row, col_map, "partner bonus"))

        est_std = _clean_float(_get_col(row, col_map, "est. standard commission"), None)
        est_ads = _clean_float(_get_col(row, col_map, "est. shop ads commission"), None)
        est_bonus = _clean_float(_get_col(row, col_map, "est. bonus"), None)
        est_partner_bonus = _clean_float(_get_col(row, col_map, "est. affiliate partner bonus"), None)
        legacy_est = _clean_float(_get_col(row, col_map, "estimated commission", "est_commission", "est commission"), None)

        est_parts = [v for v in (est_std, est_ads, est_bonus, est_partner_bonus) if v is not None]
        if est_parts:
            est_commission = round(sum(est_parts), 2)
        else:
            est_commission = legacy_est

        act_std = _clean_float(_get_col(row, col_map, "standard commission"), None)
        act_ads = _clean_float(_get_col(row, col_map, "shop ads commission"), None)
        act_bonus = _clean_float(_get_col(row, col_map, "bonus"), None)
        act_partner_bonus = _clean_float(_get_col(row, col_map, "affiliate partner bonus"), None)
        final_earned = _clean_float(
            _get_col(row, col_map, "total final earned amount", "actual commission", "actual_commission"),
            None,
        )

        if final_earned is not None:
            actual_commission = round(final_earned, 2)
        else:
            act_parts = [v for v in (act_std, act_ads, act_bonus, act_partner_bonus) if v is not None]
            actual_commission = round(sum(act_parts), 2) if act_parts else None

        is_shop_ads = bool(
            (order_type and "shop ads" in order_type.lower())
            or (ads_rate is not None and ads_rate > 0 and (est_ads or 0) > 0)
            or (act_ads is not None and act_ads > 0)
            or (ads_rate is not None and ads_rate > 0 and (std_rate is None or std_rate == 0))
        )

        # Effective commission rate
        rate = 0.0
        for candidate in (std_rate, ads_rate):
            if candidate is not None and candidate > 0:
                rate = max(rate, candidate)
        if is_shop_ads and ads_rate is not None and ads_rate > 0:
            rate = ads_rate
        elif std_rate is not None and std_rate > 0:
            rate = std_rate
        if rate == 0.0 and est_base and est_base > 0 and est_commission:
            rate = round(est_commission / est_base, 4)

        order_date = _parse_date_str(_get_col(row, col_map, "order date", "order_date", "created_at", "date"))
        settlement_date_actual = _parse_date_str(
            _get_col(row, col_map, "commission settlement date", "settlement date", "settle_date_est")
        )
        settle_date_est = settlement_date_actual if status_stage == "settled" else (
            settlement_date_actual or _parse_date_str(_get_col(row, col_map, "est. settlement date"))
        )

        if order_date:
            min_date = order_date if min_date is None or order_date < min_date else min_date
            max_date = order_date if max_date is None or order_date > max_date else max_date

        if status_stage == "settled":
            settled_count += 1
        if is_shop_ads:
            shop_ads_count += 1

        breakdown = {
            "currency": _clean_text(_get_col(row, col_map, "currency")) or "PHP",
            "items_sold": items_sold,
            "items_refunded": items_refunded,
            "indirect": _clean_text(_get_col(row, col_map, "indirect")),
            "commission_type": _clean_text(_get_col(row, col_map, "commission type")),
            "std_rate": std_rate,
            "ads_rate": ads_rate,
            "bonus_rate": bonus_rate,
            "partner_rate": partner_rate,
            "est_std": est_std,
            "est_ads": est_ads,
            "est_bonus": est_bonus,
            "act_std": act_std,
            "act_ads": act_ads,
            "act_bonus": act_bonus,
            "final_earned": final_earned,
        }

        items.append(
            ExtractedOrderItem(
                order_id=order_id,
                status_stage=status_stage,
                product_name_raw=product_name_raw,
                price=price,
                quantity=quantity,
                gmv=gmv,
                commission_rate=rate,
                est_commission=est_commission,
                actual_commission=actual_commission,
                settle_date_est=settle_date_est,
                is_shop_ads=is_shop_ads,
                order_date=order_date,
                confidence=1.0,
                sku_id=sku_id,
                product_id_tiktok=product_id_tiktok,
                shop_name=shop_name,
                order_type=order_type,
                content_id=content_id,
                content_type=content_type,
                est_commission_base=est_base,
                actual_commission_base=actual_base,
                settlement_date_actual=settlement_date_actual if status_stage == "settled" else None,
                commission_breakdown_json=json.dumps(breakdown),
            )
        )

    report = {
        "schema_mode": "tiktok_48col_affiliate" if is_tiktok_48 else "legacy_csv",
        "total_rows": len(df),
        "parsed_orders": len(items),
        "skipped_rows": skipped,
        "settled_orders": settled_count,
        "shop_ads_orders": shop_ads_count,
        "date_range": {"start": min_date, "end": max_date},
        "total_gmv": round(sum(i.gmv for i in items), 2),
        "total_est_commission": round(sum(i.est_commission or 0.0 for i in items), 2),
        "total_actual_commission": round(sum(i.actual_commission or 0.0 for i in items), 2),
        "warnings": warnings[:10],
    }
    logger.info("spreadsheet_orders_parsed", filename=filename, **{k: v for k, v in report.items() if k != "warnings"})
    return items, report


def parse_orders_spreadsheet(file_bytes: bytes, filename: str) -> List[ExtractedOrderItem]:
    """Backwards-compatible wrapper returning parsed order items."""
    items, _ = parse_orders_spreadsheet_detailed(file_bytes, filename)
    return items


def parse_content_spreadsheet(file_bytes: bytes, filename: str) -> List[Dict[str, Any]]:
    """Parse creator content/metrics CSV/XLSX rows."""
    df = _load_dataframe(file_bytes, filename)
    if df.empty:
        return []
    col_map = _normalize_header_map(list(df.columns))
    rows: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        rows.append(
            {
                "buffer_post_id": _clean_text(_get_col(row, col_map, "buffer_post_id", "post_id")),
                "tiktok_video_id": _clean_id(_get_col(row, col_map, "tiktok_video_id", "content id", "video_id")),
                "date": _parse_date_str(_get_col(row, col_map, "date", "posted_at", "order date")),
                "views": _clean_int(_get_col(row, col_map, "views", "video_views"), 0),
                "likes": _clean_int(_get_col(row, col_map, "likes"), 0),
                "comments": _clean_int(_get_col(row, col_map, "comments"), 0),
                "shares": _clean_int(_get_col(row, col_map, "shares"), 0),
                "hook_style": _clean_text(_get_col(row, col_map, "hook_style")),
            }
        )
    return rows
