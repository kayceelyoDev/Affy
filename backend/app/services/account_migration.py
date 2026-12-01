import json
import os
import shutil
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
    ClipCaption,
    ClipTag,
    Order,
    Post,
    PostMetricDaily,
    Product,
    SalesDaily,
    Schedule,
    Setting,
    Withdrawal,
)
from backend.app.services.account_config import (
    SERVICE_ORDER,
    account_clips_root,
    get_publisher_provider,
    get_setting,
    merge_credentials,
    set_setting,
)

SUPPORTED_MIGRATION_SECTIONS = ("products", "clips", "orders", "posts", "settings", "credentials", "withdrawals", "schedules")

MIGRATABLE_SETTINGS = (
    "PUBLISHER_PROVIDER",
    "ZERNIO_DISPATCH_MODE",
    "ZERNIO_PRIVACY_LEVEL",
    "ZERNIO_ALLOW_COMMENT",
    "ZERNIO_ALLOW_DUET",
    "ZERNIO_ALLOW_STITCH",
    "PLANNER_SLOT_TIMES",
    "PLANNER_SLOTS_PER_DAY",
    "PLANNER_DISCOVERY_MIN",
    "PLANNER_DISCOVERY_MAX",
    "PLANNER_DECAY_HALF_LIFE_DAYS",
    "PLANNER_MATURITY_HOURS",
    "PLANNER_COOLDOWN_DAYS",
    "PLANNER_WINNER_THRESHOLD",
    "DEFAULT_RENDER_STYLE",
    "BANNED_CLAIMS",
    "SCORING_PROFILE",
    "DAILY_QUOTA",
    "TIMEZONE",
    "CURRENCY",
    "ENABLE_TIKTOK_AUDIO",
    "TELEGRAM_ANALYTICS_COMMANDS_ENABLED",
    "TELEGRAM_ANALYTICS_AUTO_UPDATE",
    "TELEGRAM_ANALYTICS_REPORT_RANGE",
)


def _target_product_folder(source_folder: str, target_account_id: int, prod_name: str, category: str) -> str:
    root = account_clips_root(target_account_id)
    cleaned = (source_folder or "").replace("\\", "/").strip("/")
    if cleaned.startswith("clips/"):
        rel = cleaned[len("clips/"):]
        return f"{root}/{rel}"
    if cleaned.startswith("accounts/"):
        parts = cleaned.split("/", 3)
        if len(parts) == 4 and parts[2] == "clips":
            return f"{root}/{parts[3]}"
    safe_cat = (category or "General").replace(" ", "_")
    safe_name = (prod_name or "Product").replace(" ", "_")
    return f"{root}/{safe_cat}/{safe_name}"


def _resolve_disk_path(file_path: str) -> Path:
    p = Path(file_path)
    if p.is_absolute():
        return p
    return Path(settings.DATA_DIR) / file_path


def _copy_or_link_clip_file(
    src_file_path: str,
    target_rel_path: str,
    clip_copy_mode: str = "copy",
) -> None:
    src_abs = _resolve_disk_path(src_file_path)
    if not src_abs.exists() or not src_abs.is_file():
        return
    dst_abs = _resolve_disk_path(target_rel_path)
    dst_abs.parent.mkdir(parents=True, exist_ok=True)
    if dst_abs.exists():
        return
    if clip_copy_mode == "hardlink":
        try:
            os.link(src_abs, dst_abs)
            return
        except OSError:
            pass
    shutil.copy2(src_abs, dst_abs)


def _unique_target_clip_path(base_rel: str, used_paths: set[str]) -> str:
    candidate = base_rel
    if candidate not in used_paths:
        used_paths.add(candidate)
        return candidate
    stem = str(Path(base_rel).with_suffix("")).replace("\\", "/")
    suffix = Path(base_rel).suffix or ".mp4"
    idx = 2
    while f"{stem}_{idx}{suffix}" in used_paths:
        idx += 1
    chosen = f"{stem}_{idx}{suffix}"
    used_paths.add(chosen)
    return chosen


def _normalize_sections(sections: Optional[List[str]]) -> List[str]:
    if not sections:
        return ["products", "clips", "settings"]
    result: List[str] = []
    for raw in sections:
        clean = (raw or "").strip().lower()
        if clean in SUPPORTED_MIGRATION_SECTIONS and clean not in result:
            result.append(clean)
    return result


async def _ensure_product_mapping(
    db: AsyncSession,
    source_account_id: int,
    target_account_id: int,
) -> Dict[int, int]:
    src_prods = (await db.execute(select(Product).where(Product.account_id == source_account_id))).scalars().all()
    tgt_prods = (await db.execute(select(Product).where(Product.account_id == target_account_id))).scalars().all()
    tgt_by_name = {p.name.strip().lower(): p.id for p in tgt_prods}
    return {sp.id: tgt_by_name[sp.name.strip().lower()] for sp in src_prods if sp.name.strip().lower() in tgt_by_name}


async def migrate_account_data(
    db: AsyncSession,
    source_account_id: int,
    target_account_id: int,
    sections: List[str],
    clip_copy_mode: str = "copy",
    on_conflict: str = "skip",
    credential_mode: str = "copy",
    actor: str = "admin",
) -> Dict[str, Any]:
    """Copy selected account data (products, clips, orders, posts, settings, credentials) cleanly into another account."""
    src_id = int(source_account_id)
    tgt_id = int(target_account_id)
    if src_id == tgt_id:
        raise ValueError("Source and target accounts must be different.")

    src_acc = await db.get(Account, src_id)
    tgt_acc = await db.get(Account, tgt_id)
    if not src_acc:
        raise ValueError(f"Source account #{src_id} not found.")
    if not tgt_acc:
        raise ValueError(f"Target account #{tgt_id} not found.")

    norm_sections = _normalize_sections(sections)
    if not norm_sections:
        raise ValueError("Select at least one data section to migrate.")

    conflict_mode = (on_conflict or "skip").strip().lower()
    if conflict_mode not in ("skip", "overwrite"):
        conflict_mode = "skip"

    counts: Dict[str, Any] = {}
    prod_id_map = await _ensure_product_mapping(db, src_id, tgt_id)

    if "products" in norm_sections:
        src_prods = (await db.execute(select(Product).where(Product.account_id == src_id))).scalars().all()
        tgt_prods = (await db.execute(select(Product).where(Product.account_id == tgt_id))).scalars().all()
        tgt_by_name = {p.name.strip().lower(): p for p in tgt_prods}
        tgt_folders = {p.folder_path for p in tgt_prods}

        created_p = 0
        updated_p = 0
        skipped_p = 0
        for sp in src_prods:
            key_name = sp.name.strip().lower()
            existing_tp = tgt_by_name.get(key_name)
            if existing_tp:
                prod_id_map[sp.id] = existing_tp.id
                if conflict_mode == "overwrite":
                    existing_tp.category = sp.category
                    existing_tp.commission_rate = sp.commission_rate
                    existing_tp.margin_rate = sp.margin_rate
                    existing_tp.target_demographic = sp.target_demographic
                    existing_tp.active = sp.active
                    existing_tp.hook_ideas = sp.hook_ideas
                    existing_tp.tiktok_product_id = sp.tiktok_product_id
                    existing_tp.tiktok_product_url = sp.tiktok_product_url
                    updated_p += 1
                else:
                    skipped_p += 1
                continue

            new_folder = _target_product_folder(sp.folder_path, tgt_id, sp.name, sp.category)
            base_folder = new_folder
            suffix = 2
            while new_folder in tgt_folders:
                new_folder = f"{base_folder}_{suffix}"
                suffix += 1
            tgt_folders.add(new_folder)

            tp = Product(
                account_id=tgt_id,
                name=sp.name,
                category=sp.category,
                folder_path=new_folder,
                commission_rate=sp.commission_rate,
                margin_rate=sp.margin_rate,
                target_demographic=sp.target_demographic,
                active=sp.active,
                hook_ideas=sp.hook_ideas,
                tiktok_product_id=sp.tiktok_product_id,
                tiktok_product_url=sp.tiktok_product_url,
            )
            db.add(tp)
            await db.flush()
            prod_id_map[sp.id] = tp.id
            tgt_by_name[key_name] = tp
            created_p += 1

        src_aliases = (await db.execute(select(Alias).where(Alias.account_id == src_id))).scalars().all()
        tgt_alias_raws = {
            a.raw_alias
            for a in (await db.execute(select(Alias).where(Alias.account_id == tgt_id))).scalars().all()
        }
        aliases_copied = 0
        for al in src_aliases:
            if al.raw_alias in tgt_alias_raws:
                continue
            mapped_pid = prod_id_map.get(al.product_id) if al.product_id else None
            db.add(
                Alias(
                    account_id=tgt_id,
                    product_id=mapped_pid,
                    raw_alias=al.raw_alias,
                    normalized_alias=al.normalized_alias,
                    confidence=al.confidence,
                    status=al.status,
                )
            )
            tgt_alias_raws.add(al.raw_alias)
            aliases_copied += 1

        counts["products"] = {"created": created_p, "updated": updated_p, "skipped": skipped_p, "aliases_copied": aliases_copied}

    if "clips" in norm_sections:
        src_clips = (await db.execute(select(Clip).where(Clip.account_id == src_id))).scalars().all()
        all_existing_paths = set((await db.execute(select(Clip.file_path))).scalars().all())
        tgt_prod_folders = {
            p.id: p.folder_path
            for p in (await db.execute(select(Product).where(Product.account_id == tgt_id))).scalars().all()
        }

        copied_clips = 0
        skipped_clips = 0
        for sc in src_clips:
            mapped_pid = prod_id_map.get(sc.product_id)
            if not mapped_pid:
                skipped_clips += 1
                continue
            target_folder = tgt_prod_folders.get(mapped_pid) or account_clips_root(tgt_id)
            raw_rel = f"{target_folder.rstrip('/')}/{sc.filename}"
            unique_rel = _unique_target_clip_path(raw_rel, all_existing_paths)
            _copy_or_link_clip_file(sc.file_path, unique_rel, clip_copy_mode=clip_copy_mode)

            new_clip = Clip(
                account_id=tgt_id,
                product_id=mapped_pid,
                file_path=unique_rel,
                filename=Path(unique_rel).name,
                size_bytes=sc.size_bytes,
                duration_seconds=sc.duration_seconds,
                width=sc.width,
                height=sc.height,
                fps=sc.fps,
                codec=sc.codec,
                is_hdr=sc.is_hdr,
                has_audio=sc.has_audio,
                is_silent=sc.is_silent,
                status=sc.status,
                thumbnail_path=sc.thumbnail_path,
                rotation=sc.rotation,
                content_hash=sc.content_hash,
                use_count=0,
                favorite=sc.favorite,
            )
            db.add(new_clip)
            await db.flush()

            src_tags = (await db.execute(select(ClipTag).where(ClipTag.clip_id == sc.id))).scalars().all()
            for t in src_tags:
                db.add(ClipTag(clip_id=new_clip.id, tag=t.tag))

            src_caps = (await db.execute(select(ClipCaption).where(ClipCaption.clip_id == sc.id))).scalars().all()
            for cap in src_caps:
                db.add(
                    ClipCaption(
                        clip_id=new_clip.id,
                        product_id=mapped_pid,
                        language=cap.language,
                        caption_text=cap.caption_text,
                        model_used=cap.model_used,
                    )
                )
            copied_clips += 1

        counts["clips"] = {"copied": copied_clips, "skipped": skipped_clips}

    if "orders" in norm_sections:
        src_orders = (await db.execute(select(Order).where(Order.account_id == src_id))).scalars().all()
        existing_order_ids = set(
            (await db.execute(select(Order.order_id).where(Order.account_id == tgt_id))).scalars().all()
        )
        copied_o = 0
        skipped_o = 0
        for o in src_orders:
            if o.order_id in existing_order_ids:
                skipped_o += 1
                continue
            db.add(
                Order(
                    account_id=tgt_id,
                    order_id=o.order_id,
                    status_stage=o.status_stage,
                    product_id=prod_id_map.get(o.product_id) if o.product_id else None,
                    product_name_raw=o.product_name_raw,
                    price=o.price,
                    quantity=o.quantity,
                    gmv=o.gmv,
                    commission_rate=o.commission_rate,
                    est_commission=o.est_commission,
                    actual_commission=o.actual_commission,
                    settle_date_est=o.settle_date_est,
                    settle_date_changes=o.settle_date_changes,
                    is_shop_ads=o.is_shop_ads,
                    confidence=o.confidence,
                    order_date=o.order_date,
                    sku_id=o.sku_id,
                    product_id_tiktok=o.product_id_tiktok,
                    shop_name=o.shop_name,
                    order_type=o.order_type,
                    content_id=o.content_id,
                    content_type=o.content_type,
                    est_commission_base=o.est_commission_base,
                    actual_commission_base=o.actual_commission_base,
                    commission_breakdown_json=o.commission_breakdown_json,
                    source=o.source,
                    source_priority=o.source_priority,
                    attribution_method=o.attribution_method,
                    settlement_date_actual=o.settlement_date_actual,
                    extra_json=o.extra_json,
                )
            )
            existing_order_ids.add(o.order_id)
            copied_o += 1

        src_sales = (await db.execute(select(SalesDaily).where(SalesDaily.account_id == src_id))).scalars().all()
        existing_sales_keys = {
            (sd.date, sd.product_id)
            for sd in (await db.execute(select(SalesDaily).where(SalesDaily.account_id == tgt_id))).scalars().all()
        }
        for sd in src_sales:
            mapped_pid = prod_id_map.get(sd.product_id) if sd.product_id else None
            if (sd.date, mapped_pid) in existing_sales_keys:
                continue
            db.add(
                SalesDaily(
                    account_id=tgt_id,
                    date=sd.date,
                    product_id=mapped_pid,
                    orders_count=sd.orders_count,
                    gmv=sd.gmv,
                    est_commission=sd.est_commission,
                    settled_commission=sd.settled_commission,
                    refunds_count=sd.refunds_count,
                )
            )
            existing_sales_keys.add((sd.date, mapped_pid))

        counts["orders"] = {"copied": copied_o, "skipped": skipped_o}

    if "posts" in norm_sections:
        src_posts = (await db.execute(select(Post).where(Post.account_id == src_id))).scalars().all()
        copied_posts = 0
        copied_metrics = 0
        for p in src_posts:
            try:
                extra_payload = json.loads(p.extra_json) if p.extra_json else {}
                if not isinstance(extra_payload, dict):
                    extra_payload = {}
            except Exception:
                extra_payload = {}
            extra_payload["migrated_source_ids"] = {
                "source_account_id": src_id,
                "source_post_id": p.id,
                "buffer_post_id": p.buffer_post_id,
                "zernio_post_id": p.zernio_post_id,
                "tiktok_video_id": p.tiktok_video_id,
            }
            new_post = Post(
                account_id=tgt_id,
                product_id=prod_id_map.get(p.product_id) if p.product_id else None,
                render_id=None,
                publish_provider=p.publish_provider or "buffer",
                buffer_post_id=None,
                zernio_post_id=None,
                tiktok_video_id=None,
                publish_status_detail=p.publish_status_detail,
                caption=p.caption,
                caption_fingerprint=p.caption_fingerprint,
                hook_style=p.hook_style,
                style_id=p.style_id,
                media_url=p.media_url,
                mode=p.mode,
                scheduled_for=p.scheduled_for,
                posted_at=p.posted_at,
                status=p.status,
                error_message=p.error_message,
                extra_json=json.dumps(extra_payload),
                metrics_updated_at=p.metrics_updated_at,
                tiktok_item_id=p.tiktok_item_id,
                external_link=p.external_link,
            )
            db.add(new_post)
            await db.flush()
            copied_posts += 1

            src_metrics = (await db.execute(select(PostMetricDaily).where(PostMetricDaily.post_id == p.id))).scalars().all()
            for m in src_metrics:
                db.add(
                    PostMetricDaily(
                        account_id=tgt_id,
                        post_id=new_post.id,
                        date=m.date,
                        views=m.views,
                        likes=m.likes,
                        comments=m.comments,
                        shares=m.shares,
                        reach=m.reach,
                        engagement_rate=m.engagement_rate,
                        watch_time_min=m.watch_time_min,
                        avg_watch_time_sec=m.avg_watch_time_sec,
                        source=m.source,
                    )
                )
                copied_metrics += 1

        counts["posts"] = {"copied": copied_posts, "metrics_copied": copied_metrics}

    if "settings" in norm_sections:
        copied_cfg = 0
        for cfg_key in MIGRATABLE_SETTINGS:
            val = await get_setting(db, cfg_key, account_id=src_id, follow_link=False)
            if val is not None:
                existing_tgt = await get_setting(db, cfg_key, account_id=tgt_id, follow_link=False)
                if existing_tgt is not None and conflict_mode == "skip":
                    continue
                await set_setting(
                    db,
                    cfg_key,
                    val,
                    account_id=tgt_id,
                    actor=actor,
                    detach_link=False,
                    commit=False,
                )
                copied_cfg += 1
        counts["settings"] = {"copied": copied_cfg}

    if "credentials" in norm_sections:
        merge_res = await merge_credentials(
            db,
            target_account_id=tgt_id,
            source_account_id=src_id,
            services=list(SERVICE_ORDER),
            mode=credential_mode,
            only_missing=(conflict_mode == "skip"),
            actor=actor,
        )
        counts["credentials"] = {
            "merged_services": merge_res.get("merged_services", []),
            "skipped_services": merge_res.get("skipped_services", []),
        }

    if "withdrawals" in norm_sections:
        src_withdrawals = (await db.execute(select(Withdrawal).where(Withdrawal.account_id == src_id))).scalars().all()
        existing_w_keys = {
            (w.withdrawal_date, float(w.amount), w.channel, w.reference_no or "")
            for w in (await db.execute(select(Withdrawal).where(Withdrawal.account_id == tgt_id))).scalars().all()
        }
        copied_w = 0
        skipped_w = 0
        for w in src_withdrawals:
            key = (w.withdrawal_date, float(w.amount), w.channel, w.reference_no or "")
            if key in existing_w_keys and conflict_mode == "skip":
                skipped_w += 1
                continue
            db.add(
                Withdrawal(
                    account_id=tgt_id,
                    amount=float(w.amount),
                    currency=w.currency,
                    channel=w.channel,
                    reference_no=w.reference_no,
                    withdrawal_date=w.withdrawal_date,
                    status=w.status,
                    notes=w.notes,
                    receipt_path=w.receipt_path,
                    source=w.source,
                    telegram_chat_id=w.telegram_chat_id,
                    telegram_message_id=w.telegram_message_id,
                )
            )
            existing_w_keys.add(key)
            copied_w += 1
        counts["withdrawals"] = {"copied": copied_w, "skipped": skipped_w}

    db.add(
        AuditLog(
            account_id=tgt_id,
            action="ACCOUNT_DATA_MIGRATED",
            actor=actor,
            details_json=json.dumps({
                "source_account_id": src_id,
                "target_account_id": tgt_id,
                "sections": norm_sections,
                "on_conflict": conflict_mode,
                "counts": counts,
            }),
        )
    )
    await db.commit()
    return {
        "ok": True,
        "source_account_id": src_id,
        "target_account_id": tgt_id,
        "sections": norm_sections,
        "counts": counts,
    }


async def export_account_bundle(
    db: AsyncSession,
    account_id: int,
    include_secrets: bool = False,
) -> Dict[str, Any]:
    """Export an account's portable JSON bundle (products, aliases, clips metadata, orders, posts, settings)."""
    acct_id = int(account_id)
    acct = await db.get(Account, acct_id)
    if not acct:
        raise ValueError(f"Account #{acct_id} not found.")

    products = (await db.execute(select(Product).where(Product.account_id == acct_id).order_by(Product.id.asc()))).scalars().all()
    aliases = (await db.execute(select(Alias).where(Alias.account_id == acct_id))).scalars().all()
    clips = (await db.execute(select(Clip).where(Clip.account_id == acct_id))).scalars().all()
    orders = (await db.execute(select(Order).where(Order.account_id == acct_id))).scalars().all()
    posts = (await db.execute(select(Post).where(Post.account_id == acct_id))).scalars().all()
    metrics = (await db.execute(select(PostMetricDaily).where(PostMetricDaily.account_id == acct_id))).scalars().all()
    schedules = (await db.execute(select(Schedule).where(Schedule.account_id == acct_id))).scalars().all()
    withdrawals = (await db.execute(select(Withdrawal).where(Withdrawal.account_id == acct_id).order_by(Withdrawal.id.asc()))).scalars().all()

    prod_name_by_id = {p.id: p.name for p in products}
    metrics_by_post: Dict[int, List[Dict[str, Any]]] = {}
    for m in metrics:
        metrics_by_post.setdefault(m.post_id, []).append({
            "date": m.date,
            "views": m.views,
            "likes": m.likes,
            "comments": m.comments,
            "shares": m.shares,
            "reach": m.reach,
            "engagement_rate": m.engagement_rate,
            "source": m.source,
        })

    settings_map: Dict[str, str] = {}
    for k in MIGRATABLE_SETTINGS:
        val = await get_setting(db, k, account_id=acct_id, follow_link=False)
        if val is not None:
            settings_map[k] = val

    return {
        "format": "affiliate-autopilot-account-export",
        "version": 1,
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "secrets_included": False if not include_secrets else True,
        "account": {
            "id": acct.id,
            "slug": acct.slug,
            "name": acct.name,
            "handle": acct.handle,
            "color": acct.color,
            "notes": acct.notes,
            "publisher_provider": await get_publisher_provider(db, acct_id),
        },
        "settings": settings_map,
        "schedules": [
            {
                "job_type": s.job_type or s.id,
                "name": s.name,
                "description": s.description,
                "cron_expression": s.cron_expression,
                "enabled": bool(s.enabled),
                "timezone": s.timezone,
                "settings_json": s.settings_json,
            }
            for s in schedules
        ],
        "products": [
            {
                "name": p.name,
                "category": p.category,
                "commission_rate": p.commission_rate,
                "margin_rate": p.margin_rate,
                "target_demographic": p.target_demographic,
                "active": bool(p.active),
                "hook_ideas": p.hook_ideas,
                "tiktok_product_id": p.tiktok_product_id,
                "tiktok_product_url": p.tiktok_product_url,
            }
            for p in products
        ],
        "aliases": [
            {
                "product_name": prod_name_by_id.get(a.product_id),
                "raw_alias": a.raw_alias,
                "normalized_alias": a.normalized_alias,
                "confidence": a.confidence,
                "status": a.status,
            }
            for a in aliases
        ],
        "clips": [
            {
                "product_name": prod_name_by_id.get(c.product_id),
                "filename": c.filename,
                "file_path": c.file_path,
                "size_bytes": c.size_bytes,
                "duration_seconds": c.duration_seconds,
                "width": c.width,
                "height": c.height,
                "fps": c.fps,
                "codec": c.codec,
                "status": c.status,
                "content_hash": c.content_hash,
                "favorite": bool(c.favorite),
            }
            for c in clips
        ],
        "orders": [
            {
                "order_id": o.order_id,
                "status_stage": o.status_stage,
                "product_name": prod_name_by_id.get(o.product_id) if o.product_id else None,
                "product_name_raw": o.product_name_raw,
                "price": o.price,
                "quantity": o.quantity,
                "gmv": o.gmv,
                "commission_rate": o.commission_rate,
                "est_commission": o.est_commission,
                "actual_commission": o.actual_commission,
                "settle_date_est": o.settle_date_est,
                "settle_date_changes": o.settle_date_changes,
                "settlement_date_actual": o.settlement_date_actual,
                "is_shop_ads": bool(o.is_shop_ads),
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
                "extra_json": o.extra_json,
            }
            for o in orders
        ],
        "withdrawals": [
            {
                "amount": float(w.amount),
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
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in withdrawals
        ],
        "posts": [
            {
                "product_name": prod_name_by_id.get(p.product_id) if p.product_id else None,
                "publish_provider": p.publish_provider,
                "caption": p.caption,
                "caption_fingerprint": p.caption_fingerprint,
                "hook_style": p.hook_style,
                "style_id": p.style_id,
                "media_url": p.media_url,
                "mode": p.mode,
                "scheduled_for": p.scheduled_for.isoformat() if p.scheduled_for else None,
                "posted_at": p.posted_at.isoformat() if p.posted_at else None,
                "status": p.status,
                "external_link": p.external_link,
                "metrics": metrics_by_post.get(p.id, []),
            }
            for p in posts
        ],
    }


async def import_account_bundle(
    db: AsyncSession,
    target_account_id: int,
    bundle: Dict[str, Any],
    sections: Optional[List[str]] = None,
    on_conflict: str = "skip",
    actor: str = "admin",
) -> Dict[str, Any]:
    """Import a portable account JSON bundle into target_account_id."""
    if not isinstance(bundle, dict) or bundle.get("format") != "affiliate-autopilot-account-export":
        raise ValueError("Invalid bundle format: expected 'affiliate-autopilot-account-export'.")

    tgt_id = int(target_account_id)
    tgt_acc = await db.get(Account, tgt_id)
    if not tgt_acc:
        raise ValueError(f"Target account #{tgt_id} not found.")

    norm_sections = _normalize_sections(
        sections or ["products", "clips", "orders", "posts", "settings", "withdrawals", "schedules"]
    )
    conflict_mode = (on_conflict or "skip").strip().lower()
    counts: Dict[str, Any] = {}

    existing_prods = (await db.execute(select(Product).where(Product.account_id == tgt_id))).scalars().all()
    prod_by_name = {p.name.strip().lower(): p for p in existing_prods}
    used_folders = {p.folder_path for p in existing_prods}

    if "products" in norm_sections:
        created_p = 0
        updated_p = 0
        skipped_p = 0
        for item in bundle.get("products") or []:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            pname = str(item["name"]).strip()
            key_name = pname.lower()
            existing_p = prod_by_name.get(key_name)
            if existing_p:
                if conflict_mode == "overwrite":
                    existing_p.category = item.get("category", existing_p.category)
                    existing_p.commission_rate = float(item.get("commission_rate", existing_p.commission_rate))
                    existing_p.margin_rate = float(item.get("margin_rate", existing_p.margin_rate))
                    existing_p.target_demographic = item.get("target_demographic")
                    existing_p.active = bool(item.get("active", True))
                    existing_p.hook_ideas = item.get("hook_ideas")
                    existing_p.tiktok_product_id = item.get("tiktok_product_id")
                    existing_p.tiktok_product_url = item.get("tiktok_product_url")
                    updated_p += 1
                else:
                    skipped_p += 1
                continue

            cat = str(item.get("category") or "General")
            folder = _target_product_folder("", tgt_id, pname, cat)
            base_f = folder
            idx = 2
            while folder in used_folders:
                folder = f"{base_f}_{idx}"
                idx += 1
            used_folders.add(folder)

            tp = Product(
                account_id=tgt_id,
                name=pname,
                category=cat,
                folder_path=folder,
                commission_rate=float(item.get("commission_rate", 0.15)),
                margin_rate=float(item.get("margin_rate", 0.35)),
                target_demographic=item.get("target_demographic"),
                active=bool(item.get("active", True)),
                hook_ideas=item.get("hook_ideas"),
                tiktok_product_id=item.get("tiktok_product_id"),
                tiktok_product_url=item.get("tiktok_product_url"),
            )
            db.add(tp)
            await db.flush()
            prod_by_name[key_name] = tp
            created_p += 1

        existing_aliases = {
            a.raw_alias
            for a in (await db.execute(select(Alias).where(Alias.account_id == tgt_id))).scalars().all()
        }
        aliases_imported = 0
        for al in bundle.get("aliases") or []:
            if not isinstance(al, dict) or not al.get("raw_alias"):
                continue
            raw_a = str(al["raw_alias"])
            if raw_a in existing_aliases:
                continue
            pname = str(al.get("product_name") or "").strip().lower()
            mapped_p = prod_by_name.get(pname)
            db.add(
                Alias(
                    account_id=tgt_id,
                    product_id=mapped_p.id if mapped_p else None,
                    raw_alias=raw_a,
                    normalized_alias=str(al.get("normalized_alias") or raw_a.lower()),
                    confidence=float(al.get("confidence", 1.0)),
                    status=str(al.get("status") or "linked"),
                )
            )
            existing_aliases.add(raw_a)
            aliases_imported += 1

        counts["products"] = {"created": created_p, "updated": updated_p, "skipped": skipped_p, "aliases_imported": aliases_imported}

    if "clips" in norm_sections:
        all_paths = set((await db.execute(select(Clip.file_path))).scalars().all())
        imported_clips = 0
        skipped_clips = 0
        for c in bundle.get("clips") or []:
            if not isinstance(c, dict) or not c.get("filename"):
                continue
            pname = str(c.get("product_name") or "").strip().lower()
            mapped_p = prod_by_name.get(pname)
            if not mapped_p:
                skipped_clips += 1
                continue
            unique_rel = _unique_target_clip_path(f"{mapped_p.folder_path.rstrip('/')}/{c['filename']}", all_paths)
            db.add(
                Clip(
                    account_id=tgt_id,
                    product_id=mapped_p.id,
                    file_path=unique_rel,
                    filename=Path(unique_rel).name,
                    size_bytes=int(c.get("size_bytes", 0)),
                    duration_seconds=float(c.get("duration_seconds", 0.0)),
                    width=int(c.get("width", 1080)),
                    height=int(c.get("height", 1920)),
                    fps=float(c.get("fps", 30.0)),
                    codec=str(c.get("codec") or "h264"),
                    status=str(c.get("status") or "usable"),
                    content_hash=c.get("content_hash"),
                    favorite=bool(c.get("favorite", False)),
                )
            )
            imported_clips += 1
        counts["clips"] = {"imported": imported_clips, "skipped": skipped_clips}

    if "orders" in norm_sections:
        existing_oids = set(
            (await db.execute(select(Order.order_id).where(Order.account_id == tgt_id))).scalars().all()
        )
        imported_o = 0
        skipped_o = 0
        for o in bundle.get("orders") or []:
            if not isinstance(o, dict) or not o.get("order_id"):
                continue
            oid = str(o["order_id"])
            if oid in existing_oids:
                skipped_o += 1
                continue
            pname = str(o.get("product_name") or "").strip().lower()
            mapped_p = prod_by_name.get(pname)
            db.add(
                Order(
                    account_id=tgt_id,
                    order_id=oid,
                    status_stage=str(o.get("status_stage") or "unpaid"),
                    product_id=mapped_p.id if mapped_p else None,
                    product_name_raw=str(o.get("product_name_raw") or pname or "Imported Product"),
                    price=float(o.get("price", 0.0)),
                    quantity=int(o.get("quantity", 1)),
                    gmv=float(o.get("gmv", 0.0)),
                    commission_rate=float(o.get("commission_rate", 0.1)),
                    est_commission=o.get("est_commission"),
                    actual_commission=o.get("actual_commission"),
                    settle_date_est=o.get("settle_date_est"),
                    settle_date_changes=int(o.get("settle_date_changes", 0) or 0),
                    settlement_date_actual=o.get("settlement_date_actual"),
                    is_shop_ads=bool(o.get("is_shop_ads", False)),
                    confidence=float(o.get("confidence", 1.0) or 1.0),
                    order_date=o.get("order_date"),
                    sku_id=o.get("sku_id"),
                    product_id_tiktok=o.get("product_id_tiktok"),
                    shop_name=o.get("shop_name"),
                    order_type=o.get("order_type"),
                    content_id=o.get("content_id"),
                    content_type=o.get("content_type"),
                    est_commission_base=o.get("est_commission_base"),
                    actual_commission_base=o.get("actual_commission_base"),
                    commission_breakdown_json=o.get("commission_breakdown_json"),
                    source=str(o.get("source") or "import"),
                    source_priority=int(o.get("source_priority", 1) or 1),
                    attribution_method=o.get("attribution_method"),
                    extra_json=o.get("extra_json"),
                )
            )
            existing_oids.add(oid)
            imported_o += 1
        counts["orders"] = {"imported": imported_o, "skipped": skipped_o}

    if "posts" in norm_sections:
        imported_posts = 0
        for p in bundle.get("posts") or []:
            if not isinstance(p, dict):
                continue
            pname = str(p.get("product_name") or "").strip().lower()
            mapped_p = prod_by_name.get(pname)
            sched_dt = None
            if p.get("scheduled_for"):
                try:
                    sched_dt = datetime.fromisoformat(str(p["scheduled_for"]).replace("Z", "+00:00")).replace(tzinfo=None)
                except Exception:
                    pass
            posted_dt = None
            if p.get("posted_at"):
                try:
                    posted_dt = datetime.fromisoformat(str(p["posted_at"]).replace("Z", "+00:00")).replace(tzinfo=None)
                except Exception:
                    pass
            new_p = Post(
                account_id=tgt_id,
                product_id=mapped_p.id if mapped_p else None,
                publish_provider=str(p.get("publish_provider") or "buffer"),
                caption=p.get("caption"),
                caption_fingerprint=p.get("caption_fingerprint"),
                hook_style=p.get("hook_style"),
                style_id=p.get("style_id"),
                media_url=p.get("media_url"),
                mode=str(p.get("mode") or "queue"),
                scheduled_for=sched_dt,
                posted_at=posted_dt,
                status=str(p.get("status") or "draft"),
                external_link=p.get("external_link"),
            )
            db.add(new_p)
            await db.flush()
            for m in p.get("metrics") or []:
                if not isinstance(m, dict) or not m.get("date"):
                    continue
                db.add(
                    PostMetricDaily(
                        account_id=tgt_id,
                        post_id=new_p.id,
                        date=str(m["date"]),
                        views=int(m.get("views", 0)),
                        likes=int(m.get("likes", 0)),
                        comments=int(m.get("comments", 0)),
                        shares=int(m.get("shares", 0)),
                        reach=m.get("reach"),
                        engagement_rate=m.get("engagement_rate"),
                        source=str(m.get("source") or "import"),
                    )
                )
            imported_posts += 1
        counts["posts"] = {"imported": imported_posts}

    if "settings" in norm_sections:
        imported_cfg = 0
        for k, v in (bundle.get("settings") or {}).items():
            if k not in MIGRATABLE_SETTINGS:
                continue
            existing_val = await get_setting(db, k, account_id=tgt_id, follow_link=False)
            if existing_val is not None and conflict_mode == "skip":
                continue
            await set_setting(db, k, str(v), account_id=tgt_id, actor=actor, detach_link=False, commit=False)
            imported_cfg += 1
        counts["settings"] = {"imported": imported_cfg}

    if "withdrawals" in norm_sections:
        existing_w_keys = {
            (w.withdrawal_date, float(w.amount), w.channel, w.reference_no or "")
            for w in (await db.execute(select(Withdrawal).where(Withdrawal.account_id == tgt_id))).scalars().all()
        }
        imported_w = 0
        skipped_w = 0
        for w in bundle.get("withdrawals") or []:
            if not isinstance(w, dict) or w.get("amount") is None or not w.get("withdrawal_date"):
                continue
            amt = float(w["amount"])
            wdate = str(w["withdrawal_date"])
            chan = str(w.get("channel") or "gcash")
            ref = w.get("reference_no")
            key = (wdate, amt, chan, ref or "")
            if key in existing_w_keys and conflict_mode == "skip":
                skipped_w += 1
                continue
            db.add(
                Withdrawal(
                    account_id=tgt_id,
                    amount=amt,
                    currency=str(w.get("currency") or "PHP"),
                    channel=chan,
                    reference_no=ref,
                    withdrawal_date=wdate,
                    status=str(w.get("status") or "recorded"),
                    notes=w.get("notes"),
                    receipt_path=w.get("receipt_path"),
                    source=str(w.get("source") or "import"),
                    telegram_chat_id=w.get("telegram_chat_id"),
                    telegram_message_id=w.get("telegram_message_id"),
                )
            )
            existing_w_keys.add(key)
            imported_w += 1
        counts["withdrawals"] = {"imported": imported_w, "skipped": skipped_w}

    if ("schedules" in norm_sections or "settings" in norm_sections) and bundle.get("schedules"):
        from backend.app.services.scheduler import (
            DEFAULT_SCHEDULE_MAP,
            compute_next_run,
            schedule_id_for_account,
        )

        imported_sched = 0
        skipped_sched = 0
        for s in bundle.get("schedules") or []:
            if not isinstance(s, dict) or not s.get("job_type"):
                continue
            job_type = str(s["job_type"]).strip()
            sid = schedule_id_for_account(job_type, tgt_id)
            existing_s = await db.get(Schedule, sid)
            cron_expr = str(s.get("cron_expression") or DEFAULT_SCHEDULE_MAP.get(job_type, {}).get("cron_expression") or "0 0 * * *")
            tz_str = str(s.get("timezone") or "Asia/Manila")
            enabled_val = bool(s.get("enabled", True))
            settings_json = s.get("settings_json")
            if existing_s:
                if conflict_mode == "skip":
                    skipped_sched += 1
                    continue
                existing_s.cron_expression = cron_expr
                existing_s.enabled = enabled_val
                existing_s.timezone = tz_str
                if settings_json is not None:
                    existing_s.settings_json = settings_json
                existing_s.next_run_at = compute_next_run(cron_expr, tz_str, enabled_val)
                imported_sched += 1
            else:
                meta = DEFAULT_SCHEDULE_MAP.get(job_type, {})
                db.add(
                    Schedule(
                        id=sid,
                        account_id=tgt_id,
                        job_type=job_type,
                        name=str(s.get("name") or meta.get("name") or job_type),
                        description=s.get("description") or meta.get("description"),
                        cron_expression=cron_expr,
                        enabled=enabled_val,
                        timezone=tz_str,
                        settings_json=settings_json,
                        next_run_at=compute_next_run(cron_expr, tz_str, enabled_val),
                    )
                )
                imported_sched += 1
        counts["schedules"] = {"imported": imported_sched, "skipped": skipped_sched}

    db.add(
        AuditLog(
            account_id=tgt_id,
            action="ACCOUNT_DATA_IMPORTED",
            actor=actor,
            details_json=json.dumps({"target_account_id": tgt_id, "sections": norm_sections, "counts": counts}),
        )
    )
    await db.commit()
    return {"ok": True, "target_account_id": tgt_id, "sections": norm_sections, "counts": counts}
