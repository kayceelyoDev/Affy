"""Payout & Withdrawal Ledger CRUD and receipt serving endpoints."""

import html
import inspect
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.logging import logger
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import Order, User, Withdrawal
from backend.app.services.notifications.service import create_notification

router = APIRouter(
    prefix="/withdrawals",
    tags=["Withdrawals"],
    dependencies=[Depends(get_current_user)],
)


class CreateWithdrawalRequest(BaseModel):
    amount: float
    currency: str = "PHP"
    channel: str = "gcash"
    reference_no: Optional[str] = None
    withdrawal_date: Optional[str] = None
    status: str = "recorded"
    notes: Optional[str] = None
    notify_telegram: bool = False


class UpdateWithdrawalRequest(BaseModel):
    amount: Optional[float] = None
    currency: Optional[str] = None
    channel: Optional[str] = None
    reference_no: Optional[str] = None
    withdrawal_date: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


def _serialize_withdrawal(w: Withdrawal) -> Dict[str, Any]:
    return {
        "id": w.id,
        "account_id": w.account_id,
        "amount": round(float(w.amount or 0.0), 2),
        "currency": w.currency,
        "channel": w.channel,
        "reference_no": w.reference_no,
        "withdrawal_date": w.withdrawal_date,
        "status": w.status,
        "notes": w.notes,
        "receipt_path": w.receipt_path,
        "has_receipt": bool(w.receipt_path),
        "receipt_url": f"/api/withdrawals/{w.id}/receipt" if w.receipt_path else None,
        "source": w.source,
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
    }


def _resolve_safe_receipt_path(receipt_path: str) -> Optional[Path]:
    if not receipt_path:
        return None
    data_root = Path(settings.DATA_DIR).resolve()
    p = Path(receipt_path)
    candidate = p.resolve() if p.is_absolute() else (data_root / p).resolve()
    try:
        candidate.relative_to(data_root)
    except ValueError:
        return None
    return candidate


def _format_withdrawal_tg_safe(w: Withdrawal) -> str:
    try:
        from backend.app.services.notifications import templates as tmpl

        fn = getattr(tmpl, "format_withdrawal_logged", None)
        if callable(fn):
            sig = inspect.signature(fn)
            candidate_kwargs: Dict[str, Any] = {
                "withdrawal": w,
                "amount": w.amount,
                "currency": w.currency,
                "channel": w.channel,
                "reference_no": w.reference_no,
                "withdrawal_date": w.withdrawal_date,
                "status": w.status,
                "notes": w.notes,
            }
            accepted = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
            return str(fn(**accepted))
    except Exception:
        pass

    ref_line = f"\nRef: <code>{html.escape(w.reference_no)}</code>" if w.reference_no else ""
    notes_line = f"\nNotes: {html.escape(w.notes)}" if w.notes else ""
    return (
        f"💸 <b>Withdrawal Logged</b>\n"
        f"Amount: <b>{html.escape(w.currency)} {w.amount:,.2f}</b>\n"
        f"Channel: {html.escape(w.channel)}\n"
        f"Date: {html.escape(w.withdrawal_date)}{ref_line}{notes_line}"
    )


@router.get("")
async def list_withdrawals(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    channel: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """List account withdrawals with filters and settled-vs-withdrawn balance summary."""
    filters = [Withdrawal.account_id == account_id]
    if start_date:
        filters.append(Withdrawal.withdrawal_date >= start_date)
    if end_date:
        filters.append(Withdrawal.withdrawal_date <= end_date)
    if channel:
        filters.append(Withdrawal.channel == channel.strip().lower())
    if status:
        filters.append(Withdrawal.status == status.strip().lower())

    rows = (
        await db.execute(
            select(Withdrawal)
            .where(and_(*filters))
            .order_by(Withdrawal.withdrawal_date.desc(), Withdrawal.id.desc())
        )
    ).scalars().all()

    by_channel: Dict[str, float] = defaultdict(float)
    filtered_withdrawn = 0.0
    for w in rows:
        if w.status != "cancelled" or (status and status.strip().lower() == "cancelled"):
            amt = float(w.amount or 0.0)
            filtered_withdrawn += amt
            by_channel[w.channel] += amt

    all_non_cancelled_withdrawn = (
        await db.execute(
            select(func.coalesce(func.sum(Withdrawal.amount), 0.0)).where(
                Withdrawal.account_id == account_id,
                Withdrawal.status != "cancelled",
            )
        )
    ).scalar() or 0.0

    settled_commission = (
        await db.execute(
            select(func.coalesce(func.sum(Order.actual_commission), 0.0)).where(
                Order.account_id == account_id,
                Order.status_stage.not_in(["cancelled", "refunded"]),
                Order.actual_commission.is_not(None),
            )
        )
    ).scalar() or 0.0

    return {
        "account_id": account_id,
        "items": [_serialize_withdrawal(w) for w in rows],
        "summary": {
            "total_withdrawn": round(float(filtered_withdrawn), 2),
            "settled_commission": round(float(settled_commission), 2),
            "estimated_balance": round(float(settled_commission) - float(all_non_cancelled_withdrawn), 2),
            "count": len(rows),
            "by_channel": {k: round(v, 2) for k, v in by_channel.items()},
        },
    }


@router.post("")
async def create_withdrawal(
    req: CreateWithdrawalRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Record a new payout / withdrawal entry for the active account."""
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="Withdrawal amount must be greater than zero.")

    tz = await get_account_timezone(db, account_id)
    w_date = (req.withdrawal_date or "").strip() or today_str_in_tz(tz)

    w = Withdrawal(
        account_id=account_id,
        amount=round(float(req.amount), 2),
        currency=(req.currency or "PHP").strip().upper()[:16] or "PHP",
        channel=(req.channel or "gcash").strip().lower()[:64] or "gcash",
        reference_no=(req.reference_no or "").strip()[:128] or None,
        withdrawal_date=w_date[:16],
        status=(req.status or "recorded").strip().lower()[:32] or "recorded",
        notes=(req.notes or "").strip() or None,
        source="web",
    )
    db.add(w)
    await db.commit()
    await db.refresh(w)

    if req.notify_telegram:
        tg_text = _format_withdrawal_tg_safe(w)
        await create_notification(
            db,
            title=f"Withdrawal Logged ({w.currency} {w.amount:,.2f})",
            message=f"{w.channel.upper()} payout of {w.currency} {w.amount:,.2f} on {w.withdrawal_date}.",
            level="success",
            category="withdrawal",
            link="/withdrawals",
            send_telegram=True,
            telegram_text=tg_text,
            account_id=account_id,
        )
        await db.commit()

    return {"ok": True, **_serialize_withdrawal(w)}


@router.patch("/{withdrawal_id}")
async def update_withdrawal(
    withdrawal_id: int,
    req: UpdateWithdrawalRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Update any editable fields on an existing withdrawal record."""
    w = (
        await db.execute(
            select(Withdrawal).where(Withdrawal.id == withdrawal_id, Withdrawal.account_id == account_id)
        )
    ).scalar_one_or_none()
    if not w:
        raise HTTPException(status_code=404, detail="Withdrawal not found")

    if req.amount is not None:
        if req.amount <= 0:
            raise HTTPException(status_code=400, detail="Withdrawal amount must be greater than zero.")
        w.amount = round(float(req.amount), 2)
    if req.currency is not None:
        w.currency = req.currency.strip().upper()[:16] or w.currency
    if req.channel is not None:
        w.channel = req.channel.strip().lower()[:64] or w.channel
    if "reference_no" in req.model_fields_set:
        w.reference_no = (req.reference_no or "").strip()[:128] or None
    if req.withdrawal_date is not None:
        clean_date = req.withdrawal_date.strip()[:16]
        if not clean_date:
            raise HTTPException(status_code=400, detail="withdrawal_date cannot be empty")
        w.withdrawal_date = clean_date
    if req.status is not None:
        w.status = req.status.strip().lower()[:32] or w.status
    if "notes" in req.model_fields_set:
        w.notes = (req.notes or "").strip() or None

    await db.commit()
    await db.refresh(w)
    return {"ok": True, **_serialize_withdrawal(w)}


@router.delete("/{withdrawal_id}")
async def delete_withdrawal(
    withdrawal_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Delete a withdrawal record and clean up any attached receipt file."""
    w = (
        await db.execute(
            select(Withdrawal).where(Withdrawal.id == withdrawal_id, Withdrawal.account_id == account_id)
        )
    ).scalar_one_or_none()
    if not w:
        raise HTTPException(status_code=404, detail="Withdrawal not found")

    if w.receipt_path:
        safe_path = _resolve_safe_receipt_path(w.receipt_path)
        if safe_path and safe_path.exists() and safe_path.is_file():
            try:
                safe_path.unlink()
            except Exception as exc:
                logger.warning("Failed deleting withdrawal receipt file", path=str(safe_path), error=str(exc))

    await db.delete(w)
    await db.commit()
    return {"ok": True, "deleted_id": withdrawal_id}


@router.get("/{withdrawal_id}/receipt")
async def get_withdrawal_receipt(
    withdrawal_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Serve the stored receipt image for a withdrawal owned by the active account."""
    w = (
        await db.execute(
            select(Withdrawal).where(Withdrawal.id == withdrawal_id, Withdrawal.account_id == account_id)
        )
    ).scalar_one_or_none()
    if not w or not w.receipt_path:
        raise HTTPException(status_code=404, detail="Withdrawal receipt not found")

    safe_path = _resolve_safe_receipt_path(w.receipt_path)
    if not safe_path or not safe_path.exists() or not safe_path.is_file():
        raise HTTPException(status_code=404, detail="Receipt file not found on disk")

    return FileResponse(safe_path)
