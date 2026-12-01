"""Non-secret account data backup & non-destructive restore service."""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.models import (
    Account,
    Alias,
    AuditLog,
    Clip,
    DataBackup,
    Order,
    OrderEvent,
    Plan,
    PlanSlot,
    Post,
    PostMetricDaily,
    Product,
    Schedule,
    Setting,
    Withdrawal,
)
from backend.app.services.account_config import get_setting, set_setting
from backend.app.services.vault import unscope_key


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if isinstance(dt, datetime) else None


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val or not isinstance(val, str):
        return None
    try:
        cleaned = val.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        return dt
    except Exception:
        return None


def _resolve_backup_path(stored_path: str) -> Path:
    p = Path(stored_path)
    if p.is_absolute():
        return p
    return Path(settings.DATA_DIR) / p


def _safe_label(label: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (label or "backup").strip()).strip("_")
    return (cleaned[:48] if cleaned else "backup")


async def create_account_backup(
    db: AsyncSession,
    account_id: int,
    label: str,
    scope: str = "full",
    created_by: str = "system",
) -> DataBackup:
    """Export non-secret account data to JSON on disk and record a DataBackup row."""
    acct_id = int(account_id or 1)
    acct = await db.get(Account, acct_id)
    if not acct:
        raise ValueError(f"Account #{acct_id} not found")

    # 1. Non-secret settings scoped to account_id
    all_settings = (await db.execute(select(Setting).where(Setting.is_secret == False))).scalars().all()
    exported_settings: List[Dict[str, Any]] = []
    for s in all_settings:
        raw_key = unscope_key(s.key, acct_id)
        if raw_key is not None:
            exported_settings.append(
                {
                    "key": raw_key,
                    "value": s.value,
                    "description": s.description,
                    "updated_at": _iso(s.updated_at),
                }
            )

    schedules = (await db.execute(select(Schedule).where(Schedule.account_id == acct_id))).scalars().all()
    products = (await db.execute(select(Product).where(Product.account_id == acct_id))).scalars().all()
    aliases = (await db.execute(select(Alias).where(Alias.account_id == acct_id))).scalars().all()
    clips = (await db.execute(select(Clip).where(Clip.account_id == acct_id))).scalars().all()
    orders = (await db.execute(select(Order).where(Order.account_id == acct_id))).scalars().all()
    order_events = (await db.execute(select(OrderEvent).where(OrderEvent.account_id == acct_id))).scalars().all()
    posts = (await db.execute(select(Post).where(Post.account_id == acct_id))).scalars().all()
    post_metrics = (
        await db.execute(select(PostMetricDaily).where(PostMetricDaily.account_id == acct_id))
    ).scalars().all()
    plans = (await db.execute(select(Plan).where(Plan.account_id == acct_id))).scalars().all()
    plan_slots = (await db.execute(select(PlanSlot).where(PlanSlot.account_id == acct_id))).scalars().all()
    withdrawals = (await db.execute(select(Withdrawal).where(Withdrawal.account_id == acct_id))).scalars().all()

    payload: Dict[str, Any] = {
        "schema_version": 1,
        "exported_at": datetime.utcnow().isoformat(),
        "account_id": acct_id,
        "label": label,
        "scope": scope,
        "account": {
            "id": acct.id,
            "slug": acct.slug,
            "name": acct.name,
            "handle": acct.handle,
            "color": acct.color,
            "notes": acct.notes,
            "is_default": bool(acct.is_default),
            "is_active": bool(acct.is_active),
            "created_at": _iso(acct.created_at),
            "updated_at": _iso(acct.updated_at),
        },
        "settings": exported_settings,
        "schedules": [
            {
                "id": sc.id,
                "job_type": sc.job_type,
                "name": sc.name,
                "description": sc.description,
                "cron_expression": sc.cron_expression,
                "enabled": bool(sc.enabled),
                "timezone": sc.timezone,
                "settings_json": sc.settings_json,
                "last_run_at": _iso(sc.last_run_at),
                "last_status": sc.last_status,
            }
            for sc in schedules
        ],
        "products": [
            {
                "id": p.id,
                "name": p.name,
                "category": p.category,
                "folder_path": p.folder_path,
                "commission_rate": p.commission_rate,
                "margin_rate": p.margin_rate,
                "target_demographic": p.target_demographic,
                "active": bool(p.active),
                "hook_ideas": p.hook_ideas,
                "tiktok_product_id": p.tiktok_product_id,
                "tiktok_product_url": p.tiktok_product_url,
                "created_at": _iso(p.created_at),
            }
            for p in products
        ],
        "aliases": [
            {
                "id": a.id,
                "product_id": a.product_id,
                "raw_alias": a.raw_alias,
                "normalized_alias": a.normalized_alias,
                "confidence": a.confidence,
                "status": a.status,
                "created_at": _iso(a.created_at),
            }
            for a in aliases
        ],
        "clips": [
            {
                "id": c.id,
                "product_id": c.product_id,
                "file_path": c.file_path,
                "filename": c.filename,
                "size_bytes": c.size_bytes,
                "duration_seconds": c.duration_seconds,
                "width": c.width,
                "height": c.height,
                "fps": c.fps,
                "codec": c.codec,
                "is_hdr": bool(c.is_hdr),
                "has_audio": bool(c.has_audio),
                "is_silent": bool(c.is_silent),
                "status": c.status,
                "rotation": c.rotation,
                "content_hash": c.content_hash,
                "use_count": c.use_count,
                "favorite": bool(c.favorite),
                "created_at": _iso(c.created_at),
            }
            for c in clips
        ],
        "orders": [
            {
                "id": o.id,
                "order_id": o.order_id,
                "status_stage": o.status_stage,
                "product_id": o.product_id,
                "product_name_raw": o.product_name_raw,
                "price": o.price,
                "quantity": o.quantity,
                "gmv": o.gmv,
                "commission_rate": o.commission_rate,
                "est_commission": o.est_commission,
                "actual_commission": o.actual_commission,
                "settle_date_est": o.settle_date_est,
                "settle_date_changes": o.settle_date_changes,
                "is_shop_ads": bool(o.is_shop_ads),
                "matched_post_id": o.matched_post_id,
                "confidence": o.confidence,
                "order_date": o.order_date,
                "sku_id": o.sku_id,
                "product_id_tiktok": o.product_id_tiktok,
                "shop_name": o.shop_name,
                "order_type": o.order_type,
                "content_id": o.content_id,
                "content_type": o.content_type,
                "est_commission_base": o.est_commission_base,
                "actual_commission_base": o.actual_commission_base,
                "commission_breakdown_json": o.commission_breakdown_json,
                "source": o.source,
                "source_priority": o.source_priority,
                "attribution_method": o.attribution_method,
                "settlement_date_actual": o.settlement_date_actual,
                "extra_json": o.extra_json,
                "created_at": _iso(o.created_at),
            }
            for o in orders
        ],
        "order_events": [
            {
                "id": oe.id,
                "order_id": oe.order_id,
                "upload_id": oe.upload_id,
                "source": oe.source,
                "old_stage": oe.old_stage,
                "new_stage": oe.new_stage,
                "old_actual_commission": oe.old_actual_commission,
                "new_actual_commission": oe.new_actual_commission,
                "changes_json": oe.changes_json,
                "created_at": _iso(oe.created_at),
            }
            for oe in order_events
        ],
        "posts": [
            {
                "id": p.id,
                "product_id": p.product_id,
                "render_id": p.render_id,
                "publish_provider": p.publish_provider,
                "buffer_post_id": p.buffer_post_id,
                "zernio_post_id": p.zernio_post_id,
                "tiktok_video_id": p.tiktok_video_id,
                "publish_status_detail": p.publish_status_detail,
                "caption": p.caption,
                "caption_fingerprint": p.caption_fingerprint,
                "hook_style": p.hook_style,
                "style_id": p.style_id,
                "media_url": p.media_url,
                "mode": p.mode,
                "scheduled_for": _iso(p.scheduled_for),
                "posted_at": _iso(p.posted_at),
                "status": p.status,
                "error_message": p.error_message,
                "extra_json": p.extra_json,
                "metrics_updated_at": _iso(p.metrics_updated_at),
                "tiktok_item_id": p.tiktok_item_id,
                "external_link": p.external_link,
                "created_at": _iso(p.created_at),
            }
            for p in posts
        ],
        "post_metrics_daily": [
            {
                "id": m.id,
                "post_id": m.post_id,
                "date": m.date,
                "views": m.views,
                "likes": m.likes,
                "comments": m.comments,
                "shares": m.shares,
                "reach": m.reach,
                "engagement_rate": m.engagement_rate,
                "watch_time_min": m.watch_time_min,
                "avg_watch_time_sec": m.avg_watch_time_sec,
                "source": m.source,
                "created_at": _iso(m.created_at),
            }
            for m in post_metrics
        ],
        "plans": [
            {
                "id": pl.id,
                "date": pl.date,
                "status": pl.status,
                "dry_run": bool(pl.dry_run),
                "created_at": _iso(pl.created_at),
            }
            for pl in plans
        ],
        "plan_slots": [
            {
                "id": ps.id,
                "plan_id": ps.plan_id,
                "slot_index": ps.slot_index,
                "scheduled_time": ps.scheduled_time,
                "product_id": ps.product_id,
                "style_id": ps.style_id,
                "hook_style": ps.hook_style,
                "hook_text": ps.hook_text,
                "reason": ps.reason,
                "locked": bool(ps.locked),
                "source": ps.source,
                "status": ps.status,
                "render_id": ps.render_id,
                "post_id": ps.post_id,
                "slot_type": ps.slot_type,
                "points_snapshot": ps.points_snapshot,
                "selection_json": ps.selection_json,
                "created_at": _iso(ps.created_at),
            }
            for ps in plan_slots
        ],
        "withdrawals": [
            {
                "id": w.id,
                "amount": w.amount,
                "currency": w.currency,
                "channel": w.channel,
                "reference_no": w.reference_no,
                "withdrawal_date": w.withdrawal_date,
                "status": w.status,
                "notes": w.notes,
                "receipt_path": w.receipt_path,
                "source": w.source,
                "telegram_chat_id": w.telegram_chat_id,
                "telegram_message_id": w.telegram_message_id,
                "created_at": _iso(w.created_at),
            }
            for w in withdrawals
        ],
    }

    counts = {
        "settings": len(exported_settings),
        "schedules": len(schedules),
        "products": len(products),
        "aliases": len(aliases),
        "clips": len(clips),
        "orders": len(orders),
        "order_events": len(order_events),
        "posts": len(posts),
        "post_metrics_daily": len(post_metrics),
        "plans": len(plans),
        "plan_slots": len(plan_slots),
        "withdrawals": len(withdrawals),
    }

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    safe_lbl = _safe_label(label)
    rel_dir = Path("backups") / f"account_{acct_id}"
    abs_dir = Path(settings.DATA_DIR) / rel_dir
    abs_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{ts}_{safe_lbl}.json"
    abs_file = abs_dir / filename
    counter = 1
    while abs_file.exists():
        filename = f"{ts}_{counter}_{safe_lbl}.json"
        abs_file = abs_dir / filename
        counter += 1

    abs_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    size_bytes = abs_file.stat().st_size
    rel_file = (rel_dir / filename).as_posix()

    backup = DataBackup(
        account_id=acct_id,
        label=(label or "Backup")[:160],
        scope=(scope or "full")[:64],
        file_path=rel_file,
        size_bytes=size_bytes,
        summary_json=json.dumps(counts),
        created_by=(created_by or "system")[:64],
    )
    db.add(backup)
    await db.commit()
    await db.refresh(backup)
    return backup


async def list_account_backups(db: AsyncSession, account_id: int) -> List[Dict[str, Any]]:
    """List recorded backups for an account ordered newest first."""
    acct_id = int(account_id or 1)
    rows = (
        await db.execute(
            select(DataBackup)
            .where(DataBackup.account_id == acct_id)
            .order_by(DataBackup.created_at.desc(), DataBackup.id.desc())
        )
    ).scalars().all()

    items: List[Dict[str, Any]] = []
    for b in rows:
        summary: Dict[str, Any] = {}
        if b.summary_json:
            try:
                summary = json.loads(b.summary_json)
            except Exception:
                summary = {}
        abs_path = _resolve_backup_path(b.file_path)
        items.append(
            {
                "id": b.id,
                "account_id": b.account_id,
                "label": b.label,
                "scope": b.scope,
                "file_path": b.file_path,
                "size_bytes": b.size_bytes,
                "summary": summary,
                "created_by": b.created_by,
                "created_at": b.created_at.isoformat() if b.created_at else None,
                "file_exists": abs_path.exists() and abs_path.is_file(),
            }
        )
    return items


async def get_backup_file_path(db: AsyncSession, account_id: int, backup_id: int) -> Path:
    """Resolve and validate the JSON archive file path for an account backup."""
    acct_id = int(account_id or 1)
    backup = (
        await db.execute(
            select(DataBackup).where(DataBackup.id == backup_id, DataBackup.account_id == acct_id)
        )
    ).scalar_one_or_none()
    if not backup:
        raise ValueError("Backup not found")
    abs_path = _resolve_backup_path(backup.file_path)
    if not abs_path.exists() or not abs_path.is_file():
        raise FileNotFoundError("Backup archive file not found on disk")
    return abs_path


async def restore_account_backup(db: AsyncSession, account_id: int, backup_id: int) -> Dict[str, Any]:
    """Non-destructively restore missing records from an account backup JSON file."""
    acct_id = int(account_id or 1)
    abs_path = await get_backup_file_path(db, acct_id, backup_id)
    try:
        data = json.loads(abs_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Corrupt backup archive JSON: {exc}") from exc

    restored: Dict[str, int] = {
        "settings": 0,
        "products": 0,
        "aliases": 0,
        "posts": 0,
        "post_metrics_daily": 0,
        "orders": 0,
        "plans": 0,
        "plan_slots": 0,
        "withdrawals": 0,
    }
    skipped: Dict[str, int] = {k: 0 for k in restored}

    # 1. Settings (missing keys only; never overwrite newer settings)
    for item in data.get("settings") or []:
        key = item.get("key")
        val = item.get("value")
        if not key or val is None:
            continue
        existing = await get_setting(db, key, account_id=acct_id, follow_link=False)
        if existing is not None:
            skipped["settings"] += 1
            continue
        await set_setting(
            db,
            key=key,
            value=str(val),
            account_id=acct_id,
            description=item.get("description"),
            actor="backup_restore",
            detach_link=False,
            commit=False,
        )
        restored["settings"] += 1

    # 2. Products
    existing_prods = (await db.execute(select(Product).where(Product.account_id == acct_id))).scalars().all()
    by_prod_name = {p.name.strip().lower(): p for p in existing_prods}
    by_prod_folder = {p.folder_path: p for p in existing_prods if p.folder_path}
    prod_id_map: Dict[int, int] = {}

    for item in data.get("products") or []:
        old_id = item.get("id")
        name = (item.get("name") or "").strip()
        folder = (item.get("folder_path") or "").strip()
        if not name:
            continue
        match = by_prod_name.get(name.lower()) or (by_prod_folder.get(folder) if folder else None)
        if match:
            if old_id is not None:
                prod_id_map[int(old_id)] = match.id
            skipped["products"] += 1
            continue
        new_p = Product(
            account_id=acct_id,
            name=name[:128],
            category=(item.get("category") or "General")[:64],
            folder_path=(folder or f"clips/{name.replace(' ', '_')}")[:255],
            commission_rate=float(item.get("commission_rate") or 0.10),
            margin_rate=float(item.get("margin_rate") or 0.30),
            target_demographic=item.get("target_demographic"),
            active=bool(item.get("active", True)),
            hook_ideas=item.get("hook_ideas"),
            tiktok_product_id=item.get("tiktok_product_id"),
            tiktok_product_url=item.get("tiktok_product_url"),
            created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
        )
        db.add(new_p)
        await db.flush()
        by_prod_name[new_p.name.lower()] = new_p
        by_prod_folder[new_p.folder_path] = new_p
        if old_id is not None:
            prod_id_map[int(old_id)] = new_p.id
        restored["products"] += 1

    # 3. Aliases
    existing_aliases = {
        a.raw_alias
        for a in (await db.execute(select(Alias).where(Alias.account_id == acct_id))).scalars().all()
    }
    for item in data.get("aliases") or []:
        raw_alias = (item.get("raw_alias") or "").strip()
        if not raw_alias or raw_alias in existing_aliases:
            skipped["aliases"] += 1
            continue
        mapped_pid = prod_id_map.get(int(item["product_id"])) if item.get("product_id") is not None else None
        db.add(
            Alias(
                account_id=acct_id,
                product_id=mapped_pid,
                raw_alias=raw_alias[:255],
                normalized_alias=(item.get("normalized_alias") or raw_alias.lower())[:255],
                confidence=float(item.get("confidence") or 1.0),
                status=(item.get("status") or ("linked" if mapped_pid else "pending_review"))[:32],
                created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
            )
        )
        existing_aliases.add(raw_alias)
        restored["aliases"] += 1

    # 4. Posts (match existing by external IDs or fingerprint+created_at to avoid duplicates)
    existing_posts = (await db.execute(select(Post).where(Post.account_id == acct_id))).scalars().all()
    all_global_posts = (await db.execute(select(Post.buffer_post_id, Post.zernio_post_id, Post.tiktok_video_id))).all()
    used_buf = {r[0] for r in all_global_posts if r[0]}
    used_zernio = {r[1] for r in all_global_posts if r[1]}
    used_tt = {r[2] for r in all_global_posts if r[2]}

    post_by_buf = {p.buffer_post_id: p for p in existing_posts if p.buffer_post_id}
    post_by_zernio = {p.zernio_post_id: p for p in existing_posts if p.zernio_post_id}
    post_by_tt = {p.tiktok_video_id: p for p in existing_posts if p.tiktok_video_id}
    post_by_sig = {
        (p.caption or "", _iso(p.created_at)): p for p in existing_posts
    }
    post_id_map: Dict[int, int] = {}

    for item in data.get("posts") or []:
        old_id = item.get("id")
        buf_id = item.get("buffer_post_id")
        z_id = item.get("zernio_post_id")
        tt_id = item.get("tiktok_video_id")
        sig = (item.get("caption") or "", item.get("created_at"))

        existing_p = (
            (post_by_buf.get(buf_id) if buf_id else None)
            or (post_by_zernio.get(z_id) if z_id else None)
            or (post_by_tt.get(tt_id) if tt_id else None)
            or post_by_sig.get(sig)
        )
        if existing_p:
            if old_id is not None:
                post_id_map[int(old_id)] = existing_p.id
            skipped["posts"] += 1
            continue

        mapped_pid = prod_id_map.get(int(item["product_id"])) if item.get("product_id") is not None else None
        safe_buf = buf_id if (buf_id and buf_id not in used_buf) else None
        safe_z = z_id if (z_id and z_id not in used_zernio) else None
        safe_tt = tt_id if (tt_id and tt_id not in used_tt) else None
        if safe_buf:
            used_buf.add(safe_buf)
        if safe_z:
            used_zernio.add(safe_z)
        if safe_tt:
            used_tt.add(safe_tt)

        new_post = Post(
            account_id=acct_id,
            product_id=mapped_pid,
            render_id=item.get("render_id"),
            publish_provider=(item.get("publish_provider") or "buffer")[:32],
            buffer_post_id=safe_buf,
            zernio_post_id=safe_z,
            tiktok_video_id=safe_tt,
            publish_status_detail=item.get("publish_status_detail"),
            caption=item.get("caption"),
            caption_fingerprint=item.get("caption_fingerprint"),
            hook_style=item.get("hook_style"),
            style_id=item.get("style_id"),
            media_url=item.get("media_url"),
            mode=(item.get("mode") or "queue")[:32],
            scheduled_for=_parse_dt(item.get("scheduled_for")),
            posted_at=_parse_dt(item.get("posted_at")),
            status=(item.get("status") or "draft")[:32],
            error_message=item.get("error_message"),
            extra_json=item.get("extra_json"),
            metrics_updated_at=_parse_dt(item.get("metrics_updated_at")),
            tiktok_item_id=item.get("tiktok_item_id"),
            external_link=item.get("external_link"),
            created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
        )
        db.add(new_post)
        await db.flush()
        post_by_sig[(new_post.caption or "", _iso(new_post.created_at))] = new_post
        if old_id is not None:
            post_id_map[int(old_id)] = new_post.id
        restored["posts"] += 1

    # 5. PostMetricDaily
    existing_metrics = {
        (m.post_id, m.date)
        for m in (
            await db.execute(select(PostMetricDaily).where(PostMetricDaily.account_id == acct_id))
        ).scalars().all()
    }
    for item in data.get("post_metrics_daily") or []:
        old_post_id = item.get("post_id")
        mapped_post = post_id_map.get(int(old_post_id)) if old_post_id is not None else None
        m_date = item.get("date")
        if not mapped_post or not m_date or (mapped_post, m_date) in existing_metrics:
            skipped["post_metrics_daily"] += 1
            continue
        db.add(
            PostMetricDaily(
                account_id=acct_id,
                post_id=mapped_post,
                date=str(m_date)[:16],
                views=int(item.get("views") or 0),
                likes=int(item.get("likes") or 0),
                comments=int(item.get("comments") or 0),
                shares=int(item.get("shares") or 0),
                reach=item.get("reach"),
                engagement_rate=item.get("engagement_rate"),
                watch_time_min=item.get("watch_time_min"),
                avg_watch_time_sec=item.get("avg_watch_time_sec"),
                source=(item.get("source") or "buffer")[:32],
                created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
            )
        )
        existing_metrics.add((mapped_post, m_date))
        restored["post_metrics_daily"] += 1

    # 6. Orders
    existing_order_ids = {
        o.order_id
        for o in (await db.execute(select(Order).where(Order.account_id == acct_id))).scalars().all()
    }
    for item in data.get("orders") or []:
        oid = (item.get("order_id") or "").strip()
        if not oid or oid in existing_order_ids:
            skipped["orders"] += 1
            continue
        mapped_pid = prod_id_map.get(int(item["product_id"])) if item.get("product_id") is not None else None
        mapped_post = (
            post_id_map.get(int(item["matched_post_id"])) if item.get("matched_post_id") is not None else None
        )
        db.add(
            Order(
                account_id=acct_id,
                order_id=oid[:64],
                status_stage=(item.get("status_stage") or "unpaid")[:64],
                product_id=mapped_pid,
                product_name_raw=(item.get("product_name_raw") or "Unknown Product")[:255],
                price=float(item.get("price") or 0.0),
                quantity=int(item.get("quantity") or 1),
                gmv=float(item.get("gmv") or 0.0),
                commission_rate=float(item.get("commission_rate") or 0.10),
                est_commission=item.get("est_commission"),
                actual_commission=item.get("actual_commission"),
                settle_date_est=item.get("settle_date_est"),
                settle_date_changes=int(item.get("settle_date_changes") or 0),
                is_shop_ads=bool(item.get("is_shop_ads", False)),
                matched_post_id=mapped_post,
                confidence=float(item.get("confidence") or 1.0),
                order_date=item.get("order_date"),
                sku_id=item.get("sku_id"),
                product_id_tiktok=item.get("product_id_tiktok"),
                shop_name=item.get("shop_name"),
                order_type=item.get("order_type"),
                content_id=item.get("content_id"),
                content_type=item.get("content_type"),
                est_commission_base=item.get("est_commission_base"),
                actual_commission_base=item.get("actual_commission_base"),
                commission_breakdown_json=item.get("commission_breakdown_json"),
                source=(item.get("source") or "backup")[:32],
                source_priority=int(item.get("source_priority") or 1),
                attribution_method=item.get("attribution_method"),
                settlement_date_actual=item.get("settlement_date_actual"),
                extra_json=item.get("extra_json"),
                created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
            )
        )
        existing_order_ids.add(oid)
        restored["orders"] += 1

    # 7. Plans
    existing_plans = (await db.execute(select(Plan).where(Plan.account_id == acct_id))).scalars().all()
    plan_by_date = {pl.date: pl for pl in existing_plans}
    plan_id_map: Dict[int, int] = {}
    for item in data.get("plans") or []:
        old_pl_id = item.get("id")
        p_date = (item.get("date") or "").strip()
        if not p_date:
            continue
        existing_pl = plan_by_date.get(p_date)
        if existing_pl:
            if old_pl_id is not None:
                plan_id_map[int(old_pl_id)] = existing_pl.id
            skipped["plans"] += 1
            continue
        new_pl = Plan(
            account_id=acct_id,
            date=p_date[:16],
            status=(item.get("status") or "draft")[:32],
            dry_run=bool(item.get("dry_run", False)),
            created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
        )
        db.add(new_pl)
        await db.flush()
        plan_by_date[p_date] = new_pl
        if old_pl_id is not None:
            plan_id_map[int(old_pl_id)] = new_pl.id
        restored["plans"] += 1

    # 8. PlanSlots
    existing_slots = {
        (ps.plan_id, ps.slot_index)
        for ps in (await db.execute(select(PlanSlot).where(PlanSlot.account_id == acct_id))).scalars().all()
    }
    for item in data.get("plan_slots") or []:
        mapped_plan = plan_id_map.get(int(item["plan_id"])) if item.get("plan_id") is not None else None
        mapped_prod = prod_id_map.get(int(item["product_id"])) if item.get("product_id") is not None else None
        s_idx = item.get("slot_index")
        if mapped_plan is None or mapped_prod is None or s_idx is None:
            skipped["plan_slots"] += 1
            continue
        if (mapped_plan, int(s_idx)) in existing_slots:
            skipped["plan_slots"] += 1
            continue
        mapped_post = post_id_map.get(int(item["post_id"])) if item.get("post_id") is not None else None
        db.add(
            PlanSlot(
                account_id=acct_id,
                plan_id=mapped_plan,
                slot_index=int(s_idx),
                scheduled_time=(item.get("scheduled_time") or "09:00")[:8],
                product_id=mapped_prod,
                style_id=(item.get("style_id") or "style_1_classic_hook")[:64],
                hook_style=(item.get("hook_style") or "Classic Hook")[:64],
                hook_text=item.get("hook_text"),
                reason=item.get("reason") or "Restored from backup",
                locked=bool(item.get("locked", False)),
                source=(item.get("source") or "rules")[:32],
                status=(item.get("status") or "pending")[:32],
                render_id=item.get("render_id"),
                post_id=mapped_post,
                slot_type=item.get("slot_type"),
                points_snapshot=item.get("points_snapshot"),
                selection_json=item.get("selection_json"),
                created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
            )
        )
        existing_slots.add((mapped_plan, int(s_idx)))
        restored["plan_slots"] += 1

    # 9. Withdrawals
    existing_withdrawals = {
        (w.withdrawal_date, round(float(w.amount), 2), w.channel, w.reference_no or "")
        for w in (await db.execute(select(Withdrawal).where(Withdrawal.account_id == acct_id))).scalars().all()
    }
    for item in data.get("withdrawals") or []:
        w_date = item.get("withdrawal_date") or ""
        w_amt = round(float(item.get("amount") or 0.0), 2)
        w_chan = (item.get("channel") or "gcash")[:64]
        w_ref = item.get("reference_no") or ""
        sig = (w_date, w_amt, w_chan, w_ref)
        if not w_date or sig in existing_withdrawals:
            skipped["withdrawals"] += 1
            continue
        db.add(
            Withdrawal(
                account_id=acct_id,
                amount=w_amt,
                currency=(item.get("currency") or "PHP")[:16],
                channel=w_chan,
                reference_no=item.get("reference_no"),
                withdrawal_date=w_date[:16],
                status=(item.get("status") or "recorded")[:32],
                notes=item.get("notes"),
                receipt_path=item.get("receipt_path"),
                source=(item.get("source") or "backup")[:32],
                telegram_chat_id=item.get("telegram_chat_id"),
                telegram_message_id=item.get("telegram_message_id"),
                created_at=_parse_dt(item.get("created_at")) or datetime.utcnow(),
            )
        )
        existing_withdrawals.add(sig)
        restored["withdrawals"] += 1

    db.add(
        AuditLog(
            account_id=acct_id,
            action="BACKUP_RESTORED",
            actor="backup_restore",
            details_json=json.dumps({"backup_id": backup_id, "restored": restored, "skipped": skipped}),
        )
    )
    await db.commit()
    return {
        "ok": True,
        "account_id": acct_id,
        "backup_id": backup_id,
        "restored": restored,
        "skipped": skipped,
    }
