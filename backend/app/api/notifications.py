from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.models.models import Notification, User
from backend.app.services.notifications.service import (
    list_notifications,
    mark_notifications_read,
    send_telegram_message,
)


async def _require_user_when_seeded(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Optional[User]:
    try:
        return await get_current_user(request, db)
    except HTTPException:
        has_users = (await db.execute(select(User.id).limit(1))).scalar_one_or_none()
        if has_users is None:
            return None
        raise


router = APIRouter(
    prefix="/api/notifications",
    tags=["Notifications"],
    dependencies=[Depends(_require_user_when_seeded)],
)


@router.get("")
async def get_notifications(
    limit: int = 30,
    unread_only: bool = False,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    return await list_notifications(db, limit=limit, unread_only=unread_only, account_id=account_id)


@router.post("/read-all")
async def mark_all_read(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    updated = await mark_notifications_read(db, notification_id=None, account_id=account_id)
    return {"ok": True, "updated": updated}


@router.post("/{notification_id}/read")
async def mark_one_read(
    notification_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    updated = await mark_notifications_read(db, notification_id=notification_id, account_id=account_id)
    if updated == 0:
        raise HTTPException(status_code=404, detail="Notification not found or already read")
    return {"ok": True, "updated": updated}


@router.post("/test-telegram")
async def dispatch_test_telegram(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    res = await send_telegram_message(
        db,
        "<b>TikTok Affiliate Autopilot — Test Alert</b>\nTelegram outbound notifications are active and connected.",
        parse_mode="HTML",
        account_id=account_id,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Telegram dispatch failed")
    return res


@router.delete("")
async def clear_notifications(
    read_only: bool = Query(default=False),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Delete read-only or all notifications for the active account."""
    stmt = delete(Notification).where(Notification.account_id == account_id)
    if read_only:
        stmt = stmt.where(Notification.is_read == True)
    res = await db.execute(stmt)
    await db.commit()
    return {"ok": True, "deleted_count": res.rowcount or 0, "read_only": read_only}


@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Delete a single notification belonging to the active account."""
    res = await db.execute(
        delete(Notification).where(
            Notification.id == notification_id,
            Notification.account_id == account_id,
        )
    )
    if (res.rowcount or 0) == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    await db.commit()
    return {"ok": True, "deleted_id": notification_id}
