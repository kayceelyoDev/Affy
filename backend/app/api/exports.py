"""Export download, Telegram document delivery, and Google Sheets sync endpoints."""

import html
import inspect
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import Account, User
from backend.app.services.exports import (
    build_dataset_rows,
    push_to_google_sheets,
    render_csv_bytes,
    render_xlsx_bytes,
)
from backend.app.services.feature_flags import is_feature_enabled
from backend.app.services.notifications.service import resolve_telegram_config

router = APIRouter(
    prefix="/exports",
    tags=["Exports"],
    dependencies=[Depends(get_current_user)],
)


class TelegramExportRequest(BaseModel):
    dataset: str = "orders"
    format: str = "xlsx"
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class GoogleSheetsExportRequest(BaseModel):
    dataset: str = "orders"
    spreadsheet_id: Optional[str] = None
    sheet_name: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None


def _build_export_bytes(
    data: Dict[str, Any],
    dataset: str,
    fmt: str,
    date_tag: str,
) -> tuple[bytes, str, str]:
    clean_fmt = (fmt or "csv").strip().lower()
    if clean_fmt not in ("csv", "xlsx"):
        raise HTTPException(status_code=400, detail="format must be 'csv' or 'xlsx'")

    ds = (dataset or "").strip().lower()
    if ds == "full_workbook":
        if clean_fmt != "xlsx":
            raise HTTPException(status_code=400, detail="full_workbook export only supports format='xlsx'")
        content = render_xlsx_bytes(data["sheets"])
        filename = f"autopilot_full_workbook_{date_tag}.xlsx"
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return content, filename, media_type

    if clean_fmt == "xlsx":
        sheet_title = str(data.get("title") or ds.title())
        content = render_xlsx_bytes({sheet_title: (data["columns"], data["rows"])})
        filename = f"autopilot_{ds}_{date_tag}.xlsx"
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return content, filename, media_type

    content = render_csv_bytes(data["columns"], data["rows"])
    filename = f"autopilot_{ds}_{date_tag}.csv"
    media_type = "text/csv; charset=utf-8"
    return content, filename, media_type


def _format_caption_safe(
    dataset: str,
    fmt: str,
    account_name: str,
    summary: Dict[str, Any],
    start_date: Optional[str],
    end_date: Optional[str],
) -> str:
    try:
        from backend.app.services.notifications import templates as tmpl

        fn = getattr(tmpl, "format_export_caption", None)
        if callable(fn):
            sig = inspect.signature(fn)
            candidate_kwargs: Dict[str, Any] = {
                "dataset": dataset,
                "fmt": fmt,
                "format": fmt,
                "account_name": account_name,
                "summary": summary,
                "row_count": summary.get("count") or summary.get("orders_count") or summary.get("days") or 0,
                "start_date": start_date,
                "end_date": end_date,
            }
            accepted = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
            return str(fn(**accepted))
    except Exception:
        pass

    range_str = f"{start_date or 'start'} → {end_date or 'latest'}" if (start_date or end_date) else "All dates"
    return (
        f"📊 <b>Export: {html.escape(dataset.upper())}</b> ({html.escape(fmt.upper())})\n"
        f"Account: {html.escape(account_name)}\n"
        f"Range: {html.escape(range_str)}"
    )


@router.get("/{dataset}")
async def download_export(
    dataset: str,
    format: str = Query(default="csv"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Download an account-scoped dataset as CSV or styled XLSX."""
    try:
        data = await build_dataset_rows(
            db,
            account_id=account_id,
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    tz = await get_account_timezone(db, account_id)
    date_tag = today_str_in_tz(tz)
    content, filename, media_type = _build_export_bytes(data, dataset, format, date_tag)

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/telegram")
async def send_export_to_telegram(
    req: TelegramExportRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Build CSV/XLSX export and deliver it as a Telegram document attachment."""
    if not await is_feature_enabled(db, "feature_telegram_exports", account_id):
        raise HTTPException(
            status_code=403,
            detail="Telegram File & Report Exports feature is disabled for this account.",
        )

    token, chat_ids = await resolve_telegram_config(db, account_id=account_id)
    if not token:
        raise HTTPException(status_code=400, detail="TELEGRAM_BOT_TOKEN not configured in vault.")
    if not chat_ids:
        raise HTTPException(
            status_code=400,
            detail="No Telegram Chat ID configured. Open Telegram bot, send /start, and detect chat ID in Settings.",
        )

    try:
        data = await build_dataset_rows(
            db,
            account_id=account_id,
            dataset=req.dataset,
            start_date=req.start_date,
            end_date=req.end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    tz = await get_account_timezone(db, account_id)
    date_tag = today_str_in_tz(tz)
    content, filename, _ = _build_export_bytes(data, req.dataset, req.format, date_tag)

    acct = await db.get(Account, account_id)
    acct_name = acct.name if acct else f"Account #{account_id}"
    caption = _format_caption_safe(
        dataset=req.dataset,
        fmt=req.format,
        account_name=acct_name,
        summary=data.get("summary") or {},
        start_date=req.start_date,
        end_date=req.end_date,
    )

    from backend.app.services.notifications.service import send_telegram_document

    sent_targets = []
    errors = []
    for cid in chat_ids:
        res = await send_telegram_document(
            token,
            cid,
            content,
            filename,
            caption=caption,
            parse_mode="HTML",
        )
        if res.get("ok"):
            sent_targets.append(cid)
        else:
            errors.append(f"chat {cid}: {res.get('error') or 'sendDocument failed'}")

    if not sent_targets:
        raise HTTPException(status_code=400, detail="; ".join(errors) or "Telegram document dispatch failed")

    return {
        "ok": True,
        "dataset": req.dataset,
        "format": req.format,
        "filename": filename,
        "targets": sent_targets,
        "errors": errors,
    }


@router.post("/google-sheets")
async def export_to_google_sheets(
    req: GoogleSheetsExportRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Sync an export dataset directly into a Google Spreadsheet via Sheets API v4."""
    try:
        return await push_to_google_sheets(
            db,
            account_id=account_id,
            dataset=req.dataset,
            spreadsheet_id=req.spreadsheet_id,
            sheet_name=req.sheet_name,
            start_date=req.start_date,
            end_date=req.end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Google Sheets sync failed: {exc}") from exc
