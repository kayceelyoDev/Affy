import html
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import logger
from backend.app.models.models import Notification, Schedule
from backend.app.services.account_config import get_setting
from backend.app.services.vault import vault_service


async def resolve_telegram_config(db: AsyncSession, account_id: int = 1) -> Tuple[Optional[str], List[str]]:
    """Read TELEGRAM_BOT_TOKEN and allowed chat IDs from SecretsVault + Setting/env for account_id."""
    acct_id = int(account_id or 1)
    token = await vault_service.get_secret(db, "TELEGRAM_BOT_TOKEN", account_id=acct_id)
    if not token and acct_id == 1:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() or None
    elif token:
        token = token.strip()

    chat_ids_raw = await vault_service.get_secret(db, "TELEGRAM_CHAT_ID", account_id=acct_id)
    if not chat_ids_raw:
        chat_ids_raw = await get_setting(db, "TELEGRAM_ALLOWED_CHAT_IDS", account_id=acct_id)
    if not chat_ids_raw:
        chat_ids_raw = await get_setting(db, "TELEGRAM_ALLOWED_CHATS", account_id=acct_id)
    if not chat_ids_raw:
        chat_ids_raw = await get_setting(db, "TELEGRAM_CHAT_ID", account_id=acct_id)
    if not chat_ids_raw and acct_id == 1:
        chat_ids_raw = os.environ.get("TELEGRAM_ALLOWED_CHATS", "")

    chat_ids: List[str] = []
    for part in re.split(r"[\s,]+", (chat_ids_raw or "").strip()):
        cleaned = part.strip()
        if cleaned and cleaned not in chat_ids:
            chat_ids.append(cleaned)
    return token, chat_ids


def _split_telegram_chunks(text: str, limit: int = 3900) -> List[str]:
    if len(text) <= limit:
        return [text]
    chunks: List[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, limit)
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")
    return chunks


async def send_telegram_message(
    db: AsyncSession,
    text: str,
    chat_ids: Optional[List[str]] = None,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Optional[Dict[str, Any]] = None,
    account_id: int = 1,
) -> Dict[str, Any]:
    """Send an outbound Telegram message to configured chat IDs without failing silently."""
    token, configured_chats = await resolve_telegram_config(db, account_id=account_id)
    targets = chat_ids if chat_ids is not None else configured_chats

    if not token:
        return {"ok": False, "sent": 0, "error": "TELEGRAM_BOT_TOKEN not configured in vault."}
    if not targets:
        return {
            "ok": False,
            "sent": 0,
            "error": "No Telegram Chat ID configured. Open Telegram bot and send /start, then click 'Detect Chat ID' in Settings.",
        }

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks = _split_telegram_chunks(text)
    sent_count = 0
    errors: List[str] = []

    async with httpx.AsyncClient(timeout=12.0) as client:
        for cid in targets:
            for idx, chunk in enumerate(chunks):
                payload: Dict[str, Any] = {"chat_id": cid, "text": chunk}
                if parse_mode:
                    payload["parse_mode"] = parse_mode
                if reply_markup and idx == len(chunks) - 1:
                    payload["reply_markup"] = reply_markup
                try:
                    resp = await client.post(url, json=payload)
                    data = resp.json()
                    if resp.status_code == 200 and data.get("ok"):
                        sent_count += 1
                    else:
                        # Retry once as plain text if HTML entity parsing failed
                        if parse_mode and "parse" in str(data.get("description", "")).lower():
                            plain_payload = {"chat_id": cid, "text": re.sub(r"<[^>]+>", "", chunk)}
                            resp2 = await client.post(url, json=plain_payload)
                            if resp2.status_code == 200 and resp2.json().get("ok"):
                                sent_count += 1
                                continue
                        err_desc = data.get("description") or f"HTTP {resp.status_code}"
                        errors.append(f"chat {cid}: {err_desc}")
                except Exception as exc:
                    errors.append(f"chat {cid}: {exc}")

    return {
        "ok": sent_count > 0 and not errors,
        "sent": sent_count,
        "targets": targets,
        "error": "; ".join(errors) if errors else None,
    }


async def send_telegram_document(
    bot_token: str,
    chat_id: str,
    file_bytes: bytes,
    filename: str,
    caption: str = "",
    parse_mode: str = "HTML",
) -> Tuple[bool, Optional[str]]:
    """Send a binary document (e.g. XLSX/CSV) to a Telegram chat via multipart /sendDocument."""
    if not bot_token:
        return False, "TELEGRAM_BOT_TOKEN not configured."
    if not chat_id:
        return False, "No Telegram chat_id provided."

    url = f"https://api.telegram.org/bot{bot_token}/sendDocument"
    clean_caption = (caption or "")[:1024]
    data: Dict[str, Any] = {"chat_id": str(chat_id)}
    if clean_caption:
        data["caption"] = clean_caption
        if parse_mode:
            data["parse_mode"] = parse_mode

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                url,
                data=data,
                files={"document": (filename, file_bytes)},
            )
            payload = resp.json()
            if resp.status_code == 200 and payload.get("ok"):
                return True, None

            if parse_mode and clean_caption and "parse" in str(payload.get("description", "")).lower():
                plain_data = {
                    "chat_id": str(chat_id),
                    "caption": re.sub(r"<[^>]+>", "", clean_caption)[:1024],
                }
                resp2 = await client.post(
                    url,
                    data=plain_data,
                    files={"document": (filename, file_bytes)},
                )
                payload2 = resp2.json()
                if resp2.status_code == 200 and payload2.get("ok"):
                    return True, None
                return False, payload2.get("description") or f"HTTP {resp2.status_code}"

            return False, payload.get("description") or f"HTTP {resp.status_code}"
    except Exception as exc:
        return False, str(exc)


async def detect_telegram_chats(
    db: AsyncSession,
    token_override: Optional[str] = None,
    account_id: int = 1,
) -> Dict[str, Any]:
    """Poll recent Telegram bot updates (or auto-save chat_ids found) so user never needs @userinfobot."""
    token = (token_override or "").strip() or (await resolve_telegram_config(db, account_id=account_id))[0]
    if not token:
        return {"ok": False, "chats": [], "error": "TELEGRAM_BOT_TOKEN not configured."}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            me_resp = await client.get(f"https://api.telegram.org/bot{token}/getMe")
            me_data = me_resp.json()
            if not me_data.get("ok"):
                return {"ok": False, "chats": [], "error": me_data.get("description", "Invalid bot token")}
            bot_info = me_data.get("result", {})

            upd_resp = await client.get(
                f"https://api.telegram.org/bot{token}/getUpdates",
                params={"limit": 25, "timeout": 0},
            )
            upd_data = upd_resp.json()
            if not upd_data.get("ok"):
                err = upd_data.get("description", "getUpdates failed")
                return {
                    "ok": False,
                    "bot": bot_info,
                    "chats": [],
                    "error": f"{err} (Note: if Telegram webhook is set elsewhere, clear it or run inside bot container.)",
                }

            seen: Dict[str, Dict[str, Any]] = {}
            for u in upd_data.get("result", []):
                msg = u.get("message") or u.get("edited_message") or (u.get("callback_query") or {}).get("message")
                if not msg:
                    continue
                chat = msg.get("chat") or {}
                cid = chat.get("id")
                if cid is None:
                    continue
                cid_str = str(cid)
                if cid_str not in seen:
                    seen[cid_str] = {
                        "chat_id": cid_str,
                        "username": chat.get("username"),
                        "first_name": chat.get("first_name"),
                        "type": chat.get("type", "private"),
                    }

            return {
                "ok": True,
                "bot": {"username": bot_info.get("username"), "id": bot_info.get("id")},
                "chats": list(seen.values()),
            }
    except Exception as exc:
        return {"ok": False, "chats": [], "error": str(exc)}


async def create_notification(
    db: AsyncSession,
    title: str,
    message: str,
    level: str = "info",
    category: str = "system",
    link: Optional[str] = None,
    send_telegram: bool = False,
    telegram_text: Optional[str] = None,
    account_id: int = 1,
) -> Notification:
    """Create an in-app Notification row and optionally dispatch to Telegram."""
    acct_id = int(account_id or 1)
    notif = Notification(
        account_id=acct_id,
        level=level,
        category=category,
        title=title[:160],
        message=message,
        link=link,
        is_read=False,
    )
    db.add(notif)
    await db.flush()

    if send_telegram:
        tg_body = telegram_text or f"<b>{html.escape(title)}</b>\n{html.escape(message)}"
        res = await send_telegram_message(db, tg_body, parse_mode="HTML", account_id=acct_id)
        if not res.get("ok"):
            logger.warning("notification_telegram_dispatch_failed", title=title, account_id=acct_id, error=res.get("error"))

    return notif


async def list_notifications(
    db: AsyncSession,
    limit: int = 30,
    unread_only: bool = False,
    account_id: int = 1,
) -> Dict[str, Any]:
    acct_id = int(account_id or 1)
    stmt = select(Notification).where(Notification.account_id == acct_id)
    if unread_only:
        stmt = stmt.where(Notification.is_read == False)
    stmt = stmt.order_by(Notification.created_at.desc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()

    unread_count = (
        await db.execute(
            select(func.count(Notification.id)).where(
                Notification.account_id == acct_id,
                Notification.is_read == False,
            )
        )
    ).scalar() or 0

    return {
        "unread_count": int(unread_count),
        "items": [
            {
                "id": n.id,
                "account_id": n.account_id,
                "level": n.level,
                "category": n.category,
                "title": n.title,
                "message": n.message,
                "link": n.link,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in rows
        ],
    }


async def mark_notifications_read(
    db: AsyncSession,
    notification_id: Optional[int] = None,
    account_id: int = 1,
) -> int:
    acct_id = int(account_id or 1)
    stmt = update(Notification).where(Notification.account_id == acct_id).values(is_read=True)
    if notification_id is not None:
        stmt = stmt.where(Notification.id == notification_id)
    else:
        stmt = stmt.where(Notification.is_read == False)
    res = await db.execute(stmt)
    await db.commit()
    return res.rowcount or 0


async def notify_plan_render_batch_complete(db: AsyncSession, slot: Any) -> bool:
    """
    Notify Telegram & In-App Notification bell once all queued renders for a daily Plan have finished.
    Returns True if a notification was dispatched, False if renders are still pending or already notified.
    """
    from datetime import datetime, timedelta
    import json
    from backend.app.models.models import Account, Plan, PlanSlot, Product, RenderJob, Schedule
    from backend.app.services.account_config import get_publisher_provider
    from backend.app.services.notifications.templates import format_render_batch_complete

    if not slot or not getattr(slot, "plan_id", None):
        return False

    acct_id = int(getattr(slot, "account_id", 1) or 1)
    plan = await db.get(Plan, slot.plan_id)
    if not plan:
        return False

    plan_slots = (
        await db.execute(
            select(PlanSlot).where(PlanSlot.plan_id == plan.id).order_by(PlanSlot.slot_index.asc())
        )
    ).scalars().all()
    slot_ids = [s.id for s in plan_slots]
    if not slot_ids:
        return False

    jobs = (
        await db.execute(
            select(RenderJob)
            .where(RenderJob.plan_slot_id.in_(slot_ids))
            .order_by(RenderJob.created_at.asc())
        )
    ).scalars().all()
    if not jobs or any(j.status in ("pending", "rendering") for j in jobs):
        return False

    latest_batch_window = max(
        (j.created_at for j in jobs if j.created_at), default=datetime.utcnow()
    ) - timedelta(seconds=30)
    notif_title = f"Videos Ready for Review ({plan.date})"
    existing_notif = (
        await db.execute(
            select(Notification)
            .where(
                Notification.account_id == acct_id,
                Notification.title == notif_title,
                Notification.created_at >= latest_batch_window,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing_notif:
        return False

    notify_tg = True
    sched_id = "video_render_pipeline" if acct_id == 1 else f"acct_{acct_id}_video_render_pipeline"
    sched = await db.get(Schedule, sched_id)
    if sched and sched.settings_json:
        try:
            notify_tg = bool(json.loads(sched.settings_json).get("notify_telegram", True))
        except Exception:
            notify_tg = True

    latest_by_slot: Dict[int, RenderJob] = {}
    for j in jobs:
        if j.plan_slot_id:
            latest_by_slot[j.plan_slot_id] = j

    rendered_items: List[Dict[str, Any]] = []
    failed_items: List[Dict[str, Any]] = []
    for s in plan_slots:
        j = latest_by_slot.get(s.id)
        if not j:
            continue
        prod = await db.get(Product, s.product_id) if s.product_id else None
        pname = prod.name if prod else (j.title or f"Slot #{s.slot_index + 1}")
        if j.status == "completed":
            rendered_items.append({
                "product_name": pname,
                "style_id": j.style_id or "default",
                "duration": j.duration,
                "scheduled_time": s.scheduled_time,
                "slot_index": s.slot_index,
            })
        elif j.status == "failed":
            failed_items.append({
                "product_name": pname,
                "error": j.error_message or "Render failed",
                "scheduled_time": s.scheduled_time,
                "slot_index": s.slot_index,
            })

    ok_count = len(rendered_items)
    fail_count = len(failed_items)
    summary_text = f"{ok_count} video(s) generated for {plan.date} and ready for review."
    if fail_count:
        summary_text += f" ({fail_count} failed)"

    acct = await db.get(Account, acct_id)
    acct_label = f"{acct.name} ({acct.handle})" if (acct and acct.handle) else (acct.name if acct else f"Account #{acct_id}")
    provider = await get_publisher_provider(db, acct_id)
    dispatch_mode = (await get_setting(db, "ZERNIO_DISPATCH_MODE", account_id=acct_id) or "app_schedule").strip().lower()
    tg_html = format_render_batch_complete(
        account_label=acct_label,
        date_str=plan.date,
        rendered=rendered_items,
        failed=failed_items,
        provider=provider,
        dispatch_mode=dispatch_mode,
    )

    await create_notification(
        db,
        title=notif_title,
        message=summary_text,
        level="warn" if fail_count and ok_count == 0 else "success",
        category="render",
        link="/videos",
        send_telegram=notify_tg,
        telegram_text=tg_html,
        account_id=acct_id,
    )
    await db.commit()
    return True
